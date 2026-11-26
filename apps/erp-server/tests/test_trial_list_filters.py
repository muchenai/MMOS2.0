import pytest


@pytest.mark.django_db
def test_trial_search_filters_before_pagination(settings):
    settings.FEISHU_SSO_ENABLED = True
    settings.FEISHU_CLIENT_ID = "review-test"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["review-tenant"]
    settings.SESSION_COOKIE_SECURE = False
    from datetime import timedelta

    from django.utils import timezone
    from tests.test_project_trials import _approved_trial

    from modules.annotation.models import ProjectTrial

    _, pm, project, trial = _approved_trial()
    today = timezone.localdate()
    query = {
        "search": project.project_code,
        "customer_id": project.customer_id,
        "pm_id": project.pm_id,
        "project_status": project.status,
        "started_from": str(today),
        "started_to": str(today),
        "offset": 1,
        "limit": 1,
    }
    ProjectTrial.objects.filter(pk=trial.pk).update(started_at=timezone.now())
    result = pm.get("/api/v1/annotation-projects/trials", query)
    assert result.status_code == 200, result.content
    assert result.json() == {"count": 1, "items": []}
    query["search"] = "NO-SUCH-TRIAL"
    assert pm.get("/api/v1/annotation-projects/trials", query).json()["count"] == 0
    query["started_from"] = str(today + timedelta(days=1))
    assert pm.get("/api/v1/annotation-projects/trials", query).status_code == 422
    query["started_from"] = str(today)
    query["project_status"] = "WAITING_TRIAL"
    assert pm.get("/api/v1/annotation-projects/trials", query).status_code == 422
