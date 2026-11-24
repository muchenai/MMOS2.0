"""续签管理的只读基础投影。

续签来源和真实签署流程尚未接入时，续签事实仍以已有 ContractRenewal.details
保存的来源快照为准。本用例只负责权限过滤、字段投影和查询，不创建或推进续签状态。
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import business_operations_for_object, record_business_operation
from modules.iam import services as iam
from modules.iam.use_cases.person_links import active_person_id

from ..models import ContractRenewal, EmploymentContract, Person
from .onboarding_access import permits_contract_action


def _visible_people(actor):
    if not actor or not actor.is_active:
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract"):
        raise PermissionDenied
    if iam.business_permissions_enabled():
        return Person.objects.filter(
            iam.business_read_scope(actor, "hr.view_people").people_filter()
        )
    if not actor.has_perm("hr.manage_people"):
        raise PermissionDenied
    return Person.objects.all()


def _int_value(value):
    if isinstance(value, bool):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _date_value(value):
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _datetime_value(value):
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _text_value(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def _signed_int_value(value):
    if isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _reminder_rows(details):
    reminders = details.get("reminders")
    if not isinstance(reminders, list):
        return []
    rows = []
    for item in reminders:
        if not isinstance(item, dict):
            continue
        due_days = _signed_int_value(item.get("due_days"))
        ends_on = _date_value(item.get("original_ends_on"))
        scheduled_for = _datetime_value(item.get("scheduled_for"))
        row = {
            "key": _text_value(item.get("key")),
            "kind": _text_value(item.get("kind")),
            "due_days": due_days,
            "original_ends_on": ends_on,
            "stage": _text_value(item.get("stage")),
            "recipient_kind": _text_value(item.get("recipient_kind")),
            "recipient_name": _text_value(item.get("recipient_name")),
            "scheduled_for": scheduled_for,
            "state": _text_value(item.get("state")),
        }
        if all(value is not None for value in row.values()):
            rows.append(row)
    return rows


def _fact(details, *keys):
    for key in keys:
        value = details.get(key)
        if value not in (None, ""):
            return value
    return None


def _row(record, people, today):
    details = record.details if isinstance(record.details, dict) else {}
    person_id = _int_value(_fact(details, "person_id", "personId"))
    person = people.get(person_id) if person_id else None
    original = _fact(details, "original_contract", "originalContract")
    original = original if isinstance(original, dict) else {}
    assignee = _fact(details, "assignee", "pending_assignee", "handler")
    assignee = assignee if isinstance(assignee, dict) else {}
    round_no = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
    original_starts_on = _date_value(
        _fact(details, "original_starts_on", "original_contract_starts_on")
    ) or _date_value(original.get("starts_on"))
    original_ends_on = _date_value(
        _fact(details, "original_ends_on", "original_contract_ends_on")
    ) or _date_value(original.get("ends_on"))
    return {
        "id": record.pk,
        "person_id": person.pk if person else person_id,
        "person_name": person.name if person else _text_value(details.get("person_name")),
        "employee_no": person.employee_no if person else _text_value(details.get("employee_no")),
        "employee_type": _text_value(_fact(details, "employee_type", "employment_type")),
        "original_contract_id": _int_value(_fact(details, "original_contract_id", "contract_id"))
        or _int_value(original.get("id")),
        "original_contract_number": _text_value(
            _fact(details, "original_contract_number", "contract_number")
        )
        or _text_value(original.get("number")),
        "original_starts_on": original_starts_on,
        "original_ends_on": original_ends_on,
        "expiry_delta_days": (original_ends_on - today).days if original_ends_on else None,
        "renewal_type": _text_value(_fact(details, "renewal_type", "contract_type")),
        "renewal_starts_on": _date_value(_fact(details, "renewal_starts_on", "starts_on")),
        "renewal_ends_on": _date_value(_fact(details, "renewal_ends_on", "ends_on")),
        "stage": _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        or "待人事核对",
        "assignee_name": _text_value(_fact(details, "assignee_name", "pending_assignee_name"))
        or _text_value(assignee.get("name")),
        "assignee_kind": _text_value(_fact(details, "assignee_kind", "pending_assignee_kind"))
        or _text_value(assignee.get("kind")),
        "round_no": round_no,
        "decision": _text_value(_fact(details, "decision", "renewal_decision")),
        "source_status": _text_value(_fact(details, "source_status", "source_state")),
    }


def _employee_type_matches(value, requested):
    if not requested:
        return True
    normalized = (value or "").strip().upper()
    if requested == "INTERN":
        return "实习" in (value or "") or normalized in {"INTERN", "INTERNSHIP"}
    if requested == "FULL_TIME":
        return normalized in {"FULL_TIME", "FULLTIME", "全职", "全职员工"}
    return value == requested


def _detail(record, people, today):
    details = record.details if isinstance(record.details, dict) else {}
    row = _row(record, people, today)
    assignment = _fact(details, "assignment", "current_assignment")
    assignment = assignment if isinstance(assignment, dict) else {}
    pm = _fact(details, "pm", "project_manager", "confirming_manager")
    pm = pm if isinstance(pm, dict) else {}
    signing = _fact(details, "signing", "signing_result")
    signing = signing if isinstance(signing, dict) else {}
    replacement = _fact(details, "replacement", "contract_replacement")
    replacement = replacement if isinstance(replacement, dict) else {}
    new_contract_id = _int_value(details.get("new_contract_id"))
    if new_contract_id is None and row["stage"] == "已完成":
        new_contract_id = _int_value(details.get("contract_id"))
    original_contract_id = row["original_contract_id"]
    detail = {
        **row,
        "department_name": _text_value(_fact(details, "department_name", "department"))
        or _text_value(assignment.get("department_name")),
        "position_name": _text_value(_fact(details, "position_name", "position", "role"))
        or _text_value(assignment.get("position_name")),
        "work_location": _text_value(_fact(details, "work_location", "work_location_name"))
        or _text_value(assignment.get("work_location")),
        "manager_name": _text_value(_fact(details, "manager_name", "current_pm_name"))
        or _text_value(assignment.get("manager_name")),
        "contract_affiliation": _text_value(_fact(details, "contract_affiliation", "affiliation")),
        "signing_company": _text_value(_fact(details, "signing_company", "signed_company"))
        or _text_value(signing.get("company")),
        "employee_decision": _text_value(_fact(details, "employee_decision", "employee_opinion")),
        "employee_decided_at": _datetime_value(
            _fact(details, "employee_decided_at", "employee_decision_at")
        ),
        "pm_decision": _text_value(_fact(details, "pm_decision", "manager_decision")),
        "pm_name": _text_value(_fact(details, "pm_name", "confirming_pm_name"))
        or _text_value(pm.get("name")),
        "pm_decided_at": _datetime_value(_fact(details, "pm_decided_at", "pm_decision_at")),
        "signing_task_status": _text_value(_fact(details, "signing_task_status", "task_status"))
        or _text_value(signing.get("status")),
        "contract_number": _text_value(_fact(details, "contract_number", "new_contract_number"))
        or _text_value(signing.get("contract_number")),
        "new_contract_id": new_contract_id,
        "replacement_effective_on": _date_value(
            _fact(replacement, "effective_on", "replacement_effective_on")
        ),
        "replacement_status": (
            "已建立"
            if original_contract_id is not None and new_contract_id is not None
            else "待建立"
        ),
        "contract_completed_at": _datetime_value(
            _fact(details, "contract_completed_at", "completed_at")
        )
        or _datetime_value(signing.get("completed_at")),
        "file_state": _text_value(_fact(details, "file_state", "archive_state"))
        or _text_value(signing.get("file_state")),
    }
    missing_items = []
    if detail["person_id"] is None:
        missing_items.append("人员关联")
    if detail["original_contract_id"] is None or detail["original_ends_on"] is None:
        missing_items.append("原合同及到期日")
    if detail["renewal_type"] is None:
        missing_items.append("续签类型")
    if detail["stage"] in {"待PM确认", "待发放合同", "签署中"} and detail["manager_name"] is None:
        missing_items.append("归属PM")
    if detail["stage"] == "已完成" and detail["contract_number"] is None:
        missing_items.append("新合同编号")
    if detail["stage"] == "已完成" and detail["file_state"] is None:
        missing_items.append("合同文件归档")
    return {**detail, "missing_items": missing_items, "reminders": _reminder_rows(details)}


def _history(actor, renewal_id):
    rows = business_operations_for_object(
        actor=actor, object_type="contract_renewal", object_id=renewal_id
    ).filter(
        action__in=[
            "contract_renewal.transferred_to_hr",
            "contract_renewal.manual_result_recorded",
            "contract_renewal.employee_decision_recorded",
            "contract_renewal.pm_decision_recorded",
            "contract_renewal.restarted",
        ]
    )
    return [
        {
            "id": row.pk,
            "action": row.action,
            "created_at": row.created_at,
            "reason": row.reason,
            "before_stage": row.before.get("stage"),
            "after_stage": row.after.get("stage"),
            "result": row.after.get("result"),
            "decision": row.after.get("decision"),
        }
        for row in rows.order_by("-pk")
    ]


def _detail_with_history(actor, record, person, today):
    detail = _detail(record, {person.pk: person}, today)
    detail["can_record_employee_decision"] = (
        active_person_id(actor) == person.pk
        and detail["stage"] == "待员工确认"
        and detail["employee_decision"] is None
    )
    detail["can_record_pm_decision"] = (
        person.manager_id is not None
        and active_person_id(actor) == person.manager_id
        and detail["stage"] == "待PM确认"
        and detail["pm_decision"] is None
    )
    return {
        **detail,
        "history": _history(actor, record.pk),
    }


def contract_renewals_page(
    actor,
    *,
    search="",
    stage="",
    employee_type="",
    original_ends_from=None,
    original_ends_to=None,
    offset=0,
    limit=20,
):
    people = _visible_people(actor).only("person_id", "name", "employee_no", "manager_id")
    search = search.strip()
    if search:
        people = people.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
    people_by_id = {person.pk: person for person in people}
    if not people_by_id:
        return {"items": [], "count": 0, "source_state": "NO_RECORDS"}

    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    records = ContractRenewal.objects.filter(
        Q(details__person_id__in=list(people_by_id)) | Q(details__personId__in=list(people_by_id))
    )
    rows = [_row(record, people_by_id, today) for record in records.order_by("-updated_at", "-pk")]
    source_count = len(rows)
    terminal_stages = {"已完成", "不续签"}
    rows.sort(
        key=lambda row: (
            row["stage"] in terminal_stages,
            row["expiry_delta_days"] is None,
            row["expiry_delta_days"] if row["expiry_delta_days"] is not None else 0,
            -row["id"],
        )
    )
    if employee_type:
        rows = [row for row in rows if _employee_type_matches(row["employee_type"], employee_type)]
    if stage:
        rows = [row for row in rows if row["stage"] == stage]
    if original_ends_from:
        rows = [
            row
            for row in rows
            if row["original_ends_on"] is not None and row["original_ends_on"] >= original_ends_from
        ]
    if original_ends_to:
        rows = [
            row
            for row in rows
            if row["original_ends_on"] is not None and row["original_ends_on"] <= original_ends_to
        ]
    count = len(rows)
    return {
        "items": rows[offset : offset + limit],
        "count": count,
        "source_state": "AVAILABLE" if source_count else "NO_RECORDS",
    }


def contract_renewal_detail(actor, renewal_id):
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    people_by_id = {person.pk: person for person in people}
    record = ContractRenewal.objects.filter(pk=renewal_id).first()
    if record is None:
        raise HttpError(404, "续签记录不存在")
    details = record.details if isinstance(record.details, dict) else {}
    person_id = _int_value(_fact(details, "person_id", "personId"))
    if person_id not in people_by_id:
        raise HttpError(404, "续签记录不存在")
    return _detail_with_history(
        actor,
        record,
        people_by_id[person_id],
        timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
    )


def contract_renewal_todo_detail(actor, renewal_id):
    """Return the non-sensitive renewal projection for its employee or PM task."""
    actor_person_id = active_person_id(actor)
    if actor_person_id is None:
        raise PermissionDenied
    record = ContractRenewal.objects.filter(pk=renewal_id).first()
    if record is None:
        raise HttpError(404, "续签记录不存在")
    details = record.details if isinstance(record.details, dict) else {}
    person_id = _int_value(_fact(details, "person_id", "personId"))
    person = Person.objects.filter(pk=person_id).first() if person_id else None
    if person is None or actor_person_id not in {person.pk, person.manager_id}:
        raise HttpError(404, "续签记录不存在")
    return _detail_with_history(
        actor,
        record,
        person,
        timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
    )


def transfer_contract_renewal_to_hr(actor, renewal_id, reason):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = _int_value(_fact(details, "person_id", "personId"))
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage == "人事办理中":
            return _detail_with_history(actor, record, person, today)
        if current_stage not in {"待员工确认", "待PM确认", "待发放合同"}:
            raise HttpError(409, "当前续签阶段不能转人事办理")
        entered_at = timezone.now().isoformat()
        updated = {
            **details,
            "stage": "人事办理中",
            "assignee": {"name": "人事", "kind": "HR"},
            "assignee_name": "人事",
            "assignee_kind": "HR",
            "manual_processing": {
                "reason": reason.strip(),
                "previous_stage": current_stage,
                "entered_at": entered_at,
            },
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.transferred_to_hr",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={"stage": "人事办理中", "assignee_kind": "HR", "assignee_name": "人事"},
            reason=reason.strip(),
        )
        return _detail_with_history(actor, record, person, today)


def record_contract_renewal_employee_decision(actor, renewal_id, *, decision):
    """Record the linked employee's decision for the current renewal round."""
    person_id = active_person_id(actor)
    if person_id is None:
        raise PermissionDenied
    if decision not in {"renew", "not_renewed"}:
        raise HttpError(422, "续签决定无效")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        record_person_id = _int_value(_fact(details, "person_id", "personId"))
        if record_person_id != person_id:
            raise HttpError(404, "续签记录不存在")
        person = Person.objects.get(pk=person_id)
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage == "待员工确认":
            pass
        elif _text_value(_fact(details, "employee_decision", "employee_opinion")):
            return _detail_with_history(actor, record, person, today)
        else:
            raise HttpError(409, "当前续签阶段不能提交员工决定")
        value = "同意续签" if decision == "renew" else "不续签"
        updated = {
            **details,
            "employee_decision": value,
            "employee_decided_at": timezone.now().isoformat(),
            "decision": value,
            "stage": "待PM确认" if decision == "renew" else "不续签",
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.employee_decision_recorded",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={"stage": updated["stage"], "decision": value},
            reason="员工提交续签决定",
        )
        manager_id = person.manager_id if hasattr(person, "manager_id") else None
        manager_user_id = None
        if manager_id:
            from modules.iam.models import UserPersonLink

            manager_user_id = (
                UserPersonLink.objects.filter(
                    person_id=manager_id,
                    user__is_active=True,
                    user__is_integration_principal=False,
                )
                .values_list("user_id", flat=True)
                .first()
            )
        if manager_user_id:
            from modules.approval import services as approval_services

            approval_services.open_business_task(
                approval_type="HR_CONTRACT_RENEWAL",
                object_type="contract_renewal",
                object_id=record.pk,
                initiator_id=actor.pk,
                round=_int_value(_fact(updated, "round_no", "round", "current_round")) or 1,
                snapshot={
                    "person_id": person.pk,
                    "person_name": person.name,
                    "employee_no": person.employee_no,
                    "renewal_stage": updated["stage"],
                    "employee_decision": value,
                    "manager_person_id": manager_id,
                },
            )
        return _detail_with_history(actor, record, person, today)


def record_contract_renewal_pm_decision(actor, renewal_id, *, decision, expected_round=None):
    """Record the current manager's decision for the employee-approved round."""
    manager_id = active_person_id(actor)
    if manager_id is None:
        raise PermissionDenied
    if decision not in {"approve", "not_renewed"}:
        raise HttpError(422, "PM续签决定无效")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = _int_value(_fact(details, "person_id", "personId"))
        person = Person.objects.select_related("manager").filter(pk=person_id).first()
        if person is None or person.manager_id != manager_id:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        current_round = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
        if expected_round is not None and current_round != expected_round:
            raise HttpError(409, "续签确认轮次已更新")
        if current_stage == "待PM确认":
            pass
        elif _text_value(_fact(details, "pm_decision", "manager_decision")):
            return _detail_with_history(actor, record, person, today)
        else:
            raise HttpError(409, "当前续签阶段不能提交PM决定")
        value = "同意" if decision == "approve" else "不续签"
        updated = {
            **details,
            "pm_decision": value,
            "pm_name": person.name,
            "pm_decided_at": timezone.now().isoformat(),
            "decision": value,
            "stage": "待发放合同" if decision == "approve" else "不续签",
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.pm_decision_recorded",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={"stage": updated["stage"], "decision": value, "pm_person_id": manager_id},
            reason="当前归属PM提交续签决定",
        )
        from modules.approval import services as approval_services

        approval_services.finish_business_task(
            approval_type="HR_CONTRACT_RENEWAL",
            object_id=record.pk,
            actor_id=actor.pk,
            status="APPROVED" if decision == "approve" else "REJECTED",
            at=timezone.now(),
        )
        return _detail_with_history(actor, record, person, today)


def restart_contract_renewal(actor, renewal_id, reason):
    """Start a new employee/PM confirmation round before contract issuance."""
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = _int_value(_fact(details, "person_id", "personId"))
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage not in {"待员工确认", "待PM确认", "待发放合同"}:
            raise HttpError(409, "当前阶段不能重新发起确认")
        current_round = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
        restarted_at = timezone.now().isoformat()
        round_history = details.get("round_history")
        if not isinstance(round_history, list):
            round_history = []
        round_history = [
            *round_history,
            {
                "round_no": current_round,
                "stage": current_stage,
                "employee_decision": _text_value(
                    _fact(details, "employee_decision", "employee_opinion")
                ),
                "pm_decision": _text_value(_fact(details, "pm_decision", "manager_decision")),
                "restarted_at": restarted_at,
                "reason": reason.strip(),
            },
        ]
        updated = {
            **details,
            "round_no": current_round + 1,
            "stage": "待员工确认",
            "decision": None,
            "employee_decision": None,
            "employee_decided_at": None,
            "pm_decision": None,
            "pm_name": None,
            "pm_decided_at": None,
            "assignee": {"name": person.name, "kind": "EMPLOYEE"},
            "assignee_name": person.name,
            "assignee_kind": "EMPLOYEE",
            "round_history": round_history,
            "restart_reason": reason.strip(),
            "restarted_at": restarted_at,
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.restarted",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage, "round_no": current_round},
            after={"stage": "待员工确认", "round_no": current_round + 1},
            reason=reason.strip(),
        )
        if current_stage == "待PM确认":
            from modules.approval import services as approval_services

            approval_services.finish_business_task(
                approval_type="HR_CONTRACT_RENEWAL",
                object_id=record.pk,
                actor_id=actor.pk,
                status="CANCELED",
                at=timezone.now(),
            )
        return _detail_with_history(actor, record, person, today)


def record_contract_renewal_manual_result(actor, renewal_id, *, result, reason):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    if result != "not_renewed":
        raise HttpError(422, "当前只支持登记不续签结果")
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = _int_value(_fact(details, "person_id", "personId"))
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage == "不续签":
            return _detail_with_history(actor, record, person, today)
        if current_stage not in {"待人事办理", "人事办理中"}:
            raise HttpError(409, "当前续签阶段不能登记人事结果")
        reason = reason.strip()
        previous_manual = details.get("manual_processing")
        previous_manual = previous_manual if isinstance(previous_manual, dict) else {}
        updated = {
            **details,
            "stage": "不续签",
            "decision": "不续签",
            "assignee": {"name": "人事", "kind": "HR"},
            "assignee_name": "人事",
            "assignee_kind": "HR",
            "manual_processing": {
                **previous_manual,
                "result": result,
                "reason": reason,
                "recorded_at": timezone.now().isoformat(),
            },
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.manual_result_recorded",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={"stage": "不续签", "decision": "不续签", "result": result},
            reason=reason,
        )
        return _detail_with_history(actor, record, person, today)


def complete_contract_renewal_from_contract(actor, renewal_id, *, contract_id, reason):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        original = details.get("original_contract")
        original = original if isinstance(original, dict) else {}
        original_contract_id = _int_value(_fact(details, "original_contract_id")) or _int_value(
            original.get("id")
        )
        person_id = _int_value(_fact(details, "person_id", "personId"))
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage == "已完成":
            return _detail_with_history(actor, record, person, today)
        if current_stage not in {"待人事办理", "人事办理中"}:
            raise HttpError(409, "当前续签阶段不能登记已完成")
        contract = (
            EmploymentContract.objects.select_for_update()
            .filter(pk=contract_id, status="ACTIVE")
            .first()
        )
        contract_details = (
            contract.details if contract and isinstance(contract.details, dict) else {}
        )
        if contract is None or _int_value(contract_details.get("person_id")) != person.pk:
            raise HttpError(409, "所选合同不存在或不属于当前人员")
        terms = contract_details.get("terms")
        terms = terms if isinstance(terms, dict) else {}
        contract_number = _text_value(contract_details.get("contract_number"))
        signed_at = _datetime_value(contract_details.get("signed_at"))
        starts_on = _date_value(contract_details.get("starts_on") or terms.get("starts_on"))
        ends_on = _date_value(contract_details.get("ends_on") or terms.get("ends_on"))
        term_type = _text_value(contract_details.get("term_type") or terms.get("term_type"))
        original_path = _text_value(
            contract_details.get("pdf_path")
            or contract_details.get("archive_path")
            or contract_details.get("file_path")
        )
        if not contract_number or not signed_at or not starts_on:
            raise HttpError(409, "合同缺少编号、签署时间或开始日期，暂不能登记完成")
        if not ends_on and term_type != "open_ended":
            raise HttpError(409, "合同缺少截止日期或无固定期限标记，暂不能登记完成")
        if not original_path or not default_storage.exists(original_path):
            raise HttpError(409, "合同原件尚未归档，暂不能登记完成")
        replacement_effective_on = starts_on.isoformat()
        if original_contract_id and original_contract_id != contract.pk:
            original_contract = (
                EmploymentContract.objects.select_for_update()
                .filter(pk=original_contract_id, status="ACTIVE")
                .first()
            )
            if (
                original_contract
                and _int_value(original_contract.details.get("person_id")) == person.pk
            ):
                original_details = original_contract.details
                original_terms = original_details.get("terms")
                original_terms = original_terms if isinstance(original_terms, dict) else {}
                original_contract.details = {
                    **original_details,
                    "terms": {
                        **original_terms,
                        "replacement_effective_on": replacement_effective_on,
                    },
                    "replacement": {
                        "replacement_contract_id": contract.pk,
                        "effective_on": replacement_effective_on,
                        "renewal_id": record.pk,
                    },
                }
                original_contract.save(update_fields=["details", "updated_at"])
        contract.details = {
            **contract_details,
            "replaces_contract_id": original_contract_id,
            "replacement_effective_on": replacement_effective_on,
        }
        contract.save(update_fields=["details", "updated_at"])
        reason = reason.strip()
        previous_manual = details.get("manual_processing")
        previous_manual = previous_manual if isinstance(previous_manual, dict) else {}
        updated = {
            **details,
            "stage": "已完成",
            "decision": "已完成",
            "contract_id": contract.pk,
            "new_contract_id": contract.pk,
            "replacement": {
                "original_contract_id": original_contract_id,
                "new_contract_id": contract.pk,
                "effective_on": starts_on.isoformat(),
            },
            "contract_number": contract_number,
            "contract_completed_at": signed_at.isoformat(),
            "renewal_starts_on": starts_on.isoformat(),
            "renewal_ends_on": ends_on.isoformat() if ends_on else None,
            "renewal_type": _text_value(contract_details.get("contract_type"))
            or details.get("renewal_type"),
            "file_state": "已归档",
            "assignee": {"name": "人事", "kind": "HR"},
            "assignee_name": "人事",
            "assignee_kind": "HR",
            "manual_processing": {
                **previous_manual,
                "result": "completed",
                "reason": reason,
                "contract_id": contract.pk,
                "recorded_at": timezone.now().isoformat(),
            },
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.manual_result_recorded",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={
                "stage": "已完成",
                "decision": "已完成",
                "result": "completed",
                "contract_id": contract.pk,
            },
            reason=reason,
        )
        return _detail_with_history(actor, record, person, today)
