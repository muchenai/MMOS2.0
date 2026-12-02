"""Unclaimed demand availability; deadlines are enforced independently of Beat lag."""

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit.services import record_business_operation
from modules.iam.services import business_permissions_enabled, require_business_permission
from modules.organization.services import lock_structure_mutation

from ..models import ProjectInitiationRequest, ProjectRequirement
from ..schemas import RequirementSubmit, RequirementUnpublish
from .access import require_pmo

DEADLINE_REASON = "需求截止时间已到，系统自动下架"


def deadline_reached(row, *, at=None):
    return row.expires_at is not None and row.expires_at <= (at or timezone.now())


def due_requirements(*, at=None):
    return Q(status="AVAILABLE", expires_at__lte=at or timezone.now())


def unpublish_locked(row, *, actor, reason, source, at=None):
    """Caller owns the requirement row lock and transaction; status is the idempotency guard."""
    if row.status != "AVAILABLE":
        return False
    before = {"status": row.status, "version": row.version}
    row.status = "OFFLINE"
    row.unpublished_at = at or timezone.now()
    row.unpublish_reason = reason
    row.unpublish_source = source
    row.version += 1
    row.save(
        update_fields=[
            "status",
            "unpublished_at",
            "unpublish_reason",
            "unpublish_source",
            "version",
            "updated_at",
        ]
    )
    record_business_operation(
        actor=actor,
        action="requirement.expired" if source == "DEADLINE" else "requirement.unpublished",
        object_type="requirement",
        object_id=row.pk,
        before=before,
        after={
            "status": row.status,
            "version": row.version,
            "expires_at": row.expires_at,
            "unpublished_at": row.unpublished_at,
            "unpublish_source": source,
        },
        reason=reason,
    )
    return True


def expire_locked(row, *, at=None):
    at = at or timezone.now()
    return deadline_reached(row, at=at) and unpublish_locked(
        row,
        actor=None,
        reason=DEADLINE_REASON,
        source="DEADLINE",
        at=at,
    )


@transaction.atomic
def expire_requirements(*, limit=500):
    at = timezone.now()
    rows = (
        ProjectRequirement.objects.select_for_update(skip_locked=True)
        .filter(
            due_requirements(at=at),
            is_legacy=False,
        )
        .order_by("expires_at", "id")[:limit]
    )
    return sum(bool(expire_locked(row, at=at)) for row in rows)


@transaction.atomic
def unpublish_requirement(actor, requirement_id, data):
    lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(actor, "annotation.view_all_requirements")
        require_business_permission(actor, "annotation.edit_requirement")
    else:
        require_pmo(actor)
    payload = validated(RequirementUnpublish, data)
    row = get_object_or_404(
        ProjectRequirement.objects.select_for_update(),
        pk=requirement_id,
        is_legacy=False,
    )
    validate_unpublish(row, payload)
    unpublish_locked(row, actor=actor, reason=payload["reason"], source="MANUAL")
    from .catalog import requirement_result

    return requirement_result(actor, row)


def validate_unpublish(row, payload):
    """Pure shared eligibility. Writers own structure and requirement locks."""
    payload["reason"] = payload["reason"].strip()
    if row.flow_revision < 7 and not payload["reason"]:
        raise HttpError(422, "请填写下架原因")
    if row.version != payload["version"]:
        raise HttpError(409, "需求已更新，请刷新后重试")
    if row.status != "AVAILABLE" or deadline_reached(row):
        raise HttpError(409, "仅可下架尚未承接且未到期的可承接需求")
    if (
        row.projects.exists()
        or ProjectInitiationRequest.objects.filter(
            requirement=row, status__in=("EDITING", "RETURNED", "SUBMITTED", "APPROVED")
        ).exists()
    ):
        raise HttpError(409, "需求已承接")


@transaction.atomic
def relist_requirement(actor, requirement_id, data):
    lock_structure_mutation()
    if business_permissions_enabled():
        require_business_permission(actor, "annotation.view_all_requirements")
        require_business_permission(actor, "annotation.submit_requirement")
    else:
        require_pmo(actor)
    payload = validated(RequirementSubmit, data)
    row = get_object_or_404(
        ProjectRequirement.objects.select_for_update(), pk=requirement_id, is_legacy=False
    )
    if row.flow_revision < 7 or row.status != "OFFLINE" or row.version != payload["version"]:
        raise HttpError(409, "当前需求不可重新上架，请刷新后重试")
    if deadline_reached(row):
        raise HttpError(409, "需求截止时间已到，请调整后重新上架")
    if not relistable(row):
        raise HttpError(409, "请核对客户和需求资料，已承接需求不能重新上架")
    before = {"status": row.status, "version": row.version}
    row.status = "AVAILABLE"
    row.version += 1
    row.save(update_fields=["status", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="requirement.relisted",
        object_type="requirement",
        object_id=row.pk,
        before=before,
        after={"status": row.status, "version": row.version},
    )
    from .catalog import requirement_result

    return requirement_result(actor, row)


def relistable(row):
    """Shared eligibility; write callers must first acquire the requirement lock."""
    return (
        row.flow_revision >= 7
        and row.status == "OFFLINE"
        and not deadline_reached(row)
        and bool(row.customer_id)
        and row.customer.status == "ACTIVE"
        and bool(row.name.strip())
        and bool(row.business_type.strip())
        and not ProjectInitiationRequest.objects.filter(requirement=row)
        .filter(Q(status__in=("EDITING", "RETURNED", "SUBMITTED", "APPROVED")))
        .exists()
    )
