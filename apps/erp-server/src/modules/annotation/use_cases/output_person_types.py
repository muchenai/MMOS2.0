"""Shared, read-only internal/external classification for output consumers."""

from dataclasses import dataclass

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
    return person_type if person_type in EXTERNAL_TYPES else ""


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


def classify_output_person(fact, verified_person_type=None):
    kinds = {"内部": "internal", "INTERNAL": "internal", "外部": "external", "EXTERNAL": "external"}
    verified = kinds.get(verified_person_type) if getattr(fact, "person_id", None) else None
    explicit = "external" if fact.person_type in EXTERNAL_TYPES else kinds.get(fact.person_type)
    category = source_field_value(fact, "外部人员类型")
    if isinstance(category, str) and category.strip():
        if explicit == "internal" or (
            fact.person_type in EXTERNAL_TYPES and fact.person_type != category.strip()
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
