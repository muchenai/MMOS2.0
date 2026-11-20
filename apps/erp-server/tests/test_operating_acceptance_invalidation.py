from datetime import date
from types import SimpleNamespace

import pytest

from modules.annotation.use_cases.operations.recalculation import operating_report_computation


def test_legacy_effective_quantity_cache_is_pending():
    report = SimpleNamespace(
        result={"source_snapshot": {"position_cost_identity": True}, "output_value": "10"},
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        computed_at=None,
        week_start=date(2026, 11, 6),
    )
    result = operating_report_computation(report)
    assert result["calculation_status"] == "PENDING"
    assert result["output_value"] == "10"
    assert any(issue["code"] == "OUTPUT_EFFECTIVE_QUANTITY_PENDING" for issue in result["issues"])


def test_acceptance_transition_invalidates_existing_project_reports(mocker):
    from modules.annotation.use_cases.operations import recalculation

    invalidate = mocker.patch.object(recalculation, "invalidate_operating_sources")
    batch = SimpleNamespace(project_id=17, status="ACCEPTED")
    recalculation.invalidate_acceptance_output(batch, "PROCESSING")
    invalidate.assert_called_once_with(project_id=17)
    invalidate.reset_mock()
    batch.status = "VOIDED"
    recalculation.invalidate_acceptance_output(batch, "ACCEPTED")
    invalidate.assert_called_once_with(project_id=17)
    invalidate.reset_mock()
    recalculation.invalidate_acceptance_output(batch, "EDITING")
    invalidate.assert_not_called()


def test_current_effective_quantity_cache_stays_current():
    report = SimpleNamespace(
        result={
            "source_snapshot": {"position_cost_identity": True, "business_effective_quantities": []}
        },
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        computed_at=None,
    )
    assert operating_report_computation(report)["calculation_status"] == "SUCCEEDED"


def test_legacy_result_does_not_hide_failed_recalculation():
    report = SimpleNamespace(
        result={"source_snapshot": {"position_cost_identity": True}, "output_value": "10"},
        calculation_status="FAILED",
        calculation_version=1,
        desired_version=2,
        computed_at=None,
        error_code="calculation_failed",
    )
    assert operating_report_computation(report)["calculation_status"] == "FAILED"


@pytest.mark.django_db
def test_acceptance_change_advances_cached_report_version(settings):
    from django.utils import timezone
    from tests.test_operating_weekly_reports import setup as report_setup

    from modules.annotation.models import OperatingWeeklyReport
    from modules.annotation.use_cases.operations.recalculation import invalidate_acceptance_output

    actor, _, _, _, _, project, _ = report_setup.__wrapped__(settings)
    report = OperatingWeeklyReport.objects.create(
        created_by=actor,
        first_submitted_at=timezone.now(),
        project=project,
        week_start=date(2026, 11, 6),
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
    )
    invalidate_acceptance_output(
        SimpleNamespace(project_id=project.pk, status="ACCEPTED"), "PROCESSING"
    )
    report.refresh_from_db()
    assert report.desired_version == 2
    assert report.calculation_status == "PENDING"
