from decimal import Decimal

import pytest
from ninja.errors import HttpError
from tests.test_acceptance_v2 import BASE, action, post, setup_v2

from modules.annotation.models import AcceptanceBatch
from modules.annotation.use_cases.acceptance_tax import validate_tax
from modules.audit.models import BusinessOperation


@pytest.mark.parametrize(
    ("basis", "tax", "amount", "valid"),
    [
        (None, None, "100", False),
        ("EXCLUSIVE", None, "0", True),
        ("EXCLUSIVE", "0", "100", False),
        ("INCLUSIVE", None, "106000", False),
        ("INCLUSIVE", "6000", "106000", True),
        ("INCLUSIVE", "0", "100", True),
        ("INCLUSIVE", "0", "0", False),
        ("INCLUSIVE", "-1", "100", False),
        ("INCLUSIVE", "100", "100", False),
    ],
)
def test_tax_limits(basis, tax, amount, valid):
    args = (basis, Decimal(tax) if tax is not None else None, Decimal(amount))
    if valid:
        validate_tax(*args, required=True)
    else:
        with pytest.raises(HttpError) as error:
            validate_tax(*args, required=True)
        assert error.value.status_code == 422


@pytest.fixture
def tax_batch(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    return setup_v2(amount="106000.00")


@pytest.mark.django_db
def test_missing_tax_blocks_submission_and_legacy_task_can_be_completed(tax_batch):
    pmo, pm, _, row, payload = tax_batch
    draft = post(pm, BASE, {**payload, "tax_basis": None, "idempotency_key": "untaxed"}).json()
    assert action(pm, draft, "submit").status_code == 422
    submitted = action(pm, row, "submit").json()
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    AcceptanceBatch.objects.filter(pk=batch.pk).update(tax_basis=None)
    assert action(pmo, submitted, "review", approve=True).status_code == 422
    assert not batch.events.filter(action="TAX_CONFIRM").exists()
    approved = action(
        pmo, submitted, "review", approve=True, tax_basis="INCLUSIVE", tax_amount="6000"
    )
    assert approved.status_code == 200, approved.content
    assert Decimal(approved.json()["net_amount"]) == Decimal("100000")
    snapshot = batch.events.get(action="APPROVE").after["billing_snapshot"]
    assert snapshot["tax_basis"] == "INCLUSIVE"
    assert Decimal(snapshot["tax_amount"]) == Decimal("6000")
    assert snapshot["tax_confirmed_by_id"] == int(pmo.session["_auth_user_id"])


@pytest.mark.django_db
def test_historical_correction_is_versioned_idempotent_and_audited(tax_batch):
    pmo, pm, _, row, _ = tax_batch
    submitted = action(pm, row, "submit").json()
    accepted = action(pmo, submitted, "review", approve=True).json()
    batch = AcceptanceBatch.objects.get(pk=row["acceptance_id"])
    AcceptanceBatch.objects.filter(pk=batch.pk).update(
        tax_basis=None, tax_confirmed_by=None, tax_confirmed_at=None
    )
    correction = dict(
        tax_basis="INCLUSIVE", tax_amount="6000.00", reason="补录原单", idempotency_key="history"
    )
    assert action(pm, accepted, "tax-corrections", **correction).status_code == 403
    assert (
        action(pmo, accepted, "tax-corrections", **(correction | {"reason": " "})).status_code
        == 422
    )
    for _ in range(2):
        response = action(pmo, accepted, "tax-corrections", **correction)
        assert response.status_code == 200, response.content
        assert response.json()["approved_at"] == accepted["approved_at"]
        assert Decimal(response.json()["net_amount"]) == Decimal("100000.00")
    assert (
        action(
            pmo, accepted, "tax-corrections", **(correction | {"tax_amount": "6001"})
        ).status_code
        == 409
    )
    assert (
        action(
            pmo, accepted, "tax-corrections", **(correction | {"idempotency_key": "new"})
        ).status_code
        == 409
    )
    event = batch.events.get(action="TAX_CORRECT")
    assert event.before["net_amount"] is None
    assert event.after["net_amount"] == "100000.00"
    assert (
        BusinessOperation.objects.filter(
            action="acceptance.tax_correct", object_id=str(batch.pk), reason="补录原单"
        ).count()
        == 1
    )


@pytest.mark.django_db
@pytest.mark.parametrize("case", ["allowed", "unqualified", "denied", "outside", "submitter"])
def test_granular_tax_correction_uses_current_reviewer_and_project_scope(settings, case):
    from django.contrib.auth.models import Group
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import grant_operation

    from granular_settlement_helpers import create_settlement_context
    from modules.annotation import services
    from modules.iam.models import AuthorizationBinding, ProjectAuthorizationPolicy, RoleProfile

    ctx = create_settlement_context(settings)
    assert not ctx.actor.is_superuser
    ctx.batch.status = "ACCEPTED"
    ctx.batch.submitted_by = ctx.actor if case == "submitter" else ctx.other
    ctx.batch.save(update_fields=["status", "submitted_by"])
    grant_operation(ctx.person, "annotation.view_acceptance", "all")
    grant_operation(ctx.person, "annotation.approve_acceptance", "self")
    if case != "unqualified":
        role = RoleProfile.objects.create(group=Group.objects.create(name="税额审核"))
        ProjectAuthorizationPolicy.objects.create(
            pk=1, role=role, department=ctx.person.organization
        )
        AuthorizationBinding.objects.create(role=role, target_type="person", person=ctx.person)
    if case == "denied":
        grant_operation(ctx.person, "annotation.approve_acceptance", "self", effect="deny")
    if case == "outside":
        ctx.project.pm = ctx.other_person
        ctx.project.save(update_fields=["pm"])

    data = dict(
        version=1,
        tax_basis="INCLUSIVE",
        tax_amount="6.00",
        reason="原单",
        idempotency_key="correction",
    )
    detail = services.acceptance_detail(ctx.actor, ctx.batch.pk)
    assert detail["can_correct_tax"] is (case == "allowed")
    if case == "allowed":
        result = services.correct_acceptance_tax(ctx.actor, ctx.batch.pk, data)
        assert Decimal(result["net_amount"]) == Decimal("94.00")
        assert result["tax_confirmed_by_id"] == ctx.actor.pk
    else:
        with pytest.raises(PermissionDenied):
            services.correct_acceptance_tax(ctx.actor, ctx.batch.pk, data)
        ctx.batch.refresh_from_db()
        assert ctx.batch.version == 1 and ctx.batch.tax_amount is None
        assert not ctx.batch.events.exists()
        assert not BusinessOperation.objects.filter(action="acceptance.tax_correct").exists()
