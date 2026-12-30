"""试标人员操作区。推荐与借调各自核权，只返回本次操作所需的记录和人选。"""

from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.hr.models import RecruitmentDemandPerson
from modules.integration.services import trial_resource_capabilities

from ..models import (
    ProjectMember,
    ProjectTrial,
    RecommendationPool,
    RecommendationStatus,
    ResourceDispatchStatus,
    SecondmentStatus,
    TrialResourceCandidate,
    TrialStatus,
)
from ..project_status import ProjectStatus
from .trial_recommendations import can_query_other_project
from .trial_resource_access import require_trial_resource_operation


def _available_people(trial, for_loan, now):
    # 复用借调提交时的人员、来源和时效约束。候选与招聘到位按人员去重。
    active_members = ProjectMember.objects.filter(
        member_type=ProjectMember.MemberType.INTERNAL,
        status="ACTIVE",
        exited_at__isnull=True,
    )
    eligible = hr.current_employee_q(prefix="person__")
    eligible &= Q(person__employee_no__isnull=False) & ~Q(person__employee_no="")
    if for_loan:
        busy = trial.secondment_requests.filter(
            status__in=[SecondmentStatus.PENDING, SecondmentStatus.APPROVED]
        )
        eligible &= ~Q(person_id__in=busy.values("person_id"))
        eligible &= ~Exists(
            active_members.filter(project_id=trial.project_id, person_id=OuterRef("person_id"))
        )
    source_membership = active_members.filter(
        project_id=OuterRef("source_project_id"), person_id=OuterRef("person_id")
    )
    candidates = TrialResourceCandidate.objects.filter(
        eligible,
        Q(source_pool=RecommendationPool.IDLE) | Exists(source_membership),
        recommendation_request__trial=trial,
        recommendation_request__status=RecommendationStatus.SUCCEEDED,
        recommendation_request__expires_at__gt=now,
        status=TrialResourceCandidate.Status.AVAILABLE,
    ).order_by("-id")
    people = {}
    for row in candidates:
        people.setdefault(
            row.person_id,
            {
                "candidate_id": row.pk,
                "recruitment_person_id": None,
                "display_name": row.display_name_snapshot,
                "source": row.get_source_pool_display(),
            },
        )
    if for_loan:
        confirmed = RecruitmentDemandPerson.objects.filter(
            eligible, demand__trial=trial, demand__project_id=trial.project_id
        ).order_by("-id")
        for pk, person_id, name in confirmed.values_list("id", "person_id", "person__name"):
            people.setdefault(
                person_id,
                {
                    "candidate_id": None,
                    "recruitment_person_id": pk,
                    "display_name": name,
                    "source": "招聘到位",
                },
            )
    return list(people.values())


def trial_resources(actor, trial_id, kind):
    trial = get_object_or_404(ProjectTrial, pk=trial_id, project__isnull=False)
    for_loan = kind == "secondment"
    operation = "request_trial_secondment" if for_loan else "request_trial_recommendation"
    project = require_trial_resource_operation(actor, trial.project_id, operation, lock=False)
    if project.status != ProjectStatus.TRIAL or trial.status != TrialStatus.IN_PROGRESS:
        raise HttpError(409, "试标已结束，请刷新页面")
    now = timezone.now()
    pending = False
    records = []
    requests = (
        trial.secondment_requests.select_related("person").only(
            "person__name", "status", "dispatch_status", "created_at"
        )
        if for_loan
        else trial.recommendation_requests.only(
            "pool", "status", "dispatch_status", "candidate_count", "expires_at", "created_at"
        )
    )
    for row in requests.order_by("-id"):
        label = row.get_status_display()
        if row.dispatch_status in {
            ResourceDispatchStatus.FAILED,
            ResourceDispatchStatus.NOT_CONFIGURED,
        }:
            label = row.get_dispatch_status_display()
        elif not for_loan:
            if row.status in {RecommendationStatus.PENDING, RecommendationStatus.RUNNING}:
                pending = True
            elif row.status == RecommendationStatus.SUCCEEDED:
                label = (
                    f"已推荐 {row.candidate_count} 人" if row.candidate_count else "暂无推荐人选"
                )
                if row.expires_at and row.expires_at <= now:
                    label = "已过期"
        records.append(
            {
                "request_id": row.pk,
                "subject": row.person.name if for_loan else row.get_pool_display(),
                "status_label": label,
                "created_at": row.created_at,
            }
        )
    return {
        "configured": trial_resource_capabilities()[kind]["configured"],
        "can_query_other": not for_loan and can_query_other_project(trial),
        "recommendation_pending": pending,
        "records": records,
        "candidates": _available_people(trial, for_loan, now),
    }
