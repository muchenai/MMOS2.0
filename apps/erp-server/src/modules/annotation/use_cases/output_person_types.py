"""Shared, read-only internal/external classification for output consumers."""

from dataclasses import dataclass

from .output_person_type_registry import normalize_type_alias, resolve_type

EXTERNAL_TYPES = frozenset(
    {
        "兼职",
        "外包",
        "旌渝",
        "学校",
        "大地",
        "洛阳拓启",
        "博智领才",
        "成都爱智",
        "Kol嫉俗-方案2",
        "台湾晶赞",
        "智数",
        "方案一",
        "方案二",
    }
)


def external_category(person_type, category=None):
    """Keep literal source categories; billing aliases belong to rate selection."""
    if isinstance(category, str) and category.strip():
        return category.strip()
    return (
        person_type.strip()
        if isinstance(person_type, str)
        and normalize_type_alias(person_type)
        not in {"内部", "internal", "外部", "external", "项目汇总", "summary"}
        else ""
    )


def source_field_value(fact, column):
    if column in getattr(fact, "missing_columns", []):
        return None
    normalized = getattr(fact, "normalized_fields", {})
    # Retain the old-fact fallback, but never override an explicitly stored null.
    return (
        normalized[column] if column in normalized else getattr(fact, "raw_fields", {}).get(column)
    )


@dataclass(frozen=True)
class PersonClassification:
    kind: str
    reason: str = ""


def has_employee_and_name(fact):
    employee_no = getattr(fact, "employee_no", "")
    person_name = getattr(fact, "person_name", "")
    return bool(
        isinstance(employee_no, str)
        and employee_no.strip()
        and isinstance(person_name, str)
        and person_name.strip()
    )


def classify_output_person(fact, verified_person_type=None, *, registry=None, strict=False):
    kinds = {"内部": "internal", "internal": "internal", "外部": "external", "external": "external"}
    legacy_kinds = {
        "内部": "internal",
        "INTERNAL": "internal",
        "外部": "external",
        "EXTERNAL": "external",
    }
    verified = (
        (
            kinds.get(normalize_type_alias(verified_person_type))
            if registry
            else legacy_kinds.get(verified_person_type)
        )
        if getattr(fact, "person_id", None)
        else None
    )
    frozen = getattr(fact, "person_type_snapshot", {})
    if frozen and registry is None:
        kind = frozen["source_kind"]
        if verified and kind != "unknown" and verified != kind:
            return PersonClassification("unknown", "IDENTITY_CONFLICT")
        return PersonClassification(kind, frozen.get("reason", ""))
    registered = (
        resolve_type(fact.person_type, registry, include_disabled=True) if registry else None
    )
    explicit = (
        "external"
        if registered or fact.person_type in EXTERNAL_TYPES
        else (
            kinds.get(normalize_type_alias(fact.person_type))
            if registry
            else legacy_kinds.get(fact.person_type)
        )
    )
    category = source_field_value(fact, "外部人员类型")
    has_category = isinstance(category, str) and bool(category.strip())
    if strict:
        if has_category:
            category_item = (
                resolve_type(category, registry, include_disabled=True) if registry else None
            )
            if not category_item and category.strip() not in EXTERNAL_TYPES:
                return PersonClassification("unknown", "TYPE_UNRESOLVED")
        if normalize_type_alias(fact.person_type) and not explicit:
            # Non-external source labels (e.g. 全职 / 线上实习生 / 线下实习生) with both
            # employee_no and person_name identify internal personnel via HR master.
            if has_employee_and_name(fact):
                if verified == "internal":
                    return (
                        PersonClassification("unknown", "IDENTITY_CONFLICT")
                        if has_category
                        else PersonClassification("internal")
                    )
                if verified == "external" and not has_category:
                    return PersonClassification("unknown", "IDENTITY_CONFLICT")
            return PersonClassification("unknown", "TYPE_UNRESOLVED")
    if has_category:
        category_type = (
            resolve_type(category, registry, include_disabled=True) if registry else None
        )
        different_type = (
            registered["code"] != category_type["code"]
            if registered and category_type
            else fact.person_type != category.strip()
        )
        if explicit == "internal" or (
            (registered or fact.person_type in EXTERNAL_TYPES) and different_type
        ):
            return PersonClassification("unknown", "SOURCE_TYPE_CONFLICT")
        if verified == "internal":
            return PersonClassification("unknown", "IDENTITY_CONFLICT")
        explicit = "external"
    if explicit and verified and explicit != verified:
        return PersonClassification("unknown", "IDENTITY_CONFLICT")
    kind = verified or explicit
    return (
        PersonClassification(kind) if kind else PersonClassification("unknown", "TYPE_UNRESOLVED")
    )


def classification_inputs(fact):
    """Only source/master identity evidence; labels and dictionary versions are excluded."""
    return (
        getattr(fact, "person_id", None),
        getattr(fact, "employee_no", ""),
        getattr(fact, "person_name", ""),
        fact.person_type,
        source_field_value(fact, "外部人员类型"),
        "外部人员类型" in getattr(fact, "missing_columns", []),
        "人员类型" in getattr(fact, "missing_columns", []),
    )


def build_person_type_snapshot(fact, registry, *, previous=None, verified_person_type=None):
    classification = classify_output_person(fact, verified_person_type, registry=registry)
    category = external_category(fact.person_type, source_field_value(fact, "外部人员类型"))
    item = resolve_type(category, registry, include_disabled=True) if category else None
    frozen = getattr(previous, "person_type_snapshot", {}) if previous is not None else {}
    if (
        frozen
        and "外部人员类型" in getattr(fact, "missing_columns", [])
        and frozen.get("source_kind") == classification.kind == "external"
        and getattr(previous, "person_type", "") == getattr(fact, "person_type", "")
        and getattr(previous, "employee_no", "") == getattr(fact, "employee_no", "")
    ):
        return dict(frozen)
    if item and not item["enabled"] and classification.kind != "unknown":
        if previous is not None and classification_inputs(previous) == classification_inputs(fact):
            frozen = getattr(previous, "person_type_snapshot", {})
            if (
                frozen
                and frozen.get("source_kind") == "external"
                and frozen.get("type_code") == item["code"]
            ):
                return dict(frozen)
            if not frozen and external_billing_category(previous) == item["billing_key"]:
                item = dict(item)
                item["name"] = item["billing_key"]
            else:
                classification = PersonClassification("unknown", "TYPE_DISABLED")
        else:
            classification = PersonClassification("unknown", "TYPE_DISABLED")
    return {
        "revision": registry["version"],
        "source_kind": classification.kind,
        "reason": classification.reason,
        "type_code": item["code"] if item and classification.kind == "external" else "",
        "billing_key": item["billing_key"] if item and classification.kind == "external" else "",
        "type_name": item["name"] if item and classification.kind == "external" else "",
    }


def external_billing_category(fact):
    frozen = getattr(fact, "person_type_snapshot", {})
    if frozen:
        return frozen.get("billing_key", "") if frozen.get("source_kind") == "external" else ""
    category = external_category(fact.person_type, source_field_value(fact, "外部人员类型"))
    return category if category in EXTERNAL_TYPES else ""


def recognized_external_type(fact):
    return bool(external_billing_category(fact))
