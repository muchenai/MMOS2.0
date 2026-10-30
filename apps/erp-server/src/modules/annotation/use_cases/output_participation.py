"""Idempotent participation projection from accepted, employee-identified facts."""

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.iam.models import User

from ..models import ProjectOutputFact, ProjectOutputParticipation
from .access import project_for_actor
from .output_access import output_fact_project
from .output_trial_scope import trial_output_filter


def merge_output_participation(project, *, job=None, apply=False):
    """Caller holds the project lock for writes. Never changes membership or identity."""
    facts = ProjectOutputFact.objects.filter(
        project=project, record_kind="DETAIL", last_job__status__in=["SUCCEEDED", "PARTIAL"]
    ).filter(trial_output_filter())
    if job is not None:
        facts = facts.filter(last_job=job, logical_source_id=job.logical_source_id)
    people = {
        p.employee_no: p
        for p in Person.objects.filter(employee_no__in=facts.values("employee_no")).only(
            "person_id", "employee_no", "person_type"
        )
    }
    candidates, skipped = {}, 0
    for fact in facts.values(
        "employee_no",
        "person_id",
        "person_type",
        "logical_source_id",
        "work_date",
        "work_type",
        "last_job_id",
        "last_job__requested_at",
    ).iterator(chunk_size=2000):
        person = people.get(fact["employee_no"])
        expected = {"内部": "INTERNAL", "外部": "EXTERNAL"}.get(
            fact["person_type"], fact["person_type"]
        )
        if (
            not fact["employee_no"]
            or person is None
            or fact["person_id"] not in (None, person.pk)
            or expected in {"INTERNAL", "EXTERNAL"}
            and expected != person.person_type
        ):
            skipped += 1
            continue
        key = (person.pk, fact["logical_source_id"])
        day = fact["work_date"]
        observed = (fact["last_job__requested_at"], fact["last_job_id"])
        if key not in candidates:
            candidates[key] = {
                "first": day,
                "last": day,
                "types": set(),
                "first_job": observed,
                "last_job": observed,
            }
        item = candidates[key]
        item["first"] = min(item["first"], day)
        item["last"] = max(item["last"], day)
        item["first_job"] = min(item["first_job"], observed)
        item["last_job"] = max(item["last_job"], observed)
        if fact["work_type"]:
            item["types"].add(fact["work_type"])

    result = merge_participation_candidates(
        project, candidates, identity_field="person", apply=apply
    )
    result["skipped"] = skipped
    return result


def merge_participation_candidates(project, candidates, *, identity_field, apply):
    identity_key = f"{identity_field}_id"
    existing = {
        (getattr(row, identity_key), row.logical_source_id): row
        for row in ProjectOutputParticipation.objects.filter(
            project=project, **{f"{identity_field}__isnull": False}
        ).select_related("first_job", "last_job")
    }
    created, updated, unchanged = [], [], 0
    for (identity_id, source), item in candidates.items():
        row = existing.get((identity_id, source))
        if row is None:
            created.append(
                ProjectOutputParticipation(
                    project=project,
                    **{identity_key: identity_id},
                    logical_source_id=source,
                    first_work_date=item["first"],
                    last_work_date=item["last"],
                    work_types=sorted(item["types"]),
                    first_job_id=item["first_job"][1],
                    last_job_id=item["last_job"][1],
                )
            )
            continue
        values = {
            "first_work_date": min(row.first_work_date, item["first"]),
            "last_work_date": max(row.last_work_date, item["last"]),
            "work_types": sorted(set(row.work_types) | item["types"]),
            "last_job_id": max((row.last_job.requested_at, row.last_job_id), item["last_job"])[1],
            "first_job_id": min((row.first_job.requested_at, row.first_job_id), item["first_job"])[
                1
            ],
        }
        if all(getattr(row, key) == value for key, value in values.items()):
            unchanged += 1
            continue
        for key, value in values.items():
            setattr(row, key, value)
        row.updated_at = timezone.now()
        updated.append(row)
    if apply:
        ProjectOutputParticipation.objects.bulk_create(created, batch_size=500)
        ProjectOutputParticipation.objects.bulk_update(
            updated,
            [
                "first_work_date",
                "last_work_date",
                "work_types",
                "first_job",
                "last_job",
                "updated_at",
            ],
            batch_size=500,
        )
    return {
        "project_id": project.pk,
        "created": len(created),
        "updated": len(updated),
        "unchanged": unchanged,
        "skipped": 0,
        "applied": apply,
    }


@transaction.atomic
def reconcile_output_personnel(*, actor, project_id, apply=False):
    actor = User.objects.filter(
        pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
    ).first()
    if actor is None:
        raise PermissionDenied
    project_for_actor(actor, project_id)
    project = output_fact_project(actor, project_id, sync=True, lock=apply)
    result = merge_output_participation(project, apply=apply)
    if apply and (result["created"] or result["updated"]):
        record_business_operation(
            actor=actor,
            action="project.output_personnel_reconciled",
            object_type="project_output_personnel",
            object_id=project.pk,
            after={key: result[key] for key in ("project_id", "created", "updated", "skipped")},
        )
    return result
