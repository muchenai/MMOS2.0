"""Prove original contents using reviewed control IDs and finite value shapes."""

import json
from decimal import Decimal

from django.conf import settings

from ..dto.finance_approval_source import FinanceApprovalSourceError
from .finance_approval_configuration import _fields_valid
from .finance_approval_source import _constant, _money, _unique, normalize_finance_approval_source

_CONTROL_KEYS = frozenset({"id", "name", "type", "value", "currency", "ext"})


def _mapping(record):
    mappings = settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS
    mapping = mappings.get(record.approval_type) if isinstance(mappings, dict) else None
    return (
        mapping
        if _fields_valid(record.approval_type, record.source_approval_code, mapping)
        else None
    )


def _cell(control, kind):
    if not isinstance(control, dict) or set(control) - _CONTROL_KEYS:
        return False
    if not isinstance(control.get("type"), str) or (
        control.get("name") is not None and not isinstance(control["name"], str)
    ):
        return False
    if control.get("currency") is not None and not isinstance(control["currency"], str):
        return False
    ext = control.get("ext")
    if isinstance(ext, str):
        try:
            ext = json.loads(ext, object_pairs_hook=_unique)
        except (ValueError, RecursionError):
            return False
    if ext is not None and (
        not isinstance(ext, dict)
        or set(ext) - {"currency"}
        or not all(isinstance(value, str) for value in ext.values())
    ):
        return False
    value = control.get("value")
    if kind == "amount":
        if control["type"] not in {"amount", "formula"}:
            return False
        try:
            _money(value)
        except FinanceApprovalSourceError:
            return False
        return True
    if kind == "attachment":
        return (
            control["type"] == "attachmentV2"
            and isinstance(value, list)
            and all(isinstance(item, str) for item in value)
        )
    return isinstance(value, str) and (kind != "date" or control["type"] == "date")


def _controls_known(rows, mapping, *, include_attachments):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return False
    roles = {}
    for key, kind in (
        ("amount_widget_id", "amount"),
        ("reason_widget_id", "text"),
        ("project_name_widget_id", "text"),
        ("project_code_widget_id", "text"),
        ("payment_date_widget_id", "date"),
        ("payment_details_widget_id", "details"),
    ):
        if mapping.get(key):
            if mapping[key] in roles:
                return False
            roles[mapping[key]] = kind
    required = set(roles)
    for field_id in mapping.get("attachment_widget_ids", []):
        if field_id in roles:
            return False
        if include_attachments:
            roles[field_id] = "attachment"
    ids = [row.get("id") for row in rows]
    if any(not isinstance(key, str) for key in ids) or len(set(ids)) != len(ids):
        return False
    if not required <= set(ids) or set(ids) - set(roles):
        return False
    for row in rows:
        kind = roles[row["id"]]
        if kind != "details":
            if not _cell(row, kind):
                return False
            continue
        if set(row) - {"id", "name", "type", "value"} or row.get("type") != "fieldList":
            return False
        if row.get("name") is not None and not isinstance(row["name"], str):
            return False
        lines = row.get("value")
        if not isinstance(lines, list) or not 1 <= len(lines) <= 1000:
            return False
        detail_roles = {
            value: "amount" if key == "amount" else "text"
            for key, value in mapping["detail_fields"].items()
        }
        for line in lines:
            if not isinstance(line, list) or not all(isinstance(cell, dict) for cell in line):
                return False
            cell_ids = [cell.get("id") for cell in line]
            if any(not isinstance(key, str) for key in cell_ids) or len(set(cell_ids)) != len(
                cell_ids
            ):
                return False
            if set(cell_ids) != set(detail_roles) or not all(
                _cell(cell, detail_roles[cell["id"]]) for cell in line
            ):
                return False
    return True


def stored_content_known(record):
    mapping = _mapping(record)
    return bool(
        mapping
        and isinstance(record.application, dict)
        and _controls_known(record.application.get("fields"), mapping, include_attachments=False)
        and isinstance(record.attachments, list)
        and all(
            isinstance(item, dict)
            and item.get("source_field_id") in mapping.get("attachment_widget_ids", [])
            for item in record.attachments
        )
    )


def fetched_content_known(record, source):
    mapping = _mapping(record)
    if not mapping or any(
        getattr(source, source_key, None) != getattr(record, record_key)
        for source_key, record_key in (
            ("app_id", "app_id"),
            ("approval_type", "approval_type"),
            ("approval_code", "source_approval_code"),
            ("instance_code", "source_instance_code"),
        )
    ):
        return False
    try:
        rows = json.loads(
            source.form_json,
            parse_float=Decimal,
            parse_constant=_constant,
            object_pairs_hook=_unique,
        )
        normalize_finance_approval_source(source, mapping)
        return _controls_known(rows, mapping, include_attachments=True)
    except (ValueError, TypeError, RecursionError):
        return False
