from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from tests.test_quotation_signing import upload_signing
from tests.test_quotations import BASE, create, post, setup_quote
from tests.test_rev7_startup import submit

from modules.annotation.models import ProjectQuote, ProjectQuoteEvent
from modules.approval.models import ApprovalTask

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def configure(settings, tmp_path):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path


def ready(*, signing=False):
    pmo, pm, project, _, payload = setup_quote()
    from tests.granular_helpers import attach_company_fixture

    from modules.iam.models import UserPersonLink

    attach_company_fixture(UserPersonLink.objects.get(user_id=pmo.session["_auth_user_id"]).person)
    project.flow_revision = 7
    project.save(update_fields=["flow_revision"])
    project.customer.requires_quotation_signing = signing
    project.customer.save(update_fields=["requires_quotation_signing"])
    return pmo, pm, project, payload


def historical_unsigned_quote(pmo, project, payload):
    """Existing successful quotes remain eligible for the legacy completion entry."""
    project.customer.requires_quotation_signing = False
    project.customer.save(update_fields=["requires_quotation_signing"])
    row = create(pmo, payload)
    project.customer.requires_quotation_signing = True
    project.customer.save(update_fields=["requires_quotation_signing"])
    ProjectQuote.objects.filter(pk=row["quote_id"]).update(signing_required_at_review=True)
    return pmo.get(f"{BASE}/{row['quote_id']}").json()


def test_pmo_final_quote_skips_legacy_policy_but_only_waits_start():
    pmo, _, project, payload = ready()
    with patch(
        "modules.annotation.use_cases.quotations.quotation_policy_decision",
        side_effect=AssertionError("revision7 must not select a quotation approval"),
    ):
        row = create(pmo, payload)
    assert row["status"] == "SUCCEEDED"
    assert not row["requires_signing_confirmation"]
    assert row["signing_file_id"] is None
    project.refresh_from_db()
    assert project.status == "WAITING_START"
    assert project.first_started_at is None
    assert not ApprovalTask.objects.filter(instance__approval_type="PROJECT_QUOTATION").exists()


def test_pm_cannot_submit_final_quote_even_with_old_quote_edit_permission():
    _, pm, project, payload = ready()
    response = post(pm, BASE, payload)
    assert response.status_code == 403, response.content
    assert not ProjectQuote.objects.filter(project=project).exists()
    context = pm.get(f"/api/v1/annotation-projects/projects/{project.pk}/quotation-context").json()
    assert not context["capabilities"]["can_create"]


def test_saved_quote_survives_state_transition_failure():
    from django.db import DatabaseError

    from modules.annotation.services import recover_project_flow_events

    pmo, _, project, payload = ready()
    with patch("modules.annotation.use_cases.delivery._transition", side_effect=DatabaseError):
        result = create(pmo, payload)
    assert result["status"] == "SUCCEEDED"
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"
    recover_project_flow_events()
    project.refresh_from_db()
    assert project.status == "WAITING_START"


def test_pmo_price_correction_keeps_audit_without_new_approval_or_start():
    from tests.test_quotation_amendments import plan
    from tests.test_quotation_amendments import submit as amend

    pmo, _, project, payload = ready()
    original = create(pmo, payload)
    with patch(
        "modules.annotation.use_cases.quotation_amendments.quotation_policy_decision",
        side_effect=AssertionError,
    ):
        response = amend(pmo, project, plan(original), direct=True)
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "APPLIED"
    assert ProjectQuoteEvent.objects.filter(quote_id=original["quote_id"], action="AMEND").exists()
    assert not ApprovalTask.objects.filter(
        instance__approval_type="PROJECT_QUOTATION_AMENDMENT"
    ).exists()
    project.refresh_from_db()
    assert project.status == "WAITING_START"


def test_price_correction_replay_rechecks_manager_qualification():
    from tests.test_quotation_amendments import plan, preview

    from modules.hr.models import EmploymentAssignment
    from modules.iam.models import UserPersonLink

    pmo, _, project, payload = ready()
    quote = create(pmo, payload)
    proposal = plan(quote)
    impact = preview(pmo, project, proposal)
    data = {
        **proposal,
        "preview_fingerprint": impact["fingerprint"],
        "idempotency_key": "recheck",
        "direct": True,
    }
    path = f"/api/v1/annotation-projects/projects/{project.pk}/quotation-amendments"
    assert post(pmo, path, data).status_code == 200
    person = UserPersonLink.objects.get(user_id=pmo.session["_auth_user_id"]).person
    EmploymentAssignment.objects.filter(person=person).delete()
    assert post(pmo, path, data).status_code == 403


def test_quote_preparation_notice_retries_and_is_readable_only_in_scope():
    from tests.test_project_review import _actor

    from modules.annotation.models.notifications import ProjectNotification
    from modules.annotation.services import recover_project_flow_events

    pmo, pm, project, payload = ready(signing=True)
    result = historical_unsigned_quote(pmo, project, payload)
    with patch(
        "modules.annotation.models.notifications.ProjectNotification.objects.get_or_create",
        side_effect=RuntimeError,
    ):
        recover_project_flow_events()
    assert ProjectQuote.objects.get(pk=result["quote_id"]).status == "SUCCEEDED"
    recover_project_flow_events()
    recover_project_flow_events()
    assert ProjectNotification.objects.filter(source_key=f"quote-ready:{project.pk}").count() == 1
    path = "/api/v1/annotation-projects/project-notifications"
    listing = pm.get(path)
    assert listing.status_code == 200, listing.content
    assert listing.json()["unread_count"] == 1
    notice = listing.json()["items"][0]
    assert notice["event"] == "QUOTE_READY" and notice["project_id"] == project.pk
    assert pm.post(f"{path}/{notice['id']}/read").status_code == 200
    assert pm.get(path).json()["unread_count"] == 0
    outsider = _actor("NOTICE-OTHER", permissions=("annotation.view_project",))
    assert outsider.get(path).status_code == 403


def test_post_quote_signing_and_links_are_separate_facts_with_replay():
    pmo, pm, project, payload = ready(signing=True)
    row = historical_unsigned_quote(pmo, project, payload)
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    submit(user, project, "MANAGEMENT")
    assert submit(user, project, "OUTPUT")["project_status"] == "WAITING_START"
    assert upload_signing(pm, project.pk).status_code == 403
    upload = upload_signing(pmo, project.pk)
    assert upload.status_code == 200, upload.content
    body = dict(
        version=row["version"],
        idempotency_key="signing",
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-23T10:00:00+08:00",
        signing_file_id=upload.json()["file_id"],
    )
    path = f"{BASE}/{row['quote_id']}/signing"
    assert post(pm, path, body).status_code == 403
    response = post(pmo, path, body)
    assert response.status_code == 200, response.content
    project.refresh_from_db()
    assert project.status == "OPERATING"
    started = project.first_started_at
    assert post(pmo, path, body).status_code == 200
    assert post(pmo, path, {**body, "aidp_project_id": "changed"}).status_code == 409
    project.refresh_from_db()
    assert project.first_started_at == started
    assert (
        ProjectQuoteEvent.objects.filter(
            quote_id=row["quote_id"], action="SIGNING_CONFIRMED"
        ).count()
        == 1
    )


def test_signing_survives_startup_failure_and_background_retry():
    pmo, pm, project, payload = ready(signing=True)
    row = historical_unsigned_quote(pmo, project, payload)
    user = get_user_model().objects.get(pk=pm.session["_auth_user_id"])
    submit(user, project, "MANAGEMENT")
    submit(user, project, "OUTPUT")
    uploaded = upload_signing(pmo, project.pk)
    assert uploaded.status_code == 200, uploaded.content
    body = dict(
        version=row["version"],
        idempotency_key="signed-fact",
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at="2026-10-23T10:00:00+08:00",
        signing_file_id=uploaded.json()["file_id"],
    )
    with patch(
        "modules.annotation.use_cases.project_startup.evaluate_project_startup",
        side_effect=RuntimeError,
    ):
        response = post(pmo, f"{BASE}/{row['quote_id']}/signing", body)
    assert response.status_code == 200, response.content
    assert ProjectQuote.objects.get(pk=row["quote_id"]).signing_file_id == body["signing_file_id"]
    from modules.annotation.services import recover_project_flow_events

    recover_project_flow_events()
    project.refresh_from_db()
    assert project.status == "OPERATING"


@pytest.mark.parametrize("signing", [{}, {"signing_confirmation_result": "CONFIRMED"}])
def test_new_quote_requires_signing_before_submission(signing):
    pmo, _, project, payload = ready(signing=True)
    response = post(pmo, BASE, {**payload, **signing})
    assert response.status_code == 422
    assert not ProjectQuote.objects.filter(project=project).exists()
    project.refresh_from_db()
    assert project.status == "WAITING_QUOTE"


def test_new_quote_saves_complete_signing_at_submission():
    pmo, _, project, payload = ready(signing=True)
    upload = upload_signing(pmo, project.pk)
    assert upload.status_code == 200
    row = create(
        pmo,
        {
            **payload,
            "signing_confirmation_result": "CONFIRMED",
            "signing_confirmed_at": "2026-10-26T12:00:00+08:00",
            "signing_file_id": upload.json()["file_id"],
        },
    )
    assert row["signing_confirmation_result"] == "CONFIRMED"
    assert row["signing_file_id"] == upload.json()["file_id"]
    assert not row["capabilities"]["can_confirm_signing"]
