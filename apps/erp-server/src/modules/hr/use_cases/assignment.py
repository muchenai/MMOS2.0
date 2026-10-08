"""人员主任职的唯一写入口。"""

from datetime import date

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.hr.models import EmploymentAssignment, Person, PersonLifecycleHistory, PersonnelChange
from modules.organization.models import Organization, Position
from modules.organization.services import lock_structure_mutation


def _require_assignment_admin(actor, operation):
    from modules.iam.services import business_permissions_enabled, require_business_permission

    if business_permissions_enabled():
        require_business_permission(actor, "hr." + operation)
    elif not actor or not actor.is_active or not actor.has_perm("hr.manage_assignment"):
        raise PermissionDenied


def _assignment_snapshot(assignment):
    return {
        "organization_id": assignment.organization_id,
        "position_id": assignment.position_id,
        "manager_id": assignment.manager_id,
    }


def _replace_primary_assignment(
    person, organization, position, manager, *, effective_date, actor=None, reason=""
):
    if organization is None or organization.status != "ACTIVE":
        raise HttpError(422, "部门不存在或已停用")
    if position and (position.status != "ACTIVE" or position.organization_id != organization.pk):
        raise HttpError(422, "职位不属于当前部门或已停用")
    if manager and (manager.pk == person.pk or manager.status != "ACTIVE"):
        raise HttpError(422, "主管无效")
    current = (
        EmploymentAssignment.objects.select_for_update()
        .filter(person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True)
        .first()
    )
    before = _assignment_snapshot(current) if current else {}
    after = {
        "organization_id": organization.pk,
        "position_id": position.pk if position else None,
        "manager_id": manager.pk if manager else None,
    }
    if current and before == after:
        return current
    if current:
        current.status = "CLOSED"
        current.effective_to = effective_date  # exclusive end date
        current.save(update_fields=["status", "effective_to", "updated_at"])
    assignment = EmploymentAssignment.objects.create(
        person=person,
        organization=organization,
        position=position,
        manager=manager,
        employment_type=person.employment_type,
        job_level=person.job_level,
        effective_from=effective_date,
        changed_by=actor,
        change_reason=reason,
    )
    person.organization = organization
    person.position = position
    person.manager = manager
    person.save(update_fields=["organization", "position", "manager", "updated_at"])
    if actor:
        record_business_operation(
            actor=actor,
            action="assignment.changed",
            object_type="assignment",
            object_id=person.pk,
            before=before,
            after=after,
            reason=reason,
        )
    return assignment


@transaction.atomic
def change_primary_assignment(actor, person_id, organization_id, position_id, manager_id, reason):
    lock_structure_mutation()
    _require_assignment_admin(actor, "change_primary_assignment")
    reason = str(reason).strip()
    if not reason or len(reason) > 1000:
        raise HttpError(422, "请填写不超过 1000 字的调整原因")
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    if person.status != "ACTIVE":
        raise HttpError(409, "仅在职人员可调整任职")
    organization = get_object_or_404(Organization, pk=organization_id)
    position = get_object_or_404(Position, pk=position_id) if position_id else None
    manager = get_object_or_404(Person, pk=manager_id) if manager_id else None
    return _replace_primary_assignment(
        person,
        organization,
        position,
        manager,
        effective_date=date.today(),
        actor=actor,
        reason=reason,
    )


def assignment_history(actor, person_id):
    _require_assignment_admin(actor, "view_assignment_history")
    get_object_or_404(Person.objects.only("person_id"), pk=person_id)
    return list(
        EmploymentAssignment.objects.filter(person_id=person_id, is_primary=True)
        .select_related("organization", "position", "manager", "changed_by")
        .order_by("-assignment_id")
        .values(
            "assignment_id",
            "organization_id",
            "organization__organization_name",
            "position_id",
            "position__position_name",
            "manager_id",
            "manager__name",
            "effective_from",
            "effective_to",
            "status",
            "changed_by_id",
            "change_reason",
        )
    )


def assignment_options(actor, *, organization_id=None):
    """Action-qualified IDs/names only; never implies full master-data read access."""
    from django.db.models import F

    from modules.organization.services import department_options

    _require_assignment_admin(actor, "change_primary_assignment")
    positions = Position.objects.filter(status="ACTIVE", organization__status="ACTIVE")
    if organization_id is not None:
        positions = positions.filter(organization_id=organization_id)
    return {
        "departments": department_options(actor),
        "positions": list(
            positions.order_by("position_id").values(id=F("position_id"), name=F("position_name"))
        ),
        "managers": list(
            Person.objects.filter(status="ACTIVE")
            .order_by("person_id")
            .values("name", id=F("person_id"))
        ),
    }


@transaction.atomic
def apply_assignment_approval(payload: dict):
    lock_structure_mutation()
    approval_type = str(payload.get("approval_type", "")).upper()
    if approval_type not in {"POSITION_TRANSFER", "DEPARTMENT_TRANSFER"}:
        raise ValueError("assignment approval type is required")
    person = Person.objects.select_for_update().get(
        employee_no=str(payload.get("employee_no", "")).strip()
    )
    instance_code = str(payload.get("instance_code", "")).strip()
    existing = PersonnelChange.objects.filter(details__instance_code=instance_code).first()
    if existing:
        return existing
    organization = (
        Organization.objects.get(pk=payload["organization_id"])
        if payload.get("organization_id")
        else person.organization
    )
    position = (
        Position.objects.get(pk=payload["position_id"])
        if payload.get("position_id")
        else person.position
    )
    today = date.fromisoformat(payload.get("effective_date", date.today().isoformat()))
    if today != date.today():
        raise ValueError("assignment_effective_date_not_today")
    _replace_primary_assignment(
        person,
        organization,
        position,
        person.manager,
        effective_date=today,
        reason=f"飞书审批 {instance_code}",
    )
    change = PersonnelChange.objects.create(
        status="APPROVED",
        details={
            "instance_code": instance_code,
            "person_id": person.pk,
            "change_type": approval_type,
        },
    )
    PersonLifecycleHistory.objects.create(
        status="RECORDED",
        details={
            "person_id": person.pk,
            "event_type": approval_type,
            "effective_date": today.isoformat(),
            "source_instance_code": instance_code,
        },
    )
    return change
