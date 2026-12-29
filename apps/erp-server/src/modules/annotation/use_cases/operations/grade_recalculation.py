"""Reprice affected project weeks of actual grade-priced internal work."""

from collections import defaultdict
from datetime import timedelta
from uuid import uuid4

from django.db import connection, transaction

from modules.hr.services import operating_position_projection

from ...models import (
    OperatingWeeklyReport,
    PositionCostRecalculation,
    PositionCostRecalculationTarget,
    Project,
    ProjectOutputFact,
)
from ..output_person_types import classify_output_person
from .dashboard import _today
from .december_previews import schedule_december_preview
from .monthly_pricing import GRADE_START, read_monthly_pricing
from .position_cost_impact import current_cost_facts
from .recalculation import schedule_operating_report_recalculation
from .sources import _hash
from .week_scope import current_source_detail_filter
from .work_items import reconcile_unsubmitted_position_cost_week, sync_operating_work_item


@transaction.atomic
def invalidate_costs(start_month, until_month, *, person_ids=None, grade=None):
    if start_month < GRADE_START or start_month.day != 1:
        raise ValueError("Invalid grade pricing month")
    if until_month is not None and (until_month.day != 1 or until_month <= start_month):
        raise ValueError("Invalid grade pricing end month")
    summary = {
        "affected_project_ids": [],
        "recalculation_id": None,
        "saved_report_count": 0,
        "unsubmitted_week_count": 0,
    }
    today = _today()
    if today < start_month:
        return summary
    people = None if person_ids is None else set(person_ids)
    # HR imports can invalidate several intervals inside one transaction. Keep project
    # row locking in one serialization order across both label and rate changes.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [2512028, 0])
    facts = ProjectOutputFact.objects.filter(
        current_source_detail_filter(),
        work_date__gte=GRADE_START,
        work_date__lte=today,
        project__is_legacy=False,
    ).exclude(work_type="培训")
    affected = facts.filter(work_date__gte=start_month)
    if until_month is not None:
        affected = affected.filter(work_date__lt=until_month)
    if people is not None:
        affected = affected.filter(person_id__in=people)
    project_ids = list(
        Project.objects.select_for_update()
        .filter(pk__in=affected.values("project_id"))
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    # Include the adjacent month's rows in a boundary week: the fingerprint
    # represents the entire project week, irrespective of which edit triggered it.
    first_week = start_month - timedelta(days=(start_month.weekday() - 4) % 7)
    last = min(today, until_month - timedelta(days=1)) if until_month else today
    last_day = last + timedelta(days=(3 - last.weekday()) % 7)
    all_facts = list(
        facts.filter(project_id__in=project_ids, work_date__range=(first_week, last_day))
        .select_related("project__projectoutputconfiguration")
        .order_by("pk")
    )
    ids = sorted({fact.person_id for fact in all_facts if fact.person_id})
    roles = {}
    for offset in range(0, len(ids), 5000):
        roles.update(operating_position_projection(ids[offset : offset + 5000]))
    current, _ = current_cost_facts(
        [
            fact
            for fact in all_facts
            if classify_output_person(fact, roles.get(fact.person_id, {}).get("person_type")).kind
            == "internal"
        ]
    )
    prices = read_monthly_pricing(current)
    groups = defaultdict(list)
    affected_keys = set()
    for fact in current:
        week = fact.work_date - timedelta(days=(fact.work_date.weekday() - 4) % 7)
        key = fact.project_id, week
        groups[key].append(fact)
        if not start_month <= fact.work_date <= last or (
            people is not None and fact.person_id not in people
        ):
            continue
        assignments, _ = prices[fact.work_date.replace(day=1)]
        if grade is None or assignments.get(fact.person_id, {}).get("label") == grade:
            affected_keys.add(key)
    groups = {key: groups[key] for key in sorted(affected_keys)}
    project_ids = sorted({project_id for project_id, _ in groups})
    summary["affected_project_ids"] = project_ids
    if not groups:
        return summary
    weeks = {week for _, week in groups}
    latest = {
        (target.project_id, target.week_start): target
        for target in PositionCostRecalculationTarget.objects.filter(
            project_id__in=project_ids,
            week_start__in=weeks,
            job__kind="MONTHLY_LABEL",
        )
        .select_related("job")
        .order_by("project_id", "week_start", "-pk")
        .distinct("project_id", "week_start")
    }
    changed = {}
    for (project_id, week), rows in groups.items():
        operands = []
        for fact in rows:
            labels, rates = prices[fact.work_date.replace(day=1)]
            label = labels.get(fact.person_id, {})
            name = label.get("label") or None
            special_rate = label.get("special_daily_rate")
            effective_rate = special_rate if special_rate is not None else rates.get(name)
            operands.append(
                (
                    fact.pk,
                    fact.person_id,
                    fact.last_job_id,
                    fact.updated_at,
                    name,
                    bool(label.get("pending")),
                    effective_rate,
                )
            )
        key = f"{project_id}/{week}"
        digest = _hash(operands)
        last = latest.get((project_id, week))
        if not last or last.job.summary["inputs"].get(key) != digest:
            changed[(project_id, week)] = digest
        else:
            summary["recalculation_id"] = str(last.job.change_id)
            if not last.report_id and last.preview_status == "FAILED":
                last.preview_status = "PENDING"
                last.save(update_fields=["preview_status"])
                transaction.on_commit(lambda pk=last.pk: schedule_december_preview(pk))
                PositionCostRecalculation.objects.filter(pk=last.job_id).update(
                    status="PENDING", error_code=""
                )
                summary["unsubmitted_week_count"] += 1
            if last.report_id and OperatingWeeklyReport.objects.filter(
                pk=last.report_id,
                calculation_status="FAILED",
                desired_version=last.desired_version,
            ).update(calculation_status="PENDING", error_code=""):
                transaction.on_commit(
                    lambda pk=last.report_id: schedule_operating_report_recalculation(pk)
                )
                PositionCostRecalculation.objects.filter(pk=last.job_id).update(
                    status="PENDING", error_code=""
                )
                summary["saved_report_count"] += 1
    if not changed:
        return summary
    change_id = uuid4()
    summary["recalculation_id"] = str(change_id)
    inputs = {f"{pk}/{week}": digest for (pk, week), digest in changed.items()}
    job = PositionCostRecalculation.objects.create(
        change_id=change_id,
        scope_digest=_hash(inputs),
        kind="MONTHLY_LABEL",
        summary={"inputs": inputs},
    )
    reports = {
        (r.project_id, r.week_start): r
        for r in OperatingWeeklyReport.objects.select_for_update()
        .filter(project_id__in=project_ids, week_start__in=weeks)
        .select_related("project")
        .order_by("pk")
    }
    for project_id, week in sorted(changed):
        report = reports.get((project_id, week))
        if report:
            report.desired_version += 1
            report.calculation_status = "PENDING"
            report.error_code = ""
            report.save(update_fields=["desired_version", "calculation_status", "error_code"])
            sync_operating_work_item(report)
            transaction.on_commit(lambda pk=report.pk: schedule_operating_report_recalculation(pk))
            reconciled = True
            summary["saved_report_count"] += 1
        else:
            evidence = reconcile_unsubmitted_position_cost_week(project_id, week)
            reconciled = evidence["reconciled"]
            summary["unsubmitted_week_count"] += 1
        target = PositionCostRecalculationTarget.objects.create(
            job=job,
            preview_status="" if report else "PENDING",
            project_id=project_id,
            week_start=week,
            report=report,
            desired_version=report.desired_version if report else None,
            work_item_reconciled=reconciled,
            reconciliation_attempts=0 if reconciled else 1,
        )
        if not report:
            transaction.on_commit(lambda pk=target.pk: schedule_december_preview(pk))
    job.summary.update(summary)
    job.save(update_fields=["summary"])
    return summary
