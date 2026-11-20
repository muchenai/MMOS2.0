from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.hr.models import Person, RecruitmentDemandPerson
from modules.integration.services import (
    schedule_trial_resource_dispatch,
    trial_resource_capabilities,
)

from ..dto import SecondmentRequestInput, SecondmentResultInput
from ..models import (
    ProjectMember,
    RecommendationPool,
    RecommendationStatus,
    ResourceDispatchStatus,
    SecondmentStatus,
    TrialResourceCandidate,
    TrialSecondmentRequest,
    TrialStatus,
)
from ..project_status import ProjectStatus
from .personnel_scheduling_state import actual_intern_rests
from .trial_resource_access import (
    acquire_idempotency_lock,
    lock_active_trial,
    payload_fingerprint,
    require_trial_resource_editor,
    require_trial_resource_operation,
)

TRIAL_PARTICIPANT_ROLE = "TRIAL_PARTICIPANT"


def _result(row):
    return {
        "request_id": row.pk,
        "trial_id": row.trial_id,
        "candidate_id": row.candidate_id,
        "recruitment_person_id": row.recruitment_person_id,
        "person_id": row.person_id,
        "status": row.status,
        "dispatch_status": row.dispatch_status,
        "can_retry": row.dispatch_status == ResourceDispatchStatus.FAILED,
        "error_code": row.error_code,
        "project_member_id": row.project_member_id,
        "resolved_at": row.resolved_at,
        "version": row.version,
        "created_at": row.created_at,
    }


@transaction.atomic
def create_secondment_request(actor, trial_id, data):
    require_trial_resource_editor(actor, "request_trial_secondment")
    payload = validated(SecondmentRequestInput, data)
    fingerprint = payload_fingerprint(
        {
            "trial_id": trial_id,
            "candidate_id": payload["candidate_id"],
            "recruitment_person_id": payload["recruitment_person_id"],
        }
    )
    acquire_idempotency_lock("trial-secondment", actor.pk, payload["idempotency_key"])
    previous = TrialSecondmentRequest.objects.filter(
        requested_by=actor,
        idempotency_key=payload["idempotency_key"],
    ).first()
    if previous:
        if previous.request_hash != fingerprint:
            raise HttpError(409, "幂等键已用于其他借调请求")
        require_trial_resource_operation(
            actor, previous.trial.project_id, "request_trial_secondment"
        )
        return _result(previous)

    _project, trial = lock_active_trial(actor, trial_id, "request_trial_secondment")
    candidate = None
    recruitment_person = None
    source_project = None
    if payload["candidate_id"] is not None:
        candidate = get_object_or_404(
            TrialResourceCandidate.objects.select_related(
                "source_project", "recommendation_request", "person"
            ),
            pk=payload["candidate_id"],
            recommendation_request__trial=trial,
            recommendation_request__status=RecommendationStatus.SUCCEEDED,
            status=TrialResourceCandidate.Status.AVAILABLE,
        )
        person = candidate.person
        source_project = candidate.source_project
        if candidate.source_pool == RecommendationPool.OTHER_PROJECT and not (
            candidate.source_project_id
            and ProjectMember.objects.filter(
                project=candidate.source_project,
                member_type=ProjectMember.MemberType.INTERNAL,
                person=person,
                status="ACTIVE",
                exited_at__isnull=True,
            ).exists()
        ):
            raise HttpError(409, "候选人的来源项目成员关系已经失效")
        if not candidate.recommendation_request.expires_at or (
            candidate.recommendation_request.expires_at <= timezone.now()
        ):
            raise HttpError(409, "推荐结果已经过期，请重新查询")
    else:
        recruitment_person = get_object_or_404(
            RecruitmentDemandPerson.objects.select_related("person", "demand"),
            pk=payload["recruitment_person_id"],
            demand__trial=trial,
        )
        person = recruitment_person.person
    if person.status != "ACTIVE" or person.person_type != "INTERNAL" or not person.employee_no:
        raise HttpError(409, "借调人员必须是人员主库中的有效内部人员")
    if TrialSecondmentRequest.objects.filter(
        trial=trial,
        person=person,
        status__in=[SecondmentStatus.PENDING, SecondmentStatus.APPROVED],
    ).exists():
        raise HttpError(409, "该人员已有待处理或已批准的借调请求")
    capability = trial_resource_capabilities()["secondment"]
    dispatch_status = (
        ResourceDispatchStatus.PENDING
        if capability["configured"]
        else ResourceDispatchStatus.NOT_CONFIGURED
    )
    try:
        # Keep the database constraint as the final guard for concurrent requests.
        # The nested transaction is a savepoint, so an integrity error does not
        # leave the outer transaction unusable before it becomes an HTTP conflict.
        with transaction.atomic():
            row = TrialSecondmentRequest.objects.create(
                trial=trial,
                candidate=candidate,
                recruitment_person=recruitment_person,
                person=person,
                source_project=source_project,
                requested_by=actor,
                idempotency_key=payload["idempotency_key"],
                request_hash=fingerprint,
                dispatch_status=dispatch_status,
                error_code="" if capability["configured"] else capability["code"],
            )
    except IntegrityError:
        raise HttpError(409, "该人员已有待处理或已批准的借调请求") from None
    record_business_operation(
        actor=actor,
        action="trial.secondment_requested",
        object_type="trial_secondment_request",
        object_id=row.pk,
        after={
            "trial_id": trial.pk,
            "candidate_id": candidate.pk if candidate else None,
            "recruitment_person_id": recruitment_person.pk if recruitment_person else None,
            "person_id": person.pk,
            "status": row.status,
            "dispatch_status": row.dispatch_status,
            "error_code": row.error_code,
            "version": row.version,
        },
    )
    if capability["configured"]:
        schedule_trial_resource_dispatch("secondment", row.pk)
    return _result(row)


@transaction.atomic
def apply_secondment_result(request_id, data):
    payload = validated(SecondmentResultInput, data)
    fingerprint = payload_fingerprint(payload)
    row = get_object_or_404(
        TrialSecondmentRequest.objects.select_for_update(of=("self",)).select_related(
            "trial__project"
        ),
        pk=request_id,
    )
    if row.status in {SecondmentStatus.APPROVED, SecondmentStatus.REJECTED}:
        if row.result_key == payload["result_key"] and row.result_hash == fingerprint:
            return _result(row)
        raise HttpError(409, "借调请求已经处理，结果不可覆盖")
    if row.status != SecondmentStatus.PENDING:
        raise HttpError(409, "当前借调请求不能接收结果")
    if (
        row.trial.project.status != ProjectStatus.TRIAL
        or row.trial.status != TrialStatus.IN_PROGRESS
    ):
        raise HttpError(409, "试标已经结束，借调结果不再生效")

    member = None
    if payload["status"] == SecondmentStatus.APPROVED:
        # Share the personnel scheduling lock before checking occupation and adding membership.
        person = Person.objects.select_for_update(no_key=True).get(pk=row.person_id)
        if person.status != "ACTIVE" or person.person_type != "INTERNAL" or not person.employee_no:
            raise HttpError(409, "借调人员必须是人员主库中的有效内部人员")
        if actual_intern_rests(person.pk).filter(restored_on__isnull=True).exists():
            raise HttpError(409, "该人员正在调休，恢复后方可加入试标项目")
        if ProjectMember.objects.filter(
            project=row.trial.project,
            member_type=ProjectMember.MemberType.INTERNAL,
            person=person,
            status="ACTIVE",
            exited_at__isnull=True,
        ).exists():
            raise HttpError(409, "该人员已经是当前项目的有效成员")
        try:
            with transaction.atomic():
                member = ProjectMember.objects.create(
                    project=row.trial.project,
                    member_type=ProjectMember.MemberType.INTERNAL,
                    person=person,
                    project_role=TRIAL_PARTICIPANT_ROLE,
                    work_type="TRIAL",
                    joined_at=timezone.now(),
                    status="ACTIVE",
                    name_snapshot=person.name,
                    employee_no_snapshot=person.employee_no,
                )
        except IntegrityError:
            raise HttpError(409, "该人员已经是当前项目的有效成员") from None

    row.status = payload["status"]
    row.dispatch_status = ResourceDispatchStatus.SENT
    row.result_key = payload["result_key"]
    row.result_hash = fingerprint
    row.decision_reason = payload["reason"]
    row.resolved_at = timezone.now()
    row.project_member = member
    row.version += 1
    row.save()
    return _result(row)
