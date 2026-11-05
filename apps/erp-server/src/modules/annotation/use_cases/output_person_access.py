"""Read-only evidence for source-scoped person navigation; never matches names."""

from collections import defaultdict

from django.db.models import Q

from ..models import ProjectOutputFact
from .output_trial_scope import trial_output_filter

IDENTITY_EVIDENCE_FIELDS = (
    "project_id",
    "logical_source_id",
    "person_key",
    "person_id",
    "employee_no",
    "person__employee_no",
    "external_subject_id",
    "external_identity_id",
    "external_identity__project_id",
    "external_identity__logical_source_id",
    "external_subject__is_active",
    "external_subject__identity_status",
)


def identity_of(row):
    if row["person_id"]:
        if (
            row["external_subject_id"]
            or row["external_identity_id"]
            or not row["employee_no"]
            or row["person__employee_no"] != row["employee_no"]
        ):
            return None
        return ("person", row["person_id"])
    if not row["external_subject_id"] or not row["external_identity_id"]:
        return None
    if (
        row["external_identity__project_id"] != row["project_id"]
        or row["external_identity__logical_source_id"] != row["logical_source_id"]
        or not row["external_subject__is_active"]
        or row["external_subject__identity_status"] == "MERGED"
    ):
        return None
    # The fact binding deliberately overrides the mapping after a manual split.
    return ("external_subject", row["external_subject_id"])


def person_access_for_rows(rows):
    keys = {
        (row.project_id, row.logical_source_id, row.person_key)
        for row in rows
        if row.record_kind == "DETAIL" and row.person_key
    }
    if not keys:
        return {}
    scope = Q()
    for project, source, key in keys:
        scope |= Q(project_id=project, logical_source_id=source, person_key=key)
    evidence = defaultdict(set)
    # Check all history, but transfer only distinct identity evidence, never payloads
    # or one object per fact. Dates and fact IDs must not defeat DISTINCT.
    identities = (
        ProjectOutputFact.objects.filter(scope, trial_output_filter(), record_kind="DETAIL")
        .order_by()
        .values(*IDENTITY_EVIDENCE_FIELDS)
        .distinct()
    )
    for row in identities.iterator(chunk_size=1000):
        evidence[(row["project_id"], row["logical_source_id"], row["person_key"])].add(
            identity_of(row)
        )
    return {
        key: (
            (True, "", next(iter(identities)))
            if len(identities) == 1 and None not in identities
            else (False, "身份存在歧义" if len(identities) > 1 else "无法定位人员", None)
        )
        for key, identities in evidence.items()
    }


def person_access(row, capabilities):
    if row.record_kind != "DETAIL":
        return False, "汇总行不可查看人员", None
    return capabilities.get(
        (row.project_id, row.logical_source_id, row.person_key), (False, "无法定位人员", None)
    )
