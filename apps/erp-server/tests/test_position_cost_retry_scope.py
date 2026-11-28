from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import grant_operation

from modules.payroll.tests.test_position_cost_commands import roster as roster

pytestmark = pytest.mark.django_db


def test_retry_rejects_position_moved_to_another_company(roster):
    from modules.organization.models import Organization
    from modules.payroll import services
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, person, company, position = roster
    grant_operation(person, "payroll.retry_position_cost_recalculation")
    request = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        company=company,
        position=position,
        request=request,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": None}],
        before_version="a",
        after_version="b",
        recalculation_status="FAILED",
    )
    other = Organization.objects.create(
        organization_code="retry-other", organization_name="Other", organization_type="COMPANY"
    )
    position.company = other
    position.save(update_fields=["company"])
    with pytest.raises(PermissionDenied):
        services.retry_position_cost_change_recalculation(actor, change.pk)
