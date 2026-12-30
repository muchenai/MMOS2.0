"""Precise, read-only position cost impact discovery."""

from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db.models import F, Q
from django.utils import timezone

from modules.annotation.models import OperatingWeeklyReport, ProjectOutputFact, ProjectOutputSyncJob
from modules.hr.services import operating_position_projection
from modules.organization.models import Position

from ..output_person_types import classify_output_person
from .monthly_pricing import GRADE_START
from .periods import PeriodKind, resolve_operating_periods
from .sources import (
    fact_has_current_attempt,
    job_blocks_date,
    job_has_current_locator,
    job_read_source,
)
from .week_scope import current_source_detail_filter


def _intervals(intervals):
    result = []
    for interval in intervals:
        start = date.fromisoformat(interval["start"])
        end = date.fromisoformat(interval["end"]) if interval.get("end") else None
        if end is not None and end <= start:
            raise ValueError("Invalid half-open interval")
        result.append((start, end))
    return result


def _position_cost_targets(
    *, position_id, company_id, intervals, today=None, include_unmapped=False, scope_keys=None
):
    """Return exact qualifying project/Friday keys and blocked fact count internally."""
    spans = _intervals(intervals)
    if (
        not include_unmapped
        and not Position.objects.filter(
            pk=position_id, company_id=company_id, company__organization_type="COMPANY"
        ).exists()
    ):
        raise ValueError("Invalid position/company ownership")
    today = today or timezone.localdate(timezone.now(), timezone=ZoneInfo("Asia/Shanghai"))
    dates = Q(pk__in=[])
    for start, end in spans:
        part = Q(work_date__gte=start)
        if end:
            part &= Q(work_date__lt=end)
        dates |= part
    projects = Q()
    if scope_keys is not None:
        projects = Q(pk__in=[])
        for project_id, week in scope_keys:
            projects |= Q(
                project_id=project_id, work_date__gte=week, work_date__lt=week + timedelta(days=7)
            )
    dates &= Q(work_date__lt=GRADE_START)
    facts = list(
        ProjectOutputFact.objects.filter(
            projects,
            current_source_detail_filter(),
            dates,
            project__is_legacy=False,
            person__isnull=False,
            work_date__lte=today,
        )
        .select_related("project__projectoutputconfiguration")
        .order_by("pk")
    )
    people = sorted({fact.person_id for fact in facts})
    roles = {}
    for offset in range(0, len(people), 5000):
        roles.update(operating_position_projection(people[offset : offset + 5000]))
    facts = [
        fact
        for fact in facts
        if (
            include_unmapped
            or (
                roles.get(fact.person_id, {}).get("position_id") == position_id
                and roles.get(fact.person_id, {}).get("company_id") == company_id
            )
        )
        and classify_output_person(fact, roles[fact.person_id].get("person_type")).kind
        == "internal"
    ]
    current, blocked = current_cost_facts(facts)
    keys = {
        (
            fact.project_id,
            resolve_operating_periods(
                PeriodKind.WEEK, selected_date=fact.work_date, today=today
            ).query_range.start,
        )
        for fact in current
    }
    return keys, blocked


def current_cost_facts(facts):
    if not facts:
        return [], 0
    project_ids = {fact.project_id for fact in facts}
    first, last = min(f.work_date for f in facts), max(f.work_date for f in facts)
    jobs = defaultdict(list)
    for job in (
        ProjectOutputSyncJob.objects.filter(
            project_id__in=project_ids,
            logical_source_id=F("project__projectoutputconfiguration__logical_source_id"),
            source_version=F("project__projectoutputconfiguration__version"),
            date_from__lte=last,
            date_to__gte=first,
        )
        .prefetch_related("row_errors")
        .order_by("requested_at", "pk")
    ):
        if job_read_source(job):
            jobs[job.project_id].append(job)
    current, blocked = [], 0
    for fact in facts:
        latest = next(
            (
                job
                for job in reversed(jobs[fact.project_id])
                if job.date_from <= fact.work_date <= job.date_to
            ),
            None,
        )
        config = fact.project.projectoutputconfiguration
        if not (
            fact.source_version == config.version
            and fact_has_current_attempt(fact, latest)
            and job_has_current_locator(latest, config)
            and not job_blocks_date(latest, list(latest.row_errors.all()), fact.work_date)
        ):
            blocked += 1
            continue
        current.append(fact)
    return current, blocked


def preview_position_cost_impact(*, position_id, company_id, intervals):
    keys, blocked = _position_cost_targets(
        position_id=position_id, company_id=company_id, intervals=intervals
    )
    reports = (
        set(
            OperatingWeeklyReport.objects.filter(
                project_id__in={key[0] for key in keys}, week_start__in={key[1] for key in keys}
            ).values_list("project_id", "week_start")
        )
        & keys
    )
    return {
        "affected_project_count": len({project_id for project_id, _ in keys}),
        "saved_report_count": len(reports),
        "unsubmitted_week_count": len(keys - reports),
        "blocked_source_count": blocked,
    }


def _change_digest(change):
    import hashlib
    import json

    scope = {
        key: change[key]
        for key in (
            "change_id",
            "position_id",
            "company_id",
            "intervals",
            "before_version",
            "after_version",
        )
    }
    return hashlib.sha256(
        json.dumps(scope, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def invalidate_position_cost_changes(*, change_ids):
    """Finalize exactly one persisted payroll receipt as one project/week union."""
    from django.db import transaction

    from modules.annotation.models import (
        PositionCostRecalculation,
        PositionCostRecalculationTarget,
        Project,
    )
    from modules.payroll.services import position_cost_finalization_batch

    from .recalculation import schedule_operating_report_recalculation
    from .work_items import reconcile_unsubmitted_position_cost_week, sync_operating_work_item

    with transaction.atomic():
        changes = position_cost_finalization_batch(change_ids)
        if not changes:
            return {"saved_report_count": 0, "unsubmitted_week_count": 0}
        prior = {
            str(row.change_id): row
            for row in PositionCostRecalculation.objects.select_for_update().filter(
                change_id__in=[c["change_id"] for c in changes]
            )
        }
        for change in changes:
            job = prior.get(change["change_id"])
            if job and job.scope_digest != _change_digest(change):
                raise ValueError("Persisted change scope differs from prior finalization")
        if prior and len(prior) != len(changes):
            raise ValueError("Incomplete previously finalized batch")
        if prior:
            keys = set(
                PositionCostRecalculationTarget.objects.filter(job__in=prior.values()).values_list(
                    "project_id", "week_start"
                )
            )
            reports = set(
                PositionCostRecalculationTarget.objects.filter(
                    job__in=prior.values(), report__isnull=False
                ).values_list("project_id", "week_start")
            )
            return {
                "saved_report_count": len(reports),
                "unsubmitted_week_count": len(keys - reports),
            }
        memberships, blocked = {}, {}
        for change in changes:
            keys, count = _position_cost_targets(
                position_id=change["position_id"],
                company_id=change["company_id"],
                intervals=change["intervals"],
            )
            memberships[change["change_id"]] = keys
            blocked[change["change_id"]] = count
        keys = set().union(*memberships.values())
        list(
            Project.objects.select_for_update()
            .filter(pk__in={key[0] for key in keys})
            .order_by("pk")
        )
        reports = {
            (r.project_id, r.week_start): r
            for r in OperatingWeeklyReport.objects.select_for_update()
            .filter(
                project_id__in={key[0] for key in keys}, week_start__in={key[1] for key in keys}
            )
            .select_related("project")
            .order_by("pk")
            if (r.project_id, r.week_start) in keys
        }
        for report in reports.values():
            report.desired_version += 1
            report.calculation_status = "PENDING"
            report.error_code = ""
            report.save(update_fields=["desired_version", "calculation_status", "error_code"])
            sync_operating_work_item(report)
            transaction.on_commit(lambda pk=report.pk: schedule_operating_report_recalculation(pk))
        unsubmitted = {
            (project_id, week): reconcile_unsubmitted_position_cost_week(project_id, week)
            for project_id, week in sorted(keys - reports.keys())
        }
        for change in changes:
            own_keys = memberships[change["change_id"]]
            job = PositionCostRecalculation.objects.create(
                change_id=change["change_id"],
                scope_digest=_change_digest(change),
                kind="COST_CHANGE",
                generation=change["recalculation_generation"],
                status="PENDING"
                if own_keys
                else ("NOT_REQUIRED" if not change["intervals"] else "SUCCEEDED"),
                summary={
                    "affected_project_count": len({k[0] for k in own_keys}),
                    "saved_report_count": len(own_keys & reports.keys()),
                    "unsubmitted_week_count": len(own_keys - reports.keys()),
                    "blocked_source_count": blocked[change["change_id"]],
                },
            )
            PositionCostRecalculationTarget.objects.bulk_create(
                [
                    PositionCostRecalculationTarget(
                        job=job,
                        project_id=key[0],
                        week_start=key[1],
                        report=reports.get(key),
                        desired_version=reports[key].desired_version if key in reports else None,
                        work_item_reconciled=True
                        if key in reports
                        else unsubmitted[key]["reconciled"],
                        reconciliation_attempts=0
                        if key in reports or unsubmitted[key]["reconciled"]
                        else 1,
                    )
                    for key in sorted(own_keys)
                ]
            )
        return {
            "saved_report_count": len(reports),
            "unsubmitted_week_count": len(keys - reports.keys()),
        }


def position_cost_recalculation_status(*, change_ids):
    from modules.annotation.models import PositionCostRecalculation
    from modules.payroll.services import set_position_cost_change_recalculation

    result = []
    jobs = PositionCostRecalculation.objects.filter(change_id__in=change_ids).prefetch_related(
        "targets__report"
    )
    for job in jobs:
        statuses = []
        for target in job.targets.all():
            report = target.report
            if not target.work_item_reconciled:
                statuses.append("FAILED" if target.reconciliation_attempts >= 3 else "PENDING")
            elif report is None and target.preview_status:
                statuses.append(target.preview_status)
            elif report is None or (
                report.calculation_status == "SUCCEEDED"
                and report.calculation_version == report.desired_version
                and report.calculation_version >= target.desired_version
            ):
                statuses.append("SUCCEEDED")
            elif report.calculation_status == "FAILED":
                statuses.append("FAILED")
            elif report.calculation_status == "RUNNING":
                statuses.append("RUNNING")
            else:
                statuses.append("PENDING")
        status = (
            (
                "FAILED"
                if "FAILED" in statuses
                else "RUNNING"
                if "RUNNING" in statuses
                else "PENDING"
                if "PENDING" in statuses
                else "SUCCEEDED"
            )
            if statuses
            else "SUCCEEDED"
            if job.kind == "CUTOVER" and job.summary.get("done")
            else job.status
        )
        if job.kind == "CUTOVER" and not job.summary.get("done") and status == "SUCCEEDED":
            status = "PENDING"
        error_code = (
            "WORK_ITEM_RECONCILIATION_FAILED"
            if any(
                not target.work_item_reconciled and target.reconciliation_attempts >= 3
                for target in job.targets.all()
            )
            else "CALCULATION_FAILED"
            if status == "FAILED"
            else ""
        )
        updates = PositionCostRecalculation.objects.filter(pk=job.pk, generation=job.generation)
        if status not in {"SUCCEEDED", "NOT_REQUIRED"}:
            updates = updates.exclude(status__in=["SUCCEEDED", "NOT_REQUIRED"])
        updates.update(status=status, error_code=error_code, updated_at=timezone.now())
        if job.kind == "COST_CHANGE":
            set_position_cost_change_recalculation(
                change_id=job.change_id,
                generation=job.generation,
                status=status,
                summary=job.summary,
                error_code=error_code,
            )
        result.append({"change_id": str(job.change_id), "status": status, "summary": job.summary})
    return result


def recover_position_cost_recalculations(*, limit=100):
    """Recover committed receipts and re-dispatch unfinished current report versions."""
    import logging

    from modules.annotation import services
    from modules.annotation.models import PositionCostRecalculationTarget
    from modules.payroll.services import position_cost_changes_pending_finalization

    from .recalculation import schedule_operating_report_recalculation

    recovered = 0
    for ids in position_cost_changes_pending_finalization(limit=limit):
        from modules.payroll.services import get_position_cost_change

        generations = {
            change_id: get_position_cost_change(change_id)["recalculation_generation"]
            for change_id in ids
        }
        try:
            services.invalidate_position_cost_changes(change_ids=ids)
            _recover_unsubmitted_targets(change_ids=ids, limit=limit)
            services.position_cost_recalculation_status(change_ids=ids)
            reports = (
                PositionCostRecalculationTarget.objects.filter(
                    job__change_id__in=ids, report__calculation_status="PENDING"
                )
                .order_by("report_id")
                .values_list("report_id", flat=True)
                .distinct()
            )
            for report_id in reports:
                schedule_operating_report_recalculation(report_id)
            recovered += 1
        except Exception:
            logging.getLogger(__name__).warning("Position cost recovery failed")
            from modules.payroll.services import fail_position_cost_finalization

            fail_position_cost_finalization(generations=generations)
    from modules.payroll.services import (
        pending_position_cost_mapping_intents,
        position_cost_mapping_intent,
    )

    for digest in pending_position_cost_mapping_intents(limit=limit):
        intent = None
        try:
            intent = position_cost_mapping_intent(mapping_digest=digest)
            mappings = [
                dict(
                    position_id=row["position_id"],
                    company_id=row["company_id"],
                    month=row["month"].isoformat(),
                )
                for row in intent["targets"]
            ]
            services.invalidate_position_cost_mapping(
                mapping_digest=digest, mappings=mappings, generation=intent["generation"]
            )
            recovered += 1
        except Exception:
            logging.getLogger(__name__).warning("Position cost mapping recovery failed")
            from modules.payroll.services import record_position_cost_mapping_failure

            if intent is not None:
                record_position_cost_mapping_failure(
                    mapping_digest=digest, generation=intent["generation"]
                )
    from .december_previews import schedule_december_preview

    for target_id in (
        PositionCostRecalculationTarget.objects.filter(preview_status="PENDING")
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    ):
        schedule_december_preview(target_id)
    _recover_unsubmitted_targets(limit=limit)
    from modules.annotation.models import PositionCostRecalculation

    # Reconcile published evidence in bounded round-robin order. CUTOVER scan
    # completion is distinct from completion of its captured report targets.
    job_ids = list(
        PositionCostRecalculation.objects.filter(
            Q(kind__in=["MAPPING", "MONTHLY_LABEL"])
            | Q(kind="CUTOVER", summary__done=True)
            | Q(kind="COST_CHANGE", status="FAILED"),
            status__in=["PENDING", "RUNNING", "FAILED"],
        )
        .order_by("updated_at", "pk")
        .values_list("change_id", flat=True)[:limit]
    )
    if job_ids:
        services.position_cost_recalculation_status(change_ids=job_ids)
    return {"recovered_batches": recovered}


def retry_position_cost_recalculation(*, change_id, generation):
    """Retry captured targets without re-invalidating versions."""
    from django.db import transaction

    from modules.annotation.models import PositionCostRecalculation

    from .recalculation import schedule_operating_report_recalculation

    with transaction.atomic():
        job = PositionCostRecalculation.objects.select_for_update().get(change_id=change_id)
        if generation <= job.generation:
            raise ValueError("Retry generation must advance")
        job.targets.filter(work_item_reconciled=False).update(reconciliation_attempts=0)
        job.generation = generation
        job.status = (
            "PENDING"
            if job.targets.exists() or (job.kind == "CUTOVER" and not job.summary.get("done"))
            else "SUCCEEDED"
        )
        job.error_code = ""
        job.save(update_fields=["generation", "status", "error_code", "updated_at"])
        ids = list(
            job.targets.filter(report__isnull=False)
            .order_by("report_id")
            .values_list("report_id", flat=True)
        )
        reports = (
            OperatingWeeklyReport.objects.select_for_update().filter(pk__in=ids).order_by("pk")
        )
        for report in reports:
            if report.calculation_status == "FAILED" or (
                report.calculation_status == "SUCCEEDED"
                and report.calculation_version != report.desired_version
            ):
                report.calculation_status = "PENDING"
                report.error_code = ""
                report.save(update_fields=["calculation_status", "error_code"])
            if report.calculation_status == "PENDING":
                transaction.on_commit(
                    lambda pk=report.pk: schedule_operating_report_recalculation(pk)
                )
    return {"change_id": str(job.change_id), "status": "PENDING", "generation": generation}


def invalidate_position_cost_mapping(*, mapping_digest, mappings, generation):
    """Finalize a persisted mapping intent once, including unchanged monetary values."""
    import hashlib
    import json
    from uuid import NAMESPACE_URL, uuid5

    from django.db import transaction

    from modules.annotation.models import (
        PositionCostRecalculation,
        PositionCostRecalculationTarget,
        Project,
    )
    from modules.payroll.services import (
        finish_position_cost_mapping_intent,
        position_cost_mapping_intent,
    )

    from .recalculation import schedule_operating_report_recalculation
    from .work_items import reconcile_unsubmitted_position_cost_week, sync_operating_work_item

    with transaction.atomic():
        intent = position_cost_mapping_intent(mapping_digest=mapping_digest, lock=True)
        if intent["generation"] != generation or intent["status"] not in {"PENDING", "FINALIZED"}:
            raise ValueError("Stale mapping generation")
        expected = [
            dict(
                position_id=row["position_id"],
                company_id=row["company_id"],
                month=row["month"].isoformat(),
            )
            for row in intent["targets"]
        ]

        def key(row):
            return row["position_id"], row["company_id"], row["month"]

        if sorted(mappings, key=key) != sorted(expected, key=key):
            raise ValueError("Mapping scope does not match persisted intent")
        scope = hashlib.sha256(
            json.dumps(
                intent["targets"], sort_keys=True, default=str, separators=(",", ":")
            ).encode()
        ).hexdigest()
        change_id = uuid5(NAMESPACE_URL, "mmos:position-cost-mapping:" + mapping_digest)
        job = (
            PositionCostRecalculation.objects.select_for_update()
            .filter(change_id=change_id)
            .first()
        )
        if job:
            if job.scope_digest != scope or job.kind != "MAPPING":
                raise ValueError("Mapping scope differs from prior finalization")
            finish_position_cost_mapping_intent(
                mapping_digest=mapping_digest, generation=generation
            )
            return job.summary
        keys, blocked = set(), 0
        for row in intent["targets"]:
            found, count = _position_cost_targets(
                position_id=row["position_id"],
                company_id=row["company_id"],
                intervals=[
                    {
                        "start": row["month"].isoformat(),
                        "end": row["end"].isoformat() if row["end"] else None,
                    }
                ],
            )
            keys.update(found)
            blocked += count
        list(
            Project.objects.select_for_update()
            .filter(pk__in={key[0] for key in keys})
            .order_by("pk")
        )
        reports = {
            (row.project_id, row.week_start): row
            for row in OperatingWeeklyReport.objects.select_for_update()
            .filter(
                project_id__in={key[0] for key in keys}, week_start__in={key[1] for key in keys}
            )
            .select_related("project")
            .order_by("pk")
            if (row.project_id, row.week_start) in keys
        }
        for report in reports.values():
            report.desired_version += 1
            report.calculation_status = "PENDING"
            report.error_code = ""
            report.save(update_fields=["desired_version", "calculation_status", "error_code"])
            sync_operating_work_item(report)
            transaction.on_commit(lambda pk=report.pk: schedule_operating_report_recalculation(pk))
        unsubmitted = {
            (project_id, week): reconcile_unsubmitted_position_cost_week(project_id, week)
            for project_id, week in sorted(keys - reports.keys())
        }
        summary = {
            "affected_project_count": len({key[0] for key in keys}),
            "saved_report_count": len(reports),
            "unsubmitted_week_count": len(keys - reports.keys()),
            "blocked_source_count": blocked,
        }
        job = PositionCostRecalculation.objects.create(
            change_id=change_id,
            scope_digest=scope,
            kind="MAPPING",
            status="PENDING" if keys else "SUCCEEDED",
            summary=summary,
        )
        PositionCostRecalculationTarget.objects.bulk_create(
            [
                PositionCostRecalculationTarget(
                    job=job,
                    project_id=key[0],
                    week_start=key[1],
                    report=reports.get(key),
                    desired_version=reports[key].desired_version if key in reports else None,
                    work_item_reconciled=True if key in reports else unsubmitted[key]["reconciled"],
                    reconciliation_attempts=0
                    if key in reports or unsubmitted[key]["reconciled"]
                    else 1,
                )
                for key in sorted(keys)
            ]
        )
        finish_position_cost_mapping_intent(mapping_digest=mapping_digest, generation=generation)
        return summary


def invalidate_legacy_position_cost_snapshots(*, cutover_id, limit=100):
    """Bounded cursor across old saved snapshots; only proven internal facts are targeted."""
    import hashlib
    from uuid import NAMESPACE_URL, UUID, uuid5

    from django.db import transaction

    from modules.annotation.models import (
        PositionCostRecalculation,
        PositionCostRecalculationTarget,
        Project,
    )

    from .recalculation import schedule_operating_report_recalculation
    from .work_items import sync_operating_work_item

    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Invalid cutover limit")
    cutover_id = str(UUID(str(cutover_id)))
    change_id = uuid5(NAMESPACE_URL, "mmos:position-cost-cutover:" + cutover_id)
    digest = hashlib.sha256(cutover_id.encode()).hexdigest()
    with transaction.atomic():
        job, _ = PositionCostRecalculation.objects.get_or_create(
            change_id=change_id,
            defaults={
                "scope_digest": digest,
                "kind": "CUTOVER",
                "summary": {"cursor": 0, "done": False},
            },
        )
        job = PositionCostRecalculation.objects.select_for_update().get(pk=job.pk)
        if job.scope_digest != digest or job.kind != "CUTOVER":
            raise ValueError("Cutover identity conflict")
        if job.summary.get("done"):
            return job.summary
        cursor = job.summary.get("cursor", 0)
        candidates = list(
            OperatingWeeklyReport.objects.filter(pk__gt=cursor)
            .exclude(result={})
            .filter(
                Q(result__source_snapshot__position_cost_identity__isnull=True)
                | Q(result__source_snapshot__position_cost_identity=None)
                | Q(result__source_snapshot__position_cost_identity=False)
            )
            .order_by("pk")
            .values_list("pk", "project_id", "week_start")[:limit]
        )
        if not candidates:
            job.summary = {"cursor": cursor, "done": True}
            job.save(update_fields=["summary", "updated_at"])
            return job.summary
        scope = {(project_id, week) for _, project_id, week in candidates}
        first = min(week for _, week in scope)
        last = max(week for _, week in scope) + timedelta(days=7)
        keys, _ = _position_cost_targets(
            position_id=None,
            company_id=None,
            intervals=[{"start": first.isoformat(), "end": last.isoformat()}],
            include_unmapped=True,
            scope_keys=scope,
        )
        list(
            Project.objects.select_for_update()
            .filter(pk__in={key[0] for key in keys})
            .order_by("pk")
        )
        reports = (
            OperatingWeeklyReport.objects.select_for_update()
            .filter(
                pk__in=[pk for pk, project_id, week in candidates if (project_id, week) in keys]
            )
            .select_related("project")
            .order_by("pk")
        )
        for report in reports:
            if (report.result.get("source_snapshot") or {}).get("position_cost_identity"):
                continue
            if job.targets.filter(
                project_id=report.project_id, week_start=report.week_start
            ).exists():
                continue
            report.desired_version += 1
            report.calculation_status = "PENDING"
            report.error_code = ""
            report.save(update_fields=["desired_version", "calculation_status", "error_code"])
            sync_operating_work_item(report)
            PositionCostRecalculationTarget.objects.create(
                job=job,
                project_id=report.project_id,
                week_start=report.week_start,
                report=report,
                desired_version=report.desired_version,
                work_item_reconciled=True,
            )
            transaction.on_commit(lambda pk=report.pk: schedule_operating_report_recalculation(pk))
        job.summary = {"cursor": candidates[-1][0], "done": len(candidates) < limit}
        job.save(update_fields=["summary", "updated_at"])
        return job.summary


def _recover_unsubmitted_targets(*, limit, change_ids=None):
    from django.db import transaction

    from modules.annotation.models import PositionCostRecalculationTarget, Project

    from .work_items import reconcile_unsubmitted_position_cost_week

    rows = PositionCostRecalculationTarget.objects.filter(
        work_item_reconciled=False, reconciliation_attempts__lt=3
    )
    if change_ids is not None:
        rows = rows.filter(job__change_id__in=change_ids)
    pending = list(rows.order_by("pk").values_list("pk", "project_id", "week_start")[:limit])
    for target_id, project_id, week in pending:
        with transaction.atomic():
            Project.objects.select_for_update().get(pk=project_id)
            evidence = reconcile_unsubmitted_position_cost_week(project_id, week)
            PositionCostRecalculationTarget.objects.filter(
                pk=target_id, work_item_reconciled=False, reconciliation_attempts__lt=3
            ).update(
                work_item_reconciled=evidence["reconciled"],
                report_id=evidence["report_id"],
                desired_version=evidence["desired_version"],
                reconciliation_attempts=F("reconciliation_attempts") + 1,
            )


def retry_position_cost_identity_job(*, kind, identity):
    """Advance the trusted mapping/cutover job and retry its existing targets."""
    from uuid import NAMESPACE_URL, UUID, uuid5

    from django.db import transaction

    from modules.annotation.models import PositionCostRecalculation

    if kind == "MAPPING":
        if not isinstance(identity, str) or len(identity) != 64:
            raise ValueError("Invalid mapping identity")
        key = "mmos:position-cost-mapping:" + identity
    elif kind == "CUTOVER":
        key = "mmos:position-cost-cutover:" + str(UUID(str(identity)))
    else:
        raise ValueError("Invalid identity job kind")
    with transaction.atomic():
        job = PositionCostRecalculation.objects.select_for_update().get(
            change_id=uuid5(NAMESPACE_URL, key), kind=kind
        )
        if job.status not in {"PENDING", "RUNNING", "FAILED"}:
            raise ValueError("Identity job does not need retry")
        return retry_position_cost_recalculation(
            change_id=job.change_id, generation=job.generation + 1
        )


def list_monthly_label_recalculations(*, status=None, page=1, limit=20):
    """F09: 列出并同步 MONTHLY_LABEL 类项目成本异步重算任务状态与失败明细。"""
    from modules.annotation.models import PositionCostRecalculation

    qs = PositionCostRecalculation.objects.filter(kind="MONTHLY_LABEL").order_by(
        "-created_at", "-pk"
    )
    # 同步当前可见范围内的未终态任务状态，确保 FAILED/SUCCEEDED 实时可见
    recent_ids = list(
        qs.filter(status__in=["PENDING", "RUNNING", "FAILED"]).values_list("change_id", flat=True)[
            :200
        ]
    )
    if recent_ids:
        position_cost_recalculation_status(change_ids=recent_ids)

    if status:
        qs = qs.filter(status=status)
    total = qs.count()
    offset = max(0, (page - 1) * limit)
    jobs = list(qs.prefetch_related("targets__report", "targets__project")[offset : offset + limit])

    items = []
    for job in jobs:
        target_rows = []
        failed_projects = []
        for target in job.targets.all():
            report = target.report
            if not target.work_item_reconciled:
                t_status = "FAILED" if target.reconciliation_attempts >= 3 else "PENDING"
                t_error = "WORK_ITEM_RECONCILIATION_FAILED" if t_status == "FAILED" else ""
            elif report is None and target.preview_status:
                t_status = target.preview_status
                t_error = "PREVIEW_FAILED" if t_status == "FAILED" else ""
            elif report is not None:
                t_status = report.calculation_status
                t_error = report.error_code or ""
            else:
                t_status = "SUCCEEDED"
                t_error = ""
            if t_status == "FAILED":
                failed_projects.append(target.project_id)
            target_rows.append(
                {
                    "project_id": target.project_id,
                    "project_name": target.project.project_name if target.project_id else "",
                    "week_start": target.week_start.isoformat(),
                    "report_id": target.report_id,
                    "status": t_status,
                    "error_code": t_error,
                }
            )
        items.append(
            {
                "change_id": str(job.change_id),
                "status": job.status,
                "generation": job.generation,
                "error_code": job.error_code or "",
                "affected_project_ids": sorted({t["project_id"] for t in target_rows}),
                "failed_project_ids": sorted(set(failed_projects)),
                "saved_report_count": int(job.summary.get("saved_report_count", 0)),
                "unsubmitted_week_count": int(job.summary.get("unsubmitted_week_count", 0)),
                "targets": target_rows,
                "created_at": job.created_at.isoformat(),
                "updated_at": job.updated_at.isoformat(),
            }
        )
    return {"total": total, "page": page, "limit": limit, "items": items}


def retry_monthly_label_recalculation(*, change_id):
    """F09 (AC18): 幂等重试 MONTHLY_LABEL 项目成本重算任务，保留失败期间上次成功汇总。"""
    from django.db import transaction
    from ninja.errors import HttpError

    from modules.annotation.models import PositionCostRecalculation

    from .december_previews import schedule_december_preview
    from .recalculation import schedule_operating_report_recalculation

    with transaction.atomic():
        job = (
            PositionCostRecalculation.objects.select_for_update()
            .filter(change_id=change_id, kind="MONTHLY_LABEL")
            .first()
        )
        if job is None:
            raise HttpError(404, "未找到对应的成本级别重算任务")
        # 先从最新 target/report 刷新一次状态，避免陈旧缓存阻断真实失败项重试
        position_cost_recalculation_status(change_ids=[job.change_id])
        job.refresh_from_db()
        if job.status not in {"FAILED", "PENDING", "RUNNING"}:
            raise HttpError(409, "该重算任务已完成，无需重试")

        job.targets.filter(work_item_reconciled=False).update(reconciliation_attempts=0)
        job.generation += 1
        job.status = "PENDING" if job.targets.exists() else "SUCCEEDED"
        job.error_code = ""
        job.save(update_fields=["generation", "status", "error_code", "updated_at"])

        preview_target_ids = list(
            job.targets.filter(report__isnull=True, preview_status="FAILED").values_list(
                "pk", flat=True
            )
        )
        if preview_target_ids:
            job.targets.filter(pk__in=preview_target_ids).update(preview_status="PENDING")
            for target_pk in preview_target_ids:
                transaction.on_commit(lambda pk=target_pk: schedule_december_preview(pk))

        report_ids = list(
            job.targets.filter(report__isnull=False)
            .order_by("report_id")
            .values_list("report_id", flat=True)
        )
        reports = (
            OperatingWeeklyReport.objects.select_for_update()
            .filter(pk__in=report_ids)
            .order_by("pk")
        )
        for report in reports:
            if report.calculation_status == "FAILED" or (
                report.calculation_status == "SUCCEEDED"
                and report.calculation_version != report.desired_version
            ):
                report.calculation_status = "PENDING"
                report.error_code = ""
                report.save(update_fields=["calculation_status", "error_code"])
            if report.calculation_status == "PENDING":
                transaction.on_commit(
                    lambda pk=report.pk: schedule_operating_report_recalculation(pk)
                )
    return {
        "change_id": str(job.change_id),
        "status": job.status,
        "generation": job.generation,
        "error_code": "",
    }
