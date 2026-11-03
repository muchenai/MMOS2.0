"""Reviewed attachment presence policy, not a general workflow expression engine."""

import re

from ..dto.finance_approval_source import FinanceApprovalSourceError


def valid_presence_rules(ids, rules):
    if not isinstance(rules, dict) or not isinstance(ids, list):
        return False
    for widget_id, rule in rules.items():
        if widget_id not in ids or not isinstance(rule, dict):
            return False
        if rule == {"required": False} and type(rule["required"]) is bool:
            continue
        if set(rule) != {"selector_widget_id", "required_values", "allowed_values"}:
            return False
        selector = rule["selector_widget_id"]
        allowed, required = rule["allowed_values"], rule["required_values"]
        if not isinstance(selector, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", selector):
            return False
        if not all(
            isinstance(values, list) and values and all(isinstance(v, str) and v for v in values)
            for values in (allowed, required)
        ):
            return False
        if (
            len(set(allowed)) != len(allowed)
            or len(set(required)) != len(required)
            or not set(required) <= set(allowed)
        ):
            return False
    return True


def attachment_required(widget_id, controls, rules):
    rule = rules.get(widget_id)
    if rule is None:
        return True  # Existing mappings retain strict presence validation.
    if rule == {"required": False}:
        return False
    selector = controls.get(rule["selector_widget_id"])
    if not isinstance(selector, dict) or selector.get("type") != "radioV2":
        raise FinanceApprovalSourceError("finance_approval_fields_invalid")
    value = selector.get("value")
    if not isinstance(value, str) or value not in rule["allowed_values"]:
        raise FinanceApprovalSourceError("finance_approval_fields_invalid")
    return value in rule["required_values"]
