import pytest
from django.test import Client
from tests.test_project_review import _actor
from tests.test_project_trials import _approved_trial

from modules.annotation.models import ProjectInitiationRequest, ProjectTrial

pytestmark = pytest.mark.django_db
BASE = "/api/v1/annotation-projects"


@pytest.fixture(autouse=True)
def identity_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_application_summary_counts_full_scope_and_personal_actionable_records():
    pmo, pm, project, _ = _approved_trial()
    original = ProjectInitiationRequest.objects.get(project=project)
    for status in ("EDITING", "EDITING", "RETURNED", "SUBMITTED", "WITHDRAWN"):
        ProjectInitiationRequest.objects.create(
            requirement=original.requirement,
            responsible_pm=original.responsible_pm,
            actor=original.actor,
            status=status,
        )
    # Visible to PMO but outside the PM's ownership scope; not the PMO's own draft.
    from modules.hr.models import Person

    other = Person.objects.create(employee_no="SUMMARY-OTHER", name="其他负责人")
    ProjectInitiationRequest.objects.create(
        requirement=original.requirement,
        responsible_pm=other,
        actor=original.actor,
        status="EDITING",
    )
    response = pm.get(f"{BASE}/applications/summary", {"limit": 1, "search": "no-match"})
    assert response.status_code == 200, response.content
    assert response.json() == {"visible": 6, "pending": 1, "my_drafts": 2, "my_returned": 1}
    response = pmo.get(f"{BASE}/applications/summary")
    assert response.status_code == 200, response.content
    assert response.json() == {"visible": 7, "pending": 1, "my_drafts": 0, "my_returned": 0}


@pytest.mark.parametrize("status", ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"])
def test_trial_summary_uses_trial_status_and_project_scope(status):
    _, pm, project, trial = _approved_trial()
    ProjectTrial.objects.filter(pk=trial.pk).update(status=status)
    response = pm.get(f"{BASE}/trials/summary", {"offset": 100})
    assert response.status_code == 200, response.content
    expected = {"in_progress": 0, "retrospective": 0, "succeeded": 0, "failed": 0}
    expected[status.lower()] = 1
    assert response.json() == expected
    # Reassignment immediately removes the record from this PM's aggregate.
    from modules.hr.models import Person

    project.pm = Person.objects.create(employee_no="OTHER", name="其他PM")
    project.save(update_fields=["pm"])
    assert pm.get(f"{BASE}/trials/summary").json() == {
        "in_progress": 0,
        "retrospective": 0,
        "succeeded": 0,
        "failed": 0,
    }


@pytest.mark.parametrize("kind", ["applications", "trials"])
def test_summaries_require_login(kind):
    assert Client().get(f"{BASE}/{kind}/summary").status_code == 401


@pytest.mark.parametrize("kind", ["applications", "trials"])
def test_summaries_deny_authenticated_users_without_view_permission(kind):
    actor = _actor("SUMMARY-NO-PERMISSION")
    assert actor.get(f"{BASE}/{kind}/summary").status_code == 403


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("applications", {"visible": 0, "pending": 0, "my_drafts": 0, "my_returned": 0}),
        ("trials", {"in_progress": 0, "retrospective": 0, "succeeded": 0, "failed": 0}),
    ],
)
def test_summaries_return_real_zero_for_empty_visible_scope(kind, expected):
    actor = _actor("SUMMARY-EMPTY", permissions=("annotation.view_project",))
    response = actor.get(f"{BASE}/{kind}/summary")
    assert response.status_code == 200, response.content
    assert response.json() == expected
