"""Rekey current observations and observed work types without rebinding people."""

from collections import defaultdict
from datetime import datetime
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

from ..models import PersonnelOutputObservation, ProjectOutputFact, ProjectOutputParticipation
from .output_normalization import digest
from .personnel_reconciliation import _observation_source_key


class LinkConflict(ValueError):
    """The group no longer has the observed links, or a destination is occupied."""


def _observations(moves, *, lock):
    keys = {move[key] for move in moves for key in ("before", "after")}
    rows = PersonnelOutputObservation.objects.select_related("evidence").filter(
        current=True, source_key__in=keys
    )
    if lock:
        rows = rows.select_for_update()
    return {row.source_key: row for row in rows.order_by("pk")}


def _observation_version(row):
    if row is None:
        return None
    return digest(
        [
            row.pk,
            row.evidence_id,
            row.processing_version,
            row.processed,
            row.reason,
            row.person_id,
            row.evidence.verified,
            row.evidence.snapshot,
        ]
    )


def _participation_version(link):
    return digest(
        [
            link.project_id,
            link.logical_source_id,
            link.person_id,
            link.external_subject_id,
            link.first_job_id,
            link.last_job_id,
            link.first_work_date.isoformat(),
            link.last_work_date.isoformat(),
            link.relation_review_state,
        ]
    )


def _other_work_types(link, labels, renamed_ids):
    return (
        ProjectOutputFact.objects.filter(
            project_id=link.project_id,
            logical_source_id=link.logical_source_id,
            person_id=link.person_id,
            external_subject_id=link.external_subject_id,
            record_kind="DETAIL",
            work_type__in=labels,
        )
        .exclude(pk__in=renamed_ids)
        .values_list("work_type", flat=True)
        .distinct()
    )


def plan_links(facts, replacements, *, lock=False):
    """Preview one group. Use the fact's actual binding, including manual splits."""
    moves = []
    renames = defaultdict(dict)
    renamed_ids = []
    for fact in facts:
        if fact.pk not in replacements:
            continue
        new_type, new_record_key = replacements[fact.pk]
        if fact.source_record_key != new_record_key:
            target = SimpleNamespace(
                project_id=fact.project_id,
                logical_source_id=fact.logical_source_id,
                source_record_key=new_record_key,
            )
            moves.append(
                {
                    "fact_id": fact.pk,
                    "before": _observation_source_key(fact),
                    "after": _observation_source_key(target),
                }
            )
        if fact.work_type != new_type and (fact.person_id or fact.external_subject_id):
            renamed_ids.append(fact.pk)
            identity = (
                fact.project_id,
                fact.logical_source_id,
                fact.person_id,
                fact.external_subject_id,
            )
            renames[identity][fact.work_type] = new_type

    observed = _observations(moves, lock=lock)
    for move in moves:
        row = observed.get(move["before"])
        if move["after"] in observed or (
            row and row.evidence.snapshot.get("fact_id") != move["fact_id"]
        ):
            raise LinkConflict("人员核对记录冲突")
        move["version"] = _observation_version(row)

    tags = []
    for (project, source, person, subject), mapping in renames.items():
        scope = dict(
            project_id=project,
            logical_source_id=source,
            person_id=person,
            external_subject_id=subject,
        )
        links = ProjectOutputParticipation.objects.filter(**scope)
        if lock:
            links = links.select_for_update()
        link = links.first()
        if not link:
            continue
        old_labels = set(link.work_types).intersection(mapping)
        # A pending conflict on another day may still own the old label.
        labels = set(link.work_types) - old_labels
        labels.update(_other_work_types(link, old_labels, renamed_ids))
        labels.update(mapping[label] for label in old_labels)
        # A middle day can depend on both labels even when it changes neither.
        tags.append(
            {
                "pk": link.pk,
                "before": link.work_types,
                "after": link.work_types if labels == set(link.work_types) else sorted(labels),
                "before_at": link.updated_at.isoformat(),
                "version": _participation_version(link),
            }
        )
    return {"observations": moves, "participations": tags, "renamed_ids": renamed_ids}


@transaction.atomic
def apply_links(plan, *, rollback=False):
    """Caller holds the project lock. Persist the returned plan for reverse-order rollback."""
    old, new = ("after", "before") if rollback else ("before", "after")
    if rollback and len(plan["renamed_ids"]) > len(plan["participations"]):
        # Older journals omitted unchanged links. Never restore an alias against
        # an existing participation whose state the journal cannot verify.
        scopes = (
            ProjectOutputFact.objects.filter(pk__in=plan["renamed_ids"])
            .values("project_id", "logical_source_id", "person_id", "external_subject_id")
            .distinct()
        )
        recorded = [tag["pk"] for tag in plan["participations"]]
        for scope in scopes:
            if ProjectOutputParticipation.objects.filter(**scope).exclude(pk__in=recorded).exists():
                raise LinkConflict("项目参与记录缺少回退快照")
    observed = _observations(plan["observations"], lock=True)
    for move in plan["observations"]:
        row = observed.get(move[old])
        if move[new] in observed or _observation_version(row) != move["version"]:
            raise LinkConflict("人员核对记录已变化")
        if row:
            # The publication snapshot may back a prior review. Keep that evidence intact.
            row.source_key = move[new]
            row.save(update_fields=["source_key"])
    for tag in plan["participations"]:
        link = ProjectOutputParticipation.objects.select_for_update().filter(pk=tag["pk"]).first()
        if (
            not link
            or link.updated_at != datetime.fromisoformat(tag[old + "_at"])
            or link.work_types != tag[old]
            or _participation_version(link) != tag["version"]
        ):
            raise LinkConflict("项目参与记录已变化")
        if tag["before"] == tag["after"]:
            tag["after_at"] = tag["before_at"]
            continue
        if rollback:
            # A skipped rollback on another day can still need the full label.
            removed = set(tag["after"]) - set(tag["before"])
            if _other_work_types(link, removed, plan["renamed_ids"]).exists():
                raise LinkConflict("其他明细仍使用该工作类型")
        else:
            tag["after_at"] = timezone.now().isoformat()
        ProjectOutputParticipation.objects.filter(pk=link.pk).update(
            work_types=tag[new], updated_at=datetime.fromisoformat(tag[new + "_at"])
        )
    return plan
