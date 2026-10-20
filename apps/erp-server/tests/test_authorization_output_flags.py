import pytest
from django.contrib.auth.models import Group, Permission

from granular_helpers import create_ready_actor
from modules.hr.models import Person
from modules.iam import services
from modules.iam.authorization_schemas import AuthorizationState
from modules.iam.models import AuthorizationBinding, FeishuIdentity, PermissionScope, RoleProfile

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("reason", ["来源", ""])
def test_state_exposes_historical_source_flags_and_keeps_live_rows_distinct(
    client, settings, reason
):
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    person = Person.objects.create(employee_no="FLAGS1", name="员工")
    role = RoleProfile.objects.create(group=Group.objects.create(name="源角色"))
    permission = Permission.objects.get(
        codename="view_project", content_type__app_label="annotation"
    )
    for historical in [False, True]:
        AuthorizationBinding.objects.create(
            role=role,
            target_type="person",
            person=person,
            reason=reason,
            is_legacy_source=historical,
        )
        PermissionScope.objects.create(
            person=person,
            permission=permission,
            scope="all",
            reason=reason,
            is_legacy_source=historical,
        )
    client.force_login(actor)
    settings.FEISHU_SSO_ENABLED = True
    settings.SESSION_COOKIE_SECURE = False
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    response = client.get("/api/v1/iam/authorization/state")
    assert response.status_code == 200
    data = response.json()
    assert [row["is_legacy_source"] for row in data["bindings"]] == [False, True]
    assert [row["is_legacy_source"] for row in data["exceptions"]] == [False, True]
    assert [row["reason"] for row in data["bindings"]] == [reason, reason]
    assert [row["reason"] for row in data["exceptions"]] == [reason, reason]
    output = AuthorizationState.model_validate(services.authorization_state(actor))
    assert output.bindings[1].is_legacy_source is True
    # Reading legacy blank reasons must not relax current write validation.
    for endpoint in ["preview", "save"]:
        payload = {"kind": "role", "name": "禁止空原因", "reason": ""}
        if endpoint == "save":
            payload["preview_token"] = "not-issued"
        rejected = client.post(
            f"/api/v1/iam/authorization/{endpoint}", payload, content_type="application/json"
        )
        assert rejected.status_code == 422
        assert any(error["loc"][-1] == "reason" for error in rejected.json()["detail"])
    assert not Group.objects.filter(name="禁止空原因").exists()
