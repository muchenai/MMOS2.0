"""Idempotent participation projection from accepted, employee-identified facts."""

from datetime import datetime, time
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person, Resignation
from modules.iam.models import User

from ..models import (
    ExternalWorkSubject,
    ProjectMember,
    ProjectOutputFact,
    ProjectOutputParticipation,
)
from ..project_status import TERMINAL_PROJECT_STATUSES
from .access import project_for_actor
from .output_access import output_fact_project
from .output_trial_scope import trial_output_filter
from .output_work_types import WORK_TYPE_RENAMES, merged_work_types, retained_work_types

BJ = ZoneInfo("Asia/Shanghai")


def _output_role(work_types):
    """Map an observed output type to a stable project-member execution role.

    做过质检/审核的人记为执行角色 QC（质检员）。QA（质控组长）只来自 ProjectRoleAssignment
    的显式指派，成员角色不使用 QA，以免在名单和提成中与之混淆。
    """
    values = {value.strip() for value in work_types if isinstance(value, str) and value.strip()}
    if "试标" in values:
        return "TRIAL_PARTICIPANT"
    if values & {"质检", "审核"}:
        return "QC"
    if "标注" in values:
        return "ANNOTATOR"
    return "MEMBER"


def _output_work_type(work_types):
    values = sorted(
        {value.strip() for value in work_types if isinstance(value, str) and value.strip()}
    )
    return values[0] if values else "产出"


def _relation_review_state(*, effective_at, last_work_date):
    if effective_at is None:
        return ProjectOutputParticipation.RelationReviewState.NORMAL
    effective_date = effective_at.astimezone(BJ).date()
    if last_work_date < effective_date:
        return ProjectOutputParticipation.RelationReviewState.HISTORICAL
    return ProjectOutputParticipation.RelationReviewState.PENDING_REVIEW


def _combine_review_states(current, incoming):
    states = {current, incoming}
    if ProjectOutputParticipation.RelationReviewState.PENDING_REVIEW in states:
        return ProjectOutputParticipation.RelationReviewState.PENDING_REVIEW
    if ProjectOutputParticipation.RelationReviewState.HISTORICAL in states:
        return ProjectOutputParticipation.RelationReviewState.HISTORICAL
    return ProjectOutputParticipation.RelationReviewState.NORMAL


def _ensure_internal_project_members(project, candidates, *, actor=None):
    """ProjectMember is created only from accepted internal output facts.

    Candidate/onboarding records remain projections and do not create memberships. A
    verified output fact is a separate, explicit project-work signal. Existing active
    memberships keep their manually assigned role and work type.
    """
    if project.status in TERMINAL_PROJECT_STATUSES:
        return []
    person_ids = {identity_id for (identity_id, _source) in candidates}
    if not person_ids:
        return []
    people = {
        person.pk: person
        for person in Person.objects.filter(pk__in=person_ids).only(
            "pk", "name", "employee_no", "person_type", "employment_status"
        )
    }
    existing = {
        member.person_id: member
        for member in ProjectMember.objects.filter(
            project=project, person_id__in=person_ids, member_type=ProjectMember.MemberType.INTERNAL
        ).order_by("person_id", "-pk")
    }
    effective_dates = {}
    for person_id, effective_at in (
        Resignation.objects.filter(
            person_id__in=person_ids,
            status="APPLIED",
            change__effective_at__isnull=False,
        )
        .order_by("person_id", "-change__effective_at")
        .values_list("person_id", "change__effective_at")
    ):
        effective_dates.setdefault(person_id, effective_at)
    created = []
    now = timezone.now()
    for (person_id, _source), item in candidates.items():
        person = people.get(person_id)
        if person is None or person.person_type != "INTERNAL":
            continue
        if person_id in existing:
            continue
        joined_at = timezone.make_aware(
            datetime.combine(item["first"], time.min), timezone.get_current_timezone()
        )
        exited_at = (
            effective_dates.get(person_id)
            if person.employment_status == Person.EmploymentStatus.LEFT
            else None
        )
        if person.employment_status == Person.EmploymentStatus.LEFT and (
            exited_at is None or joined_at >= exited_at
        ):
            continue
        member = ProjectMember.objects.create(
            project=project,
            person=person,
            member_type=ProjectMember.MemberType.INTERNAL,
            project_role=_output_role(item["types"]),
            work_type=_output_work_type(item["types"]),
            joined_at=min(joined_at, now),
            status="EXITED" if exited_at else "ACTIVE",
            name_snapshot=person.name,
            employee_no_snapshot=person.employee_no or "",
            exited_at=exited_at,
        )
        record_business_operation(
            actor=actor,
            action="project.output_membership_reconciled",
            object_type="project_member",
            object_id=member.pk,
            after={
                "status": member.status,
                "exited_at": exited_at,
                "job_id": item["last_job"][1],
                "last_work_date": item["last"],
                "source": "accepted_output",
            },
            reason="有效产出补齐项目人员关系"
            if not exited_at
            else "离职后的历史产出补齐历史项目关系",
        )
        created.append(member)
    return created


def _inactivity_reentry(project, subject, last_work_date):
    """True when the latest exit was inactivity and new work arrived on/after exit day."""
    last_member = (
        ProjectMember.objects.filter(
            project=project,
            external_subject=subject,
            member_type=ProjectMember.MemberType.EXTERNAL,
        )
        .exclude(exited_at__isnull=True)
        .order_by("-exited_at", "-pk")
        .first()
    )
    return bool(
        last_member is not None
        and last_member.status == "INACTIVE"
        and last_work_date >= timezone.localdate(last_member.exited_at, timezone=BJ)
    )


def _ensure_external_project_members(project, candidates):
    """Create an external current relation only when the identity is unambiguous."""
    if project.status in TERMINAL_PROJECT_STATUSES:
        return []
    subject_ids = {identity_id for (identity_id, _source) in candidates}
    subjects = {
        subject.pk: subject
        for subject in ExternalWorkSubject.objects.filter(pk__in=subject_ids)
        .order_by("pk")
        .select_for_update()
        .only("pk", "display_name", "identity_status", "is_active")
    }
    created = []
    now = timezone.now()
    for (subject_id, _source), item in candidates.items():
        subject = subjects.get(subject_id)
        if subject is None or not subject.is_active or subject.identity_status != "VERIFIED":
            continue
        active = ProjectMember.objects.filter(
            external_subject=subject,
            member_type=ProjectMember.MemberType.EXTERNAL,
            status="ACTIVE",
            exited_at__isnull=True,
        )
        if active.exists():
            if active.exclude(project=project).exists():
                participations = ProjectOutputParticipation.objects.filter(
                    project=project, external_subject=subject
                )
                participations.exclude(relation_review_state="HISTORICAL").update(
                    relation_review_state="PENDING_REVIEW"
                )
                if participations.filter(
                    relation_review_state="HISTORICAL"
                ).exists() and _inactivity_reentry(project, subject, item["last"]):
                    participations.filter(relation_review_state="HISTORICAL").update(
                        relation_review_state="PENDING_REVIEW",
                        updated_at=now,
                    )
            continue
        participations = ProjectOutputParticipation.objects.filter(
            project=project, external_subject=subject
        )
        if participations.filter(relation_review_state="PENDING_REVIEW").exists():
            continue
        joined_day = item["first"]
        if participations.filter(relation_review_state="HISTORICAL").exists():
            if not _inactivity_reentry(project, subject, item["last"]):
                continue
            participations.filter(relation_review_state="HISTORICAL").update(
                relation_review_state=ProjectOutputParticipation.RelationReviewState.NORMAL,
                updated_at=now,
            )
            joined_day = item["last"]
        joined_at = timezone.make_aware(
            datetime.combine(joined_day, time.min), timezone.get_current_timezone()
        )
        created.append(
            ProjectMember.objects.create(
                project=project,
                external_subject=subject,
                member_type=ProjectMember.MemberType.EXTERNAL,
                project_role=_output_role(item["types"]),
                work_type=_output_work_type(item["types"]),
                joined_at=min(joined_at, now),
                status="ACTIVE",
                name_snapshot=subject.display_name,
            )
        )
    return created


def merge_output_participation(project, *, job=None, apply=False, actor=None):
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
        project, candidates, identity_field="person", apply=apply, actor=actor
    )
    result["skipped"] = skipped
    return result


def merge_participation_candidates(project, candidates, *, identity_field, apply, actor=None):
    identity_key = f"{identity_field}_id"
    existing = {
        (getattr(row, identity_key), row.logical_source_id): row
        for row in ProjectOutputParticipation.objects.filter(
            project=project, **{f"{identity_field}__isnull": False}
        ).select_related("first_job", "last_job")
    }
    effective_dates = {}
    if identity_field == "person":
        for person_id, effective_at in (
            Resignation.objects.filter(
                person_id__in={identity_id for identity_id, _ in candidates},
                status="APPLIED",
                change__effective_at__isnull=False,
            )
            .order_by("person_id", "-change__effective_at")
            .values_list("person_id", "change__effective_at")
        ):
            effective_dates.setdefault(person_id, effective_at)
    created, updated, unchanged = [], [], 0
    retained = set()
    if any(set(row.work_types).intersection(WORK_TYPE_RENAMES) for row in existing.values()):
        retained = retained_work_types(ProjectOutputFact.objects.filter(project=project))
    for (identity_id, source), item in candidates.items():
        relation_review_state = _relation_review_state(
            effective_at=effective_dates.get(identity_id),
            last_work_date=item["last"],
        )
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
                    relation_review_state=relation_review_state,
                    first_job_id=item["first_job"][1],
                    last_job_id=item["last_job"][1],
                )
            )
            continue
        values = {
            "first_work_date": min(row.first_work_date, item["first"]),
            "last_work_date": max(row.last_work_date, item["last"]),
            "work_types": merged_work_types(row, item["types"], retained),
            "relation_review_state": _combine_review_states(
                row.relation_review_state, relation_review_state
            ),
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
                "relation_review_state",
                "first_job",
                "last_job",
                "updated_at",
            ],
            batch_size=500,
        )
        if identity_field == "person":
            members = _ensure_internal_project_members(project, candidates, actor=actor)
        elif identity_field == "external_subject":
            members = _ensure_external_project_members(project, candidates)
        else:
            members = []
    else:
        members = []
    return {
        "project_id": project.pk,
        "created": len(created),
        "updated": len(updated),
        "unchanged": unchanged,
        "skipped": 0,
        "applied": apply,
        "members_created": len(members),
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
    result = merge_output_participation(project, apply=apply, actor=actor)
    if apply and (result["created"] or result["updated"]):
        record_business_operation(
            actor=actor,
            action="project.output_personnel_reconciled",
            object_type="project_output_personnel",
            object_id=project.pk,
            after={key: result[key] for key in ("project_id", "created", "updated", "skipped")},
        )
    return result
