from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.integration.services import (
    schedule_trial_resource_dispatch,
    trial_resource_capabilities,
)

from ..dto import RecommendationRequestInput, RecommendationResultInput
from ..models import (
    Project,
    ProjectMember,
    RecommendationPool,
    RecommendationStatus,
    ResourceDispatchStatus,
    TrialRecommendationRequest,
    TrialResourceCandidate,
    TrialStatus,
)
from ..project_status import ProjectStatus
from .trial_resource_access import (
    acquire_idempotency_lock,
    lock_active_trial,
    payload_fingerprint,
    require_trial_resource_editor,
    require_trial_resource_operation,
)


def _result(row):
    candidates = [
        {
            "candidate_id": candidate.pk,
            "person_id": candidate.person_id,
            "display_name": candidate.display_name_snapshot,
            "employee_no": candidate.employee_no_snapshot or None,
            "source_pool": candidate.source_pool,
        }
        for candidate in row.candidates.order_by("id")
    ]
    return {
        "request_id": row.pk,
        "trial_id": row.trial_id,
        "pool": row.pool,
        "status": row.status,
        "dispatch_status": row.dispatch_status,
        "candidate_count": row.candidate_count,
        "can_retry": row.status == RecommendationStatus.FAILED
        or row.dispatch_status == ResourceDispatchStatus.FAILED,
        "error_code": row.error_code,
        "external_request_id": row.external_request_id,
        "version": row.version,
        "created_at": row.created_at,
        "expires_at": row.expires_at,
        "candidates": candidates,
    }


def can_query_other_project(trial):
    latest_idle = trial.recommendation_requests.filter(pool=RecommendationPool.IDLE).last()
    return bool(
        latest_idle
        and latest_idle.status == RecommendationStatus.SUCCEEDED
        and latest_idle.candidate_count == 0
        and latest_idle.expires_at is not None
        and latest_idle.expires_at > timezone.now()
    )


@transaction.atomic
def create_recommendation_request(actor, trial_id, data):
    require_trial_resource_editor(actor, "request_trial_recommendation")
    payload = validated(RecommendationRequestInput, data)
    fingerprint = payload_fingerprint({"trial_id": trial_id, "pool": payload["pool"]})
    acquire_idempotency_lock("trial-recommendation", actor.pk, payload["idempotency_key"])
    previous = TrialRecommendationRequest.objects.filter(
        requested_by=actor,
        idempotency_key=payload["idempotency_key"],
    ).first()
    if previous:
        if previous.request_hash != fingerprint:
            raise HttpError(409, "幂等键已用于其他推荐请求")
        require_trial_resource_operation(
            actor, previous.trial.project_id, "request_trial_recommendation"
        )
        return _result(previous)

    _project, trial = lock_active_trial(actor, trial_id, "request_trial_recommendation")
    if payload["pool"] == RecommendationPool.OTHER_PROJECT and not can_query_other_project(trial):
        raise HttpError(409, "空闲人员推荐结果须在有效期内且无人选，才能查询其他项目")

    capability = trial_resource_capabilities()["recommendation"]
    status = (
        RecommendationStatus.PENDING
        if capability["configured"]
        else RecommendationStatus.NOT_CONFIGURED
    )
    dispatch_status = (
        ResourceDispatchStatus.PENDING
        if capability["configured"]
        else ResourceDispatchStatus.NOT_CONFIGURED
    )
    row = TrialRecommendationRequest.objects.create(
        trial=trial,
        pool=payload["pool"],
        status=status,
        dispatch_status=dispatch_status,
        requested_by=actor,
        idempotency_key=payload["idempotency_key"],
        request_hash=fingerprint,
        error_code="" if capability["configured"] else capability["code"],
    )
    record_business_operation(
        actor=actor,
        action="trial.recommendation_requested",
        object_type="trial_resource_request",
        object_id=row.pk,
        after={
            "trial_id": trial.pk,
            "pool": row.pool,
            "status": row.status,
            "candidate_count": 0,
            "error_code": row.error_code,
            "version": row.version,
        },
    )
    if capability["configured"]:
        schedule_trial_resource_dispatch("recommendation", row.pk)
    return _result(row)


def _validated_candidate(request, payload):
    person = get_object_or_404(
        Person,
        pk=payload["person_id"],
        status="ACTIVE",
        person_type="INTERNAL",
    )
    source_project = None
    if request.pool == RecommendationPool.IDLE:
        if payload["source_project_id"] is not None:
            raise HttpError(422, "空闲人员候选不能携带来源项目")
    else:
        if payload["source_project_id"] is None:
            raise HttpError(422, "其他项目候选必须提供来源项目")
        if payload["source_project_id"] == request.trial.project_id:
            raise HttpError(422, "候选来源项目不能是当前项目")
        source_project = get_object_or_404(
            Project,
            pk=payload["source_project_id"],
            is_legacy=False,
        )
        if not ProjectMember.objects.filter(
            project=source_project,
            member_type=ProjectMember.MemberType.INTERNAL,
            person=person,
            status="ACTIVE",
            exited_at__isnull=True,
        ).exists():
            raise HttpError(422, "候选人与来源项目当前成员关系不一致")
    return person, source_project


@transaction.atomic
def apply_recommendation_result(request_id, data):
    payload = validated(RecommendationResultInput, data)
    fingerprint = payload_fingerprint(payload)
    request = get_object_or_404(
        TrialRecommendationRequest.objects.select_for_update(of=("self",)).select_related(
            "trial__project"
        ),
        pk=request_id,
    )
    if request.status in {RecommendationStatus.SUCCEEDED, RecommendationStatus.FAILED}:
        if request.result_key == payload["result_key"] and request.result_hash == fingerprint:
            return _result(request)
        raise HttpError(409, "推荐请求已经处理，结果不可覆盖")
    if request.status not in {RecommendationStatus.PENDING, RecommendationStatus.RUNNING}:
        raise HttpError(409, "当前推荐请求不能接收结果")
    if (
        request.trial.project.status != ProjectStatus.TRIAL
        or request.trial.status != TrialStatus.IN_PROGRESS
    ):
        raise HttpError(409, "试标已经结束，推荐结果不再生效")
    if payload["status"] == RecommendationStatus.FAILED:
        if not payload["error_code"] or payload["candidates"]:
            raise HttpError(422, "失败结果必须提供错误码且不能包含候选人")
        request.status = RecommendationStatus.FAILED
        request.error_code = payload["error_code"]
        request.last_error_at = timezone.now()
        request.expires_at = None
    else:
        if payload["error_code"]:
            raise HttpError(422, "成功结果不能包含错误码")
        seen_people = set()
        candidates = []
        for candidate_payload in payload["candidates"]:
            if candidate_payload["person_id"] in seen_people:
                raise HttpError(422, "推荐结果包含重复候选人")
            seen_people.add(candidate_payload["person_id"])
            person, source_project = _validated_candidate(request, candidate_payload)
            candidates.append(
                TrialResourceCandidate(
                    recommendation_request=request,
                    person=person,
                    source_pool=request.pool,
                    source_project=source_project,
                    stable_subject_key=f"person:{person.pk}",
                    display_name_snapshot=person.name,
                    employee_no_snapshot=person.employee_no or "",
                )
            )
        TrialResourceCandidate.objects.bulk_create(candidates)
        request.status = RecommendationStatus.SUCCEEDED
        request.candidate_count = len(candidates)
        request.error_code = ""
    request.result_key = payload["result_key"]
    request.result_hash = fingerprint
    request.completed_at = timezone.now()
    if request.status == RecommendationStatus.SUCCEEDED:
        request.expires_at = request.completed_at + timedelta(
            seconds=settings.TRIAL_RECOMMENDATION_TTL_SECONDS
        )
    request.version += 1
    request.save()
    return _result(request)
