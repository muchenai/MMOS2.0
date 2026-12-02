import pytest
from tests.legacy_recruitment_helpers import seed_recruitment_demand
from tests.test_project_trials import _approved_trial

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def settings_override(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False


def test_project_keeps_execution_history_but_has_no_legacy_write_routes():
    from modules.annotation.models import Project
    from modules.hr.models import RecruitmentDemand

    _pmo, pm, project, trial = _approved_trial()
    Project.objects.filter(pk=project.pk).update(status="OPERATING")
    row = seed_recruitment_demand(project, pm)
    seed_recruitment_demand(project, pm, trial=trial)
    root = "/api/v1/annotation-projects"
    path = f"{root}/projects/{project.pk}/recruitment-demands"
    payload = {"headcount": 1, "requirement_text": "新增需求", "idempotency_key": "old-entry"}
    count = RecruitmentDemand.objects.count()
    assert pm.post(path, payload, content_type="application/json").status_code == 405
    assert pm.post(f"{path}/{row.pk}/retry", {}, content_type="application/json").status_code == 404
    trial_path = f"{root}/trials/{trial.pk}/recruitment-demands"
    assert pm.post(trial_path, payload, content_type="application/json").status_code == 404
    listed = pm.get(path)
    assert listed.status_code == 200, listed.content
    assert [(r["demand_id"], r["dispatch_status"], r["can_retry"]) for r in listed.json()] == [
        (row.pk, "FAILED", False)
    ]
    assert RecruitmentDemand.objects.count() == count
