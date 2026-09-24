from django.core.exceptions import PermissionDenied
from django.db import transaction

from modules.audit.services import record_business_operation
from modules.hr.models import Person

from ..models import Organization, Position


def require_organization_admin(actor) -> None:
    if not actor.is_active or not actor.has_perm("organization.manage_organization"):
        raise PermissionDenied


def _department_data(item: Organization) -> dict:
    return {
        "id": item.pk,
        "organization_code": item.organization_code,
        "organization_name": item.organization_name,
        "organization_type": item.organization_type,
        "parent_id": item.parent_id,
        "status": item.status,
    }


def _position_data(item: Position) -> dict:
    return {
        "id": item.pk,
        "position_code": item.position_code,
        "position_name": item.position_name,
        "company_id": item.organization_id,
        "status": item.status,
    }


def _audit_department(actor, item: Organization, before: dict | None) -> None:
    data = _department_data(item)
    after = {
        key: data[key] for key in ("organization_code", "organization_name", "parent_id", "status")
    }
    record_business_operation(
        actor=actor,
        action="organization.updated" if before else "organization.created",
        object_type="organization",
        object_id=item.pk,
        before=before,
        after=after,
    )


def _audit_position(actor, item: Position, before: dict | None) -> None:
    data = _position_data(item)
    after = {key: data[key] for key in ("position_code", "position_name", "company_id", "status")}
    record_business_operation(
        actor=actor,
        action="position.updated" if before else "position.created",
        object_type="position",
        object_id=item.pk,
        before=before,
        after=after,
    )


def _company_of(item: Organization) -> Organization:
    seen = set()
    while item.organization_type != "COMPANY":
        if item.pk in seen or item.parent_id is None:
            raise ValueError("organization_company_missing")
        seen.add(item.pk)
        item = Organization.objects.get(pk=item.parent_id)
    return item


def list_departments(actor) -> list[dict]:
    require_organization_admin(actor)
    return [_department_data(item) for item in Organization.objects.order_by("organization_id")]


@transaction.atomic
def save_department(actor, payload: dict, department_id: int | None = None) -> Organization:
    require_organization_admin(actor)
    if not isinstance(payload, dict):
        raise ValueError("organization_invalid")
    item = (
        Organization.objects.select_for_update().get(pk=department_id)
        if department_id is not None
        else None
    )
    if item is not None and item.organization_type != "DEPARTMENT":
        raise ValueError("company_not_editable_here")
    allowed = {"organization_code", "organization_name", "parent_id", "status"}
    if set(payload) - allowed:
        raise ValueError("organization_invalid")
    code = payload.get("organization_code", item.organization_code if item else "")
    name = payload.get("organization_name", item.organization_name if item else "")
    status = payload.get("status", item.status if item else "ACTIVE")
    parent_id = payload.get("parent_id", item.parent_id if item else None)
    if not isinstance(code, str) or not code.strip() or len(code.strip()) > 64:
        raise ValueError("organization_code_invalid")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 128:
        raise ValueError("organization_name_invalid")
    if status not in {"ACTIVE", "INACTIVE"}:
        raise ValueError("organization_status_invalid")
    if not isinstance(parent_id, int):
        raise ValueError("organization_parent_missing")
    parent = Organization.objects.select_for_update().get(pk=parent_id)
    if parent.status != "ACTIVE":
        raise ValueError("organization_parent_inactive")
    company = _company_of(parent)
    if item is not None:
        if item.pk == parent.pk:
            raise ValueError("organization_cycle")
        cursor = parent
        seen = set()
        while cursor.organization_type != "COMPANY":
            if cursor.pk == item.pk or cursor.pk in seen:
                raise ValueError("organization_cycle")
            seen.add(cursor.pk)
            cursor = Organization.objects.get(pk=cursor.parent_id)
        if _company_of(item).pk != company.pk:
            raise ValueError("organization_cross_company")
        if status == "INACTIVE" and item.status == "ACTIVE":
            if item.children.filter(status="ACTIVE").exists():
                raise ValueError("active_children")
            if Person.objects.filter(organization=item, status="ACTIVE").exists():
                raise ValueError("active_people")
    duplicate = Organization.objects.filter(organization_code=code.strip())
    if item is not None:
        duplicate = duplicate.exclude(pk=item.pk)
    if duplicate.exists():
        raise ValueError("organization_code_duplicate")
    if item is None:
        item = Organization.objects.create(
            organization_code=code.strip(),
            organization_name=name.strip(),
            organization_type="DEPARTMENT",
            parent=parent,
            status=status,
        )
        _audit_department(actor, item, None)
        return item
    before_data = _department_data(item)
    before = {
        key: before_data[key]
        for key in ("organization_code", "organization_name", "parent_id", "status")
    }
    item.organization_code = code.strip()
    item.organization_name = name.strip()
    item.parent = parent
    item.status = status
    item.save(
        update_fields=["organization_code", "organization_name", "parent", "status", "updated_at"]
    )
    _audit_department(actor, item, before)
    return item


def list_positions(actor) -> list[dict]:
    require_organization_admin(actor)
    return [
        _position_data(item)
        for item in Position.objects.select_related("organization")
        .filter(organization__organization_type="COMPANY")
        .order_by("position_id")
    ]


@transaction.atomic
def save_position(actor, payload: dict, position_id: int | None = None) -> Position:
    require_organization_admin(actor)
    if not isinstance(payload, dict) or set(payload) - {
        "position_code",
        "position_name",
        "company_id",
        "status",
    }:
        raise ValueError("position_invalid")
    item = (
        Position.objects.select_for_update().get(pk=position_id)
        if position_id is not None
        else None
    )
    code = payload.get("position_code", item.position_code if item else "")
    name = payload.get("position_name", item.position_name if item else "")
    company_id = payload.get("company_id", item.organization_id if item else None)
    status = payload.get("status", item.status if item else "ACTIVE")
    if not isinstance(code, str) or not code.strip() or len(code.strip()) > 64:
        raise ValueError("position_code_invalid")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 128:
        raise ValueError("position_name_invalid")
    if not isinstance(company_id, int) or status not in {"ACTIVE", "INACTIVE"}:
        raise ValueError("position_invalid")
    company = Organization.objects.select_for_update().get(pk=company_id)
    if company.organization_type != "COMPANY" or company.status != "ACTIVE":
        raise ValueError("position_company_invalid")
    duplicate_code = Position.objects.filter(position_code=code.strip())
    duplicate_name = Position.objects.filter(
        organization=company, position_name=name.strip(), status="ACTIVE"
    )
    if item is not None:
        duplicate_code = duplicate_code.exclude(pk=item.pk)
        duplicate_name = duplicate_name.exclude(pk=item.pk)
    if duplicate_code.exists():
        raise ValueError("position_code_duplicate")
    if status == "ACTIVE" and duplicate_name.exists():
        raise ValueError("position_name_duplicate")
    if item is None:
        item = Position.objects.create(
            position_code=code.strip(),
            position_name=name.strip(),
            organization=company,
            status=status,
        )
        _audit_position(actor, item, None)
        return item
    before_data = _position_data(item)
    before = {
        key: before_data[key] for key in ("position_code", "position_name", "company_id", "status")
    }
    item.position_code = code.strip()
    item.position_name = name.strip()
    item.organization = company
    item.status = status
    item.save(
        update_fields=["position_code", "position_name", "organization", "status", "updated_at"]
    )
    _audit_position(actor, item, before)
    return item
