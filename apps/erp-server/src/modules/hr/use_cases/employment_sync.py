"""账号状态同步仅更新当前任职标记；不伪造入离职日期或审批历史。"""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.iam import services as iam
from modules.iam.models import User
from modules.organization.services import lock_structure_mutation

from ..models import Person


def require_employment_sync_admin(actor):
    if not isinstance(actor, User) or actor._state.adding:
        raise PermissionDenied
    fresh = iam.active_user(actor, exclude_authorities=True, exclude_access_ended=True)
    if fresh is None or not fresh.is_superuser:
        raise PermissionDenied
    if iam.business_permissions_enabled():
        for code in ("hr.view_people", "hr.edit_person", "hr.set_person_status"):
            iam.require_business_permission(fresh, code)
    return fresh


@transaction.atomic
def apply_directory_employment_states(actor, rows, *, batch_key, app_id, digest, tenant_key):
    lock_structure_mutation()
    actor = require_employment_sync_admin(actor)
    people = {
        row.pk: row
        for row in Person.objects.select_for_update().filter(pk__in=[r["person_id"] for r in rows])
    }
    for row in rows:
        person = people.get(row["person_id"])
        if (
            person is None
            or person.person_type != "INTERNAL"
            or person.employee_no != row["employee_no"]
            or not person.company_id
            or person.updated_at.isoformat() != row["updated_at"]
            or row["target"] not in {"EMPLOYED", "LEFT"}
        ):
            raise HttpError(409, "人员身份或状态在读取后变化，请重新预览")
    changed = 0
    for row in rows:
        person = people[row["person_id"]]
        target = row["target"]
        if (
            target == "EMPLOYED"
            and person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
        ):
            raise HttpError(409, "待入职人员需核实签署结果，不能按账号激活转在职")
        if target == "EMPLOYED" and (
            person.status != "ACTIVE" or person.employment_status in {"LEAVING", "LEFT"}
        ):
            raise HttpError(409, "已停用或离职人员需人工核实，不能自动恢复")
        status = "INACTIVE" if target == "LEFT" else person.status
        if person.employment_status == target and person.status == status:
            if target == "LEFT":
                iam.revoke_directory_person_access(
                    actor,
                    person_id=person.pk,
                    tenant_key=tenant_key,
                    employee_no=person.employee_no,
                )
            continue
        before = {"employment_status": person.employment_status, "status": person.status}
        person.employment_status, person.status = target, status
        person.assignment_version += 1
        person.save(
            update_fields=["employment_status", "status", "assignment_version", "updated_at"]
        )
        if target == "LEFT":
            iam.revoke_directory_person_access(
                actor, person_id=person.pk, tenant_key=tenant_key, employee_no=person.employee_no
            )
        audit.record_business_operation(
            actor=actor,
            action="person.employment_synced",
            object_type="person_employment",
            object_id=person.pk,
            before=before,
            after={
                "employment_status": target,
                "status": status,
                "batch_key": batch_key,
                "app_id": app_id,
                "digest": digest,
            },
            reason="已核验飞书账号状态",
        )
        changed += 1
    if changed:
        iam.advance_authorization_revision()
    return changed
