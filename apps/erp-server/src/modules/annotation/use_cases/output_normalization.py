"""Canonical source normalization. No aliases, fuzzy identity matching or row-number keys."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from openpyxl.utils.datetime import from_excel

from modules.hr.models import Person
from modules.integration import services as integration

from ..models import Project
from ..project_names import NAME_WHITESPACE
from .output_effective_quantity import is_blank_quantity
from .output_person_types import (
    build_person_type_snapshot,
    classify_output_person,
    external_category,
)
from .output_source_validation import OUTPUT_WORK_TYPES
from .output_trial_scope import is_trial_project, is_trial_work

NUMBERS = {
    "出勤工时": "attendance_hours",
    "项目结算工时": "settlement_hours",
    "目标产量": "target_quantity",
    "产出量": "output_quantity",
    "有效产出量": "effective_quantity",
    "被抽检量": "inspected_quantity",
    "返修量": "rework_quantity",
    "准确率": "accuracy",
    "试标成本": "trial_cost",
}


class RowError(ValueError):
    pass


def project_name_value(value):
    """Use a single displayed selection, never an option ID or a fuzzy label."""
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], str):
        value = value[0]
    if isinstance(value, (list, tuple)) and all(
        isinstance(part, Mapping)
        and part.get("type", "text") == "text"
        and isinstance(part.get("text"), str)
        for part in value
    ):
        value = "".join(part["text"] for part in value)
    if value is None or isinstance(value, str) and not value.strip(NAME_WHITESPACE):
        raise RowError("missing_project_name")
    if not isinstance(value, str):
        raise RowError("invalid_project_name")
    return value.strip(NAME_WHITESPACE)


def project_name_identity(value):
    return value.strip(NAME_WHITESPACE).lower()


def project_row_matches(project, row):
    return project_name_identity(project_name_value(row.values.get("项目名称"))) == (
        project_name_identity(project.project_name)
    )


def json_value(value):
    if isinstance(value, Mapping):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [json_value(v) for v in value]
    if isinstance(value, (Decimal, date, datetime)):
        return str(value)
    return value


def text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    # Base text cells use text segments. Never use person/user/list labels as identity.
    if isinstance(value, (list, tuple)) and all(
        isinstance(v, Mapping) and isinstance(v.get("text"), str) for v in value
    ):
        return "".join(v["text"] for v in value).strip()
    if isinstance(value, (int, Decimal)) and not isinstance(value, bool):
        return str(value)
    raise RowError("invalid_text")


def work_type_text(value):
    if isinstance(value, (list, tuple)) and len(value) == 1 and isinstance(value[0], str):
        value = value[0]
    return text(value)


def trial_row_matches(project, row):
    return not is_trial_project(project) or is_trial_work(
        work_type_text(row.values.get("工作类型"))
    )


def has_project_rows(project, snapshot):
    for row in snapshot.rows:
        try:
            if project_row_matches(project, row):
                return True
        except RowError:
            continue
    return False


def digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def work_date(value, *, source_kind):
    if isinstance(value, datetime):
        return value.astimezone(ZoneInfo("Asia/Shanghai")).date() if value.tzinfo else value.date()
    if isinstance(value, date):
        return value
    if source_kind in {"SHEETS", "FILE"} and (
        isinstance(value, (int, float, Decimal))
        and not isinstance(value, bool)
        or isinstance(value, str)
        and re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value.strip())
    ):
        # Sheets/Excel use serial days; Base dates use Unix milliseconds.
        try:
            serial = float(value)
            if serial < 1:
                raise ValueError
            parsed = from_excel(serial)
            if not isinstance(parsed, datetime):
                raise ValueError
            return parsed.date()
        except (ValueError, OverflowError, TypeError):
            raise RowError("invalid_date") from None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            return datetime.fromtimestamp(value / 1000, ZoneInfo("Asia/Shanghai")).date()
        except (ValueError, OverflowError, OSError):
            raise RowError("invalid_date") from None
    try:
        rendered = text(value)
        match = re.fullmatch(r"(\d{4})([/\.])(\d{1,2})\2(\d{1,2})", rendered)
        if match:
            return date(int(match[1]), int(match[3]), int(match[4]))
        if re.match(r"\d{4}-\d{2}-\d{2}[ T]", rendered):
            parsed = datetime.fromisoformat(rendered)
            return (
                parsed.astimezone(ZoneInfo("Asia/Shanghai")).date()
                if parsed.tzinfo
                else parsed.date()
            )
        return date.fromisoformat(rendered)
    except (ValueError, TypeError):
        raise RowError("invalid_date") from None


def is_non_data_output_note(values, *, source_kind="SHEETS"):
    """Recognize an isolated text heading, never a malformed business record.

    Sheets often place task-section titles under the date column. No other
    populated cell may be discarded, including unknown columns or numeric zero.
    This is exclusion evidence only, not proof for deleting historical facts.
    """
    if source_kind not in {"SHEETS", "FILE"} or not isinstance(values, Mapping):
        return False
    populated = {
        key: value
        for key, value in values.items()
        if value is not None and not (isinstance(value, str) and not value.strip())
    }
    if set(populated) != {"日期"}:
        return False
    value = populated["日期"]
    if not isinstance(value, str):
        return False
    value = value.strip()
    if value.startswith(("=", "#", "+", "-", "@")) or not any(c.isalpha() for c in value):
        return False
    try:
        work_date(value, source_kind=source_kind)
    except RowError:
        return True
    return False


def normalize_identity(project, row, *, source_kind, old=None, registry=None, strict_type=True):
    if not project_row_matches(project, row):
        raise RowError("project_name_mismatch")
    raw = {k: json_value(v) for k, v in row.values.items() if k in integration.OUTPUT_COLUMNS}
    person_type = text(raw.get("人员类型"))
    category = text(raw.get("外部人员类型"))
    kind = "SUMMARY" if person_type == "项目汇总" else row.record_kind
    if kind not in {"DETAIL", "SUMMARY"}:
        raise RowError("unknown_hierarchy")
    day = work_date(raw.get("日期"), source_kind=source_kind)
    if kind == "DETAIL":
        name = text(raw.get("姓名"))
        if not name:
            raise RowError("missing_person_name")
        work = work_type_text(raw.get("工作类型"))
        if not work:
            raise RowError("missing_work_type")
        if work not in OUTPUT_WORK_TYPES:
            raise RowError("invalid_work_type")
        attendance = raw.get("出勤工时")
        if attendance is None or isinstance(attendance, str) and not attendance.strip():
            raise RowError("missing_attendance_hours")
        attendance_value = numeric_value(attendance)
        if attendance_value is None:
            raise RowError("invalid_number")
        if attendance_value <= 0:
            raise RowError("non_positive_attendance_hours")
    if kind == "DETAIL" and not text(raw.get("工号")) and not person_type and not category:
        raise RowError("unidentified_person")
    merged = {**(old.raw_fields if old else {}), **raw}
    canonical = {k: v for k, v in merged.items() if k in integration.OUTPUT_COLUMNS}
    day = work_date(canonical.get("日期"), source_kind=source_kind)
    identifier = text(canonical.get("项目标识"))
    if identifier and identifier not in {str(project.pk), project.project_code}:
        raise RowError("project_mismatch")
    employee = text(canonical.get("工号"))
    try:
        name = text(canonical.get("姓名"))
    except RowError:
        if not employee:
            raise
        name = ""
    # Retained raw values are provenance, not current type assertions when a
    # column is absent. Only present source values may override the master.
    person = None
    if kind == "SUMMARY":
        key = ""
    else:
        person = Person.objects.filter(employee_no=employee).first() if employee else None
        internal_candidate = bool(employee and name and not category)
        classification = classify_output_person(
            SimpleNamespace(
                person_type=person_type,
                person_id=person.pk if person else None,
                employee_no=employee,
                person_name=name,
                normalized_fields={"外部人员类型": category},
            ),
            person.person_type if person else None,
            registry=registry,
            strict=strict_type,
        )
        if (
            strict_type
            and (person_type or category)
            and classification.reason == "TYPE_UNRESOLVED"
            and not (internal_candidate and person is None)
        ):
            raise RowError("person_type_unknown")
        if classification.reason in {"IDENTITY_CONFLICT", "SOURCE_TYPE_CONFLICT"}:
            raise RowError("identity_type_conflict")
        if person is not None:
            key = digest(["employee", employee])
        elif classification.kind == "external" and (name or employee):
            # New identities always prefer the source identifier. Existing generic
            # keys are retained only through the exact historical compatibility map.
            key = digest(
                [
                    "external",
                    project.pk,
                    external_category(person_type, category),
                    "id" if employee else "name",
                    employee or name,
                ]
            )
        else:
            raise RowError("person_not_found" if employee else "unidentified_person")
    work = work_type_text(canonical.get("工作类型"))
    subproject = text(canonical.get("子项目标识"))
    if subproject:
        children = list(
            Project.objects.filter(parent_id=project.pk)
            .filter(models_query(subproject))
            .values_list("pk", flat=True)[:2]
        )
        if not children:
            raise RowError("subproject_mismatch")
        if len(children) != 1:
            raise RowError("ambiguous_subproject")
        subproject = str(children[0])
    business_key = digest([project.pk, subproject, key, work, day.isoformat(), kind])
    parent_key = row.parent_record_key
    if not parent_key:
        raw_parent = canonical.get("人员产出记录标识")
        if raw_parent is None:
            raw_parent = merged.get("人员产出记录标识")
        if raw_parent not in (None, ""):
            try:
                parent_key = text(raw_parent)
            except RowError:
                parent_key = ""
    fields = dict(
        business_key=business_key,
        person=person,
        person_key=key,
        employee_no=employee,
        person_name=name or (person.name if person else ""),
        person_type=person_type,
        work_date=day,
        work_type=work,
        subproject_identifier=subproject,
        parent_record_key=parent_key,
        record_kind=kind,
        raw_fields=merged,
    )
    return fields, canonical


def numeric_value(value, *, column=None):
    """Keep optional blanks and the existing decimal bounds consistent."""
    if is_blank_quantity(column, value):
        return Decimal(0)
    if value is None or value == "":
        return None
    try:
        number = Decimal(str(value))
        if (
            not number.is_finite()
            or abs(number) >= Decimal("1e18")
            or number.as_tuple().exponent < -6
        ):
            raise InvalidOperation
        return number
    except (InvalidOperation, ValueError):
        raise RowError("invalid_number") from None


def normalize(project, row, *, source_kind, old=None, identity=None, registry=None):
    fields, canonical = (
        identity
        if identity is not None
        else normalize_identity(project, row, source_kind=source_kind, old=old, registry=registry)
    )
    fields = dict(fields)
    fields["confirmation_status"] = text(canonical.get("确认状态"))
    for field, maximum in (
        ("employee_no", 64),
        ("person_name", 128),
        ("person_type", 128),
        ("work_type", 128),
        ("subproject_identifier", 128),
        ("parent_record_key", 128),
        ("confirmation_status", 32),
    ):
        if len(fields[field]) > maximum:
            raise RowError("text_too_long")
    normalized = {}
    for column, value in canonical.items():
        if column == "项目名称":
            normalized[column] = project_name_value(value)
        elif column == "工作类型":
            normalized[column] = fields["work_type"]
        elif column == "日期":
            normalized[column] = fields["work_date"].isoformat()
        elif column == "子项目标识":
            normalized[column] = fields["subproject_identifier"]
        elif column in NUMBERS or column == "质检通过量":
            # Base retains old raw fields when a column disappears. Only a current blank is zero.
            if column not in row.values and is_blank_quantity(column, value):
                number = None
            else:
                number = numeric_value(value, column=column)
            if column in NUMBERS:
                fields[NUMBERS[column]] = number
            normalized[column] = format(number.normalize(), "f") if number is not None else None
        elif column in {"是否审核", "优秀绩效"} and isinstance(value, bool):
            normalized[column] = value
        else:
            normalized[column] = text(value)
    fields["normalized_fields"] = normalized
    return fields


def models_query(identifier):
    from django.db.models import Q

    return (
        Q(project_code=identifier) | Q(pk=int(identifier))
        if identifier.isdecimal()
        else Q(project_code=identifier)
    )


def legacy_external_keys(existing):
    """Index only exact unbound generic identities from this project's current source."""
    keys = defaultdict(lambda: defaultdict(set))
    for fact in existing.values():
        if (
            fact.person_id is not None
            or fact.record_kind != "DETAIL"
            or fact.person_type not in {"外部", "EXTERNAL"}
        ):
            continue
        # Missing source columns suppress live classification, not retained identity
        # evidence. The same category must still resolve when that column returns.
        retained_category = getattr(fact, "normalized_fields", {}).get(
            "外部人员类型", getattr(fact, "raw_fields", {}).get("外部人员类型")
        )
        category = external_category(fact.person_type, retained_category)
        keys[fact.employee_no, fact.person_name][category].add(fact.person_key)
    return keys


def preserve_legacy_external_key(project, fields, canonical, keys):
    if fields["person"] is not None or fields["record_kind"] != "DETAIL":
        return
    category = external_category(fields["person_type"], text(canonical.get("外部人员类型")))
    prior_categories = keys.get((fields["employee_no"], fields["person_name"]), {})
    if fields["person_type"] in {"外部", "EXTERNAL"} and "外部人员类型" not in canonical:
        # Only a missing column may reuse one uniquely established category's key.
        # Do not restore its value into this snapshot or guess across categories.
        if len(prior_categories) > 1:
            raise RowError("identity_type_conflict")
        matches = next(iter(prior_categories.values()), set())
    else:
        matches = prior_categories.get(category, set())
    if len(matches) > 1:
        raise RowError("identity_type_conflict")
    if matches:
        fields["person_key"] = next(iter(matches))
        fields["business_key"] = digest(
            [
                project.pk,
                fields["subproject_identifier"],
                fields["person_key"],
                fields["work_type"],
                fields["work_date"].isoformat(),
                fields["record_kind"],
            ]
        )


def prepare(project, snapshot, kind, existing, *, registry=None):
    groups, errors = defaultdict(list), []
    external_keys = None
    # A conflicting stable source ID is unsafe even if one copy has bad identity.
    keys = Counter()
    if kind == "BASE":
        for row in snapshot.rows:
            try:
                if not project_row_matches(project, row):
                    continue
            except RowError:
                pass
            keys[row.record_key] += 1
    for index, row in enumerate(snapshot.rows):
        try:
            if set(row.original_nonempty_columns or ()) == {"日期"} and is_non_data_output_note(
                row.values, source_kind=kind
            ):
                continue
            # Shared sheets may contain other projects, including invalid people,
            # dates or duplicate keys. Those rows are outside this sync's scope.
            if not project_row_matches(project, row):
                continue
            if not trial_row_matches(project, row):
                continue
            if kind == "BASE" and not row.record_key:
                raise RowError("missing_record_key")
            old = existing.get(row.record_key) if kind == "BASE" else None
            identity = normalize_identity(
                project, row, source_kind=kind, old=old, registry=registry
            )
            fields, canonical = identity
            if fields["person"] is None and fields["record_kind"] == "DETAIL":
                if external_keys is None:
                    external_keys = legacy_external_keys(existing)
                preserve_legacy_external_key(project, fields, canonical, external_keys)
            groups[fields["business_key"]].append((index, row, identity))
        except RowError as error:
            errors.append((index, row, str(error)))
    valid = []
    multiline = (
        {
            fact.business_key
            for fact in existing.values()
            if fact.source_record_key.startswith("m2:")
        }
        if kind != "BASE"
        else set()
    )
    for business_key, members in groups.items():
        normalized, failed = [], []
        for index, row, identity in members:
            try:
                fields = normalize(project, row, source_kind=kind, identity=identity)
                normalized.append((index, row, fields, record_fingerprint(fields)))
            except RowError as error:
                failed.append((index, row, str(error)))
        fingerprints = [item[3] for item in normalized]
        ambiguous = (
            len(members) > 1
            and (failed or members[0][2][0]["record_kind"] == "SUMMARY")
            or len(fingerprints) != len(set(fingerprints))
            or any(keys[row.record_key] > 1 for _, row, _ in members)
        )
        if ambiguous:
            errors.extend((index, row, "duplicate_business_key") for index, row, _ in members)
            continue
        errors.extend(failed)
        for index, row, fields, fingerprint in normalized:
            key = (
                row.record_key
                if kind == "BASE"
                else "m2:" + fingerprint
                if len(members) > 1 or business_key in multiline
                else business_key
            )
            previous = existing.get(key)
            if previous is not None:
                # Classification metadata must never alter a source identity or a manual split.
                from .output_person_types import classification_inputs

                candidate = SimpleNamespace(
                    **fields, person_id=fields["person"].pk if fields["person"] else None
                )
                if classification_inputs(previous) == classification_inputs(candidate):
                    fields["person_key"] = previous.person_key
                    fields["business_key"] = digest(
                        [
                            project.pk,
                            fields["subproject_identifier"],
                            previous.person_key,
                            fields["work_type"],
                            fields["work_date"].isoformat(),
                            fields["record_kind"],
                        ]
                    )
            if registry is not None and fields["record_kind"] == "DETAIL":
                candidate = SimpleNamespace(
                    **fields,
                    person_id=fields["person"].pk if fields["person"] else None,
                    missing_columns=list(snapshot.missing_columns),
                )
                frozen = build_person_type_snapshot(
                    candidate,
                    registry,
                    previous=previous,
                    verified_person_type=fields["person"].person_type if fields["person"] else None,
                )
                if frozen["reason"] == "TYPE_DISABLED":
                    errors.append((index, row, "person_type_disabled"))
                    continue
                fields["person_type_snapshot"] = frozen
            valid.append((index, row, key, fields))
    return valid, errors


def record_fingerprint(fields):
    """Canonical business contents, independent of physical order and ID spelling."""
    values = fields["normalized_fields"]
    identity = {"日期", "姓名", "工号", "项目名称", "项目标识", "子项目标识", "工作类型"}
    content = []
    for column in integration.OUTPUT_COLUMNS:
        if column in identity:
            continue
        value = values.get(column)
        if column in NUMBERS or column == "质检通过量":
            # Keep pre-existing multiline keys and distinguish a blank from a written zero.
            if is_blank_quantity(column, fields["raw_fields"].get(column)):
                value = None
            value = format(Decimal(value).normalize(), "f") if value is not None else ""
            if value == "-0":
                value = "0"
        content.append((column, "" if value is None else value))
    return digest([fields["business_key"], fields["parent_record_key"], content])


def error_record_key(project, row, kind):
    if kind == "BASE":
        return row.record_key
    try:
        # Relax only unknown-type validation for error lineage. This cannot publish
        # a fact, and all project/date/identity conflict checks remain in force.
        fields, _ = normalize_identity(project, row, source_kind=kind, strict_type=False)
        return fields["business_key"]
    except RowError:
        return ""
