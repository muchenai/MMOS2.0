"""Exercise event DTOs using actual domain snapshot writers."""

from decimal import Decimal

import pytest

pytest_plugins = ["tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db


def test_project_history_real_update_snapshots(ctx):
    from modules.annotation import services
    from modules.assistant.services import command_specs

    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    services.update_project(
        ctx.actor, ctx.project.pk, {"version": ctx.project.version, "remarks": "真实历史"}
    )
    original = services.project_history(ctx.actor, ctx.project.pk)
    projected = (
        command_specs()["project.history"]
        .output_schema.model_validate(original)
        .model_dump(mode="json")
    )
    operation = projected["operations"][-1]
    assert operation["after"]["remarks"] == "真实历史"
    assert operation["before"]["started_on"] is None
    assert operation["after"]["pa_ids"] == []


@pytest.mark.parametrize("workflow", [1, 2])
def test_acceptance_real_event_snapshots(ctx, workflow):
    from modules.annotation import services
    from modules.annotation.models import AcceptanceBatch
    from modules.annotation.use_cases.acceptances import _event, _snapshot
    from modules.assistant.services import command_specs

    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    batch = AcceptanceBatch.objects.create(
        project=ctx.project,
        sequence=1,
        title="真实验收事件",
        delivery_scope="交付",
        amount=Decimal("12.30"),
        recorded_by=ctx.actor,
        workflow_version=workflow,
    )
    before = _snapshot(batch)
    batch.title = "变更后"
    batch.save(update_fields=["title"])
    _event(ctx.actor, batch, "UPDATE", before)
    original = services.acceptance_detail(ctx.actor, batch.pk)
    projected = (
        command_specs()["acceptance.get"]
        .output_schema.model_validate(original)
        .model_dump(mode="json")
    )
    event = projected["revisions"][0]
    assert event["before"]["title"] == "真实验收事件"
    assert event["after"]["title"] == "变更后"
    assert event["after"]["amount"] == "12.30"
    assert event["after"]["confirmed_on"] is None
    assert event["after"]["is_final"] is False
