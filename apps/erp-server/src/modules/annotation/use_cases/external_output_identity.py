"""Source-scoped unverified identities; never a global natural-person match."""

from uuid import uuid4

from django.db import transaction
from django.db.models import Q

from modules.hr.models import Person

from ..models import ExternalSourceIdentity, ExternalWorkSubject, Project, ProjectOutputFact
from .output_person_types import classify_output_person
from .output_trial_scope import trial_output_filter


@transaction.atomic
def create_external_subject(name):
    subject = ExternalWorkSubject.objects.create(
        subject_code=f"EXT-PENDING-{uuid4().hex}",
        subject_type=ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
        display_name=name.strip(),
        source_system="PROJECT_OUTPUT",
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


@transaction.atomic
def merge_external_output_participation(project, *, job=None, apply=False):
    """Preview without writes; application serializes source resolution by project."""
    if apply:
        Project.objects.select_for_update().get(pk=project.pk)
        accepted = ProjectOutputFact.objects.filter(
            project=project, last_job__status__in=["SUCCEEDED", "PARTIAL"]
        )
        if job is not None:
            accepted = accepted.filter(last_job=job, logical_source_id=job.logical_source_id)
        accepted.filter(Q(person__isnull=False) | ~Q(record_kind="DETAIL")).update(
            external_subject=None, external_identity=None
        )
    facts = list(external_candidate_facts(project, job=job))
    known_numbers = set(
        Person.objects.filter(
            employee_no__in=[fact.employee_no for fact in facts if fact.employee_no]
        ).values_list("employee_no", flat=True)
    )
    mappings = {
        (row.logical_source_id, row.source_name): row
        for row in ExternalSourceIdentity.objects.filter(project=project)
    }
    created, linked, skipped = 0, 0, 0
    for fact in facts:
        name = fact.person_name.strip()
        if (
            not name
            or fact.employee_no in known_numbers
            or classify_output_person(fact).kind != "external"
        ):
            skipped += 1
            if apply and (fact.external_subject_id or fact.external_identity_id):
                fact.external_subject = None
                fact.external_identity = None
                fact.save(update_fields=["external_subject", "external_identity"])
            continue
        key = (fact.logical_source_id, name)
        identity = mappings.get(key)
        if key not in mappings:
            created += 1
            if apply:
                identity = ExternalSourceIdentity.objects.create(
                    project=project,
                    logical_source_id=key[0],
                    source_name=name,
                    external_subject=create_external_subject(name),
                )
            mappings[key] = identity
        # A selected-fact split overrides the source default until the source name changes.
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
