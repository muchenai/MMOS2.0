"""任职影响预览与确认。令牌只包含 ID/摘要，不包含姓名、凭证或原始载荷。"""

import hashlib
import json
from dataclasses import asdict

from django.core import signing
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.organization.services import lock_structure_mutation

from ..models import EmploymentAssignment, Person
from ..schemas import CompanyAssignmentInput
from ..types import AssignmentCommand
from .assignment_validation import assignment_ids, check_projection, target_resources

SALT = "hr.company-assignment.v1"
SCHEDULING_MANAGER_LOCK_REASON = (
    "该员工当前由项目调配管理归属，直属经理随正式换项或实习生提取自动联动更新，不可在此手动更改。"
)


def is_direct_manager_locked_by_scheduling(person) -> bool:
    from modules.annotation import services as annotation_services

    return annotation_services.is_person_managed_by_project_scheduling(person.pk)


def require_direct_manager_editable(person, current, target_manager_id: int | None) -> None:
    if (
        current is not None
        and target_manager_id != current.manager_id
        and is_direct_manager_locked_by_scheduling(person)
    ):
        raise HttpError(409, SCHEDULING_MANAGER_LOCK_REASON)


def command_data(actor, person_id, command):
    from modules.iam.services import require_assignment_operator

    if not isinstance(command, AssignmentCommand):
        raise HttpError(422, "任职维护必须使用明确的公司命令")
    data = validated(CompanyAssignmentInput, asdict(command))
    require_assignment_operator(
        actor, person_id, department_id=data["department_id"], manager_id=data["manager_id"]
    )
    return data


def current_for_change(person, today, *, allow_leaving=False):
    rows = list(
        EmploymentAssignment.objects.select_for_update().filter(
            person=person, is_primary=True, effective_to__isnull=True
        )
    )
    if len(rows) > 1:
        raise HttpError(409, "当前主任职记录冲突，请先核实")
    current = rows[0] if rows else None
    check_projection(person, current, today, allow_leaving=allow_leaving)
    return current


def command_digest(actor, data):
    return hashlib.sha256(
        json.dumps({**data, "actor_id": actor.pk}, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def authorization_impact(actor, person, data):
    from modules.iam.services import assignment_authorization_impact

    return assignment_authorization_impact(
        actor,
        person.pk,
        **{key: data[key] for key in ["company_id", "department_id", "position_id", "manager_id"]},
    )


def _confirmation(actor, person, digest):
    from modules.iam.services import assignment_authorization_stamp

    return dict(
        actor_id=actor.pk,
        person_id=person.pk,
        command_digest=digest,
        assignment_version=person.assignment_version,
        stamp=assignment_authorization_stamp(),
    )


def validate_preview(actor, person, data, token):
    try:
        if not isinstance(token, str) or not token or len(token) > 8192:
            raise signing.BadSignature
        payload = signing.loads(token, salt=SALT, max_age=300)
    except signing.BadSignature:
        raise HttpError(409, "任职预览已失效，请重新预览") from None
    digest = command_digest(actor, data)
    if payload != _confirmation(actor, person, digest):
        raise HttpError(409, "命令、授权、身份或主数据已变化，请重新预览")
    authorization_impact(actor, person, data)  # 即时重新校验受保护目标及授权上限。
    if payload != _confirmation(actor, person, digest):
        raise HttpError(409, "授权在校验期间已变化，请重新预览")


@transaction.atomic
def preview_assignment(actor, person_id, command: AssignmentCommand):
    lock_structure_mutation()
    data = command_data(actor, person_id, command)
    person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
    current = current_for_change(person, timezone.localdate())
    if person.assignment_version != data["expected_version"]:
        raise HttpError(409, "任职已更新，请重新加载后预览")
    require_direct_manager_editable(person, current, data["manager_id"])
    target_resources(person, data)
    digest = command_digest(actor, data)
    confirmation = _confirmation(actor, person, digest)
    impact = authorization_impact(actor, person, data)
    if confirmation != _confirmation(actor, person, digest):
        raise HttpError(409, "授权在预览期间已变化，请重新预览")
    before = assignment_ids(current) if current else {}
    if before:
        before["department_id"] = before.pop("organization_id")
    return dict(
        person_id=person.pk,
        assignment_version=person.assignment_version,
        authorization_revision=confirmation["stamp"]["revision"],
        preview_token=signing.dumps(confirmation, salt=SALT),
        before=before,
        after={
            key: data[key] for key in ["company_id", "department_id", "position_id", "manager_id"]
        },
        **impact,
    )
