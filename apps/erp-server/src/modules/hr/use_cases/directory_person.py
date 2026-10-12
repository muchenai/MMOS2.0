"""受控单人导入：领域权限/旧值核验、人员与任职原子写入、不可变幂等回执。

不是外部同步入口。integration 仍须检查批次、人工决策、独立导入权限及映射身份。
"""

import hashlib
import json
from dataclasses import asdict

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import Field, StrictInt

from erp_server.business import NonEmpty, StrictSchema, validated
from modules.audit import services as audit
from modules.iam import services as iam
from modules.iam.types import OrganizationObjectScope
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import DirectoryPersonImportReceipt, Person
from ..types import AssignmentCommand, DirectoryPersonCommand, DirectoryPersonResult
from .assignment import change_primary_assignment
from .assignment_preview import current_for_change, preview_assignment
from .people import save_person


class _Input(StrictSchema):
    company_id: StrictInt = Field(gt=0)
    employee_no: NonEmpty = Field(max_length=64, pattern=r"^\S+$")
    name: NonEmpty = Field(max_length=128)
    department_id: StrictInt = Field(gt=0)
    position_id: StrictInt | None = Field(gt=0)
    idempotency_key: NonEmpty = Field(max_length=128, pattern=r"^\S+$")
    person_id: StrictInt | None = Field(gt=0)
    expected_version: StrictInt | None = Field(ge=0)
    before_name: NonEmpty | None = Field(max_length=128)
    before_department_id: StrictInt | None = Field(gt=0)
    before_position_id: StrictInt | None = Field(gt=0)


def _changes_assignment(data):
    return data["person_id"] is None or any(
        data[before] != data[after]
        for before, after in (
            ("before_department_id", "department_id"),
            ("before_position_id", "position_id"),
        )
    )


def _authorize(actor, data):
    if not iam.business_permissions_enabled():
        raise PermissionDenied
    context = iam.business_authorization_summary(actor, granular=True)
    scopes = context["object_scopes"]
    read = scopes.get("hr.view_people", OrganizationObjectScope())
    assignment = scopes.get("hr.change_primary_assignment", OrganizationObjectScope())
    if data["person_id"] is None:
        if (
            context["scopes"]["hr.create_person"] != "all"
            or not read.has_grant
            or not read.allow_all
            or read.deny_all
            or read.deny_people
            or read.deny_departments
            or not assignment.department_allowed(data["department_id"])
        ):
            raise PermissionDenied
    else:
        person = get_object_or_404(
            Person.objects.filter(read.people_filter()).select_for_update(), pk=data["person_id"]
        )
        if data["before_name"] != data["name"]:
            edit = scopes.get("hr.edit_person", OrganizationObjectScope())
            if not Person.objects.filter(edit.people_filter(), pk=person.pk).exists():
                raise PermissionDenied
        if _changes_assignment(data):
            iam.require_assignment_operator(actor, person.pk, department_id=data["department_id"])


def _result(receipt):
    return DirectoryPersonResult(
        receipt.person_id, receipt.assignment_id, receipt.result_version, receipt.changed
    )


@transaction.atomic
def import_directory_person(actor, command: DirectoryPersonCommand):
    if not isinstance(command, DirectoryPersonCommand):
        raise HttpError(422, "导入必须使用明确的人员命令")
    data = validated(_Input, asdict(command))
    new = data["person_id"] is None
    evidence = ("expected_version", "before_name", "before_department_id", "before_position_id")
    if (new and any(data[k] is not None for k in evidence)) or (
        not new and any(data[k] is None for k in evidence[:3])
    ):
        raise HttpError(422, "新增与修改的人员证据不一致")
    lock_structure_mutation()
    _authorize(actor, data)  # 重放也必须重新检查；回执不是权限凭证。
    request_digest = hashlib.sha256(
        json.dumps({**data, "actor_id": actor.pk}, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()
    receipt = DirectoryPersonImportReceipt.objects.filter(
        actor=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if receipt:
        if receipt.request_digest != request_digest:
            raise HttpError(409, "导入幂等键已用于不同命令")
        # 新增命令也不能借回执读取已被移至无权范围的人员。
        if new:
            iam.require_assignment_operator(
                actor, receipt.person_id, department_id=data["department_id"]
            )
        return _result(receipt)
    company = get_object_or_404(Organization.objects.select_for_update(), pk=data["company_id"])
    if (
        company.organization_type != "COMPANY"
        or company.status != "ACTIVE"
        or company.parent_id is not None
        or company.company_id is not None
        or Organization.objects.filter(organization_type="COMPANY").count() != 1
    ):
        raise HttpError(409, "公司归属尚未明确或已停用")
    if new:
        if Person.objects.filter(employee_no=data["employee_no"]).exists():
            raise HttpError(409, "员工编号已存在；必须使用明确人员 ID 和旧值证据")
        person = save_person(actor, {k: data[k] for k in ("employee_no", "name")})
        person.company = company
        person.save(update_fields=["company", "updated_at"])
    else:
        person = get_object_or_404(Person.objects.select_for_update(), pk=data["person_id"])
        if (
            person.company_id != company.pk
            or person.employee_no != data["employee_no"]
            or person.assignment_version != data["expected_version"]
            or person.name != data["before_name"]
            or person.organization_id != data["before_department_id"]
            or person.position_id != data["before_position_id"]
        ):
            raise HttpError(409, "人员身份、任职版本或旧值已变化")
        assignment = current_for_change(person, timezone.localdate())
        if assignment is None:
            raise HttpError(409, "存量人员必须先核实主任职")
    before = dict(
        company_id=person.company_id,
        organization_id=person.organization_id,
        position_id=person.position_id,
        assignment_version=person.assignment_version,
    )
    if _changes_assignment(data):
        assignment_command = AssignmentCommand(
            company_id=company.pk,
            department_id=data["department_id"],
            position_id=data["position_id"],
            manager_id=person.manager_id,  # 通讯录不覆盖主管、就业类型或生命周期。
            expected_version=person.assignment_version,
            idempotency_key="directory:" + request_digest,
            reason="已确认的通讯录导入",
        )
        preview = preview_assignment(actor, person.pk, assignment_command)
        assignment = change_primary_assignment(
            actor, person.pk, assignment_command, preview_token=preview["preview_token"]
        )
    if not new and person.name != data["name"]:
        save_person(actor, {"name": data["name"]}, person_id=person.pk)
    person.refresh_from_db()
    changed = (
        new
        or data["before_name"] != data["name"]
        or any(
            (data[k] != getattr(person, field))
            for k, field in (
                ("before_department_id", "organization_id"),
                ("before_position_id", "position_id"),
            )
        )
    )
    receipt = DirectoryPersonImportReceipt.objects.create(
        actor=actor,
        idempotency_key=data["idempotency_key"],
        request_digest=request_digest,
        person=person,
        assignment=assignment,
        result_version=person.assignment_version,
        changed=changed,
    )
    audit.record_business_operation(
        actor=actor,
        action="directory_person.applied",
        object_type="directory_person_import",
        object_id=person.pk,
        before=before,
        after={
            "company_id": person.company_id,
            "organization_id": person.organization_id,
            "position_id": person.position_id,
            "assignment_id": assignment.pk,
            "assignment_version": person.assignment_version,
            "receipt_id": receipt.pk,
            "changed": changed,
        },
    )
    return _result(receipt)
