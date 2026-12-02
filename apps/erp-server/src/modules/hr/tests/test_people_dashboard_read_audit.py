import pytest
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.audit.models import BusinessOperation
from modules.hr.use_cases import people_dashboard as dashboard
from modules.iam.models import FeishuIdentity


@pytest.mark.django_db
@pytest.mark.parametrize("endpoint", ["summary", "details"])
def test_dashboard_failed_read_is_traceable_and_can_be_retried(
    client, settings, monkeypatch, endpoint
):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="dashboard-audit")
    for code in ("hr.view_people_dashboard", "hr.view_people", "hr.view_assignment_history"):
        grant_operation(person, code)
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    client.raise_request_exception = False
    url = "/api/v1/hr/people-dashboard" + ("/details" if endpoint == "details" else "")
    events = BusinessOperation.objects.filter(actor=actor, action="people_dashboard.read_failed")

    assert client.get(url).status_code == 200
    assert client.get(url, {"preset": "custom"}).status_code == 422
    assert not events.exists()

    def failed_read(actor):
        raise RuntimeError("模拟取数失败，异常正文不应进入应用审计")

    with monkeypatch.context() as patch:
        patch.setattr(dashboard, "_load_sources", failed_read)
        assert client.get(url).status_code == 500
    event = events.get()
    assert event.after["endpoint"] == endpoint
    assert event.reason == "RuntimeError"
    assert event.created_at is not None
    assert client.get(url).status_code == 200
    assert events.count() == 1
