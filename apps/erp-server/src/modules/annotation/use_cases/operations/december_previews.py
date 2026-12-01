"""Publish unsubmitted December calculations without creating a submitted weekly report."""

import logging
from datetime import timedelta
from types import SimpleNamespace

from django.db import InterfaceError, OperationalError, transaction

from ...models import PositionCostRecalculationTarget, Project
from .december_costs import CUTOVER, DECEMBER, JANUARY, LAST_SUCCESS
from .sources import calculate_report

logger = logging.getLogger(__name__)


def unsubmitted_report(project, week):
    return SimpleNamespace(
        pk=None,
        project=project,
        project_id=project.pk,
        week_start=week,
        first_submitted_at=None,
        checked_quantity=None,
        subsidy=None,
        extra_cost=None,
        version=0,
        desired_version=0,
    )


def schedule_december_preview(target_id):
    from ...tasks import recalculate_december_preview_task

    try:
        recalculate_december_preview_task.delay(target_id)
    except Exception:
        logger.warning("December preview dispatch pending target=%s", target_id)


@transaction.atomic
def recalculate_december_preview(target_id):
    # Serialize with label/rate invalidation, which also locks the project before its targets.
    project_id = PositionCostRecalculationTarget.objects.values_list("project_id", flat=True).get(
        pk=target_id
    )
    Project.objects.select_for_update().only("pk").get(pk=project_id)
    target = (
        PositionCostRecalculationTarget.objects.select_for_update(of=("self",))
        .select_related("project")
        .get(pk=target_id)
    )
    if target.preview_status != "PENDING":
        return target.preview_status
    if PositionCostRecalculationTarget.objects.filter(
        project_id=project_id,
        week_start=target.week_start,
        job__kind="MONTHLY_LABEL",
        pk__gt=target.pk,
    ).exists():
        target.preview_status = "SUPERSEDED"
        target.save(update_fields=["preview_status"])
        return target.preview_status
    try:
        with transaction.atomic():
            result = calculate_report(
                unsubmitted_report(target.project, target.week_start),
                include_cost_detail=True,
                include_calculation_rows=True,
            )
            # A source can be retired after discovery, leaving only non-December details.
            for line in result["cost_detail"]["rows"]:
                line["work_date"] = str(line["work_date"])
                line["week_start"] = str(line["week_start"])
            target.preview_result = result
            target.preview_status = "SUCCEEDED"
            target.save(update_fields=["preview_result", "preview_status"])
    except (OperationalError, InterfaceError):
        raise
    except Exception:
        logger.warning("December preview calculation failed target=%s", target_id)
        target.preview_status = "FAILED"
        target.save(update_fields=["preview_status"])
    return target.preview_status


def failed_preview_results(previews, today):
    keys = {
        (r.project_id, r.week_start)
        for r in previews
        if r.week_start < JANUARY and r.week_start + timedelta(days=6) >= DECEMBER
    }
    if today < CUTOVER or not keys:
        return {}
    targets = (
        PositionCostRecalculationTarget.objects.filter(
            job__kind="MONTHLY_LABEL",
            project_id__in={pk for pk, _ in keys},
            week_start__in={week for _, week in keys},
        )
        .exclude(preview_status="")
        .order_by("project_id", "week_start", "-pk")
    )
    latest = targets.distinct("project_id", "week_start").values_list(
        "project_id", "week_start", "preview_status"
    )
    failed = {
        (pk, week) for pk, week, status in latest if (pk, week) in keys and status == "FAILED"
    }
    if not failed:
        return {}
    results = {key: {"issues": ["calculation:failed"]} for key in failed}
    previous = targets.filter(
        preview_status="SUCCEEDED",
        project_id__in={pk for pk, _ in failed},
        week_start__in={week for _, week in failed},
    ).distinct("project_id", "week_start")
    for pk, week, result in previous.values_list("project_id", "week_start", "preview_result"):
        if (pk, week) in failed and result is not None:
            results[(pk, week)] = {**result, "issues": [*result.get("issues", []), LAST_SUCCESS]}
    return results
