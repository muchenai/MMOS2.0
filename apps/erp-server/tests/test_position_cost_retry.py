from uuid import uuid4

import pytest
from django.core.exceptions import PermissionDenied
from tests.granular_helpers import grant_operation

from modules.payroll.tests.test_position_cost_commands import roster as roster
from modules.payroll.tests.test_position_cost_mapping import admin as admin

pytestmark = pytest.mark.django_db


def test_retry_requires_fresh_authority_and_uses_trusted_change(roster, monkeypatch):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.models import PositionCostBatchRequest, PositionCostChange

    actor, person, company, position = roster
    receipt = PositionCostBatchRequest.objects.create(actor=actor, key=uuid4(), payload_digest="x")
    change = PositionCostChange.objects.create(
        actor=actor,
        company=company,
        position=position,
        request=receipt,
        commands=[],
        before=[],
        after=[],
        intervals=[{"start": "2026-10-01", "end": None}],
        before_version="a",
        after_version="b",
        recalculation_status="FAILED",
    )
    calls = []
    monkeypatch.setattr(
        annotation,
        "retry_position_cost_recalculation",
        lambda **kw: calls.append(kw),
        raising=False,
    )
    with pytest.raises(PermissionDenied):
        payroll.retry_position_cost_change_recalculation(actor, change.pk)
    grant_operation(person, "payroll.retry_position_cost_recalculation")
    payroll.retry_position_cost_change_recalculation(actor, change.pk)
    assert calls == [{"change_id": str(change.pk), "generation": 2}]
    change.refresh_from_db()
    assert change.recalculation_status == "PENDING" and change.recalculation_generation == 2
    assert not payroll.set_position_cost_change_recalculation(
        change_id=change.pk, generation=1, status="FAILED"
    )


def test_mapping_handoff_includes_position_company_and_month(
    admin, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.tests.test_position_cost_mapping import cost, position

    selected = position()
    cost()
    calls = []
    monkeypatch.setattr(
        annotation, "invalidate_position_cost_mapping", lambda **kw: calls.append(kw), raising=False
    )
    preview = payroll.preview_position_cost_mapping(actor=admin)
    with django_capture_on_commit_callbacks(execute=True):
        payroll.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    assert calls == [
        {
            "mapping_digest": preview["digest"],
            "generation": 1,
            "mappings": [
                {
                    "position_id": selected.pk,
                    "company_id": selected.company_id,
                    "month": "2026-01-01",
                }
            ],
        }
    ]
