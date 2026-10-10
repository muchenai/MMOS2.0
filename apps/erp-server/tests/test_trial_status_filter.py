import pytest
from tests.test_project_trials import _approved_trial

from modules.annotation.models import Project, ProjectTrial
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def sso_settings(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def _other_trial(project, *, code, status):
    other = Project.objects.create(
        project_code=code,
        project_name=code,
        customer=project.customer,
        requirement=project.requirement,
        purpose="试标状态筛选测试",
        pm=Person.objects.create(employee_no=code, name="其他 PM"),
        is_legacy=False,
    )
    return ProjectTrial.objects.create(project=other, status=status)


@pytest.mark.parametrize("status", ["IN_PROGRESS", "RETROSPECTIVE", "SUCCEEDED", "FAILED"])
def test_trial_status_filter_preserves_pm_and_pmo_scope(status):
    pmo, pm, project, trial = _approved_trial()
    trial.status = status
    trial.save(update_fields=["status"])
    matching = _other_trial(project, code="FILTER-MATCH", status=status)
    different = "FAILED" if status != "FAILED" else "IN_PROGRESS"
    _other_trial(project, code="FILTER-OTHER", status=different)
    ProjectTrial.objects.create(project=None, status=status)

    own = pm.get("/api/v1/annotation-projects/trials", {"status": status})
    assert own.status_code == 200
    assert own.json()["count"] == 1
    assert [row["trial_id"] for row in own.json()["items"]] == [trial.pk]
    assert all(row["status"] == status for row in own.json()["items"])

    all_visible = pmo.get("/api/v1/annotation-projects/trials", {"status": status})
    assert all_visible.status_code == 200
    assert all_visible.json()["count"] == 2
    assert [row["trial_id"] for row in all_visible.json()["items"]] == [matching.pk, trial.pk]
    assert all(row["status"] == status for row in all_visible.json()["items"])
    assert pmo.get("/api/v1/annotation-projects/trials").json()["count"] == 3


def test_trial_status_filter_precedes_count_and_pagination():
    pmo, pm, project, trial = _approved_trial()
    trial.status = "SUCCEEDED"
    trial.save(update_fields=["status"])
    matching = _other_trial(project, code="FILTER-SUCCESS", status="SUCCEEDED")
    _other_trial(project, code="FILTER-FAILURE", status="FAILED")

    response = pmo.get(
        "/api/v1/annotation-projects/trials", {"status": "SUCCEEDED", "offset": 1, "limit": 1}
    )
    assert response.status_code == 200
    assert response.json()["count"] == 2
    assert [row["trial_id"] for row in response.json()["items"]] == [trial.pk]
    assert matching.pk != trial.pk
    empty = pm.get("/api/v1/annotation-projects/trials", {"status": "FAILED"})
    assert empty.status_code == 200
    assert empty.json() == {"count": 0, "items": []}


@pytest.mark.parametrize("status", ["TRIAL", "SUCCESS", "UNKNOWN", "SUCCEEDED,FAILED"])
def test_trial_status_filter_rejects_non_trial_statuses(status):
    _pmo, pm, _project, _trial = _approved_trial()
    assert pm.get("/api/v1/annotation-projects/trials", {"status": status}).status_code == 422
