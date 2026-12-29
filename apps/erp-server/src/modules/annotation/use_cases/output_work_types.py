"""Only the historical import and correction paths may translate old work types."""

WORK_TYPE_RENAMES = {"助理": "项目助理", "经理": "项目经理"}


def retained_work_types(facts):
    """Old labels must remain visible while unresolved details still use them."""
    return set(
        facts.filter(record_kind="DETAIL", work_type__in=WORK_TYPE_RENAMES).values_list(
            "project_id", "logical_source_id", "person_id", "external_subject_id", "work_type"
        )
    )


def merged_work_types(row, incoming, retained):
    labels = set(row.work_types) | incoming
    for alias, full in WORK_TYPE_RENAMES.items():
        key = (row.project_id, row.logical_source_id, row.person_id, row.external_subject_id, alias)
        if full in incoming and key not in retained:
            labels.discard(alias)
    return sorted(labels)


def work_type_group(fact):
    """The caller scopes rows to a single logical source and detail records."""
    return (
        fact.project_id,
        fact.subproject_identifier,
        fact.person_key,
        WORK_TYPE_RENAMES.get(fact.work_type, fact.work_type),
        fact.work_date,
    )


def work_type_business_key(fact):
    from .output_normalization import digest

    project, subproject, person, work, day = work_type_group(fact)
    return digest([project, subproject, person, work, day.isoformat(), "DETAIL"])


def work_type_fingerprint(fact):
    from .output_normalization import record_fingerprint

    # Historical tables have different raw quantity labels. Their normalized
    # fields already distinguish missing values from an explicit zero.
    raw = fact.raw_fields
    if fact.source_record_key.startswith(("internal:", "external:")):
        raw = fact.normalized_fields
    return record_fingerprint(
        {
            "business_key": work_type_business_key(fact),
            "parent_record_key": getattr(fact, "parent_record_key", ""),
            "normalized_fields": fact.normalized_fields,
            "raw_fields": raw,
        }
    )


def has_work_type_conflict(facts):
    fingerprints = [work_type_fingerprint(fact) for fact in facts]
    return len(set(fingerprints)) != len(fingerprints)
