"""Stable output classification and unit evidence for project metrics."""

from .output_person_types import PersonClassification, classify_output_person, source_field_value


def metric_person(row):
    frozen = getattr(row, "person_type_snapshot", None)
    if frozen:
        kind = frozen.get("source_kind") if isinstance(frozen, dict) else None
        if kind in {"internal", "external", "unknown"}:
            return PersonClassification(kind, frozen.get("reason", ""))
        return PersonClassification("unknown", "TYPE_UNRESOLVED")
    return classify_output_person(row, strict=True)


def quantity_unit(row):
    units = {
        value.strip()
        for field in ("计量单位", "产出单位", "单位")
        if isinstance(value := source_field_value(row, field), str) and value.strip()
    }
    return next(iter(units)) if len(units) == 1 else None if units else ""


def filter_metric_people(rows, person_scope):
    return (
        rows
        if person_scope == "all"
        else [
            row
            for row in rows
            if row.record_kind == "DETAIL" and metric_person(row).kind == person_scope
        ]
    )
