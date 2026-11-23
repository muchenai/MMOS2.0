"""Personnel lifecycle effects on project relationships."""

from datetime import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import ProjectMember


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
    return ended
