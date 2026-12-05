"""完整产出读取后结束超期外部成员关系，保留身份和历史。"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Max
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr.services import evaluate_external_inactivity
from modules.hr.types import InactivityAction

from ..models import (
    ExternalWorkSubject,
    ProjectMember,
    ProjectOutputFact,
    ProjectOutputParticipation,
    ProjectOutputSyncJob,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from .external_people import current_part_time_subject_q


def end_inactive_external_members(project, job):
    """调用方已在同一事务锁定项目、验证来源、权限和完整读取证据。"""
    now = timezone.now()
    today = timezone.localdate(now, timezone=ZoneInfo("Asia/Shanghai"))
    evidence = job.deletion_evidence
    window_start = today - timedelta(days=15)
    if (
        project.pk != job.project_id
        or project.status in TERMINAL_PROJECT_STATUSES
        or job.status != "SUCCEEDED"
        or job.deletion_status != "VERIFIED"
        or evidence.get("trial_only")
        or job.date_to < today
    ):
        return
    # 每日常规同步覆盖今天和前14天，差的那天必须有同版本的完整结果。
    if job.date_from > window_start:
        if job.date_from != window_start + timedelta(days=1):
            return
        previous = (
            ProjectOutputSyncJob.objects.filter(
                project=project,
                logical_source_id=job.logical_source_id,
                source_version=job.source_version,
                date_from__lte=window_start,
                date_to__gte=window_start,
                requested_at__lt=job.requested_at,
            )
            .order_by("-requested_at", "-pk")
            .first()
        )
        if (
            previous is None
            or previous.status != "SUCCEEDED"
            or previous.deletion_status != "VERIFIED"
            or previous.deletion_evidence.get("trial_only")
        ):
            return

    members = list(
        ProjectMember.objects.select_for_update(of=("self",))
        .filter(
            current_part_time_subject_q(),
            project=project,
            member_type=ProjectMember.MemberType.EXTERNAL,
            external_subject__is_active=True,
            external_subject__identity_status=ExternalWorkSubject.IdentityStatus.VERIFIED,
            status="ACTIVE",
            exited_at__isnull=True,
            joined_at__lte=now,
        )
        .order_by("pk")
    )
    if not members:
        return
    latest = {
        row["external_subject_id"]: row["day"]
        for row in ProjectOutputFact.objects.filter(
            project=project,
            logical_source_id=job.logical_source_id,
            record_kind="DETAIL",
            external_subject_id__in=[member.external_subject_id for member in members],
        )
        .values("external_subject_id")
        .annotate(day=Max("work_date"))
    }
    for member in members:
        day = latest.get(member.external_subject_id)
        joined_date = timezone.localdate(member.joined_at, timezone=ZoneInfo("Asia/Shanghai"))
        # 以前一段项目成员关系的产出结束新入项，会误移出刚重新加入的人员；
        # 若冲突核对或建项后满 15 天仍无新产出，以 joined_at 作为无产出起算基准。
        anchor = joined_date if day is None or day < joined_date else day
        decision = evaluate_external_inactivity(
            latest_business_date=anchor, observed_at=now, source_read_complete=True
        )
        if decision.action != InactivityAction.END_CURRENT_RELATION:
            continue
        member.status, member.exited_at = "INACTIVE", now
        member.save(update_fields=["status", "exited_at", "updated_at"])
        ProjectOutputParticipation.objects.filter(
            project=project,
            external_subject_id=member.external_subject_id,
        ).exclude(
            relation_review_state=ProjectOutputParticipation.RelationReviewState.PENDING_REVIEW
        ).update(
            relation_review_state=ProjectOutputParticipation.RelationReviewState.HISTORICAL,
            updated_at=now,
        )
        record_business_operation(
            actor=job.actor,
            action="project.external_member_inactivity_ended",
            object_type="project_member",
            object_id=member.pk,
            before={"status": "ACTIVE"},
            after={
                "status": member.status,
                "exited_at": now,
                "job_id": job.pk,
                "last_work_date": day,
            },
            reason=decision.reason,
        )
