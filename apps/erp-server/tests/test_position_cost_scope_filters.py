from datetime import date

import pytest
from tests.test_operating_sources_db import add_week_detail

pytest_plugins = ["tests.test_operating_sources_db"]
pytestmark = pytest.mark.django_db


def test_same_name_other_company_fact_is_not_affected(data):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact
    from modules.hr.models import Person
    from modules.organization.models import Organization, Position

    _, company, project, config = data
    person = project.pm
    person.company = company
    person.save(update_fields=["company"])
    person.position.company = company
    person.position.save(update_fields=["company"])
    original = add_week_detail(data, date(2026, 10, 1))
    other_company = Organization.objects.create(
        organization_code="impact-other", organization_name="Other", organization_type="COMPANY"
    )
    other_position = Position.objects.create(
        position_code="impact-other",
        position_name=person.position.position_name,
        company=other_company,
    )
    other_person = Person.objects.create(
        employee_no="impact-other",
        name="Other",
        company=other_company,
        position=other_position,
        person_type="INTERNAL",
    )
    ProjectOutputFact.objects.create(
        project=project,
        last_job=original.last_job,
        logical_source_id=config.logical_source_id,
        source_version=config.version,
        source_record_key="other",
        business_key="other",
        person_key="other",
        person=other_person,
        person_type="INTERNAL",
        work_date=original.work_date,
    )
    original.delete()
    result = services.preview_position_cost_impact(
        position_id=person.position_id,
        company_id=company.pk,
        intervals=[{"start": "2026-10-01", "end": "2026-11-01"}],
    )
    assert result["affected_project_count"] == 0
    assert result["unsubmitted_week_count"] == 0
