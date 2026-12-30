"""人员地点接入底座：准备服务只校验，不保存、不代表审批通过。"""

from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated

from ..models import EmploymentAssignment, PendingOnboarding, Person
from ..work_location_schemas import (
    OnboardingWorkLocationApplyInput,
    OnboardingWorkLocationInput,
    WorkLocationPreparationInput,
)
from .assignment_preview import current_for_change


@transaction.atomic
def prepare_person_work_location(actor, person_id, payload):
    """人员办理调用前可预检；实际写入时仍要重验权限、版本、日期和审批证据。"""
    # 服务间延迟导入，避免IAM启动时加载HR形成循环。
    from modules.iam.services import business_object_scope, business_read_scope
    from modules.organization import services as organization

    organization.lock_structure_mutation()
    # 必须同时可看、可改目标人员；仅有人事角色名称不能放行。
    view = business_read_scope(actor, "hr.view_people")
    edit = business_object_scope(actor, "hr.edit_person")
    person = get_object_or_404(
        Person.objects.select_for_update().filter(view.people_filter(), edit.people_filter()),
        pk=person_id,
    )
    data = validated(WorkLocationPreparationInput, payload)
    if person.assignment_version != data["expected_assignment_version"]:
        raise HttpError(409, "人员任职已变化，请重新读取核对")
    if (
        person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or person.employment_status not in (None, "EMPLOYED")
        or person.company_id is None
    ):
        raise HttpError(409, "人员状态或公司归属待核对，不能准备地点办理")
    location = organization.work_location_for_business(
        actor,
        data["work_location_id"],
        business_day=data["business_day"],
    )
    return {
        "person_id": person.pk,
        "assignment_version": person.assignment_version,
        "current_location_id": person.work_location_ref_id,
        "legacy_location_text": person.work_location,
        "proposed_location": location,
        # 返回校验结果不是写权限、审批证据或可重复使用的提交令牌。
        "ready_to_apply": False,
        "blocked_reason": "onboarding_or_verified_approval_required",
    }


def _people_for_onboarding(actor):
    from modules.iam.services import business_object_scope, business_read_scope

    view = business_read_scope(actor, "hr.view_people")
    edit = business_object_scope(actor, "hr.edit_person")
    return Person.objects.filter(view.people_filter(), edit.people_filter())


def _onboarding_for_location(actor, onboarding_id, *, lock=False):
    people = _people_for_onboarding(actor)
    rows = PendingOnboarding.objects.filter(person_id__in=people.values("pk"))
    if lock:
        rows = rows.select_for_update()
    row = get_object_or_404(rows, pk=onboarding_id)
    if lock:
        # 只锁该记录关联的人，避免把其他有权限查看的人员一并锁住。
        get_object_or_404(people.select_for_update(), pk=row.person_id)
    return row


def _onboarding_location(row):
    return {
        "onboarding_id": row.pk,
        "work_location_id": row.work_location_id,
        "version": row.work_location_version,
        "applied_at": row.work_location_applied_at,
    }


def person_onboarding_work_locations(actor, person_id):
    person = get_object_or_404(_people_for_onboarding(actor), pk=person_id)
    rows = PendingOnboarding.objects.filter(person=person, status="ACTIVE").order_by("-pk")
    return [_onboarding_location(row) for row in rows]


def onboarding_work_location(actor, onboarding_id):
    return _onboarding_location(_onboarding_for_location(actor, onboarding_id))


@transaction.atomic
def save_onboarding_work_location(actor, onboarding_id, payload):
    from modules.audit import services as audit
    from modules.organization import services as organization

    data = validated(OnboardingWorkLocationInput, payload)
    organization.lock_structure_mutation()
    row = _onboarding_for_location(actor, onboarding_id, lock=True)
    if row.status != "ACTIVE" or row.work_location_applied_at is not None:
        raise HttpError(409, "该入职记录已停止办理")
    if row.work_location_version != data["expected_version"]:
        raise HttpError(409, "入职地点已变化，请重新读取核对")
    # 相同地点重复保存不增加版本或审计记录。
    if row.work_location_id == data["work_location_id"]:
        return _onboarding_location(row)
    organization.work_location_for_business(
        actor,
        data["work_location_id"],
        business_day=timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
    )
    before = _onboarding_location(row)
    row.work_location_id = data["work_location_id"]
    row.work_location_version += 1
    row.save(update_fields=["work_location", "work_location_version", "updated_at"])
    after = _onboarding_location(row)
    audit.record_business_operation(
        actor=actor,
        action="onboarding.work_location_saved",
        object_type="pending_onboarding",
        object_id=row.pk,
        before=before,
        after=after,
    )
    from ..services import schedule_formal_onboarding_registration

    schedule_formal_onboarding_registration(row.pk)
    return after


@transaction.atomic
def apply_onboarding_work_location(actor, onboarding_id, payload):
    """经明确关联的入职记录，首次为已经建档的人员登记地点。"""
    from modules.audit import services as audit
    from modules.organization import services as organization

    data = validated(OnboardingWorkLocationApplyInput, payload)
    organization.lock_structure_mutation()
    row = _onboarding_for_location(actor, onboarding_id, lock=True)
    if row.work_location_applied_at is not None:
        return _onboarding_location(row)
    if row.status != "ACTIVE" or row.work_location_version != data["expected_version"]:
        raise HttpError(409, "入职记录已变化，请重新读取核对")
    person = Person.objects.select_for_update().get(pk=row.person_id)
    day = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    if (
        person.status != "ACTIVE"
        or person.person_type != "INTERNAL"
        or person.employment_status not in (None, "EMPLOYED")
        or person.hire_date is None
        or person.hire_date > day
        or not all(
            (person.company_id, person.organization_id, person.position_id, person.manager_id)
        )
    ):
        raise HttpError(409, "请先核对人员建档日期和任职资料")
    if person.work_location_ref_id or person.work_location:
        raise HttpError(409, "人员已有地点资料，请走地点变更或核对流程")
    if row.work_location_id is None:
        raise HttpError(422, "请先保存入职地点")
    assignment = current_for_change(person, day)
    if assignment is None:
        raise HttpError(409, "人员缺少有效主任职")
    # 入职任职之后若只因正式换项、调休恢复换过直属经理（开了新段），这些段与入职任职同属一段
    # 任职事实，地点一并补录。从当前任职往前只沿首尾相接的前一段回溯到入职日（当天被替换的
    # 记录不在链上）；部门、岗位等有过变化或任一段已有地点时走变更流程。
    segments = [assignment]
    while segments[0].effective_from > person.hire_date:
        previous = (
            EmploymentAssignment.objects.select_for_update()
            .filter(
                person=person,
                is_primary=True,
                effective_from__lt=segments[0].effective_from,
                effective_to=segments[0].effective_from - timedelta(days=1),
            )
            .order_by("-effective_from", "-pk")
            .first()
        )
        if previous is None or previous.effective_from < person.hire_date:
            raise HttpError(409, "当前任职不是地点为空的入职任职，请先核对任职历史")
        segments.insert(0, previous)
    facts = ("company_id", "organization_id", "position_id", "employment_type", "job_level")
    if (
        segments[0].effective_from != person.hire_date
        or any(s.work_location_id or s.work_location_name_snapshot for s in segments)
        or any(
            [getattr(s, name) for name in facts] != [getattr(assignment, name) for name in facts]
            for s in segments
        )
    ):
        raise HttpError(409, "当前任职不是地点为空的入职任职，请先核对任职历史")
    location = organization.work_location_for_business(
        actor, row.work_location_id, business_day=day
    )
    before = _onboarding_location(row)
    # 首次补录只补入职任职（及其后只换直属经理的段）的空字段，后续任职或历史已有地点走变更流程。
    for segment in segments:
        segment.work_location_id = location["id"]
        segment.work_location_name_snapshot = location["name"]
        segment.save(update_fields=["work_location", "work_location_name_snapshot", "updated_at"])
    person.work_location_ref_id = location["id"]
    person.assignment_version += 1
    person.save(update_fields=["work_location_ref", "assignment_version", "updated_at"])
    row.work_location_applied_at = timezone.now()
    row.work_location_version += 1
    row.save(update_fields=["work_location_applied_at", "work_location_version", "updated_at"])
    after = _onboarding_location(row)
    audit.record_business_operation(
        actor=actor,
        action="onboarding.work_location_applied",
        object_type="pending_onboarding",
        object_id=row.pk,
        before=before | {"person_id": person.pk, "person_location_id": None},
        after=after | {"person_id": person.pk, "person_location_id": row.work_location_id},
    )
    from modules.payroll import services as payroll_services

    payroll_services.recalculate_cost_grade_for_assignment(
        person=person,
        assignment=assignment,
        effective_date=assignment.effective_from,
        before_department_id=assignment.organization_id,
        before_position_id=assignment.position_id,
        before_location_name="",
        trigger_ref=f"入职地点登记 #{row.pk}",
        reason="入职工作地点补录生效",
        actor=actor,
    )
    return after


def apply_approved_work_location_change(evidence_id):
    """接同事审批证据的保留入口，当前一律拒绝，不接受自报APPROVED或任意JSON。"""
    # 待对接：信息变更审批定义、本人身份控件、地点稳定映射、生效日期、
    # 集成主体权限、重复事件、撤回和迟到处理。确认后复用现有证据核验框架。
    # 不通过新增环境变量或调用参数打开，避免测试占位误变成生产写入。
    raise HttpError(409, "工作地点审批映射尚未确认，暂不执行人员地点变更")
