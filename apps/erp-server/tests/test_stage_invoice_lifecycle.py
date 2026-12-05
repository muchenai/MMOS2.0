import pytest
from ninja.errors import HttpError
from tests.billing_application_helpers import INVOICE_URL, arranged_invoice_payload
from tests.test_acceptance_v2 import action
from tests.test_rev7_acceptance import ready
from tests.test_rev7_group_invoices import approved_group, configure, post  # noqa: F401
from tests.test_rev7_maintenance import maintain, operating

from modules.annotation.models import AcceptanceBillingRequest, Project, ProjectStatusHistory

pytestmark = pytest.mark.django_db


def test_company_stage_approval_preserves_project_state():
    pmo, pm, project, row, _ = ready()
    submitted = action(pm, row, "submit")
    approved = action(pmo, submitted.json(), "review", approve=True)
    assert approved.status_code == 200, approved.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    assert not ProjectStatusHistory.objects.filter(
        project=project, to_status="STAGE_DELIVERED"
    ).exists()


@pytest.mark.parametrize("status", ["OPERATING", "STAGE_DELIVERED", "PAUSED", "CLOSED"])
def test_company_invoice_completion_and_reversal_preserve_project_state(status):
    pmo, _, first, second, _, _, body = approved_group()
    Project.objects.filter(pk__in=[first.pk, second.pk]).update(status=status)
    body = arranged_invoice_payload(pmo, body)
    response = post(pmo, INVOICE_URL, body)
    assert response.status_code == 200, response.content
    first.refresh_from_db()
    second.refresh_from_db()
    expected = status
    assert first.status == second.status == expected
    version = first.version
    assert post(pmo, INVOICE_URL, body).status_code == 200
    first.refresh_from_db()
    assert first.version == version
    invoice = response.json()
    reversed_invoice = post(
        pmo,
        f"/api/v1/annotation-projects/settlement/invoices/{invoice['id']}/reverse",
        {
            "version": invoice["version"],
            "reason": "更正发票",
            "evidence_url": "https://example.com/reverse",
        },
    )
    assert reversed_invoice.status_code == 200, reversed_invoice.content
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == second.status == status


@pytest.mark.parametrize("command", ["STAGE_DELIVER", "FINAL_DELIVER"])
def test_manual_delivery_result_is_forbidden(command):
    user, _, project = operating()
    with pytest.raises(HttpError) as error:
        maintain(user, project, command)
    assert error.value.status_code == 422


def test_submitting_another_acceptance_does_not_restore_stage_project():
    _, pm, project, row, _ = ready()
    Project.objects.filter(pk=project.pk).update(status="STAGE_DELIVERED")
    response = action(pm, row, "submit")
    assert response.status_code == 200, response.content
    project.refresh_from_db()
    assert project.status == "STAGE_DELIVERED"


def test_all_effective_stage_invoices_must_complete_before_resume():
    from django.contrib.auth import get_user_model

    from modules.annotation.use_cases.stage_invoice_lifecycle import sync_stage_invoice_status

    pmo, _, first, _, _, batches, _ = approved_group()
    actor = get_user_model().objects.get(pk=pmo.session["_auth_user_id"])
    from modules.annotation.models import AcceptanceBatch

    AcceptanceBatch.objects.filter(pk__in=[batch.pk for batch in batches]).update(company=None)
    second = batches[1]
    second.project = first
    second.sequence = 2
    second.save(update_fields=["project", "sequence"])
    AcceptanceBillingRequest.objects.filter(batch=second).update(project=first)
    Project.objects.filter(pk=first.pk).update(status="STAGE_DELIVERED")
    AcceptanceBillingRequest.objects.filter(batch=batches[0]).update(status="COMPLETED")
    sync_stage_invoice_status(actor, first.pk)
    first.refresh_from_db()
    assert first.status == "STAGE_DELIVERED"
    AcceptanceBillingRequest.objects.filter(batch=second).update(status="COMPLETED")
    sync_stage_invoice_status(actor, first.pk)
    first.refresh_from_db()
    assert first.status == "OPERATING"


def test_company_approval_with_failed_finance_handoff_preserves_state():
    from unittest.mock import patch

    pmo, pm, project, row, _ = ready()
    row = action(pm, row, "submit").json()
    with patch(
        "modules.annotation.use_cases.acceptance_group_handoff.materialize_group_handoff",
        side_effect=RuntimeError,
    ):
        response = action(pmo, row, "review", approve=True)
    assert response.status_code == 200
    project.refresh_from_db()
    assert project.status == "OPERATING"
