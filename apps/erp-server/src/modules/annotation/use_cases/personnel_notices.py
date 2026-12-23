"""Per-person durable inbox and independently replayable Feishu deliveries."""

import re
from collections import defaultdict
from functools import cache
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, PermissionDenied
from django.db import transaction
from django.db.models import Q

from modules.hr.models import Person
from modules.iam.models import PermissionScope, User
from modules.iam.services import (
    active_person_id,
    business_all_scope_person_ids,
    business_has_permission,
)
from modules.integration import services as integration

from ..models import (
    PersonnelOutputCase,
    PersonnelScheduleEvent,
    PersonnelScheduleNotice,
    Project,
    ProjectRoleAssignment,
    SchedulingProjectManagerPeriod,
)
from .personnel_loans import verified_project_pm_period
from .personnel_reconciliation import (
    CROSS_PROJECT_HOURS,
    NON_COVERAGE_CASE_REASONS,
    can_read_personnel_output_case,
    hours_case_has_current_manager,
)
from .personnel_scheduling import SchedulingVerificationRequired
from .personnel_scheduling_access import active_schedule_actor, personnel_schedule_project
from .personnel_todos import COORDINATION_PERMISSIONS, coordination_allowed, schedule_target

CROSS_PROJECT_HOURS_ACTION = "cross_project_hours"
DIGEST_ACTIONS = frozenset(reason.lower() for reason in NON_COVERAGE_CASE_REASONS)

SYSTEM_ACTIONS = {
    "transfer_activated",
    "loan_started",
    "loan_ended",
    "rest_started",
    "rest_resumed",
    "rest_corrected",
    "planned_rest_expired",
    "planned_rest_early_returned",
    "loan_overdue",
    "return_origin_project_ended",
    "transfer_blocked_return",
    "manager_sync_blocked",
    "historical_transfer_hr_review",
    "settlement_exceeds_attendance",
    "output_without_clockin",
    "clockin_without_output",
}


def is_system_event(event):
    return event.actor_id is None or event.action in SYSTEM_ACTIONS


LABELS = {
    # 页面称谓：换项为“长期使用”，借调为“短期使用”，预释放为“预计释放”。
    "transfer_requested": "长期使用待确认",
    "loan_requested": "短期使用待确认",
    "transfer_confirmed": "长期使用已同意",
    "loan_confirmed": "短期使用已同意",
    "transfer_rejected": "长期使用已拒绝",
    "loan_rejected": "短期使用已拒绝",
    "transfer_changed": "长期使用计划已修改",
    "transfer_cancelled": "长期使用已取消",
    "loan_cancelled": "短期使用已取消",
    "loan_returned": "短期使用已归还",
    "loan_started": "短期使用已开始",
    "loan_ended": "短期使用已结束",
    "loan_overdue": "短期使用超期未归还",
    "return_origin_project_ended": "原项目已结束，归还人员当前无在项项目请重新安排",
    "transfer_blocked_return": "前笔短期使用超期未归还，预约长期使用已挂起待归还后生效",
    "transfer_activated": "长期使用已生效",
    "rest_started": "调休已开始",
    "rest_planned": "调休计划已确认",
    "rest_edited": "预计调休计划已修改",
    "rest_recalled": "预计调休已提前召回",
    "rest_converted_to_direct": "预计调休已转为直接调休",
    "planned_rest_expired": "预计调休已到期归队",
    "planned_rest_early_returned": "预计调休领用已提前归还，次日起恢复原项目工作",
    "rest_claimed": "调休恢复计划已确认",
    "rest_cancelled": "调休已取消",
    "rest_claim_cancelled": "调休恢复计划已取消",
    "rest_resumed": "调休已恢复",
    "rest_corrected": "出勤复检已更正调休记录",
    "release_due": "预计释放到期未承接",
    "route_changed": "待确认申请已转交当前管理PM",
    "coordination": "人员归属待协调",
    "backfill_due": "实际用人待补办",
    CROSS_PROJECT_HOURS_ACTION: "跨项目当日出勤合计超过8小时，请复核本项目工时",
    "settlement_exceeds_attendance": "项目结算工时大于出勤工时，请复核工时记录",
    "output_without_clockin": "有产出或项目出勤但无飞书打卡，请核实出勤",
    "clockin_without_output": "有飞书打卡但无产出或项目出勤，请核实工作记录",
    "release_published": "人员已设置预计释放",
    "release_changed": "预计释放时间已修改",
    "release_withdrawn": "预计释放已取消",
    "manager_sync_blocked": "直属经理主库校验未通过，调配生效已挂起",
    "historical_transfer_hr_review": "历史换项补办已确认，存在后续任职变更请人事核对历史分段",
}

MANAGER_SYNC_BLOCK_REASON_LABELS = {
    "CROSS_COMPANY_MANAGER": "接收PM与员工不属于同一有效主体公司",
    "NO_CURRENT_ASSIGNMENT": "员工缺少有效初始主任职记录",
    "ASSIGNMENT_CONFLICT": "员工主任职与人员主库投影不一致",
    "MANAGER_CYCLE": "直属经理汇报链存在循环",
    "INVALID_MANAGER": "接收PM任职状态无效或未归属公司",
}


def hr_assignment_operator_ids(worker_id: int | None = None) -> set[int]:
    recipients = set(business_all_scope_person_ids(("hr.change_primary_assignment",)))
    if not worker_id:
        return recipients
    scoped_person_ids = set(
        PermissionScope.objects.filter(
            permission__content_type__app_label="hr",
            permission__codename="change_primary_assignment",
            effect="allow",
            is_active=True,
        ).values_list("person_id", flat=True)
    )
    for user in (
        _notice_users()
        .filter(userpersonlink__person_id__in=scoped_person_ids - recipients)
        .select_related("userpersonlink")
    ):
        if business_has_permission(user, "hr.change_primary_assignment", owner_person_id=worker_id):
            recipients.add(user.userpersonlink.person_id)
    return recipients


def _notice_users():
    return User.objects.filter(
        is_active=True,
        is_integration_principal=False,
        integration_authorities__isnull=True,
        userpersonlink__isnull=False,
    )


def coordinator_ids():
    return business_all_scope_person_ids(COORDINATION_PERMISSIONS)


def _hours_notice_case(event):
    data = event.payload
    case = PersonnelOutputCase.objects.filter(
        pk=data.get("case_id"),
        project_id=data.get("project_id"),
        person_id=data.get("person_id"),
        reason=CROSS_PROJECT_HOURS,
    ).first()
    return case if case and hours_case_has_current_manager(case) else None


def _hours_recipient_allowed(user, person_id, case):
    if user is None or active_person_id(user) != person_id:
        return False
    if person_id == case.using_pm_id:
        eligible = business_has_permission(
            user, "annotation.read_personnel_schedule", owner_person_id=person_id
        )
    else:
        eligible = coordination_allowed(user)
    return eligible and can_read_personnel_output_case(user, case)


def hours_recipients(case, coordinators):
    receiver = case.using_pm_id
    user = _notice_users().filter(userpersonlink__person_id=receiver).first()
    return {receiver} if _hours_recipient_allowed(user, receiver, case) else coordinators()


def visible_personnel_schedule_notices(actor, *, unread_only=False):
    person_id = active_person_id(actor)
    rows = PersonnelScheduleNotice.objects.filter(person_id=person_id)
    if unread_only:
        rows = rows.filter(read_at__isnull=True)
    warnings = list(
        rows.filter(event__action=CROSS_PROJECT_HOURS_ACTION)
        .exclude(status="CANCELLED")
        .values_list("pk", "event__payload")
    )
    if not warnings:
        return rows.exclude(event__action=CROSS_PROJECT_HOURS_ACTION)
    try:
        fresh = active_schedule_actor(actor)
    except PermissionDenied:
        return rows.exclude(event__action=CROSS_PROJECT_HOURS_ACTION)
    cases = (
        PersonnelOutputCase.objects.filter(
            reason=CROSS_PROJECT_HOURS,
            pk__in={
                data["case_id"] for _, data in warnings if isinstance(data.get("case_id"), int)
            },
        )
        .select_related("project")
        .prefetch_related("observations")
        .in_bulk()
    )
    periods = defaultdict(list)
    for period in SchedulingProjectManagerPeriod.objects.filter(
        project_id__in={case.project_id for case in cases.values()}, superseded_at__isnull=True
    ).select_related("evidence"):
        periods[period.project_id].append(period)

    @cache
    def date_manager(project_id, pm_id, day):
        overlaps = [
            p
            for p in periods[project_id]
            if p.starts_on <= day and (p.ends_on is None or p.ends_on >= day)
        ]
        try:
            return verified_project_pm_period(pm_id, overlaps, day, day).manager_id
        except SchedulingVerificationRequired:
            return None

    @cache
    def reads_project(project_id):
        try:
            personnel_schedule_project(fresh, project_id, None, "read")
        except PermissionDenied:
            return False
        return True

    own_read = business_has_permission(
        fresh, "annotation.read_personnel_schedule", owner_person_id=person_id
    )
    coordinator = coordination_allowed(fresh)
    visible_hours_ids = []
    for pk, data in warnings:
        case = cases.get(data.get("case_id"))
        if not case or (case.project_id, case.person_id) != (
            data.get("project_id"),
            data.get("person_id"),
        ):
            continue
        if date_manager(case.project_id, case.project.pm_id, case.starts_on) != case.using_pm_id:
            continue
        if person_id == case.using_pm_id:
            if not own_read:
                continue
            if not reads_project(case.project_id) and not all(
                date_manager(case.project_id, case.project.pm_id, row.work_date) == person_id
                for row in case.observations.all()
            ):
                continue
        elif not coordinator:
            continue
        visible_hours_ids.append(pk)
    return rows.filter(~Q(event__action=CROSS_PROJECT_HOURS_ACTION) | Q(pk__in=visible_hours_ids))


_RAW_PERSON_REF = re.compile(r"人员#(\d+)")
_RAW_PROJECT_REF = re.compile(r"(原?)项目#(\d+)")


def _project_display_label(project_obj):
    if not project_obj:
        return "未知项目"
    code = (project_obj.project_code or "").strip()
    name = (project_obj.project_name or "").strip()
    if name and code:
        return f"{name}（{code}）"
    return name or code or "未知项目"


def format_schedule_notice_titles(titles_or_rows):
    """Replace any legacy raw DB PK prefixes (人员#123 / 项目#456) with real names in bulk."""
    raw_titles = [
        row if isinstance(row, str) else str((row.title if hasattr(row, "title") else row) or "")
        for row in titles_or_rows
    ]
    person_ids: set[int] = set()
    project_ids: set[int] = set()
    for title in raw_titles:
        person_ids.update(int(match) for match in _RAW_PERSON_REF.findall(title))
        project_ids.update(int(pid) for _, pid in _RAW_PROJECT_REF.findall(title))
    if not person_ids and not project_ids:
        return raw_titles
    people = (
        dict(Person.objects.filter(pk__in=person_ids).values_list("pk", "name"))
        if person_ids
        else {}
    )
    projects = (
        Project.objects.filter(pk__in=project_ids)
        .only("pk", "project_name", "project_code")
        .in_bulk()
        if project_ids
        else {}
    )

    def _replace_person(match):
        pid = int(match.group(1))
        name = (people.get(pid) or "").strip()
        return name or "未知人员"

    def _replace_project(match):
        prefix = match.group(1)
        pid = int(match.group(2))
        label = _project_display_label(projects.get(pid))
        return f"原项目 {label}" if prefix else label

    return [
        _RAW_PROJECT_REF.sub(_replace_project, _RAW_PERSON_REF.sub(_replace_person, title))
        for title in raw_titles
    ]


def prepare_schedule_notices(event, *, system=False, coordinators=None):
    data, action = event.payload, event.action
    worker = data.get("person_id")
    original = data.get("handling_pm_id") or data.get("original_pm_id") or event.represented_pm_id
    receiver = data.get("manager_id")
    project = data.get("target_project_id") or data.get("project_id")

    def resolve_coordinators():
        if callable(coordinators):
            return set(coordinators())
        return set(coordinator_ids() if coordinators is None else coordinators)

    if action in {
        "transfer_requested",
        "loan_requested",
        "release_due",
        "transfer_changed",
        "transfer_cancelled",
        "loan_cancelled",
    }:
        recipients = {original}
        if data.get("loan_subtype") == "PLANNED_REST_BORROW":
            origin_pid = data.get("handling_project_id") or data.get("original_project_id")
            if origin_pid:
                recipients.update(
                    ProjectRoleAssignment.objects.filter(
                        project_id=origin_pid, role="PA"
                    ).values_list("person_id", flat=True)
                )
    elif action == "planned_rest_early_returned":
        recipients = {original}
        origin_pid = data.get("handling_project_id") or data.get("original_project_id")
        if origin_pid:
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=origin_pid, role="PA").values_list(
                    "person_id", flat=True
                )
            )
    elif action == "planned_rest_expired":
        recipients = {worker, original}
        if project:
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=project, role="PA").values_list(
                    "person_id", flat=True
                )
            )
    elif action == "loan_returned":
        recipients = {original}
        origin_pid = data.get("handling_project_id") or data.get("original_project_id")
        if origin_pid:
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=origin_pid, role="PA").values_list(
                    "person_id", flat=True
                )
            )
    elif action in {
        "transfer_confirmed",
        "loan_confirmed",
        "transfer_rejected",
        "loan_rejected",
        "backfill_due",
    }:
        recipients = {receiver}
    elif action in {"loan_ended", "route_changed"}:
        recipients = {original, receiver}
    elif action == "loan_overdue":
        # 2.12.1：每日 10:00 向借入 PM/PA、原所属 PM/PA 及 PMO 发送双通道持续催办。
        recipients = {receiver, original} | resolve_coordinators()
        recipients.update(Project.objects.filter(pk=project).values_list("pm_id", flat=True))
        recipients.update(
            ProjectRoleAssignment.objects.filter(project_id=project, role="PA").values_list(
                "person_id", flat=True
            )
        )
        origin_pid = data.get("handling_project_id") or data.get("original_project_id")
        if origin_pid:
            recipients.update(Project.objects.filter(pk=origin_pid).values_list("pm_id", flat=True))
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=origin_pid, role="PA").values_list(
                    "person_id", flat=True
                )
            )
    elif action == "return_origin_project_ended":
        recipients = {original} | resolve_coordinators()
        origin_pid = data.get("handling_project_id") or data.get("original_project_id")
        if origin_pid:
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=origin_pid, role="PA").values_list(
                    "person_id", flat=True
                )
            )
    elif action == "transfer_blocked_return":
        recipients = {original, receiver, data.get("borrowing_pm_id")} | resolve_coordinators()
    elif action in {
        "settlement_exceeds_attendance",
        "output_without_clockin",
        "clockin_without_output",
    }:
        recipients = {receiver}
        if project:
            recipients.update(Project.objects.filter(pk=project).values_list("pm_id", flat=True))
            recipients.update(
                ProjectRoleAssignment.objects.filter(project_id=project, role="PA").values_list(
                    "person_id", flat=True
                )
            )
        if not (recipients - {None}):
            recipients = resolve_coordinators()
    elif action == CROSS_PROJECT_HOURS_ACTION:
        case = _hours_notice_case(event)
        if case is None:
            event.delivery_status = "COMPLETE"
            event.save(update_fields=["delivery_status"])
            return
        receiver = case.using_pm_id
        recipients = hours_recipients(case, resolve_coordinators)
    elif action == "coordination":
        recipients = resolve_coordinators() | {original}
        if data.get("summary"):
            recipients.update(data.get("using_pm_ids", []))
    elif action == "manager_sync_blocked":
        recipients = (
            {original, receiver} | resolve_coordinators() | hr_assignment_operator_ids(worker)
        )
    elif action == "historical_transfer_hr_review":
        recipients = resolve_coordinators() | hr_assignment_operator_ids(worker)
    elif action in {"transfer_activated", "loan_started", "rest_corrected"}:
        recipients = {original, receiver, worker}
    elif action == "rest_started":
        recipients = {worker}
    elif action.startswith("rest_"):
        recipients = {worker, receiver}
    else:
        recipients = set()
    if action == "rest_corrected":
        recipients.update(data.get("observed_pm_ids", []))
        recipients.add(data.get("planned_receiver_id"))
        if data.get("ownership_uncertain"):
            recipients.update(resolve_coordinators())
    if action == "rest_resumed" and project:
        recipients.update(
            ProjectRoleAssignment.objects.filter(project_id=project).values_list(
                "person_id", flat=True
            )
        )
        recipients.update(Project.objects.filter(pk=project).values_list("pm_id", flat=True))
    proxy = active_person_id(event.actor) if event.actor_id and not system else None
    represented = event.represented_pm_id
    if action == "loan_returned" and proxy and proxy != original:
        recipients.discard(proxy)
    if proxy and proxy != represented and action != "roster_confirmed":
        recipients.add(represented)
    else:
        proxy = None
    label = LABELS.get(action, "人员调配事项已处理")
    if data.get("loan_subtype") == "PLANNED_REST_BORROW":
        planned_borrow_labels = {
            "loan_requested": "预计调休领用待确认",
            "loan_confirmed": "预计调休领用已同意",
            "loan_rejected": "预计调休领用已拒绝",
            "loan_cancelled": "预计调休领用已取消",
            "loan_started": "预计调休领用已开始",
            "loan_returned": "预计调休领用已归还",
            "loan_overdue": "预计调休领用超期未归还",
        }
        label = planned_borrow_labels.get(action, label)
    worker_name = (
        (Person.objects.filter(pk=worker).values_list("name", flat=True).first() or "").strip()
        if worker
        else ""
    )
    previous_plan = data.get("previous_plan") if action == "transfer_changed" else None
    previous_project_id = (
        previous_plan.get("project_id") if isinstance(previous_plan, dict) else None
    )
    project_ids = {pid for pid in (project, previous_project_id) if pid}
    project_map = (
        Project.objects.filter(pk__in=project_ids)
        .only("pk", "project_name", "project_code")
        .in_bulk()
        if project_ids
        else {}
    )
    prefix = f"{worker_name or '未知人员'} · " if worker else ""
    if project:
        prefix += f"{_project_display_label(project_map.get(project))} · "
    business_day = (
        data.get("restored_on")
        or (
            data.get("ends_on")
            if action in {"loan_returned", "loan_ended", "loan_overdue"}
            else None
        )
        or data.get("starts_on")
    )
    if action == "coordination" and data.get("summary"):
        case_count = data.get("case_count")
        summary_label = f"有 {case_count} 条{label}" if case_count else label
        title = prefix + summary_label + (f" · {business_day}" if business_day else "")
    else:
        title = prefix + label + (f" · {business_day}" if business_day else "")
    if action == "rest_corrected" and data.get("planned_restoration"):
        title += f" · 原计划恢复 {data['planned_restoration']}"
    if action == "rest_corrected" and data.get("ownership_uncertain"):
        title += " · 项目归属待核实"
    if action == "transfer_changed" and previous_plan:
        prev_label = _project_display_label(project_map.get(previous_project_id))
        title += f" · 原项目 {prev_label}，原计划 {previous_plan['starts_on']}"
    if action in {"transfer_rejected", "loan_rejected"} and data.get("decision_reason"):
        title += f" · {data['decision_reason']}"
    if action == "manager_sync_blocked" and data.get("error_code"):
        reason_text = MANAGER_SYNC_BLOCK_REASON_LABELS.get(
            data["error_code"], str(data["error_code"])
        )
        title += f" · {reason_text}"
    if action == "loan_overdue" and data.get("overdue_days"):
        planned_end = data.get("planned_ends_on") or data.get("ends_on") or ""
        title += (
            f" · 预计归还 {planned_end}，已超期 {data['overdue_days']} 天，请借入方尽快办理归还"
        )
    if action == "planned_rest_early_returned":
        returned_on = data.get("actual_returned_on") or data.get("ends_on") or ""
        planned_rest_end = data.get("planned_rest_ends_on") or ""
        title += (
            f" · 领用方已于 {returned_on} 提前归还，自次日起恢复原项目工作，"
            f"原预计调休（原定截止 {planned_rest_end}）不再继续"
        )
    proxy_name = Person.objects.get(pk=proxy).name if proxy else ""
    origin_project = data.get("handling_project_id") or data.get("original_project_id")
    origin_pa_ids = (
        set(
            ProjectRoleAssignment.objects.filter(project_id=origin_project, role="PA").values_list(
                "person_id", flat=True
            )
        )
        if origin_project
        else set()
    )
    target_operator_ids = {receiver}
    if project:
        target_operator_ids.update(
            ProjectRoleAssignment.objects.filter(project_id=project, role="PA").values_list(
                "person_id", flat=True
            )
        )
    for person_id in recipients - {None}:
        if (
            action == "transfer_blocked_return"
            and person_id == data.get("borrowing_pm_id")
            and person_id not in {original, receiver}
            and data.get("blocking_loan_id")
            and data.get("borrowing_project_id")
        ):
            target = schedule_target(
                arrangement_id=data["blocking_loan_id"],
                project_id=data["borrowing_project_id"],
                view="requests",
            )
        else:
            use_origin = bool(
                origin_project
                and (
                    person_id == original
                    or (person_id in origin_pa_ids and person_id not in target_operator_ids)
                )
            )
            target = schedule_target(
                case_id=data.get("case_id"),
                arrangement_id=data.get("arrangement_id"),
                project_id=origin_project if use_origin else project,
                intern=action.startswith("rest_") or action == "planned_rest_expired",
                view="cases" if action == "coordination" and data.get("summary") else "",
            )
        message = (f"{proxy_name}已代办 · " if proxy and person_id == represented else "") + title
        notice, created = PersonnelScheduleNotice.objects.get_or_create(
            event=event,
            person_id=person_id,
            defaults={"title": message[:220], "target_url": target},
        )
        if action == CROSS_PROJECT_HOURS_ACTION and not created and notice.status == "CANCELLED":
            notice.status, notice.digest, notice.queued_at = "PENDING", None, None
            notice.save(update_fields=["status", "digest", "queued_at"])
    if event.notices.exclude(status="CANCELLED").exists():
        event.delivery_status = "READY"
    elif action == CROSS_PROJECT_HOURS_ACTION:
        # Keep the event pending so recovery can recheck recipient eligibility.
        return
    else:
        event.delivery_status = "COMPLETE"
    event.save(update_fields=["delivery_status"])


def system_event(key, action, data, represented=None, *, coordinators=None):
    event, created = PersonnelScheduleEvent.objects.get_or_create(
        event_key=key,
        defaults={
            "action": action,
            "payload": data,
            "represented_pm_id": represented,
        },
    )
    if created:
        prepare_schedule_notices(event, system=True, coordinators=coordinators)
    return event


def _absolute_entry(path):
    # SSO callbacks share the deployed ERP origin behind Nginx.
    site = urlsplit(settings.FEISHU_REDIRECT_URI)
    if (
        not site.hostname
        or site.username
        or site.password
        or not (
            site.scheme == "https"
            or (site.scheme == "http" and site.hostname in {"localhost", "127.0.0.1"})
        )
        or not path.startswith(("/project-people?", "/project-intern-pool?"))
    ):
        raise ImproperlyConfigured("Personnel scheduling entry URL is unavailable")
    return f"{site.scheme}://{site.netloc}{path}"


@transaction.atomic
def deliver_personnel_notice(notice_id, *, manual_retry=False, attempt=None):
    event_id = PersonnelScheduleNotice.objects.values_list("event_id", flat=True).get(pk=notice_id)
    event = PersonnelScheduleEvent.objects.select_for_update().get(pk=event_id)
    notice = event.notices.select_for_update().get(pk=notice_id)
    if attempt is not None and (not notice.queued_at or attempt != notice.attempts):
        return notice.status
    if notice.status in {"SENT", "CANCELLED"} or (notice.attempts >= 4 and not manual_retry):
        return notice.status
    if (
        not manual_retry
        and not getattr(settings, "PERSONNEL_OUTPUT_CASE_FEISHU_PUSH_ENABLED", True)
        and event.action == "coordination"
        and event.event_key.startswith(("case:", "case_coordination:"))
    ):
        return notice.status
    if event.action == CROSS_PROJECT_HOURS_ACTION:
        case = _hours_notice_case(event)
        if case is None:
            event.notices.filter(status__in=["PENDING", "FAILED"]).update(status="CANCELLED")
            event.delivery_status = "COMPLETE"
            event.save(update_fields=["delivery_status"])
            return "CANCELLED"
    # Tasks queued by older workers must not bypass the recipient's daily batch.
    if event.action in DIGEST_ACTIONS:
        return notice.status
    notice.attempts += 1
    try:
        integration.send_personnel_schedule_notice(
            notice.person_id,
            f"{notice.title}\n{_absolute_entry(notice.target_url)}",
            message_key=f"personnel:{event.pk}:{notice.person_id}",
        )
    except Exception as exc:
        notice.status, notice.error_code = "FAILED", type(exc).__name__[:64]
    else:
        notice.status, notice.error_code = "SENT", ""
    notice.queued_at = None
    notice.save(update_fields=["status", "error_code", "attempts", "queued_at"])
    event.attempts += 1
    event.delivery_status = (
        "FAILED"
        if event.notices.filter(status="FAILED").exists()
        else "READY"
        if event.notices.exclude(status="SENT").exists()
        else "COMPLETE"
    )
    event.save(update_fields=["attempts", "delivery_status"])
    return notice.status


def retry_personnel_schedule_notice(actor, *, notice_id):
    """仅补发本人失败通知，不重新触发任何换项、借调或调休业务动作。"""
    from ninja.errors import HttpError

    fresh = active_schedule_actor(actor)
    notice = (
        visible_personnel_schedule_notices(fresh)
        .select_related("event")
        .filter(pk=notice_id)
        .first()
    )
    if notice is None:
        raise PermissionDenied
    if notice.status != "FAILED":
        raise HttpError(409, "当前通知状态不支持补发")
    if notice.event.action in DIGEST_ACTIONS:
        from .personnel_digest import retry_digest_notice

        retry_digest_notice(notice)
    else:
        deliver_personnel_notice(notice.pk, manual_retry=True)
    notice.refresh_from_db(fields=["status", "attempts", "error_code"])
    return {
        "notice_id": notice.pk,
        "status": notice.status,
        "attempts": notice.attempts,
        "error_code": notice.error_code,
    }
