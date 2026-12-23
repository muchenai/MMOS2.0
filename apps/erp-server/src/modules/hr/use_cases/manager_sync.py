"""人员主库直属经理受控同步服务。

直属经理表示人员归属谁，与项目 PM 是两个概念：借调（短期使用）和 PMO 改派项目 PM
都不改直属经理。会改变归属的调配办理经 hr.services 调用本服务：
- 长期使用（正式换项）生效；
- 实习生调休被其他 PM 提取后恢复。

写入规则（不新建 HR 人事异动，不回写飞书通讯录）：
- 当前主任职从生效日之前开始：经任职写入内核 ``replace_assignment`` 在生效日关闭当前任职、
  开新任职段，公司、部门、岗位、员工类型、职级和办公地点沿用，只换直属经理，历史不被改写；
- 当前主任职从生效日当天开始：原地同步该段经理和快照；
- 当前主任职从生效日之后开始：拒绝覆写更晚的 HR 任职段，返回 ``ASSIGNMENT_CONFLICT``；
- 没有当前主任职：只更新人员主库直属经理。
只要直属经理实际变化，均须在锁定目标经理和校验汇报链前先以非阻塞方式取组织结构锁：
调度调用方此时已持有当前人员行锁，而 HR 与项目编辑先取结构锁再锁人员，拿不到锁即返回
``STRUCTURE_BUSY``，换项或调休保持待生效由调度下次重试，避免锁顺序倒置死锁与汇报环竞态。
"""

from django.db import OperationalError, transaction

from modules.audit.services import record_business_operation
from modules.organization.services import try_lock_structure_mutation

from ..models import EmploymentAssignment, Person
from .assignment_validation import valid_employee
from .assignment_write import replace_assignment

# 来源 -> (审计动作, 审计里的来源编号字段, 新任职段的变更原因)
_SOURCES = {
    "transfer": ("hr.person_manager_updated_by_transfer", "transfer_id", "正式换项生效"),
    "rest": ("hr.person_manager_updated_by_rest", "rest_id", "调休恢复"),
}


class PersonManagerSyncError(Exception):
    """Raised when a scheduling target PM cannot legally become a person's direct manager."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def validate_person_manager_for_project_transfer(
    person_id: int, manager_id: int | None, *, check_assignment: bool = True
) -> str | None:
    """只读校验目标 PM 能否作为人员主库直属经理；返回错误码或 None。

    当前任职与人员投影不一致时返回 ASSIGNMENT_CONFLICT：这类人员的 HR 任职变更同样会被
    拒绝，在申请、提取时就拦下，避免换项或调休到生效日才卡住且无人知晓。
    """
    if not isinstance(manager_id, int):
        return "INVALID_MANAGER"
    if person_id == manager_id:
        return "MANAGER_CYCLE"
    person = (
        Person.objects.filter(pk=person_id)
        .only(
            "pk",
            "company_id",
            "organization_id",
            "position_id",
            "manager_id",
            "employment_type",
            "job_level",
            "work_location_ref_id",
        )
        .first()
    )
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
    if check_assignment:
        current = _current_assignment(person).first()
        if current is not None and _projection_conflict(person, current):
            return "ASSIGNMENT_CONFLICT"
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


def _current_assignment(person):
    return EmploymentAssignment.objects.filter(
        person=person, is_primary=True, status="ACTIVE", effective_to__isnull=True
    ).order_by("-effective_from", "-pk")


def _projection_conflict(person, current):
    """当前任职与人员投影不一致（直属经理除外，它正是要改的字段）。"""
    return (
        current.company_id is None
        or current.organization_id is None
        or current.company_id != person.company_id
        or current.organization_id != person.organization_id
        or current.position_id != person.position_id
        or current.employment_type != person.employment_type
        or current.job_level != person.job_level
        or current.work_location_id != person.work_location_ref_id
    )


def _require_projection(person, current):
    """开新段前确认当前任职与人员投影一致，避免新段悄悄改掉部门、岗位、类型或职级。"""
    if _projection_conflict(person, current):
        raise PersonManagerSyncError("ASSIGNMENT_CONFLICT")


@transaction.atomic
def _update_person_manager(actor, person_id, *, manager_id, effective_date, source, source_id):
    action, source_field, reason = _SOURCES[source]
    if not isinstance(manager_id, int):
        raise PersonManagerSyncError("INVALID_MANAGER")
    if person_id == manager_id:
        raise PersonManagerSyncError("MANAGER_CYCLE")
    # 调度调用方已持有 person_id 行锁；先只锁 person_id，切勿在拿到结构锁前阻塞等待 manager_id。
    person = Person.objects.select_for_update(no_key=True).filter(pk=person_id).first()
    if person is None:
        raise PersonManagerSyncError("INVALID_MANAGER")

    before_manager_id = person.manager_id
    if before_manager_id == manager_id:
        error_code = validate_person_manager_for_project_transfer(
            person.pk, manager_id, check_assignment=False
        )
        if error_code is not None:
            raise PersonManagerSyncError(error_code)
        manager = Person.objects.filter(pk=manager_id).only("pk", "name").first()
        if manager is None:
            raise PersonManagerSyncError("INVALID_MANAGER")
        current = _current_assignment(person).select_for_update().first()
        if (
            current is not None
            and current.manager_id == manager.pk
            and current.manager_name_snapshot != manager.name
        ):
            if not try_lock_structure_mutation():
                raise PersonManagerSyncError("STRUCTURE_BUSY")
            current.manager_name_snapshot = manager.name
            current.save(update_fields=["manager_name_snapshot", "updated_at"])
        return {
            "changed": False,
            "before_manager_id": before_manager_id,
            "after_manager_id": manager.pk,
            "assignment_id": current.pk if current else None,
        }

    # 直属经理确需变化：先以非阻塞方式拿到组织结构锁，再在独立 savepoint 内非阻塞锁目标经理
    # （避免与不拿结构锁的多人批量锁如合同派发、对账按主键升序锁产生死锁），随后做汇报环与投影校验。
    if not try_lock_structure_mutation():
        raise PersonManagerSyncError("STRUCTURE_BUSY")
    try:
        with transaction.atomic():
            manager = (
                Person.objects.select_for_update(no_key=True, nowait=True)
                .filter(pk=manager_id)
                .first()
            )
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) != "55P03":
            raise
        raise PersonManagerSyncError("STRUCTURE_BUSY") from exc
    if manager is None:
        raise PersonManagerSyncError("INVALID_MANAGER")
    error_code = validate_person_manager_for_project_transfer(
        person.pk, manager.pk, check_assignment=False
    )
    if error_code is not None:
        raise PersonManagerSyncError(error_code)

    current = _current_assignment(person).select_for_update().first()
    before_manager_name = (
        Person.objects.filter(pk=before_manager_id).values_list("name", flat=True).first()
        if before_manager_id
        else None
    )
    before_version = person.assignment_version

    if current is not None:
        _require_projection(person, current)
        if current.effective_from > effective_date:
            # 延迟生效的换项/调休不得原地覆写 HR 在其后建立的更新任职段。
            raise PersonManagerSyncError("ASSIGNMENT_CONFLICT")
        if current.effective_from < effective_date:
            assignment = replace_assignment(
                actor=actor,
                person=person,
                current=current,
                company=current.company,
                department=current.organization,
                position=current.position,
                manager=manager,
                date=effective_date,
                reason=reason,
            )
        else:
            person.manager = manager
            person.assignment_version += 1
            person.save(update_fields=["manager", "assignment_version", "updated_at"])
            assignment = current
            current.manager = manager
            current.manager_name_snapshot = manager.name
            current.save(update_fields=["manager", "manager_name_snapshot", "updated_at"])
    else:
        person.manager = manager
        person.assignment_version += 1
        person.save(update_fields=["manager", "assignment_version", "updated_at"])
        assignment = None

    record_business_operation(
        actor=actor,
        action=action,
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
            "assignment_id": assignment.pk if assignment else None,
            "assignment_version": person.assignment_version,
            source_field: source_id,
            "effective_date": effective_date.isoformat(),
        },
    )
    return {
        "changed": True,
        "before_manager_id": before_manager_id,
        "after_manager_id": manager.pk,
        "assignment_id": assignment.pk if assignment else None,
    }


def update_person_manager_for_project_transfer(
    actor,
    person_id: int,
    *,
    manager_id: int,
    effective_date,
    transfer_id: int,
) -> dict:
    """正式换项生效时同步更新 MMOS 人员主库直属经理并记录审计。"""
    return _update_person_manager(
        actor,
        person_id,
        manager_id=manager_id,
        effective_date=effective_date,
        source="transfer",
        source_id=transfer_id,
    )


def update_person_manager_for_rest_resume(
    actor,
    person_id: int,
    *,
    manager_id: int,
    effective_date,
    rest_id: int,
) -> dict:
    """调休被其他 PM 提取并恢复时，把人员主库直属经理改为提取方 PM 并记录审计。"""
    return _update_person_manager(
        actor,
        person_id,
        manager_id=manager_id,
        effective_date=effective_date,
        source="rest",
        source_id=rest_id,
    )
