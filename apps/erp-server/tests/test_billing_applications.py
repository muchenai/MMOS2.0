from decimal import Decimal

import pytest
from tests.test_acceptance_groups import ready_group
from tests.test_acceptance_v2 import action, post

from modules.annotation.models import AcceptanceBatch, ProjectWorkItem

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects/billing-applications"


@pytest.fixture(autouse=True)
def configure(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def accepted_pair():
    pmo, pm, project, other, first, second, _ = ready_group()
    from modules.annotation.models import CustomerCompany

    CustomerCompany.objects.filter(pk=project.company_id).update(
        full_name="测试客户有限公司", taxpayer_id="TEST-BUYER-001"
    )
    approved = []
    for row in (first, second):
        response = action(pmo, row, "review", approve=True, reason="审核通过")
        assert response.status_code == 200, response.content
        approved.append(response.json())
    return pmo, pm, project, other, approved


def application_payload(rows, key="application-one"):
    return {
        "items": [{"acceptance_id": r["acceptance_id"], "version": r["version"]} for r in rows],
        "idempotency_key": key,
        "reason": "安排本期开票",
    }


def test_approval_waits_for_pmo_application_before_finance_work():
    from modules.annotation.models import AcceptanceApprovalGroup, AcceptanceBillingRequest

    pmo, _, _, _, rows = accepted_pair()
    assert not AcceptanceApprovalGroup.objects.exists()
    assert AcceptanceBillingRequest.objects.count() == 2
    assert not ProjectWorkItem.objects.filter(audience="FINANCE").exists()
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    assert Decimal(response.json()["total_amount"]) == Decimal("150.35")
    assert ProjectWorkItem.objects.filter(kind="BILLING_APPLICATION_FINANCE").count() == 1


def test_cancel_releases_reservation_but_retains_original_members():
    from modules.annotation.models import BillingApplicationMember

    pmo, _, _, _, rows = accepted_pair()
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    app = response.json()
    assert post(pmo, BASE, application_payload(rows, "duplicate")).status_code == 409
    cancelled = post(
        pmo,
        f"{BASE}/{app['id']}/cancel",
        {
            "version": app["version"],
            "reason": "拆分重提",
            "idempotency_key": "cancel-one",
        },
    )
    assert cancelled.status_code == 200, cancelled.content
    assert cancelled.json()["status"] == "CANCELLED"
    assert (
        BillingApplicationMember.objects.filter(application_id=app["id"], active=False).count() == 2
    )
    recreated = post(pmo, BASE, application_payload(rows[:1], "replacement"))
    assert recreated.status_code == 200, recreated.content


def test_application_stale_member_rolls_back_every_reservation():
    from modules.annotation.models import BillingApplication

    pmo, _, _, _, rows = accepted_pair()
    data = application_payload(rows)
    data["items"][1]["version"] += 1
    response = post(pmo, BASE, data)
    assert response.status_code == 409, response.content
    assert not BillingApplication.objects.exists()
    assert AcceptanceBatch.objects.filter(status="ACCEPTED").count() == 2


def test_pmo_application_replay_checks_content_and_pm_cannot_arrange():
    pmo, pm, _, _, rows = accepted_pair()
    payload = application_payload(rows)
    assert post(pm, BASE, payload).status_code in {403, 404}
    response = post(pmo, BASE, payload)
    assert response.status_code == 200, response.content
    replay = post(pmo, BASE, payload)
    assert replay.status_code == 200 and replay.json()["id"] == response.json()["id"]
    assert post(pmo, BASE, {**payload, "reason": "different"}).status_code == 409


def test_finance_return_retains_history_and_releases_all_members():
    pmo, _, _, _, rows = accepted_pair()
    created = post(pmo, BASE, application_payload(rows))
    assert created.status_code == 200, created.content
    app = created.json()
    url = f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/return"
    payload = {"version": app["version"], "reason": "请拆分", "idempotency_key": "return-one"}
    response = post(pmo, url, payload)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "RETURNED"
    assert post(pmo, url, payload).status_code == 200
    assert post(pmo, BASE, application_payload(rows, "recreated")).status_code == 200


def test_legacy_combined_approval_is_retired_without_mutating_acceptances():
    pmo, _, _, _, _, _, payload = ready_group()
    response = post(pmo, "/api/v1/annotation-projects/acceptance-groups/approve", payload)
    assert response.status_code == 409
    assert AcceptanceBatch.objects.filter(status="SUBMITTED").count() == 2


def test_positive_application_allows_finance_to_complete_buyer_identity():
    from modules.annotation.models import CustomerCompany

    pmo, _, project, _, rows = accepted_pair()
    CustomerCompany.objects.filter(pk=project.company_id).update(full_name="")
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    assert response.json()["company_confirmed_at"] is None


def test_finance_global_visibility_does_not_grant_pmo_arrangement():
    from tests.test_project_review import _actor

    _, _, _, _, rows = accepted_pair()
    finance = _actor(
        "ONLY-FINANCE",
        permissions=(
            "annotation.view_project",
            "annotation.manage_all_projects",
            "annotation.change_project",
            "annotation.view_settlement",
            "annotation.manage_settlement",
        ),
    )
    assert post(finance, BASE, application_payload(rows)).status_code == 403
    assert finance.get(BASE + "/candidates").status_code == 403


def test_all_member_visibility_applies_to_list_detail_and_cancel():
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission

    from modules.hr.models import Person

    pmo, pm, _, other, rows = accepted_pair()
    outsider = Person.objects.create(employee_no="OTHER-PM", name="其他经理")
    other.pm = outsider
    other.save(update_fields=["pm"])
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="manage_billing_applications"
        )
    )
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    app = response.json()
    listed = pm.get(BASE)
    assert listed.status_code == 200 and listed.json()["count"] == 0
    assert pm.get(f"{BASE}/{app['id']}").status_code == 403
    assert post(
        pm,
        f"{BASE}/{app['id']}/cancel",
        {
            "version": app["version"],
            "reason": "无权",
            "idempotency_key": "unauthorized-cancel",
        },
    ).status_code in {403, 404}


def test_zero_application_closes_without_fake_invoice():
    from tests.test_acceptance_v2 import setup_v2

    from modules.annotation.models import BillingApplicationMember, SettlementInvoice

    pmo, pm, _, row, _ = setup_v2(amount="0.00")
    submitted = action(pm, row, "submit").json()
    reviewed = action(pmo, submitted, "review", approve=True).json()
    response = post(pmo, BASE, application_payload([reviewed]))
    assert response.status_code == 200, response.content
    app = response.json()
    result = post(
        pmo,
        f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}/complete-zero",
        {
            "version": app["version"],
            "reason": "零金额无需开票",
            "idempotency_key": "zero",
        },
    )
    assert result.status_code == 200, result.content
    assert result.json()["status"] == "COMPLETED_ZERO"
    assert not SettlementInvoice.objects.exists()
    assert not BillingApplicationMember.objects.filter(
        application_id=app["id"], active=True
    ).exists()


def test_legacy_reconciliation_is_dry_run_and_preserves_membership():
    from django.contrib.auth import get_user_model

    from modules.annotation.models import (
        AcceptanceApprovalGroup,
        AcceptanceApprovalMember,
        AcceptanceGroupHandoff,
        BillingApplication,
    )
    from modules.annotation.services import reconcile_billing_applications

    pmo, _, project, _, rows = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    batches = list(AcceptanceBatch.objects.filter(pk__in=[r["acceptance_id"] for r in rows]))
    from modules.annotation.use_cases.customer_companies import basic_company_snapshot

    group = AcceptanceApprovalGroup.objects.create(
        customer_id=project.customer_id,
        company_id=project.company_id,
        company_snapshot=basic_company_snapshot(project.company),
        total_amount="150.35",
        approved_by=actor,
        approved_at=batches[0].approved_at,
        idempotency_key="historical-group",
        request_hash="0" * 64,
    )
    for batch in batches:
        event = batch.events.filter(action="APPROVE").get()
        AcceptanceApprovalMember.objects.create(
            group=group,
            batch=batch,
            amount=batch.amount,
            snapshot=event.after["billing_snapshot"],
            source_event=event,
        )
    legacy_work = ProjectWorkItem.objects.create(
        project=project,
        kind="ACCEPTANCE_GROUP_FINANCE",
        audience="FINANCE",
        source_key=f"acceptance-group:{group.pk}:finance",
        title="历史开票安排",
    )
    legacy_exception = ProjectWorkItem.objects.create(
        project=project,
        kind="ACCEPTANCE_GROUP_EXCEPTION",
        audience="PMO",
        source_key=f"acceptance-group:{group.pk}:exception",
        title="历史交接异常",
    )
    AcceptanceGroupHandoff.objects.create(
        group=group,
        status="FAILED",
        finance_work_item=legacy_work,
        exception_work_item=legacy_exception,
    )
    report = reconcile_billing_applications(None)
    assert report["groups"][0]["disposition"] == "READY"
    assert not BillingApplication.objects.exists()
    applied = reconcile_billing_applications(actor, apply=True)
    app = BillingApplication.objects.get(pk=applied["groups"][0]["application_id"])
    assert app.legacy_group_id == group.pk
    assert set(app.members.values_list("batch_id", flat=True)) == set(
        group.members.values_list("batch_id", flat=True)
    )
    assert group.members.count() == 2
    legacy_work.refresh_from_db()
    legacy_exception.refresh_from_db()
    assert legacy_work.status == legacy_exception.status == "RETIRED"


def test_legacy_single_reconciliation_waits_for_pmo_composition():
    from django.contrib.auth import get_user_model

    from modules.annotation.models import BillingApplication
    from modules.annotation.services import reconcile_billing_applications

    pmo, _, _, _, rows = accepted_pair()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    report = reconcile_billing_applications(actor, apply=True)
    assert {row["disposition"] for row in report["singles"]} == {"WAIT_PMO"}
    assert not BillingApplication.objects.exists()
    assert not ProjectWorkItem.objects.filter(audience="FINANCE", status="OPEN").exists()
    assert pmo.get(BASE + "/candidates").json()["count"] == len(rows)


def test_confirmed_v1_acceptance_can_enter_pmo_application_without_fabricated_approval():
    from django.utils import timezone
    from tests.test_staged_acceptance import seed_legacy_v1_batch

    from modules.annotation.models import AcceptanceBillingRequest, AcceptanceEvent
    from modules.annotation.use_cases.acceptances import _snapshot

    pmo, _, _, batch = seed_legacy_v1_batch(
        status="ACCEPTED",
        confirmed_on=timezone.localdate(),
        evidence_url="https://example.com/customer-confirmation",
    )
    pmo_user_id = pmo.session["_auth_user_id"]
    AcceptanceEvent.objects.create(
        batch=batch, action="APPROVE", recorded_by_id=pmo_user_id, before={}, after={}
    )
    AcceptanceEvent.objects.create(
        batch=batch,
        action="CONFIRM",
        recorded_by_id=pmo_user_id,
        before={},
        after=_snapshot(batch),
    )
    candidates = pmo.get(BASE + "/candidates")
    assert candidates.status_code == 200, candidates.content
    assert candidates.json()["count"] == 1
    confirmed = {"acceptance_id": batch.pk, "version": batch.version}
    response = post(pmo, BASE, application_payload([confirmed]))
    assert response.status_code == 200, response.content
    request = AcceptanceBillingRequest.objects.get(batch_id=batch.pk)
    assert request.source_event.action == "CONFIRM"
    assert request.batch.events.filter(action="APPROVE").count() == 1
    assert request.batch.approved_at is None


def test_unproven_v1_accepted_row_is_reported_for_review():
    from tests.test_staged_acceptance import seed_legacy_v1_batch

    from modules.annotation.services import reconcile_billing_applications

    pmo, _, _, batch = seed_legacy_v1_batch(status="ACCEPTED")
    report = reconcile_billing_applications(None)
    assert report["singles"][0]["disposition"] == "REVIEW_REQUIRED"
    assert pmo.get(BASE + "/candidates").json()["count"] == 0


def test_changed_target_is_visible_as_reconfirmation_without_losing_return_action():
    from modules.annotation.models import AcceptanceBillingRequest

    pmo, _, _, _, rows = accepted_pair()
    response = post(pmo, BASE, application_payload(rows))
    assert response.status_code == 200, response.content
    app = response.json()
    AcceptanceBillingRequest.objects.filter(batch_id=rows[0]["acceptance_id"]).update(
        current_target_amount="120.00"
    )
    result = pmo.get(f"/api/v1/annotation-projects/finance/billing-applications/{app['id']}")
    assert result.status_code == 200, result.content
    assert result.json()["needs_reconfirmation"] is True
    assert result.json()["can_create_invoice"] is False
    assert result.json()["can_return"] is True
