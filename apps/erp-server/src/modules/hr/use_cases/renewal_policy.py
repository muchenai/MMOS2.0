"""Shared renewal write lock, confirmed employee categories and calendar-month dates."""

from calendar import monthrange
from datetime import date, datetime, timedelta

from django.db import connection

from .employment_types import (
    _FULL_TIME_VALUES,
    _INTERN_VALUES,
    normalize_onboarding_employment_type,
    resolve_contract_type,
)

FULL_TIME_TYPES = _FULL_TIME_VALUES
INTERN_TYPES = _INTERN_VALUES
FINAL_STAGES = frozenset({"已完成", "不续签"})
ISSUE_LABELS = {
    "main_contract_missing": "缺少已核实签署的用工主合同",
    "main_contract_ambiguous": "用工主合同关联不唯一",
    "contract_person_conflict": "合同人员关联存在冲突",
    "contract_terms_conflict": "合同期限来源值存在冲突",
    "signature_unknown": "合同签署依据待核对",
    "term_type_missing": "合同期限类型待核对",
    "start_date_missing": "原合同开始日期缺失",
    "end_date_missing": "固定期限合同结束日期缺失",
    "term_conflict": "合同日期或终止依据存在冲突",
    "employee_type_unconfirmed": "人员用工类型待核对",
    "intern_type_unconfirmed": "需要区分在校实习生和往届实习生",
    "renewal_period_invalid": "原合同日期超出可计算的续签期间",
    "existing_renewal_conflict": "同一原合同已有多条续签记录，需核对关联",
    "contract_source_changed": "原合同或用工条件已变化，需要重新确认或转人事办理",
    "person_ineligible": "当前人员状态不满足自动续签条件",
}


def parse_iso_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def issue_labels(details):
    discovery = details.get("discovery") or {}
    return [ISSUE_LABELS.get(code, "续签来源资料待核对") for code in discovery.get("issues", [])]


def lock_renewal_updates():
    # Same transaction-level lock for discovery and human decisions. Source
    # contract writers may hold person locks, so discovery never overlaps a
    # renewal decision that is waiting for that person's source facts.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [78294, 1])


def employee_group(value):
    normalized = (value or "").strip().upper()
    if normalized in FULL_TIME_TYPES:
        return "FULL_TIME"
    if normalized in INTERN_TYPES:
        return "INTERN"
    return None


def renewal_type(value):
    if normalize_onboarding_employment_type(value) in {"STUDENT_INTERN", "FORMER_INTERN"}:
        return resolve_contract_type(value)
    return None


def renewal_period(original_end):
    """Excel EDATE(start, 3) - 1, clamping to the target month's final day."""
    starts_on = original_end + timedelta(days=1)
    month_index = starts_on.year * 12 + starts_on.month - 1 + 3
    year, month = divmod(month_index, 12)
    month += 1
    target = date(year, month, min(starts_on.day, monthrange(year, month)[1]))
    return starts_on, target - timedelta(days=1)


def positive_id(value):
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    return None


def record_person_id(details):
    values = {positive_id(details[key]) for key in ("person_id", "personId") if key in details}
    return values.pop() if len(values) == 1 and None not in values else None


def original_contract_references(details):
    original = details.get("original_contract") or details.get("originalContract") or {}
    nested = original.get("id") if isinstance(original, dict) else None
    references = (
        (details.get("original_contract_id"), nested)
        if renewal_stage(details) == "已完成"
        else (details.get("original_contract_id"), details.get("contract_id"), nested)
    )
    return {positive_id(value) for value in references if value is not None}


def original_contract_id(details):
    # Completed legacy rows sometimes use contract_id for the new contract.
    values = original_contract_references(details)
    return values.pop() if len(values) == 1 and None not in values else None


def renewal_stage(details):
    return details.get("stage") or details.get("renewal_status") or details.get("process_status")


def record_version(details):
    return positive_id(details.get("record_version")) or 1


def renewal_round(details):
    return (
        positive_id(details.get("round_no") or details.get("round") or details.get("current_round"))
        or 1
    )


def confirmation_source_ready(record):
    discovery = record.details.get("discovery") or {}
    if not discovery and record.discovery_key is None:
        return True
    return (
        record.status == "ACTIVE"
        and discovery.get("state") == "eligible"
        and not discovery.get("issues")
    )
