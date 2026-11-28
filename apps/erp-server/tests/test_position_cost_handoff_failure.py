from uuid import uuid4

import pytest

from modules.payroll.tests.test_position_cost_commands import roster as roster
from modules.payroll.tests.test_position_cost_mapping import admin as admin

pytestmark = pytest.mark.django_db


def test_failed_handoff_is_visible_and_requires_explicit_retry(
    roster, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.tests.test_position_cost_commands import command

    actor, _, _, position = roster

    def fail(**kwargs):
        raise ValueError("private source detail")

    monkeypatch.setattr(annotation, "invalidate_position_cost_changes", fail)
    commands = [command(position)]
    preview = payroll.preview_position_cost_batch(actor, commands)
    with django_capture_on_commit_callbacks(execute=True):
        result = payroll.apply_position_cost_batch(
            actor, commands, preview_digest=preview["digest"], idempotency_key=uuid4()
        )
    change_id = result["groups"][0]["change_id"]
    change = payroll.get_position_cost_change(change_id)
    assert change["recalculation_status"] == "FAILED"
    assert change["recalculation_error_code"] == "FINALIZATION_FAILED"
    assert not payroll.position_cost_changes_pending_finalization(limit=10)


def test_mapping_handoff_has_finite_recovery_and_authorized_retry(
    admin, monkeypatch, django_capture_on_commit_callbacks
):
    from modules.annotation import services as annotation
    from modules.payroll import services as payroll
    from modules.payroll.models import PositionCostMappingRequest
    from modules.payroll.tests.test_position_cost_mapping import cost, position

    position()
    cost()

    def fail(**kwargs):
        raise ValueError("private")

    monkeypatch.setattr(annotation, "invalidate_position_cost_mapping", fail)
    preview = payroll.preview_position_cost_mapping(actor=admin)
    with django_capture_on_commit_callbacks(execute=True):
        payroll.apply_position_cost_mapping(actor=admin, preview_digest=preview["digest"])
    intent = PositionCostMappingRequest.objects.get(digest=preview["digest"])
    assert intent.attempts == 1 and intent.status == "PENDING"
    for _ in range(5):
        annotation.recover_position_cost_recalculations(limit=10)
    intent.refresh_from_db()
    assert intent.attempts == 3 and intent.status == "FAILED"
    payroll.retry_position_cost_mapping_finalization(actor=admin, mapping_digest=preview["digest"])
    intent.refresh_from_db()
    assert intent.attempts == 0 and intent.status == "PENDING"
