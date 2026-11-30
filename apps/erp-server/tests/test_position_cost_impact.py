from datetime import date

import pytest
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_preview_uses_exact_position_half_open_interval_and_current_source(data):
    from modules.annotation import services

    _, company, project, config = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    inside = add_week_detail(data, date(2026, 10, 1))
    inside.person_type = ""
    inside.save(update_fields=["person_type"])
    add_week_detail(data, date(2026, 11, 1))
    result = services.preview_position_cost_impact(
        position_id=person.position_id,
        company_id=company.pk,
        intervals=[{"start": "2026-10-01", "end": "2026-11-01"}],
    )
    assert result["affected_project_count"] == 1
    assert result["saved_report_count"] == 0
    assert result["unsubmitted_week_count"] == 1
    assert result["blocked_source_count"] == 0
    assert config.source_status == "CONFIGURED"


def test_targets_exclude_external_conflicts_and_stale_attempts(data):
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.annotation.use_cases.operations.position_cost_impact import _position_cost_targets

    actor, company, project, config = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    fact = add_week_detail(data, date(2026, 10, 1))
    external = ProjectOutputFact.objects.create(
        project=project,
        last_job=fact.last_job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="conflict",
        business_key="conflict",
        person_key="conflict",
        person=person,
        person_type="兼职",
        work_date=fact.work_date,
    )
    keys, blocked = _position_cost_targets(
        position_id=person.position_id,
        company_id=company.pk,
        intervals=[{"start": "2026-10-01", "end": "2026-11-01"}],
        today=date(2026, 11, 3),
    )
    assert keys == {(project.pk, date(2026, 9, 25))}
    assert blocked == 0
    assert external.pk
    ProjectOutputSyncJob.objects.create(
        project=project,
        actor=actor,
        date_from=fact.work_date,
        date_to=fact.work_date,
        source_version=config.version,
        logical_source_id=config.logical_source_id,
        status="FAILED",
        error_code="row_errors",
    )
    keys, blocked = _position_cost_targets(
        position_id=person.position_id,
        company_id=company.pk,
        intervals=[{"start": "2026-10-01", "end": "2026-11-01"}],
        today=date(2026, 11, 3),
    )
    assert keys == set()
    assert blocked == 1


def test_invalid_ownership_and_reversed_interval_are_rejected(data):
    from modules.annotation import services

    _, company, project, _ = data
    person = project.pm
    person.position.company = company
    person.position.save(update_fields=["company"])
    with pytest.raises(ValueError):
        services.preview_position_cost_impact(
            position_id=person.position_id,
            company_id=company.pk,
            intervals=[{"start": "2026-11-01", "end": "2026-10-01"}],
        )
    with pytest.raises(ValueError):
        services.preview_position_cost_impact(
            position_id=person.position_id,
            company_id=company.pk + 1000,
            intervals=[],
        )
