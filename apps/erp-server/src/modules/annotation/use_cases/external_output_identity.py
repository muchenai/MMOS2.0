"""Source-scoped unverified identities; never a global natural-person match."""

from collections import defaultdict
from uuid import uuid4

from django.db import transaction
from django.db.models import Q

from modules.hr.models import Person
from modules.integration.services import ProjectTableSourceError

from ..models import ExternalSourceIdentity, ExternalWorkSubject, Project, ProjectOutputFact
from .output_normalization import digest, text
from .output_person_types import classify_output_person, external_category
from .output_trial_scope import trial_output_filter


@transaction.atomic
def create_external_subject(name, *, source_system="PROJECT_OUTPUT"):
    subject = ExternalWorkSubject.objects.create(
        subject_code=f"EXT-PENDING-{uuid4().hex}",
        subject_type=ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
        display_name=name.strip(),
        source_system=source_system,
    )
    subject.subject_code = f"EXT{subject.pk:010d}"
    subject.save(update_fields=["subject_code"])
    return subject


def external_candidate_facts(project, *, job=None):
    facts = (
        ProjectOutputFact.objects.filter(
            project=project,
            record_kind="DETAIL",
            person__isnull=True,
            last_job__status__in=["SUCCEEDED", "PARTIAL"],
        )
        .filter(trial_output_filter())
        .select_related("last_job")
    )
    if job is not None:
        facts = facts.filter(last_job=job, logical_source_id=job.logical_source_id)
    return facts


def source_identity_key(fact):
    # Missing live columns do not erase retained identity evidence, just as the
    # ingestion compatibility map preserves prior fact keys when a column returns.
    category = fact.normalized_fields.get("外部人员类型", fact.raw_fields.get("外部人员类型"))
    identifier = fact.employee_no.strip()
    return digest(
        [
            external_category(fact.person_type, text(category)),
            "id" if identifier else "name",
            identifier or fact.person_name.strip(),
        ]
    )


def _legacy_source_tokens(identities):
    legacy = {row.pk: row for row in identities if not row.source_identity_key}
    evidence = defaultdict(set)
    for fact in ProjectOutputFact.objects.filter(external_identity_id__in=legacy):
        identity = legacy[fact.external_identity_id]
        valid = (
            fact.project_id == identity.project_id
            and fact.logical_source_id == identity.logical_source_id
            and fact.person_id is None
            and fact.record_kind == "DETAIL"
            and classify_output_person(fact).kind == "external"
        )
        evidence[identity.pk].add(source_identity_key(fact) if valid else None)
    return legacy, evidence


def legacy_source_evidence(identities):
    legacy, evidence = _legacy_source_tokens(identities)
    by_key = defaultdict(list)
    for pk, tokens in evidence.items():
        for token in tokens - {None}:
            by_key[legacy[pk].logical_source_id, token].append((legacy[pk], len(tokens) == 1))
    return by_key


@transaction.atomic
def claim_legacy_source_identity_keys(project, *, logical_source_id):
    """Freeze existing NULL-map evidence before source facts can be replaced.

    Only mapping metadata changes here: never create profiles, facts or participation.
    The publication transaction must cover this call and all following fact writes.
    """
    Project.objects.select_for_update(no_key=True).get(pk=project.pk)
    identities = list(
        ExternalSourceIdentity.objects.filter(project=project, logical_source_id=logical_source_id)
    )
    legacy, evidence = _legacy_source_tokens(identities)
    claimed = {row.source_identity_key: row.pk for row in identities if row.source_identity_key}
    for pk, tokens in evidence.items():
        if len(tokens) != 1 or None in tokens:
            raise ProjectTableSourceError("external_identity_reconciliation_required")
        token = next(iter(tokens))
        if token in claimed and claimed[token] != pk:
            raise ProjectTableSourceError("external_identity_reconciliation_required")
        identity = legacy[pk]
        identity.source_identity_key = token
        identity.version += 1
        identity.save(update_fields=["source_identity_key", "version"])
        claimed[token] = pk


@transaction.atomic
def merge_external_output_participation(project, *, job=None, apply=False, fact_ids=None):
    """Preview without writes; application serializes source resolution by project."""
    if apply:
        Project.objects.select_for_update(no_key=True).get(pk=project.pk)
        accepted = ProjectOutputFact.objects.filter(
            project=project, last_job__status__in=["SUCCEEDED", "PARTIAL"]
        )
        if job is not None:
            accepted = accepted.filter(last_job=job, logical_source_id=job.logical_source_id)
        if fact_ids is not None:
            accepted = accepted.filter(pk__in=fact_ids)
        accepted.filter(Q(person__isnull=False) | ~Q(record_kind="DETAIL")).update(
            external_subject=None, external_identity=None
        )
    candidates = external_candidate_facts(project, job=job)
    if fact_ids is not None:
        candidates = candidates.filter(pk__in=fact_ids)
    facts = list(candidates)
    known_numbers = set(
        Person.objects.filter(
            employee_no__in=[fact.employee_no for fact in facts if fact.employee_no]
        ).values_list("employee_no", flat=True)
    )
    identities = list(ExternalSourceIdentity.objects.filter(project=project))
    mappings = {
        (row.logical_source_id, row.source_identity_key): row
        for row in identities
        if row.source_identity_key
    }
    legacy = legacy_source_evidence(identities)
    created, linked, skipped = 0, 0, 0
    for fact in facts:
        name = fact.person_name.strip()
        display_name = name or fact.employee_no.strip()
        if (
            not display_name
            or fact.employee_no in known_numbers
            or classify_output_person(fact).kind != "external"
        ):
            skipped += 1
            if apply and (fact.external_subject_id or fact.external_identity_id):
                fact.external_subject = None
                fact.external_identity = None
                fact.save(update_fields=["external_subject", "external_identity"])
            continue
        key = (fact.logical_source_id, source_identity_key(fact))
        identity = mappings.get(key)
        candidates = legacy.get(key, [])
        if candidates:
            if (
                len(candidates) != 1
                or not candidates[0][1]
                or identity is not None
                and identity.pk != candidates[0][0].pk
            ):
                raise ProjectTableSourceError("external_identity_reconciliation_required")
            identity = candidates[0][0]
            if not identity.source_identity_key:
                identity.source_identity_key = key[1]
                identity.version += 1
                if apply:
                    identity.save(update_fields=["source_identity_key", "version"])
            mappings[key] = identity
        if key not in mappings:
            created += 1
            if apply:
                identity = ExternalSourceIdentity.objects.create(
                    project=project,
                    logical_source_id=key[0],
                    source_identity_key=key[1],
                    source_name=name,
                    external_subject=create_external_subject(display_name),
                )
            mappings[key] = identity
        # A selected-fact split overrides the default until its source identity key changes.
        if (
            identity is not None
            and fact.external_identity_id == identity.pk
            and fact.external_subject_id
        ):
            continue
        linked += 1
        if apply:
            fact.external_identity = identity
            fact.external_subject_id = identity.external_subject_id
            fact.save(update_fields=["external_identity", "external_subject"])
    if apply:
        refresh_external_participation(project)
    return {
        "project_id": project.pk,
        "created": created,
        "linked": linked,
        "skipped": skipped,
        "applied": apply,
    }


@transaction.atomic
def refresh_external_participation(project):
    """Extend observed history after explicit fact rebinding; absence never erases history."""
    from .output_participation import merge_participation_candidates

    Project.objects.select_for_update().get(pk=project.pk)
    candidates = {}
    for fact in external_candidate_facts(project).filter(external_subject__isnull=False):
        key = (fact.external_subject_id, fact.logical_source_id)
        observed = (fact.last_job.requested_at, fact.last_job_id)
        item = candidates.setdefault(
            key,
            {
                "first": fact.work_date,
                "last": fact.work_date,
                "types": set(),
                "first_job": observed,
                "last_job": observed,
            },
        )
        item["first"] = min(item["first"], fact.work_date)
        item["last"] = max(item["last"], fact.work_date)
        item["first_job"] = min(item["first_job"], observed)
        item["last_job"] = max(item["last_job"], observed)
        if fact.work_type:
            item["types"].add(fact.work_type)
    return merge_participation_candidates(
        project, candidates, identity_field="external_subject", apply=True
    )
