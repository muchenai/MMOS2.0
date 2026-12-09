"""人员主库直属经理（项目经理）受控同步服务。

供项目调配「长期使用（正式换项）」生效时经 hr.services 调用：
- 仅更新 MMOS 人员主库 Person.manager，不涉及 HR 变更任职（不新建 EmploymentAssignment，
  不修改公司、部门、岗位、职级、员工类型或办公地点），不回写飞书通讯录；
- 若人员存在当前生效主任职，原地同步 manager 与 manager_name_snapshot 以保持 HR 投影校验一致。
"""

from django.db import transaction

from modules.audit.services import record_business_operation

from ..models import EmploymentAssignment, Person
from .assignment_validation import valid_employee


class PersonManagerSyncError(Exception):
    """Raised when a transfer target PM cannot legally become a person's direct manager."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_person_manager_for_project_transfer(
    person_id: int, manager_id: int | None
) -> str | None:
    """只读校验目标项目 PM 能否作为人员主库直属经理；返回错误码或 None。"""
    if not isinstance(manager_id, int):
        return "INVALID_MANAGER"
    if person_id == manager_id:
        return "MANAGER_CYCLE"
    person = Person.objects.filter(pk=person_id).only("pk", "company_id", "manager_id").first()
    manager = (
        Person.objects.filter(pk=manager_id)
        .only(
            "pk",
            "name",
            "status",
            "person_type",
            "employment_status",
            "company_id",
            "manager_id",
        )
        .first()
    )
    if person is None or manager is None:
        return "INVALID_MANAGER"
    if not valid_employee(manager):
        return "INVALID_MANAGER"
    if person.company_id is not None and manager.company_id != person.company_id:
        return "INVALID_MANAGER"
    seen = {person.pk}
    node = manager
    while node is not None:
        if node.pk in seen:
            return "MANAGER_CYCLE"
        seen.add(node.pk)
        node = (
            Person.objects.filter(pk=node.manager_id).only("pk", "manager_id").first()
            if node.manager_id
            else None
        )
    return None


@transaction.atomic
def update_person_manager_for_project_transfer(
    actor,
    person_id: int,
    *,
    manager_id: int,
    effective_date,
    transfer_id: int,
) -> dict:
    """正式换项生效时同步更新 MMOS 人员主库直属经理并记录审计。"""
    if person_id == manager_id:
        raise PersonManagerSyncError("MANAGER_CYCLE")
    locked = {
        row.pk: row
        for row in Person.objects.select_for_update(no_key=True)
        .filter(pk__in=[person_id, manager_id])
        .order_by("pk")
    }
    person = locked.get(person_id)
    manager = locked.get(manager_id)
    if person is None or manager is None:
        raise PersonManagerSyncError("INVALID_MANAGER")
    error_code = validate_person_manager_for_project_transfer(person.pk, manager.pk)
    if error_code is not None:
        raise PersonManagerSyncError(error_code)

    current = (
        EmploymentAssignment.objects.select_for_update()
        .filter(person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True)
        .order_by("-effective_from", "-pk")
        .first()
    )
    before_manager_id = person.manager_id
    if before_manager_id == manager.pk:
        if current is not None and (
            current.manager_id != manager.pk or current.manager_name_snapshot != manager.name
        ):
            current.manager = manager
            current.manager_name_snapshot = manager.name
            current.save(update_fields=["manager", "manager_name_snapshot", "updated_at"])
        return {
            "changed": False,
            "before_manager_id": before_manager_id,
            "after_manager_id": manager.pk,
            "assignment_id": current.pk if current else None,
        }

    before_manager_name = (
        Person.objects.filter(pk=before_manager_id).values_list("name", flat=True).first()
        if before_manager_id
        else None
    )
    before_version = person.assignment_version

    person.manager = manager
    person.assignment_version += 1
    person.save(update_fields=["manager", "assignment_version", "updated_at"])

    if current is not None:
        current.manager = manager
        current.manager_name_snapshot = manager.name
        current.save(update_fields=["manager", "manager_name_snapshot", "updated_at"])

    record_business_operation(
        actor=actor,
        action="hr.person_manager_updated_by_transfer",
        object_type="person",
        object_id=person.pk,
        before={
            "manager_id": before_manager_id,
            "manager_name": before_manager_name,
            "assignment_version": before_version,
        },
        after={
            "manager_id": manager.pk,
            "manager_name": manager.name,
            "assignment_id": current.pk if current else None,
            "assignment_version": person.assignment_version,
            "transfer_id": transfer_id,
            "effective_date": effective_date.isoformat(),
        },
    )
    return {
        "changed": True,
        "before_manager_id": before_manager_id,
        "after_manager_id": manager.pk,
        "assignment_id": current.pk if current else None,
    }
