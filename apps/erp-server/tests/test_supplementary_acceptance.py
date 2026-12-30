"""REQ-0053 F03: only existing deliveries of manually ended projects can be declared."""

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import bind_project_pmo, create_ready_actor, grant_operation
from tests.test_acceptance_single_approve import ctx as ctx
from tests.test_acceptance_single_approve import review, submit

from modules.annotation import services
from modules.annotation.models import ProjectQuote, ProjectRoleAssignment, ProjectStatusHistory
from modules.annotation.models.acceptance import AcceptanceEvent

pytestmark = pytest.mark.django_db


@pytest.fixture
def ended(ctx):
    bind_project_pmo(ctx.other_person)
    grant_operation(ctx.other_person, "annotation.close_project_manually")
    services.close_project_manually(
        ctx.pmo,
        ctx.project.pk,
        {
            "version": ctx.project.version,
            "reason": "提前结束",
            "idempotency_key": "manual-end",
        },
    )
    ctx.project.refresh_from_db()
    return ctx


def priced(ctx):
    return ProjectQuote.objects.create(
        project=ctx.project,
        status="SUCCEEDED",
        unit_price=10,
        pricing_method="计件",
        source="SUPPLEMENTARY",
        manual_closure=ctx.project.manual_closure,
        round=1,
        created_by=ctx.pmo,
        submitted_by=ctx.pmo,
        submitted_at=timezone.now(),
        is_legacy=False,
    )


def test_options_create_rework_and_final_keep_manual_end(ended):
    c = ended
    before = list(ProjectStatusHistory.objects.values())
    assert services.acceptance_project_options(c.pm)["count"] == 0
    assert not services.project_detail(c.pm, c.project.pk)["can_create_acceptance"]
    with pytest.raises(HttpError, match="PMO"):
        submit(c)
    quote = priced(c)
    assert services.acceptance_project_options(c.pm)["items"][0]["id"] == c.project.pk
    assert services.project_detail(c.pm, c.project.pk)["can_create_acceptance"]
    with pytest.raises(HttpError, match="数据量"):
        submit(c, key="zero", quantity_description="0")
    row = submit(c, final=True)
    with pytest.raises(HttpError, match="已有最终"):
        submit(c, key="second", final=True)
    returned = review(c.pmo, row, approve=False, reason="请补正")
    assert returned["status"] == "NEEDS_CHANGES"
    resubmitted = services.acceptance_submit(
        c.pm, row["acceptance_id"], {"version": returned["version"]}
    )
    assert review(c.pmo, resubmitted)["status"] == "ACCEPTED"
    c.project.refresh_from_db()
    assert c.project.status == "CLOSED"
    assert list(ProjectStatusHistory.objects.values()) == before
    assert services.acceptance_project_options(c.pm)["count"] == 0
    with pytest.raises(HttpError, match="不可新增"):
        submit(c, key="extra")
    for event in AcceptanceEvent.objects.filter(batch_id=row["acceptance_id"], action="SUBMIT"):
        assert event.after["manual_closure_id"] == c.project.manual_closure.pk
        assert event.after["quote_id"] == quote.pk


def test_existing_draft_requires_price_even_when_original_project_was_exempt(ctx):
    draft = services.acceptance_create(
        ctx.pm,
        {
            "project_id": ctx.project.pk,
            "idempotency_key": "before",
            "amount": "100",
            "is_final": False,
            "period_start": "2026-12-01",
            "period_end": "2026-12-02",
            "quantity_description": "120",
            "tax_basis": "EXCLUSIVE",
            "evidence_file_id": ctx.evidence.pk,
        },
    )
    bind_project_pmo(ctx.other_person)
    grant_operation(ctx.other_person, "annotation.close_project_manually")
    services.close_project_manually(
        ctx.pmo,
        ctx.project.pk,
        {
            "version": ctx.project.version,
            "idempotency_key": "end",
            "reason": "项目停止",
        },
    )
    pk = draft["acceptance_id"]
    assert not services.acceptance_detail(ctx.pm, pk)["can_submit"]
    with pytest.raises(HttpError, match="PMO"):
        services.acceptance_submit(ctx.pm, pk, {"version": draft["version"]})
    priced(ctx)
    assert services.acceptance_detail(ctx.pm, pk)["can_submit"]
    assert (
        services.acceptance_submit(ctx.pm, pk, {"version": draft["version"]})["status"]
        == "SUBMITTED"
    )


@pytest.mark.parametrize(("role", "allowed"), [("PA", True), ("QA", False)])
def test_delegate_after_manual_end(ended, settings, role, allowed):
    c = ended
    priced(c)
    grant_operation(c.person, "annotation.delegate_project_member_acceptance", "self")
    actor, person = create_ready_actor(settings, suffix="supplement" + role)
    assignment = ProjectRoleAssignment.objects.create(project=c.project, role=role, person=person)
    if not allowed:
        with pytest.raises(PermissionDenied):
            submit(c, actor=actor)
        assignment.permission_overrides = {"acceptance": True}
        assignment.save(update_fields=["permission_overrides"])
    assert services.acceptance_project_options(actor)["count"] == 1
    row = submit(c, actor=actor)
    assert row["status"] == "SUBMITTED"
    assert not row["can_approve"]


def test_unfinished_old_final_does_not_block_a_new_final(ended):
    ended.batch.is_final = True
    ended.batch.save(update_fields=["is_final"])
    priced(ended)
    assert submit(ended, final=True)["status"] == "SUBMITTED"


def test_effective_final_remains_a_settled_fact_after_manual_close(ended):
    ended.batch.is_final = True
    ended.batch.status = "ACCEPTED"
    ended.batch.save(update_fields=["is_final", "status"])
    priced(ended)
    assert services.acceptance_project_options(ended.pm)["count"] == 0
    with pytest.raises(HttpError, match="不可新增"):
        submit(ended, final=True)
