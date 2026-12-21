"""Personnel lifecycle effects on project relationships."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import PersonnelArrangement, ProjectMember

BJ = ZoneInfo("Asia/Shanghai")


def _close_active_arrangements(*, query, effective_at: datetime, kinds=("WORK",)) -> None:
    effective_day = effective_at.astimezone(BJ).date()
    last_day = effective_day - timedelta(days=1)
    for arr in (
        query.select_for_update()
        .filter(kind__in=kinds, status="ACTIVE")
        .filter(Q(ends_on__isnull=True) | Q(ends_on__gt=last_day) | Q(kind="SECONDMENT"))
        .order_by("pk")
    ):
        if arr.starts_on <= last_day:
            arr.status = "ENDED"
            arr.ends_on = min(arr.ends_on, last_day) if arr.ends_on is not None else last_day
            arr.version += 1
            arr.save(update_fields=["status", "ends_on", "version"])
        else:
            arr.status = "CANCELED"
            arr.version += 1
            arr.save(update_fields=["status", "version"])


@transaction.atomic
def end_person_project_members(
    *, actor, person_id: int, effective_at: datetime, source_change_id: int
):
    """End current internal project memberships at a verified resignation boundary.

    The annotation module owns ProjectMember writes. Historical rows remain intact and
    their output relations are never removed. Replaying the same resignation only finds
    already-ended rows, so it is idempotent.
    """
    if effective_at.tzinfo is None:
        effective_at = timezone.make_aware(effective_at, timezone.get_current_timezone())
    members = (
        ProjectMember.objects.select_for_update()
        .filter(
            person_id=person_id,
            member_type=ProjectMember.MemberType.INTERNAL,
            status="ACTIVE",
            joined_at__lte=effective_at,
        )
        .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=effective_at))
        .order_by("pk")
    )
    ended = []
    for member in members:
        exited_at = max(member.joined_at, effective_at)
        before = {"status": member.status, "exited_at": member.exited_at}
        member.status = "EXITED"
        member.exited_at = exited_at
        member.save(update_fields=["status", "exited_at", "updated_at"])
        record_business_operation(
            actor=actor,
            action="project.resignation_members_ended",
            object_type="project_member",
            object_id=member.pk,
            before=before,
            after={
                "status": member.status,
                "exited_at": member.exited_at,
                "source_change_id": source_change_id,
            },
            reason="人员离职生效，结束当前项目关系",
        )
        ended.append(
            {
                "project_member_id": member.pk,
                "project_id": member.project_id,
                "exited_at": exited_at,
            }
        )
    _close_active_arrangements(
        query=PersonnelArrangement.objects.filter(person_id=person_id),
        effective_at=effective_at,
        kinds=("WORK", "SECONDMENT"),
    )
    for plan in (
        PersonnelArrangement.objects.select_for_update()
        .filter(person_id=person_id)
        .filter(
            Q(kind="RELEASE", status="PUBLISHED")
            | Q(kind__in=["TRANSFER", "SECONDMENT"], status__in=["PENDING", "CONFIRMED"])
        )
        .order_by("pk")
    ):
        plan.status = "CANCELED"
        plan.version += 1
        plan.save(update_fields=["status", "version"])
    return ended


@transaction.atomic
def end_project_members(*, actor, project_id: int, effective_at: datetime, source: str):
    """Close current project-member relations when a project reaches a terminal state.

    ProjectMember is owned by annotation.  This keeps the relation and its audit
    history in place while making the closure idempotent for repeated status
    callbacks or retries.
    """
    if effective_at.tzinfo is None:
        effective_at = timezone.make_aware(effective_at, timezone.get_current_timezone())
    members = (
        ProjectMember.objects.select_for_update()
        .filter(project_id=project_id, status="ACTIVE", joined_at__lte=effective_at)
        .filter(Q(exited_at__isnull=True) | Q(exited_at__gt=effective_at))
        .order_by("pk")
    )
    ended = []
    for member in members:
        exited_at = max(member.joined_at, effective_at)
        before = {"status": member.status, "exited_at": member.exited_at}
        member.status = "EXITED"
        member.exited_at = exited_at
        member.save(update_fields=["status", "exited_at", "updated_at"])
        record_business_operation(
            actor=actor,
            action="project.members_ended",
            object_type="project_member",
            object_id=member.pk,
            before=before,
            after={"status": member.status, "exited_at": exited_at, "source": source},
            reason="项目进入终态，结束当前项目关系",
        )
        ended.append(
            {
                "project_member_id": member.pk,
                "project_id": member.project_id,
                "exited_at": exited_at,
            }
        )
    _close_active_arrangements(
        query=PersonnelArrangement.objects.filter(project_id=project_id),
        effective_at=effective_at,
        kinds=("WORK",),
    )
    for release in (
        PersonnelArrangement.objects.select_for_update()
        .filter(project_id=project_id, kind="RELEASE", status="PUBLISHED")
        .order_by("pk")
    ):
        release.status = "WITHDRAWN"
        release.version += 1
        release.save(update_fields=["status", "version"])
    return ended
