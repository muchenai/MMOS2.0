"""人员主库直属经理受控同步服务。

直属经理表示人员归属谁，与项目 PM 是两个概念：借调（短期使用）、预计调休领用和 PMO 改派项目 PM
都不改直属经理。会改变归属的调配办理经 hr.services 调用本服务：
- 长期使用（正式换项）生效及符合条件的历史正式换项补办；
- 实习生直接调休被其他 PM 提取后恢复（含提取后提前出现接收项目确认出勤恢复）。

写入规则（不回写飞书通讯录）：
- 公司治理启用环境下，员工必须具备唯一有效初始主任职且与人员主库投影一致，否则阻断返回
  ``NO_CURRENT_ASSIGNMENT`` / ``ASSIGNMENT_CONFLICT``；跨主体公司返回 ``CROSS_COMPANY_MANAGER``；
- 当前主任职从生效日之前开始：经任职写入内核 ``replace_assignment`` 在生效日关闭当前任职、
  开新任职段，公司、部门、岗位、员工类型、职级和办公地点沿用，只换直属经理，历史不被改写；
- 当前主任职从生效日当天开始：整段都在生效日当天起算，原地同步该段经理和快照；
- 当前主任职晚于生效日开始（例如延迟生效期间 HR 已创建更新的主任职段）：
  返回 ``ASSIGNMENT_CONFLICT``，拒绝静默覆写更新的任职历史；
- 同事务写入结构化 ``PersonnelChange`` 溯源回执（回填 ``assignment.source_change_id``）并调用
  ``advance_authorization_revision()`` 刷新权限缓存版本。
开新段与 HR 任职变更一样需要组织结构锁。调度调用方此时已持有人员行锁，而 HR 与项目编辑是
先取结构锁、再锁人员/项目，所以这里只用非阻塞方式取锁：拿不到即返回 STRUCTURE_BUSY，
换项或调休保持待生效，由调度下次重试，避免锁顺序倒置造成死锁或长时间等待。
"""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.organization.models import Organization
from modules.organization.services import try_lock_structure_mutation

from ..models import EmploymentAssignment, Person, PersonnelChange
from .assignment_validation import valid_employee
from .assignment_write import replace_assignment

_SHANGHAI = ZoneInfo("Asia/Shanghai")

# 来源 -> (审计动作, 审计里的来源编号字段, 新任职段变更原因, PersonnelChange 来源编码, 幂等键前缀)
_SOURCES = {
    "transfer": (
        "hr.person_manager_updated_by_transfer",
        "transfer_id",
        "正式换项生效",
        "SCHEDULE_TRANSFER_SYNC",
        "schedule_transfer",
    ),
    "rest": (
        "hr.person_manager_updated_by_rest",
        "rest_id",
        "调休恢复",
        "SCHEDULE_REST_EXTRACT_SYNC",
        "schedule_rest",
    ),
    "historical_transfer": (
        "hr.person_manager_updated_by_historical_transfer",
        "transfer_id",
        "正式换项补办生效",
        "SCHEDULE_TRANSFER_BACKFILL_SYNC",
        "schedule_transfer_backfill",
    ),
    "reconcile": (
        "hr.person_manager_reconciled_by_scheduling",
        "transfer_id",
        "调配归属基线对齐",
        "SCHEDULE_BASELINE_RECONCILE",
        "schedule_reconcile",
    ),
}


class PersonManagerSyncError(Exception):
    """Raised when a scheduling target PM cannot legally become a person's direct manager."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _company_governance_active(person, manager) -> bool:
    return bool(
        person.company_id is not None
        or manager.company_id is not None
        or Organization.objects.filter(organization_type="COMPANY").exists()
    )


def validate_person_manager_for_project_transfer(
    person_id: int, manager_id: int | None, *, check_assignment: bool = True
) -> str | None:
    """只读校验目标 PM 能否作为人员主库直属经理；返回错误码或 None。

    当前缺少有效主任职时返回 NO_CURRENT_ASSIGNMENT，与人员投影不一致时返回 ASSIGNMENT_CONFLICT，
    跨主体公司返回 CROSS_COMPANY_MANAGER：在申请、审批、提取阶段即拦下，避免到生效日才卡住。
    """
    if type(manager_id) is not int:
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
    if _company_governance_active(person, manager):
        if manager.company_id is None:
            return "INVALID_MANAGER"
        if person.company_id is not None and manager.company_id != person.company_id:
            return "CROSS_COMPANY_MANAGER"
        if check_assignment:
            if person.company_id is None:
                return "NO_CURRENT_ASSIGNMENT"
            rows = list(_current_assignment(person)[:2])
            if not rows:
                return "NO_CURRENT_ASSIGNMENT"
            if len(rows) > 1 or _projection_conflict(person, rows[0]):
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


def _record_personnel_change(
    *,
    person,
    assignment,
    effective_date,
    change_source,
    idempotency_prefix,
    source_field,
    source_id,
    reason,
    before_manager_id,
    before_manager_name,
    before_version,
    after_manager_id,
    after_manager_name,
):
    base_key = f"{idempotency_prefix}:{source_id}"
    idem_key = (
        f"{base_key}:v{person.assignment_version}"
        if PersonnelChange.objects.filter(person=person, idempotency_key=base_key).exists()
        else base_key
    )
    change = PersonnelChange.objects.create(
        person=person,
        company_id=person.company_id,
        assignment=assignment,
        idempotency_key=idem_key,
        result_version=person.assignment_version,
        status="APPLIED",
        effective_at=datetime.combine(effective_date, time.min, _SHANGHAI),
        applied_at=timezone.now(),
        details={
            "source": change_source,
            source_field: source_id,
            "reason": reason,
            "effective_date": effective_date.isoformat(),
            "before": {
                "company_id": person.company_id,
                "organization_id": person.organization_id,
                "position_id": person.position_id,
                "manager_id": before_manager_id,
                "manager_name": before_manager_name,
                "assignment_version": before_version,
            },
            "after": {
                "company_id": person.company_id,
                "organization_id": person.organization_id,
                "position_id": person.position_id,
                "manager_id": after_manager_id,
                "manager_name": after_manager_name,
                "assignment_id": assignment.pk,
                "assignment_version": person.assignment_version,
            },
        },
    )
    if assignment is not None:
        assignment.source_change_id = change.pk
        assignment.save(update_fields=["source_change_id", "updated_at"])
    return change


@transaction.atomic
def _update_person_manager(actor, person_id, *, manager_id, effective_date, source, source_id):
    from modules.iam.services import advance_authorization_revision

    action, source_field, reason, change_source, idempotency_prefix = _SOURCES[source]
    if person_id == manager_id:
        raise PersonManagerSyncError("MANAGER_CYCLE")
    person = Person.objects.select_for_update(no_key=True).filter(pk=person_id).first()
    if person is None:
        raise PersonManagerSyncError("INVALID_MANAGER")

    before_manager_id = person.manager_id
    if before_manager_id == manager_id:
        # 写入时只在真要变更经理时要求主任职与投影完整一致：同一 PM 内的正式换项
        # 直属经理不变、无需写入，不能因投影问题永久卡在生效前。
        error_code = validate_person_manager_for_project_transfer(
            person.pk, manager_id, check_assignment=False
        )
        if error_code is not None:
            raise PersonManagerSyncError(error_code)
        manager_name = (
            Person.objects.filter(pk=manager_id).values_list("name", flat=True).first() or ""
        )
        preview_rows = list(_current_assignment(person)[:2])
        preview = preview_rows[0] if preview_rows else None
        if (
            len(preview_rows) == 1
            and preview is not None
            and (preview.manager_id != manager_id or preview.manager_name_snapshot != manager_name)
        ):
            if not try_lock_structure_mutation():
                raise PersonManagerSyncError("STRUCTURE_BUSY")
            manager = Person.objects.select_for_update(no_key=True).filter(pk=manager_id).first()
            if manager is None:
                raise PersonManagerSyncError("INVALID_MANAGER")
            current_rows = list(_current_assignment(person).select_for_update()[:2])
            current = current_rows[0] if current_rows else None
            if (
                len(current_rows) == 1
                and current is not None
                and (
                    current.manager_id != manager.pk
                    or current.manager_name_snapshot != manager.name
                )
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
        return {
            "changed": False,
            "before_manager_id": before_manager_id,
            "after_manager_id": manager_id,
            "assignment_id": preview.pk if preview else None,
        }

    # 先非阻塞获取全局组织结构锁，再锁目标经理行并重验汇报链，
    # 消除与 HR 先拿结构锁再锁人员行的死锁与成环 TOCTOU。
    if not try_lock_structure_mutation():
        raise PersonManagerSyncError("STRUCTURE_BUSY")
    manager = Person.objects.select_for_update(no_key=True).filter(pk=manager_id).first()
    if manager is None:
        raise PersonManagerSyncError("INVALID_MANAGER")
    error_code = validate_person_manager_for_project_transfer(
        person.pk, manager.pk, check_assignment=False
    )
    if error_code is not None:
        raise PersonManagerSyncError(error_code)

    current_rows = list(_current_assignment(person).select_for_update()[:2])
    current = current_rows[0] if current_rows else None
    before_manager_name = (
        Person.objects.filter(pk=before_manager_id).values_list("name", flat=True).first()
        if before_manager_id
        else None
    )
    before_version = person.assignment_version
    company_active = _company_governance_active(person, manager)

    if company_active:
        if person.company_id is None or not current_rows:
            raise PersonManagerSyncError("NO_CURRENT_ASSIGNMENT")
        if len(current_rows) > 1:
            raise PersonManagerSyncError("ASSIGNMENT_CONFLICT")
        _require_projection(person, current)
        if current.effective_from > effective_date:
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
            current.manager = manager
            current.manager_name_snapshot = manager.name
            current.save(update_fields=["manager", "manager_name_snapshot", "updated_at"])
            assignment = current
        _record_personnel_change(
            person=person,
            assignment=assignment,
            effective_date=effective_date,
            change_source=change_source,
            idempotency_prefix=idempotency_prefix,
            source_field=source_field,
            source_id=source_id,
            reason=reason,
            before_manager_id=before_manager_id,
            before_manager_name=before_manager_name,
            before_version=before_version,
            after_manager_id=manager.pk,
            after_manager_name=manager.name,
        )
        advance_authorization_revision()
    else:
        if current is not None and current.effective_from > effective_date:
            raise PersonManagerSyncError("ASSIGNMENT_CONFLICT")
        person.manager = manager
        person.assignment_version += 1
        person.save(update_fields=["manager", "assignment_version", "updated_at"])
        assignment = current
        if current is not None:
            current.manager = manager
            current.manager_name_snapshot = manager.name
            current.save(update_fields=["manager", "manager_name_snapshot", "updated_at"])
        advance_authorization_revision()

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
    """正式换项生效时同步更新 MMOS 人员主库直属经理并记录审计与人事变动回执。"""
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
    """调休被其他 PM 提取并恢复时，把人员主库直属经理改为提取方 PM 并记录审计与人事变动回执。"""
    return _update_person_manager(
        actor,
        person_id,
        manager_id=manager_id,
        effective_date=effective_date,
        source="rest",
        source_id=rest_id,
    )


@transaction.atomic
def sync_person_manager_for_historical_transfer(
    actor,
    person_id: int,
    *,
    manager_id: int,
    effective_date,
    transfer_id: int,
    has_later_management_period: bool = False,
) -> dict:
    """历史正式换项补办确认时的直属经理联动：若之后已有更晚换项/任职或已离职，绝不倒改当前直属经理。"""
    person = Person.objects.select_for_update(no_key=True).filter(pk=person_id).first()
    if person is None:
        raise PersonManagerSyncError("INVALID_MANAGER")
    if person.manager_id == manager_id and not has_later_management_period:
        return {
            "changed": False,
            "before_manager_id": person.manager_id,
            "after_manager_id": manager_id,
            "assignment_id": None,
            "skipped_reason": "",
        }
    has_later_assignment = EmploymentAssignment.objects.filter(
        person=person,
        is_primary=True,
        effective_from__gt=effective_date,
    ).exists()
    superseded = (
        has_later_management_period
        or has_later_assignment
        or not valid_employee(person, allow_leaving=True)
    )
    if superseded:
        if person.manager_id != manager_id:
            record_business_operation(
                actor=actor,
                action="hr.historical_transfer_manager_review_noted",
                object_type="person",
                object_id=person.pk,
                before={
                    "manager_id": person.manager_id,
                    "assignment_version": person.assignment_version,
                },
                after={
                    "transfer_id": transfer_id,
                    "effective_date": effective_date.isoformat(),
                    "target_manager_id": manager_id,
                    "current_manager_id": person.manager_id,
                    "skipped_reason": "SUPERSEDED_BY_LATER_CHANGE",
                },
            )
        return {
            "changed": False,
            "before_manager_id": person.manager_id,
            "after_manager_id": person.manager_id,
            "assignment_id": None,
            "skipped_reason": "SUPERSEDED_BY_LATER_CHANGE",
        }
    result = _update_person_manager(
        actor,
        person_id,
        manager_id=manager_id,
        effective_date=effective_date,
        source="historical_transfer",
        source_id=transfer_id,
    )
    return {**result, "skipped_reason": ""}


def reconcile_person_manager_from_scheduling(
    actor,
    person_id: int,
    *,
    manager_id: int,
    effective_date,
    source_id: int,
) -> dict:
    """上线前存量一线交付人员调配归属与人员主库直属经理基线对齐写入口。"""
    return _update_person_manager(
        actor,
        person_id,
        manager_id=manager_id,
        effective_date=effective_date,
        source="reconcile",
        source_id=source_id,
    )
