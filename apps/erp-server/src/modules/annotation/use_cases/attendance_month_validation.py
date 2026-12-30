"""Validate source evidence without mutating effective attendance."""

import hashlib
import json
from collections import defaultdict
from decimal import Decimal

from modules.hr.models import Person
from modules.integration.services import is_project_table_formula

from ..attendance_month_access import authorized_targets, target_filter
from ..attendance_month_queries import target_roster
from ..attendance_values import EDITABLE, NUMBERS, number_value, text_value
from ..models import AttendanceMonthEffective, AttendanceMonthRow
from .output_source_validation import FORMULA_ERRORS


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def target_key(row):
    return ("PROJECT", row.project_id) if row.project_id else ("DEPARTMENT", row.department_id)


def effective_key(row):
    return (*target_key(row), row.person_id)


def target_name(target):
    return target.project_name if hasattr(target, "project_name") else target.organization_name


def normalized_values(raw, *, department=False, online=False):
    values, errors = {}, []
    for field in EDITABLE:
        # 飞书十列模板没有工资天数，原始行须保留缺列与显式空值的区别。
        if online and field == "wage_days" and field not in raw:
            continue
        value = raw.get(field)
        if field in NUMBERS:
            try:
                value = number_value(value)
                if field in {"wage_days", "attendance_days"}:
                    if value is None:
                        errors.append("required:" + field)
                    elif Decimal(value) < 0:
                        errors.append("invalid_number:" + field)
            except ValueError:
                errors.append("invalid_number:" + field)
                value = None
        else:
            text = text_value(value)
            if value is not None and text is None:
                errors.append("invalid_text:" + field)
            value = text
            if value is not None and len(value) > 4000:
                errors.append("invalid_text:" + field)
        values[field] = value
    if values["employee_type"] not in {"线上", "线下"}:
        errors.append("invalid_employee_type")
    if values["extra_amount"] is not None and not values["remarks"]:
        errors.append("amount_requires_remarks")
    if department and not values["remarks"]:
        errors.append("department_work_remarks_required")
    return values, errors


def _project_people(source_rows, codes):
    # Only look up employee numbers for projects in the submitter's authorized scope.
    numbers = {
        text_value(raw.get("employee_no"))
        for _, raw in source_rows
        if (target := codes.get(text_value(raw.get("project_code"))))
        and target[1].project_name == text_value(raw.get("project_name"))
    }
    return {
        person["employee_no"]: person
        for person in Person.objects.filter(employee_no__in=numbers - {None, ""}).values(
            "person_id", "employee_no", "name"
        )
    }


def prepare_rows(change, source_rows):
    """Source tuples are (stable source ordinal, raw canonical field dictionary)."""
    _, _, targets = authorized_targets(
        change.actor, change.month.owner_pm_id, change.month.month, submit=True
    )
    codes = {obj.project_code: (key, obj) for key, obj in targets.items() if key[0] == "PROJECT"}
    departments = {}
    for key, obj in targets.items():
        if key[0] == "DEPARTMENT":
            departments.setdefault(obj.organization_name, []).append((key, obj))
    online = change.kind == "ONLINE"
    people = _project_people(source_rows, codes) if online else {}
    roster_cache, candidates = {}, []
    by_employee = defaultdict(list)
    for ordinal, raw in source_rows:
        code, name = text_value(raw.get("project_code")), text_value(raw.get("project_name"))
        selected = codes.get(code) if code else None
        formula_errors = [
            field
            for field, value in raw.items()
            if online
            and isinstance(value, str)
            and (value.strip() in FORMULA_ERRORS or is_project_table_formula(value))
        ]
        errors = [f"formula_error:{field}" for field in formula_errors]
        if code:
            if "project_code" in formula_errors:
                selected = None
            elif not selected:
                errors.append("project_unavailable")
            elif selected[1].project_name != name and "project_name" not in formula_errors:
                errors.append("project_name_mismatch")
        else:
            matches = departments.get(name, [])
            if len(matches) == 1:
                selected = matches[0]
            else:
                errors.append("department_ambiguous" if matches else "department_unavailable")
        if raw.get("project_code") not in (None, "") and code is None:
            selected = None
            errors = ["invalid_project_code"]
        number = text_value(raw.get("employee_no"))
        if not number:
            errors.append("required:employee_no")
        if not text_value(raw.get("name")):
            errors.append("required:name")
        if not text_value(raw.get("project_manager")):
            errors.append("required:project_manager")
        person, roles = None, []
        if selected and code and change.kind == "ROW_EDIT":
            # Editing an effective record keeps the locked person's identity and role.
            person = raw
            roles = [raw["role"]]
        elif (
            selected
            and number
            and "employee_no" not in formula_errors
            and not (online and code and target_name(selected[1]) != name)
        ):
            key, target = selected
            roster_key = key if key[0] == "PROJECT" else ("DEPARTMENT", target.company_id)
            if roster_key not in roster_cache:
                indexed = defaultdict(list)
                for person_record in target_roster(
                    key[0],
                    target,
                    change.month.month,
                    change.business_submitted_at or change.submitted_at,
                ):
                    if person_record.get("employee_no"):
                        indexed[person_record["employee_no"]].append(person_record)
                roster_cache[roster_key] = indexed
            found = roster_cache[roster_key].get(number, [])
            if code and online:
                # The roster can supply a role, but does not determine who can be imported.
                person = people.get(number)
                if person is None:
                    errors.append("unknown_employee_no")
                elif len(found) == 1 and found[0]["person_id"] == person["person_id"]:
                    roles = found[0]["roles"]
            elif len(found) != 1 or not found[0].get("person_id"):
                errors.append("unidentified_person")
            else:
                person = found[0]
                roles = person.get("roles", [])
                if not person.get("eligible", True):
                    errors.append(person.get("reason") or "person_ineligible")
        values, field_errors = normalized_values(raw, department=not code, online=online)
        for error in field_errors:
            field = "employee_type" if error == "invalid_employee_type" else error.partition(":")[2]
            if field not in formula_errors:
                errors.append(error)
        key = selected[0] if selected else ("PROJECT" if code else "DEPARTMENT", None)
        candidates.append(
            AttendanceMonthRow(
                change=change,
                ordinal=ordinal,
                source_record_key=str(ordinal),
                raw_values=raw,
                project_id=key[1] if key[0] == "PROJECT" else None,
                department_id=key[1] if key[0] == "DEPARTMENT" else None,
                person_id=person["person_id"] if person else None,
                employee_no=(number or "")[:64],
                name=(person["name"] if person else text_value(raw.get("name")) or "")[:128],
                role=roles[0] if len(roles) == 1 else "",
                values=values,
                errors=list(dict.fromkeys(errors)),
                scope_snapshot={
                    "target_kind": key[0],
                    "target_name": target_name(selected[1]) if selected else "",
                    "owner_pm_id": change.month.owner_pm_id,
                },
            )
        )
        employee_key = raw["person_id"] if change.kind == "ROSTER" else number
        if selected and employee_key and "employee_no" not in formula_errors:
            by_employee[(*key, employee_key)].append(candidates[-1])
    for group in by_employee.values():
        if len(group) > 1:
            for row in group:
                row.errors.append("duplicate_employee")
    current = {
        effective_key(e): e
        for e in AttendanceMonthEffective.objects.filter(month=change.month)
        .filter(target_filter(targets))
        .select_related("row")
    }
    observed = {effective_key(row) for row in candidates}
    for row in candidates:
        prior = current.get(effective_key(row))
        if (
            prior
            and not prior.is_removed
            and "wage_days" not in row.values
            and "wage_days" in prior.values
        ):
            row.values["wage_days"] = prior.values["wage_days"]
        row.expected_effective_id = prior.pk if prior else None
        row.expected_effective_version = prior.version if prior else None
    missing = [e for key, e in current.items() if key not in observed and not e.is_removed]
    fingerprint = {
        "rows": [
            {
                "ordinal": r.ordinal,
                "target": effective_key(r),
                "values": r.values,
                "errors": r.errors,
                "scope": r.scope_snapshot,
                "expected": [r.expected_effective_id, r.expected_effective_version],
            }
            for r in candidates
        ],
        "missing": sorted((e.pk, e.version) for e in missing),
    }
    return candidates, missing, digest(fingerprint)
