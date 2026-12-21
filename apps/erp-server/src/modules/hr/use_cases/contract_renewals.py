"""已有续签记录的查询、员工与PM确认及人工办理。

到期识别、签署执行及通知经各自可恢复用例承接。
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

from ..contract_execution_policy import contract_execution
from ..models import ContractRenewal, EmploymentContract, Person
from .contract_exit import contract_type_for_person, is_main_contract
from .onboarding_access import permits_contract_action
from .renewal_policy import (
    confirmation_source_ready,
    employee_group,
    issue_labels,
    lock_renewal_updates,
    positive_id,
)
from .renewal_policy import (
    original_contract_id as policy_original_contract_id,
)
from .renewal_policy import (
    record_person_id as renewal_person_id,
)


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
            if "reasons" in item:
                row["reasons"] = item["reasons"]
            rows.append(row)
    return rows


def _fact(details, *keys):
    for key in keys:
        value = details.get(key)
        if value not in (None, ""):
            return value
    return None


def _version(details):
    return _int_value(details.get("record_version")) or 1


def _confirmation_round(details, expected_round):
    current = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
    if type(expected_round) is not int or expected_round != current:
        raise HttpError(409, "续签确认轮次已更新，请重新读取当前记录")
    return current


def _confirmation_version(details, expected_version):
    if type(expected_version) is not int or expected_version != _version(details):
        raise HttpError(409, "续签记录已更新，请重新读取后办理")


def _original_start(details, original):
    return _date_value(
        _fact(details, "original_starts_on", "original_contract_starts_on")
    ) or _date_value(original.get("starts_on"))


def _row(record, people, today):
    details = record.details if isinstance(record.details, dict) else {}
    person_id = renewal_person_id(details)
    person = people.get(person_id) if person_id else None
    original = _fact(details, "original_contract", "originalContract")
    original = original if isinstance(original, dict) else {}
    assignee = _fact(details, "assignee", "pending_assignee", "handler")
    assignee = assignee if isinstance(assignee, dict) else {}
    if record.discovery_key and person and details.get("stage") == "待PM确认":
        from .renewal_notifications import usable_manager

        manager = usable_manager(record, person)
        assignee = {
            "name": manager.name if manager else "待人事指定确认人",
            "kind": "PM" if manager else "HR",
        }
    else:
        assignee = {
            "name": _fact(details, "assignee_name", "pending_assignee_name")
            or assignee.get("name"),
            "kind": _fact(details, "assignee_kind", "pending_assignee_kind")
            or assignee.get("kind"),
        }
    round_no = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
    original_starts_on = _original_start(details, original)
    original_ends_on = _date_value(
        _fact(details, "original_ends_on", "original_contract_ends_on")
    ) or _date_value(original.get("ends_on"))
    return {
        "id": record.pk,
        "person_id": person.pk if person else person_id,
        "person_name": person.name if person else _text_value(details.get("person_name")),
        "employee_no": person.employee_no if person else _text_value(details.get("employee_no")),
        "employee_type": _text_value(_fact(details, "employee_type", "employment_type")),
        "original_contract_id": policy_original_contract_id(details),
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
        "assignee_name": _text_value(assignee.get("name")),
        "assignee_kind": _text_value(assignee.get("kind")),
        "round_no": round_no,
        "version": _version(details),
        "decision": _text_value(_fact(details, "decision", "renewal_decision")),
        "source_status": _text_value(_fact(details, "source_status", "source_state")),
    }


def _employee_type_matches(value, requested):
    if not requested:
        return True
    group = employee_group(value)
    if requested == "INTERN":
        return group == "INTERN" or (group != "FULL_TIME" and "实习" in (value or ""))
    if requested == "FULL_TIME":
        return group == "FULL_TIME"
    return value == requested


def _detail(record, people, today):
    details = record.details if isinstance(record.details, dict) else {}
    row = _row(record, people, today)
    original = _fact(details, "original_contract", "originalContract")
    original = original if isinstance(original, dict) else {}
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
    onboarding_id = positive_id(original.get("onboarding_id"))
    original_url = None
    if original_contract_id is not None:
        if original.get("source") == "fadada_direct" and onboarding_id:
            original_url = f"/api/v1/hr/onboarding-contract-samples/{onboarding_id}/pdf"
        elif original.get("source") in {None, "hr_historical_material"}:
            original_url = (
                f"/api/v1/hr/historical-contracts/{original_contract_id}/pdf?download=false"
            )
    person = people.get(row["person_id"])
    manager_name = (
        (person.manager.name if person and person.manager else None)
        if record.discovery_key
        else (
            _text_value(_fact(details, "manager_name", "current_pm_name"))
            or _text_value(assignment.get("manager_name"))
        )
    )
    detail = {
        **row,
        "department_name": _text_value(_fact(details, "department_name", "department"))
        or _text_value(assignment.get("department_name")),
        "position_name": _text_value(_fact(details, "position_name", "position", "role"))
        or _text_value(assignment.get("position_name")),
        "work_location": _text_value(_fact(details, "work_location", "work_location_name"))
        or _text_value(assignment.get("work_location")),
        "manager_name": manager_name,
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
        "discovery_state": (details.get("discovery") or {}).get("state"),
        "discovery_issues": issue_labels(details),
        "initial_reminder_at": _datetime_value(details.get("initial_reminder_at")),
        "original_contract_url": original_url,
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
            "contract_renewal.discovery_created",
            "contract_renewal.discovery_updated",
            "contract_renewal.signing_updated",
            "contract_renewal.signing_managed",
            "contract_renewal.confirmer_assigned",
            "contract_renewal.pm_task_reassigned",
            "contract_renewal.pm_task_restored",
            "contract_renewal.pm_task_cancelled",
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


def _decision_pending(details, participant):
    stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
    employee_decision = _text_value(_fact(details, "employee_decision", "employee_opinion"))
    if participant == "employee":
        return stage == "待员工确认" and not employee_decision
    round_no = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
    return (
        participant == "pm"
        and stage == "待PM确认"
        and employee_decision == "同意续签"
        and details.get("employee_decision_round", round_no) == round_no
        and not _text_value(_fact(details, "pm_decision", "manager_decision"))
    )


def _detail_with_history(actor, record, person, today):
    from .renewal_detail import execution_detail
    from .renewal_notifications import current_manager_id

    detail = _detail(record, {person.pk: person}, today)
    source_ready = confirmation_source_ready(record)
    actor_person_id = iam.active_person_id(actor)
    detail["can_record_employee_decision"] = (
        source_ready
        and actor_person_id == person.pk
        and _decision_pending(record.details, "employee")
    )
    detail["can_record_pm_decision"] = (
        source_ready
        and actor_person_id is not None
        and actor_person_id == current_manager_id(record, person)
        and _decision_pending(record.details, "pm")
    )
    return {
        **detail,
        **execution_detail(actor, record, person),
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
    people = (
        _visible_people(actor)
        .select_related("manager")
        .only("person_id", "name", "employee_no", "manager_id", "manager__name")
    )
    search = search.strip()
    if search:
        people = people.filter(Q(name__icontains=search) | Q(employee_no__icontains=search))
    people_by_id = {person.pk: person for person in people}
    from .renewal_discovery import can_discover_renewals

    can_discover = can_discover_renewals(actor)
    if not people_by_id:
        return {
            "items": [],
            "count": 0,
            "source_state": "NO_RECORDS",
            "can_discover": can_discover,
            "review_items": [],
            "review_count": 0,
        }

    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    records = ContractRenewal.objects.filter(
        Q(details__person_id__in=[str(pk) for pk in people_by_id])
        | Q(details__person_id__in=list(people_by_id))
        | Q(details__personId__in=list(people_by_id))
        | Q(details__personId__in=[str(pk) for pk in people_by_id])
    ).exclude(discovery_key__isnull=False, status="INACTIVE")
    rows = [
        _row(record, people_by_id, today)
        for record in records.order_by("-updated_at", "-pk")
        if renewal_person_id(record.details) in people_by_id
    ]
    unclassified = [row for row in rows if employee_group(row["employee_type"]) is None]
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
        "can_discover": can_discover,
        "review_items": unclassified[:20],
        "review_count": len(unclassified),
    }


def contract_renewal_detail(actor, renewal_id):
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    people_by_id = {person.pk: person for person in people}
    record = ContractRenewal.objects.filter(pk=renewal_id).first()
    if record is None:
        raise HttpError(404, "续签记录不存在")
    details = record.details if isinstance(record.details, dict) else {}
    person_id = renewal_person_id(details)
    if person_id not in people_by_id:
        raise HttpError(404, "续签记录不存在")
    return _detail_with_history(
        actor,
        record,
        people_by_id[person_id],
        timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")),
    )


def _participant_renewal(actor, renewal_id, participant, *, lock=False):
    from .renewal_notifications import current_manager_id, usable_manager

    actor_person_id = iam.active_person_id(actor)
    if actor_person_id is None:
        raise PermissionDenied
    records = ContractRenewal.objects.all()
    people = Person.objects.select_related("manager")
    if lock:
        lock_renewal_updates()
        records = records.select_for_update()
        people = people.select_for_update(of=("self",))
    record = records.filter(pk=renewal_id).first()
    details = record.details if record and isinstance(record.details, dict) else {}
    person = people.filter(pk=renewal_person_id(details)).first()
    if person is None:
        raise HttpError(404, "续签记录不存在")
    if participant in {None, "employee"} and actor_person_id == person.pk:
        return record, person
    if (
        participant in {None, "pm"}
        and actor_person_id == current_manager_id(record, person)
        and (participant is None or usable_manager(record, person) is not None)
    ):
        return record, person
    raise HttpError(404, "续签记录不存在")


def contract_renewal_todo_detail(actor, renewal_id):
    """按员工或当前确认人授权，保留 Web 办理所需的字段权限。"""
    record, person = _participant_renewal(actor, renewal_id, None)
    return _detail_with_history(
        actor, record, person, timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    )


_DECISION_LABELS = {"renew": "同意续签", "approve": "同意", "not_renewed": "不续签"}


def _recorded_decision(actor, details, participant, round_no, min_version):
    return (
        details.get(f"{participant}_decided_by") == actor.pk
        and details.get(f"{participant}_decision_round") == round_no
        and bool(details.get(f"{participant}_decision"))
        and _version(details) >= min_version
    )


def contract_renewal_decision_preview(
    actor,
    renewal_id,
    *,
    participant,
    decision,
    expected_round,
    expected_version,
    expected_salary_basis=None,
    lock=False,
    allow_recorded=False,
):
    from .renewal_discovery import verify_discovered_renewal

    record, person = _participant_renewal(actor, renewal_id, participant, lock=lock)
    details = record.details
    round_no = _confirmation_round(details, expected_round)
    if record.status != "ACTIVE":
        raise HttpError(409, "续签记录已停用")
    recorded = (
        allow_recorded
        and _recorded_decision(actor, details, participant, round_no, expected_version + 1)
        and details.get(f"{participant}_decision") == _DECISION_LABELS[decision]
    )
    if not recorded:
        _confirmation_version(details, expected_version)
        if not _decision_pending(details, participant):
            raise HttpError(409, "当前续签阶段不能提交该决定")
        verify_discovered_renewal(record, person, lock=lock)
        if participant == "employee" and decision == "renew":
            _employee_salary_snapshot(record, person, expected_salary_basis)
    return {
        "round_no": round_no,
        "version": _version(details),
        "stage": _text_value(_fact(details, "stage", "renewal_status", "process_status")),
    }


def contract_renewal_decision_receipt(
    actor, renewal_id, *, participant, round_no=None, version=None
):
    from .renewal_detail import restricted_renewal_detail

    record, person = _participant_renewal(actor, renewal_id, participant)
    details = record.details
    # 旧回执仅有续签 ID，重新开轮后无法再将它归属到某次决定。
    current_round = _confirmation_round(details, 1 if round_no is None else round_no)
    if record.status != "ACTIVE" or not _recorded_decision(
        actor, details, participant, current_round, 2 if version is None else version
    ):
        raise HttpError(409, "本轮没有当前操作者的续签决定")
    detail = _detail_with_history(
        actor, record, person, timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    )
    return restricted_renewal_detail(detail)


def _employee_salary_snapshot(record, person, expected_salary_basis):
    if record.discovery_key is None and expected_salary_basis is None:
        return None
    from .renewal_signing_basis import current_salary, salary_basis_digest

    snapshot = current_salary(person)
    if expected_salary_basis != salary_basis_digest(snapshot):
        raise HttpError(409, "本轮日薪标准已变化或尚未读取，请刷新后重新确认")
    return snapshot


def transfer_contract_renewal_to_hr(actor, renewal_id, reason):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = renewal_person_id(details)
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage == "人事办理中":
            return _detail_with_history(actor, record, person, today)
        if current_stage not in {"待员工确认", "待PM确认", "待发放合同", "待人事办理"}:
            raise HttpError(409, "当前续签阶段不能转人事办理")
        _require_before_issuance(record)
        entered_at = timezone.now().isoformat()
        updated = {
            **details,
            "record_version": _version(details) + 1,
            "stage": "人事办理中",
            "stage_entered_at": entered_at,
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
        if current_stage == "待PM确认":
            from modules.approval import services as approval_services

            approval_services.finish_business_task(
                approval_type="HR_CONTRACT_RENEWAL",
                object_id=record.pk,
                actor_id=actor.pk,
                status="CANCELLED",
                at=timezone.now(),
                round=_int_value(_fact(details, "round_no", "round", "current_round")) or 1,
            )
        return _detail_with_history(actor, record, person, today)


def record_contract_renewal_employee_decision(
    actor, renewal_id, *, decision, expected_round, expected_version, expected_salary_basis=None
):
    """Record the linked employee's decision for the current renewal round."""
    person_id = iam.active_person_id(actor)
    if person_id is None:
        raise PermissionDenied
    if decision not in {"renew", "not_renewed"}:
        raise HttpError(422, "续签决定无效")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        record_person_id = renewal_person_id(details)
        if record_person_id != person_id:
            raise HttpError(404, "续签记录不存在")
        current_round = _confirmation_round(details, expected_round)
        person = Person.objects.select_related("manager").get(pk=person_id)
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        value = _DECISION_LABELS[decision]
        if current_stage == "待员工确认":
            pass
        elif (
            _text_value(_fact(details, "employee_decision", "employee_opinion")) == value
            and details.get("employee_decision_round", current_round) == current_round
        ):
            return _detail_with_history(actor, record, person, today)
        else:
            raise HttpError(409, "当前续签阶段不能提交员工决定")
        _confirmation_version(details, expected_version)
        from .renewal_discovery import verify_discovered_renewal

        verify_discovered_renewal(record, person)
        salary_snapshot = (
            _employee_salary_snapshot(record, person, expected_salary_basis)
            if decision == "renew"
            else None
        )
        decided_at = timezone.now().isoformat()
        assignee = {
            "name": (person.manager.name if person.manager else "待人事指定确认人")
            if decision == "renew"
            else None,
            "kind": ("PM" if person.manager else "HR") if decision == "renew" else None,
        }
        updated = {
            **details,
            **({"salary_snapshot": salary_snapshot} if salary_snapshot else {}),
            "record_version": _version(details) + 1,
            "employee_decision": value,
            "employee_decision_round": current_round,
            "employee_decided_by": actor.pk,
            "employee_decided_at": decided_at,
            "decision": value,
            "stage": "待PM确认" if decision == "renew" else "不续签",
            "stage_entered_at": decided_at,
            "assignee": assignee,
            "assignee_name": assignee["name"],
            "assignee_kind": assignee["kind"],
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
        if decision == "renew" and manager_id:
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
                    "renewal_version": updated["record_version"],
                    "manager_person_id": manager_id,
                },
            )
        from .renewal_notifications import schedule_renewal_event

        schedule_renewal_event(
            record, "employee_agreed" if decision == "renew" else "employee_declined"
        )
        return _detail_with_history(actor, record, person, today)


def record_contract_renewal_pm_decision(
    actor, renewal_id, *, decision, expected_round, expected_version, reason=""
):
    """Record the current manager's decision for the employee-approved round."""
    manager_id = iam.active_person_id(actor)
    if manager_id is None:
        raise PermissionDenied
    if decision not in {"approve", "not_renewed"}:
        raise HttpError(422, "PM续签决定无效")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = renewal_person_id(details)
        person = Person.objects.select_related("manager").filter(pk=person_id).first()
        from .renewal_notifications import current_manager_id

        if person is None or current_manager_id(record, person) != manager_id:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        current_round = _confirmation_round(details, expected_round)
        value = _DECISION_LABELS[decision]
        if (
            _text_value(_fact(details, "employee_decision", "employee_opinion")) != "同意续签"
            or details.get("employee_decision_round", current_round) != current_round
        ):
            raise HttpError(409, "本轮员工尚未有效同意续签，请先核对员工决定")
        if current_stage == "待PM确认":
            pass
        elif (
            _text_value(_fact(details, "pm_decision", "manager_decision")) == value
            and details.get("pm_decision_round", current_round) == current_round
        ):
            return _detail_with_history(actor, record, person, today)
        else:
            raise HttpError(409, "当前续签阶段不能提交PM决定")
        _confirmation_version(details, expected_version)
        from .renewal_discovery import verify_discovered_renewal

        verify_discovered_renewal(record, person)
        reason_text = str(reason or "").strip()
        updated = {
            **details,
            "record_version": _version(details) + 1,
            "pm_decision": value,
            "pm_decision_round": current_round,
            "pm_decided_by": actor.pk,
            "pm_name": Person.objects.get(pk=manager_id).name,
            "pm_decided_at": timezone.now().isoformat(),
            **({"pm_decision_reason": reason_text} if reason_text else {}),
            "decision": value,
            "stage": "待发放合同" if decision == "approve" else "不续签",
            "stage_entered_at": timezone.now().isoformat(),
            "assignee": {
                "name": "系统" if decision == "approve" else None,
                "kind": "SYSTEM" if decision == "approve" else None,
            },
            "assignee_name": "系统" if decision == "approve" else None,
            "assignee_kind": "SYSTEM" if decision == "approve" else None,
        }
        record.details = updated
        record.save(update_fields=["details", "updated_at"])
        record_business_operation(
            actor=actor,
            action="contract_renewal.pm_decision_recorded",
            object_type="contract_renewal",
            object_id=record.pk,
            before={"stage": current_stage},
            after={
                "stage": updated["stage"],
                "decision": value,
                "pm_person_id": manager_id,
            },
            reason=reason_text or "当前归属PM提交续签决定",
        )
        from modules.approval import services as approval_services

        approval_services.finish_business_task(
            approval_type="HR_CONTRACT_RENEWAL",
            object_id=record.pk,
            actor_id=actor.pk,
            status="APPROVED" if decision == "approve" else "REJECTED",
            at=timezone.now(),
            round=current_round,
        )
        from .renewal_notifications import schedule_renewal_event
        from .renewal_signing import schedule_renewal_signing

        if decision == "approve":
            schedule_renewal_signing(record.pk)
        else:
            schedule_renewal_event(record, "pm_declined")
        return _detail_with_history(actor, record, person, today)


def restart_contract_renewal(actor, renewal_id, reason):
    """Start a new employee/PM confirmation round before contract issuance."""
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = renewal_person_id(details)
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        if current_stage not in {"待员工确认", "待PM确认", "待发放合同"}:
            raise HttpError(409, "当前阶段不能重新发起确认")
        _require_before_issuance(record)
        current_round = _int_value(_fact(details, "round_no", "round", "current_round")) or 1
        restarted_now = timezone.now()
        restarted_at = restarted_now.isoformat()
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
                **(
                    {
                        "original_contract": details.get("original_contract"),
                        "renewal_starts_on": details.get("renewal_starts_on"),
                        "renewal_ends_on": details.get("renewal_ends_on"),
                        "discovery": details.get("discovery"),
                    }
                    if record.discovery_key
                    else {}
                ),
            },
        ]
        from .renewal_discovery import restarted_source_details

        source_details = restarted_source_details(record, person, restarted_now)
        updated = {
            **source_details,
            "record_version": _version(details) + 1,
            "round_no": current_round + 1,
            "stage": "待员工确认",
            "stage_entered_at": restarted_at,
            "decision": None,
            "employee_decision": None,
            "employee_opinion": None,
            "employee_decided_at": None,
            "employee_decision_round": None,
            "employee_decided_by": None,
            "pm_decision": None,
            "manager_decision": None,
            "pm_name": None,
            "pm_decided_at": None,
            "pm_decision_round": None,
            "pm_decided_by": None,
            "salary_snapshot": None,
            "signing_issue": None,
            "assigned_confirmer": None,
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
                status="CANCELLED",
                at=timezone.now(),
            )
        from .renewal_notifications import schedule_renewal_event

        schedule_renewal_event(record, "restarted")
        return _detail_with_history(actor, record, person, today)


def _require_before_issuance(record):
    from ..models import RenewalSigningAttempt
    from .renewal_policy import renewal_round

    if RenewalSigningAttempt.objects.filter(
        renewal=record,
        round_no=renewal_round(record.details),
        state__in=["LAUNCHING", "UNKNOWN", "LAUNCHED", "COMPLETED", "REVOKED", "TERMINATED"],
    ).exists():
        raise HttpError(409, "本轮合同已发出或结果待核实，请先核对原签署任务")


def record_contract_renewal_manual_result(actor, renewal_id, *, result, reason):
    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    if result != "not_renewed":
        raise HttpError(422, "当前只支持登记不续签结果")
    people = _visible_people(actor).only("person_id", "name", "employee_no")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        person_id = renewal_person_id(details)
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
            "record_version": _version(details) + 1,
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
        from .renewal_notifications import schedule_renewal_event

        schedule_renewal_event(record, "not_renewed")
        return _detail_with_history(actor, record, person, today)


def complete_contract_renewal_from_contract(
    actor,
    renewal_id,
    *,
    contract_id,
    reason,
    salary_amount=None,
    salary_unit=None,
    signing_company=None,
):
    from .historical_contracts import _ledger_deleted, _ledger_facts
    from .renewal_contract_sources import _terms

    if not permits_contract_action(actor, "hr.change_employmentcontract"):
        raise PermissionDenied
    if not permits_contract_action(actor, "hr.view_employmentcontract_original"):
        raise PermissionDenied
    people = _visible_people(actor).only("person_id", "name", "employee_no", "employment_type")
    today = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai"))
    with transaction.atomic():
        lock_renewal_updates()
        record = ContractRenewal.objects.select_for_update().filter(pk=renewal_id).first()
        if record is None:
            raise HttpError(404, "续签记录不存在")
        details = record.details if isinstance(record.details, dict) else {}
        original_contract_id = policy_original_contract_id(details)
        person_id = renewal_person_id(details)
        person = people.filter(pk=person_id).first() if person_id else None
        if person is None:
            raise HttpError(404, "续签记录不存在")
        current_stage = _text_value(_fact(details, "stage", "renewal_status", "process_status"))
        supplies_salary = salary_amount is not None or salary_unit is not None
        granular = iam.business_permissions_enabled()
        if supplies_salary and granular:
            from ..services import can_access_person_sensitive_field

            if not can_access_person_sensitive_field(actor, person.pk, "hr.record_renewal_salary"):
                raise PermissionDenied
        if current_stage == "已完成":
            if (
                _int_value(details.get("new_contract_id") or details.get("contract_id"))
                != contract_id
            ):
                raise HttpError(409, "本轮已关联其他完成合同，请核对原办理结果")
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
        if (
            contract is None
            or _ledger_deleted(contract)
            or renewal_person_id(contract_details) != person.pk
        ):
            raise HttpError(409, "所选合同不存在或不属于当前人员")
        facts = _ledger_facts(contract)
        actual_type = _text_value(facts.get("contract_type"))
        expected_type = contract_type_for_person(person)
        # 全职按已签主合同的实际名称登记，实习生仍按用工类型核对指定协议。
        full_time = employee_group(person.employment_type) == "FULL_TIME"
        if (
            is_main_contract(facts) is not True
            or is_main_contract({"contract_type": actual_type}) is not True
            or not expected_type
            or (full_time and "劳动" not in actual_type)
            or (not full_time and actual_type != expected_type)
        ):
            raise HttpError(409, "请核对所选合同是否为符合当前用工类型的主合同")
        if (
            ContractRenewal.objects.exclude(pk=record.pk)
            .filter(
                Q(details__new_contract_id=contract.pk)
                | Q(details__new_contract_id=str(contract.pk))
            )
            .exists()
            or contract_details.get("source") == "fadada_renewal"
            and _int_value(contract_details.get("renewal_id")) != record.pk
        ):
            raise HttpError(409, "所选合同已关联其他续签，请核对业务依据")
        terms, term_issues = _terms(facts)
        contract_number = _text_value(facts.get("contract_number"))
        signed_at = _datetime_value(facts.get("signed_at"))
        starts_on = _date_value(terms["starts_on"])
        ends_on = _date_value(terms["ends_on"])
        term_type = _text_value(terms["term_type"])
        original_path = _text_value(
            contract_details.get("pdf_path")
            or contract_details.get("archive_path")
            or contract_details.get("file_path")
        )
        if not contract_number or not signed_at or not starts_on:
            raise HttpError(409, "合同缺少编号、签署时间或开始日期，暂不能登记完成")
        if not ends_on and term_type != "open_ended":
            raise HttpError(409, "合同缺少截止日期或无固定期限标记，暂不能登记完成")
        # 允许追溯登记，按新合同起始日核对执行依据，旧台账有截止日但可能未标记固定期限。
        normalized_terms = {**terms, "term_type": term_type or "fixed"}
        execution = contract_execution("signed", normalized_terms, today=starts_on)
        execution_today = contract_execution("signed", normalized_terms, today=today)
        if (
            term_issues
            or execution["state"] != "in_effect"
            or execution_today["state"] in {"terminated", "superseded"}
        ):
            raise HttpError(409, "请核对续签合同的有效期和终止依据")
        if not original_path or not default_storage.exists(original_path):
            raise HttpError(409, "合同原件尚未归档，暂不能登记完成")
        if (
            not original_contract_id
            or contract.pk == original_contract_id
            or contract_details.get("ledger_deleted") is True
            or contract_details.get("state")
            in {
                "terminated",
                "revoked",
            }
        ):
            raise HttpError(409, "所选合同不能作为本轮续签完成依据")
        salary = contract_details.get("salary_snapshot") or {}
        if supplies_salary:
            from .renewal_signing_basis import salary_amount as validate_salary_amount

            # Manual salary entry previously required a granular business grant even in LEGACY.
            if not granular:
                raise PermissionDenied
            unit = salary_unit.strip() if isinstance(salary_unit, str) else ""
            if not unit or len(unit) > 32:
                raise HttpError(422, "请填写实际续签合同的计薪单位")
            salary = {
                "amount": validate_salary_amount(salary_amount),
                "unit": unit,
                "source_contract_id": contract.pk,
                "recorded_by": actor.pk,
                "captured_at": timezone.now().isoformat(),
            }
        if not salary.get("amount") or not salary.get("unit"):
            raise HttpError(409, "请依据实际续签合同补齐薪资及计薪单位")
        company = (
            signing_company.strip()
            if isinstance(signing_company, str)
            else contract_details.get("signing_company")
        )
        if not isinstance(company, str) or not company.strip() or len(company) > 200:
            raise HttpError(409, "请依据已签合同补齐实际签署单位")
        replacement_effective_on = starts_on.isoformat()
        original_contract = (
            EmploymentContract.objects.select_for_update()
            .filter(pk=original_contract_id, status="ACTIVE")
            .first()
        )
        if (
            original_contract is None
            or _ledger_deleted(original_contract)
            or renewal_person_id(original_contract.details) != person.pk
            or is_main_contract(_ledger_facts(original_contract)) is not True
        ):
            raise HttpError(409, "请核对本轮续签的原合同是否为该人员的有效主合同")
        original_details = original_contract.details
        original_period, original_issues = _terms(_ledger_facts(original_contract))
        original_start = _date_value(original_period["starts_on"])
        if not original_period["starts_on"]:
            snapshot = _fact(details, "original_contract", "originalContract")
            original_start = _original_start(
                details, snapshot if isinstance(snapshot, dict) else {}
            )
        if original_issues or not original_start or starts_on <= original_start:
            raise HttpError(409, "续签合同开始日须晚于已核实的原合同开始日")
        if (
            original_details.get("replacement")
            or original_period["replacement_effective_on"]
            or positive_id(original_details.get("replaces_contract_id")) == contract.pk
            or contract_details.get("replaces_contract_id")
            or contract_details.get("replacement")
            or terms["replacement_effective_on"]
        ):
            raise HttpError(409, "新旧合同已有冲突的替代关系，请核对后办理")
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
            "salary_snapshot": salary,
            "signing_company": company,
            "replaces_contract_id": original_contract_id,
            "replacement_effective_on": replacement_effective_on,
        }
        contract.save(update_fields=["details", "updated_at"])
        reason = reason.strip()
        previous_manual = details.get("manual_processing")
        previous_manual = previous_manual if isinstance(previous_manual, dict) else {}
        updated = {
            **details,
            "record_version": _version(details) + 1,
            "stage": "已完成",
            "decision": "已完成",
            "original_contract_id": original_contract_id,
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
            "renewal_type": actual_type,
            "file_state": "已归档",
            "salary_snapshot": salary,
            "contract_affiliation": contract_details.get("affiliation"),
            "signing_company": company,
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
        from .renewal_notifications import schedule_renewal_event

        schedule_renewal_event(record, "completed")
        return _detail_with_history(actor, record, person, today)
