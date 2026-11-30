"""经理交接周的归属、金额与详细周报只读边界。"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from django.utils import timezone
from tests.granular_helpers import activate_granular_permissions, grant_operation
from tests.test_operating_amount_permissions import snapshot
from tests.test_operating_weekly_reports import add_actual_week_source
from tests.test_operating_weekly_reports import setup as weekly_setup

from modules.annotation import services
from modules.annotation.models import (
    OperatingWeeklyReport,
    PersonnelScheduleEvidence,
    SchedulingProjectManagerPeriod,
)
from modules.annotation.use_cases.operations.manager_periods import ManagerSegment, manager_segments
from modules.annotation.use_cases.operations.periods import DateRange
from modules.annotation.use_cases.personnel_reconciliation import record_project_pm_change
from modules.iam.models import FeishuIdentity

setup = weekly_setup
pytestmark = pytest.mark.django_db
WEEK = date(2026, 11, 13)
HANDOFF = date(2026, 11, 16)
END = date(2026, 11, 19)


def reassign(project, owner, actor, monkeypatch):
    monkeypatch.setattr(
        "modules.annotation.use_cases.personnel_reconciliation.schedule_today", lambda: HANDOFF
    )
    previous = project.pm_id
    project.pm = owner
    project.version += 1
    project.save(update_fields=["pm", "version"])
    record_project_pm_change(project, {"pm_id": previous}, actor)


def weekly_report(actor, project, week):
    result = snapshot()
    result.update(output_value="50000", total_cost="10000", profit="40000")
    result["source_snapshot"].update(
        cutoff=(week + timedelta(days=6)).isoformat(), business_effective_quantities=True
    )
    result["daily"] = []
    for i in range(7):
        day = week + timedelta(days=i)
        working = day.weekday() < 5
        result["daily"].append(
            {
                "day": day.isoformat(),
                "value": "50000" if i == 0 else "0",
                "operating_allocated_value_exact": [10000 if working else 0, 1],
                "cost": "2000" if working else "0",
                "profit": "8000" if working else "0",
            }
        )
    return OperatingWeeklyReport.objects.create(
        project=project,
        week_start=week,
        first_submitted_at=timezone.now(),
        created_by=actor,
        idempotency_key=f"manager-report-{week}",
        checked_quantity="70",
        remarks="整周备注",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        result=result,
    )


def test_historical_report_is_day_scoped_and_read_only(setup, monkeypatch):
    pm, person, other, successor, pmo, project, _ = setup
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 27, 6, tzinfo=UTC))
    reassign(project, successor, pmo, monkeypatch)
    # 改派会作废旧快照：这里验证重算已成功后的可见范围。
    before = weekly_report(pm, project, WEEK - timedelta(weeks=1))
    handoff = weekly_report(pm, project, WEEK)
    after = weekly_report(other, project, WEEK + timedelta(weeks=1))
    detail = services.operating_report_detail(pm, handoff.pk)
    assert detail["output_value"] is not None, (
        detail["amount_permissions"],
        detail["issues"],
        detail["calculation_status"],
    )
    assert (Decimal(detail["output_value"]), Decimal(detail["total_cost"])) == (10000, 2000)
    assert detail["issues"][0]["code"] == "manager_period_subtotal"
    assert detail["can_edit"] is detail["can_comment"] is False
    assert (detail["remarks"], detail["checked_quantity"], detail["audit"]) == ("", "", [])
    assert detail["financial_summary"] is detail["calculation_detail"] is None
    assert services.operating_report_detail(pm, before.pk)["remarks"] == "整周备注"
    with pytest.raises(Http404):
        services.operating_report_detail(pm, after.pk)
    with pytest.raises((Http404, PermissionDenied)):
        services.update_operating_report(
            pm, handoff.pk, {"version": handoff.version, "remarks": "越界"}
        )
    with pytest.raises((Http404, PermissionDenied)):
        services.operating_finance_summary(pm, project.pk)
    page = services.operating_report_page(pm, project_id=project.pk, limit=1)
    assert page["total"] == 2 and page["items"][0]["id"] == handoff.pk
    assert (
        services.operating_report_page(pm, project_id=project.pk, pm_id=successor.pk)["total"] == 0
    )
    for manager, expected in ((person, (10000, 2000)), (successor, (40000, 8000))):
        page = services.operating_report_page(
            other, pm_id=manager.pk, project_id=project.pk, start=WEEK, end=END
        )
        assert page["total"] == 1
        row = page["items"][0]
        assert (Decimal(row["output_value"]), Decimal(row["total_cost"])) == expected
    assert services.operating_report_detail(other, handoff.pk)["remarks"] == "整周备注"


def test_historical_detail_api_applies_current_denials_and_redacts_metrics(setup, monkeypatch):
    pm, person, _, successor, pmo, project, _ = setup
    activate_granular_permissions()
    for key in ("reports", "value", "cost"):
        grant_operation(person, "annotation.view_operating_" + key, "self")
    grant_operation(person, "annotation.view_operating_cost", "self", effect="deny")
    reassign(project, successor, pmo, monkeypatch)
    report = weekly_report(pm, project, WEEK)
    client = Client()
    client.force_login(pm)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=pm).pk
    session["iam_auth_version"] = pm.auth_version
    session.save()
    url = f"/api/v1/annotation-projects/operations/reports/{report.pk}"
    response = client.get(url)
    assert response.status_code == 200, response.content
    data = response.json()
    assert Decimal(data["output_value"]) == 10000
    assert data["total_cost"] is data["profit"] is None
    assert data["can_edit"] is False
    grant_operation(person, "annotation.view_operating_reports", "self", effect="deny")
    assert client.get(url).status_code == 404


def test_unsubmitted_scope_uses_tenure_for_rows_preview_and_total(setup, monkeypatch):
    pm, person, other, successor, pmo, project, _ = setup
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 27, 6, tzinfo=UTC))
    reassign(project, successor, pmo, monkeypatch)
    next_week = WEEK + timedelta(weeks=1)
    previous_week = WEEK - timedelta(weeks=1)
    for day in (previous_week, WEEK, next_week):
        add_actual_week_source(other, project, day)
    # 完整历史周保留项目小计，逐人产量与工时仅在原有权限允许时显示。
    current_preview = services.operating_week_preview(other, project.pk, previous_week)
    assert current_preview["calculation_detail"]["rows"]
    historical_preview = services.operating_week_preview(pm, project.pk, previous_week)
    assert historical_preview["confirmation_status"] == "UNSUBMITTED"
    assert historical_preview["calculation_detail"] is None
    assert historical_preview["can_create"] is False
    page = services.operating_unsubmitted(
        pm, project_id=project.pk, start=WEEK, end=next_week, limit=1
    )
    assert page["total"] == 1 and page["items"][0]["week_start"] == WEEK
    preview = services.operating_week_preview(pm, project.pk, WEEK)
    assert preview["can_create"] is False and preview["calculation_detail"] is None
    assert preview["issues"][0]["code"] == "manager_period_subtotal"
    with pytest.raises(Http404):
        services.operating_week_preview(pm, project.pk, next_week)
    assert (
        services.operating_unsubmitted(
            other, pm_id=person.pk, project_id=project.pk, start=WEEK, end=next_week
        )["total"]
        == 1
    )


def test_segments_first_change_and_two_changes_on_handoff_day(setup, monkeypatch):
    pm, original, _, successor, pmo, project, _ = setup
    period = DateRange(WEEK, END)
    assert manager_segments([project], period)[project.pk] == [
        ManagerSegment(WEEK, END, original.pk)
    ]
    reassign(project, successor, pmo, monkeypatch)
    assert manager_segments([project], period)[project.pk] == [
        ManagerSegment(WEEK, HANDOFF - date.resolution, original.pk),
        ManagerSegment(HANDOFF, END, successor.pk),
    ]
    reassign(project, original, pm, monkeypatch)
    assert manager_segments([project], period)[project.pk] == [
        ManagerSegment(WEEK, END, original.pk)
    ]


def test_unknown_gaps_and_conflicting_intervals_do_not_grant_tenure(setup):
    pm, original, _, successor, _, project, _ = setup
    proof = PersonnelScheduleEvidence.objects.create(
        source_system="roster", source_key="scope", source_version="1", verified=True
    )
    for manager, begin, end in (
        (original, HANDOFF, HANDOFF + date.resolution),
        (successor, HANDOFF + date.resolution, END - date.resolution),
    ):
        SchedulingProjectManagerPeriod.objects.create(
            project=project,
            manager=manager,
            starts_on=begin,
            ends_on=end,
            evidence=proof,
            confirmed_by=pm,
        )
    segments = manager_segments([project], DateRange(WEEK, END))[project.pk]
    assert segments == [
        ManagerSegment(WEEK, HANDOFF - date.resolution, None),
        ManagerSegment(HANDOFF, HANDOFF, original.pk),
        ManagerSegment(HANDOFF + date.resolution, HANDOFF + date.resolution, None),
        ManagerSegment(END - date.resolution, END - date.resolution, successor.pk),
        ManagerSegment(END, END, None),
    ]
