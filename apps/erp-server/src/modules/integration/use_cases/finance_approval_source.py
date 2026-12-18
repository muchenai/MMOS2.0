"""Finance source facts require explicit, reviewed field mappings before normalization."""

import json
import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.finance_approval_attachments import attachment_reference
from ..feishu.finance_approval_client import FeishuFinanceApprovalClient
from .finance_attachment_presence import attachment_required, valid_presence_rules


@sensitive_variables()
def read_finance_approval_source(*, definitions, approval_type, instance_code):
    """Internal connector only; callers own permissions, persistence and task leases."""
    return FeishuFinanceApprovalClient(definitions=definitions).fetch_instance(
        approval_type, instance_code
    )


def _invalid():
    raise FinanceApprovalSourceError("finance_approval_fields_invalid")


def _constant(_value):
    _invalid()


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _invalid()
        result[key] = value
    return result


def _money(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
        _invalid()
    try:
        amount = Decimal(value)
        if not amount.is_finite() or not 0 <= amount < Decimal("10000000000000000"):
            _invalid()
        rounded = amount.quantize(Decimal("0.01"))
        if amount != rounded:
            _invalid()
        return rounded
    except (InvalidOperation, ValueError):
        _invalid()


def _currency(control, mapping, *, allowed=("CNY",)):
    ext = control.get("ext")
    if isinstance(ext, str):
        try:
            ext = json.loads(ext, object_pairs_hook=_unique)
        except (ValueError, RecursionError):
            raise FinanceApprovalSourceError("finance_approval_currency_unconfirmed") from None
    if ext is not None and not isinstance(ext, dict):
        raise FinanceApprovalSourceError("finance_approval_currency_unconfirmed")
    values = [control.get("currency"), ext.get("currency") if ext else None]
    supplied = [value for value in values if value is not None]
    if any(not isinstance(value, str) or not value for value in supplied):
        raise FinanceApprovalSourceError("finance_approval_currency_unconfirmed")
    if len(set(supplied)) > 1:
        raise FinanceApprovalSourceError("finance_approval_currency_unconfirmed")
    currency = supplied[0] if supplied else mapping.get("constant_currency")
    if currency not in allowed:
        raise FinanceApprovalSourceError("finance_approval_currency_unconfirmed")
    return currency


def _text(control, *, required=False):
    if not isinstance(control, dict) or not isinstance(control.get("value"), str):
        _invalid()
    value = control["value"].strip()
    if required and not value:
        _invalid()
    return value


def _json_value(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, list):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        if value.get("type") == "attachmentV2":
            return {
                "id": value.get("id"),
                "type": "attachmentV2",
                "value": [attachment_reference(item) for item in value.get("value", [])]
                if isinstance(value.get("value"), list)
                else [],
            }
        return {key: _json_value(item) for key, item in value.items()}
    return value


def _attachment_controls(value):
    if isinstance(value, dict):
        if value.get("type") == "attachmentV2":
            yield value
        else:
            for child in value.values():
                yield from _attachment_controls(child)
    elif isinstance(value, list):
        for child in value:
            yield from _attachment_controls(child)


def _attachments(rows, controls, ids, rules):
    for widget_id in ids:
        required = attachment_required(widget_id, controls, rules)
        if widget_id not in controls:
            if required:
                _invalid()
            continue
        if controls[widget_id].get("type") != "attachmentV2":
            _invalid()
        if widget_id in rules and required and not controls[widget_id].get("value"):
            _invalid()
    attachments = []
    try:
        for control in _attachment_controls(rows):
            if not isinstance(control.get("id"), str) or not re.fullmatch(
                r"[A-Za-z0-9_-]{1,128}", control["id"]
            ):
                _invalid()
            if not isinstance(control.get("value"), list):
                _invalid()
            for reference in control["value"]:
                safe_reference = attachment_reference(reference)
                attachments.append(
                    {
                        "name": "",
                        "source_reference": safe_reference,
                        "source_field_id": control.get("id", ""),
                        "status": "CONTROLLED"
                        if safe_reference.startswith("urlsha256-")
                        else "UNAVAILABLE",
                        "reason": "下载时重新读取飞书并核对权限"
                        if safe_reference.startswith("urlsha256-")
                        else "尚未核验飞书附件读取权限，仅保留附件引用",
                    }
                )
    except RecursionError:
        _invalid()
    return attachments


def _project_payment(controls, mapping):
    detail_id, date_id = (
        mapping.get("payment_details_widget_id"),
        mapping.get("payment_date_widget_id"),
    )
    if not all(isinstance(value, str) and value for value in (detail_id, date_id)):
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    fields = mapping.get("detail_fields")
    if not isinstance(fields, dict) or set(fields) != {
        "project_name",
        "project_code",
        "reason",
        "amount",
    }:
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    if (
        not all(isinstance(value, str) and value for value in fields.values())
        or len(set(fields.values())) != 4
    ):
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    detail, date = controls.get(detail_id), controls.get(date_id)
    if (
        not isinstance(detail, dict)
        or detail.get("type") != "fieldList"
        or not isinstance(date, dict)
        or date.get("type") != "date"
    ):
        _invalid()
    payment_date = _text(date, required=True)
    rows = detail.get("value")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 1000:
        _invalid()
    result, total = [], Decimal("0.00")
    for index, row in enumerate(rows, 1):
        if not isinstance(row, list) or not all(isinstance(cell, dict) for cell in row):
            _invalid()
        ids = [cell.get("id") for cell in row]
        if any(not isinstance(key, str) or not key for key in ids) or len(set(ids)) != len(ids):
            _invalid()
        cells = dict(zip(ids, row, strict=True))
        money = cells.get(fields["amount"])
        if not isinstance(money, dict) or money.get("type") != "amount":
            _invalid()
        _currency(money, mapping)
        amount = None if money.get("value") is None else _money(money.get("value"))
        total = total + amount if total is not None and amount is not None else None
        result.append(
            {
                "source_line_no": index,
                "project_name": _text(cells.get(fields["project_name"]), required=True),
                "project_code": _text(cells.get(fields["project_code"]), required=True),
                "reason": _text(cells.get(fields["reason"]), required=True),
                "amount": str(amount) if amount is not None else None,
            }
        )
    projects = {(line["project_code"], line["project_name"]) for line in result}
    code, name = next(iter(projects)) if len(projects) == 1 else ("", "")
    return (
        (_money(total) if total is not None else None),
        {"payment_date": payment_date, "payment_details": result},
        code,
        name,
    )


@sensitive_variables()
def normalize_finance_approval_source(source, mapping):
    """Normalize only configured widget IDs; no name guessing, FX or money posting.

    Mapping values are reviewed deployment configuration, never an HTTP payload.
    Unknown source structures fail closed and leave the previous successful record intact.
    """
    if not isinstance(mapping, Mapping) or mapping.get("approval_code") != source.approval_code:
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    amount_id = mapping.get("amount_widget_id")
    project_details = source.approval_type == "PROJECT_PAYMENT" and bool(
        mapping.get("payment_details_widget_id")
    )
    if not project_details and (not isinstance(amount_id, str) or not amount_id):
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    try:
        rows = json.loads(
            source.form_json,
            parse_float=Decimal,
            parse_constant=_constant,
            object_pairs_hook=_unique,
        )
    except (ValueError, UnicodeError, RecursionError):
        _invalid()
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        _invalid()
    ids = [row.get("id") for row in rows]
    if any(not isinstance(key, str) or not key for key in ids) or len(ids) != len(set(ids)):
        _invalid()
    controls = dict(zip(ids, rows, strict=True))
    if source.approval_type == "PROJECT_PAYMENT" and source.status not in {
        "PENDING",
        "APPROVED",
        "REJECTED",
        "CANCELED",
        "DELETED",
    }:
        return {
            "source_applicant_open_id": source.applicant_open_id,
            "conclusion": "UNKNOWN",
            "approved_amount": None,
            "currency": mapping.get("constant_currency", "CNY"),
            "application": {
                "source_status": source.status,
                "reverted": source.reverted,
                "serial_number": source.serial_number,
                "source_start_time": source.start_time,
                "source_end_time": source.end_time,
            },
            "attachments": [],
            "source_completeness": {"attachments": False},
            "project_code": "",
            "project_name": "",
        }
    extra, detail_project_code, detail_project_name = {}, "", ""
    if project_details:
        amount, extra, detail_project_code, detail_project_name = _project_payment(
            controls, mapping
        )
        currency = "CNY"
        if amount_id:
            money = controls.get(amount_id)
            if not isinstance(money, dict) or money.get("type") not in {"amount", "formula"}:
                _invalid()
            currency = _currency(money, mapping)
            amount = None if money.get("value") is None else _money(money.get("value"))
    else:
        money = controls.get(amount_id)
        if not isinstance(money, dict) or money.get("type") not in {"amount", "formula"}:
            _invalid()
        currency = _currency(
            money,
            mapping,
            allowed=("CNY", "USD", "SGD", "HKD", "MYR")
            if source.approval_type == "CORPORATE_PAYMENT"
            else ("CNY",),
        )
        amount = (
            None
            if source.approval_type == "PROJECT_PAYMENT" and money.get("value") is None
            else _money(money.get("value"))
        )
    reason_id = mapping.get("reason_widget_id")
    reason = _text(controls.get(reason_id), required=True) if reason_id else ""
    attachment_ids = mapping.get("attachment_widget_ids", [])
    if not isinstance(attachment_ids, list) or not all(
        isinstance(key, str) for key in attachment_ids
    ):
        _invalid()
    presence_rules = mapping.get("attachment_presence_rules", {})
    if not valid_presence_rules(attachment_ids, presence_rules):
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    attachments_complete = True
    try:
        attachments = _attachments(rows, controls, attachment_ids, presence_rules)
    except FinanceApprovalSourceError:
        if source.approval_type != "PROJECT_PAYMENT":
            raise
        attachments, attachments_complete = [], False
    labels = mapping.get("field_labels", {})
    if not isinstance(labels, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in labels.items()
    ):
        _invalid()
    if any(row.get("name") is not None and not isinstance(row["name"], str) for row in rows):
        _invalid()
    fields = [
        {
            "id": row["id"],
            "name": row.get("name") or labels.get(row["id"]) or row["id"],
            "type": row.get("type"),
            "value": _json_value(row.get("value")),
        }
        for row in rows
        if row.get("type") != "attachmentV2"
    ]
    project_code_id, project_name_id = (
        mapping.get("project_code_widget_id"),
        mapping.get("project_name_widget_id"),
    )
    return {
        "source_applicant_open_id": source.applicant_open_id,
        "conclusion": "REVERTED"
        if source.reverted
        else (
            "UNKNOWN"
            if source.approval_type == "PROJECT_PAYMENT"
            and source.status not in {"PENDING", "APPROVED", "REJECTED", "CANCELED", "DELETED"}
            else source.status
        ),
        **(
            {
                "source_completeness": {
                    "attachments": attachments_complete,
                    "amount": amount is not None,
                    "application": amount is not None,
                }
            }
            if source.approval_type == "PROJECT_PAYMENT"
            else {}
        ),
        "approved_amount": amount if source.status == "APPROVED" and not source.reverted else None,
        "currency": currency,
        "application": {
            **extra,
            "fields": fields,
            "reason": reason,
            "requested_amount": str(amount) if amount is not None else None,
            "source_status": source.status,
            "reverted": source.reverted,
            "serial_number": source.serial_number,
            **(
                {"source_start_time": source.start_time, "source_end_time": source.end_time}
                if source.approval_type == "PROJECT_PAYMENT"
                else {}
            ),
        },
        "attachments": attachments,
        "project_code": _text(controls.get(project_code_id))
        if project_code_id
        else detail_project_code,
        "project_name": _text(controls.get(project_name_id))
        if project_name_id
        else detail_project_name,
    }


@sensitive_variables()
def read_finance_approval_snapshot(*, approval_type, instance_code):
    mappings = settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS
    mapping = mappings.get(approval_type) if isinstance(mappings, dict) else None
    if not isinstance(mapping, dict) or not mapping:
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    definitions = settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
    if mapping.get("approval_code") != definitions.get(approval_type):
        raise FinanceApprovalSourceError("finance_approval_fields_unconfirmed")
    source = read_finance_approval_source(
        definitions=definitions, approval_type=approval_type, instance_code=instance_code
    )
    snapshot = normalize_finance_approval_source(source, mapping)
    # Compare the official completion time without adding fields to the public application.
    snapshot["source_end_time"] = source.end_time
    return snapshot
