"""通过 Django HTTP 接口验证工作地点维护，使用测试库中的模拟身份。"""

from uuid import uuid4

import pytest
from django.test import Client

from modules.audit.models import BusinessOperation
from modules.iam.models import FeishuIdentity, PermissionScope, UserPersonLink
from modules.organization.models import WorkLocation

from .test_work_locations import owner as owner

pytestmark = pytest.mark.django_db
URL = "/api/v1/organization/work-locations"


@pytest.fixture
def location_client(owner):
    # 复用仓库已有的合成SSO上下文，不增加任何生产登录或模拟身份入口。
    client = Client()
    client.force_login(owner)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=owner).pk
    session["iam_auth_version"] = owner.auth_version
    session.save()
    return client


def payload(**overrides):
    return (
        dict(
            name="接口测试地点",
            address="测试地址",
            status="IN_USE",
            validity_mode="ALWAYS_ENABLED",
            idempotency_key=str(uuid4()),
        )
        | overrides
    )


def test_http_create_retry_read_update_and_stale_version(location_client):
    body = payload()
    response = location_client.post(URL, body, content_type="application/json")
    assert response.status_code == 200, response.content
    created = response.json()
    assert created["selectable"] is True
    retry = location_client.post(URL, body, content_type="application/json")
    assert retry.status_code == 200 and retry.json()["id"] == created["id"]
    assert WorkLocation.objects.count() == 1
    assert BusinessOperation.objects.filter(action="work_location.created").count() == 1
    listing = location_client.get(URL)
    assert listing.status_code == 200, listing.content
    assert listing.json()["items"][0]["code"] == created["code"]
    update = {key: value for key, value in body.items() if key != "idempotency_key"}
    update |= dict(name="接口更正地点", expected_version=created["version"])
    updated = location_client.put(f"{URL}/{created['id']}", update, content_type="application/json")
    assert updated.status_code == 200, updated.content
    assert updated.json()["version"] == created["version"] + 1
    stale = location_client.put(f"{URL}/{created['id']}", update, content_type="application/json")
    assert stale.status_code == 409
    assert WorkLocation.objects.get().name == "接口更正地点"


def test_http_invalid_dates_and_source_fields_never_write(location_client):
    for body in [
        payload(validity_mode="DATE_RANGE", valid_from="2026-11-10", valid_until="2026-11-09"),
        payload(validity_mode="DATE_RANGE"),
        payload(source_code="伪造来源"),
    ]:
        response = location_client.post(URL, body, content_type="application/json")
        assert response.status_code == 422, response.content
    assert not WorkLocation.objects.exists()


def test_http_revoked_permission_applies_to_existing_session(location_client, owner):
    person = UserPersonLink.objects.get(user=owner).person
    PermissionScope.objects.filter(
        person=person, permission__codename="view_work_locations"
    ).delete()
    assert location_client.get(URL).status_code == 403
    assert location_client.post(URL, payload(), content_type="application/json").status_code == 403
    assert not WorkLocation.objects.exists()


def test_http_anonymous_is_rejected():
    client = Client()
    assert client.get(URL).status_code == 401
    assert client.post(URL, payload(), content_type="application/json").status_code == 401


def test_http_delete_and_reject_edit_after_delete(location_client):
    created = location_client.post(URL, payload(), content_type="application/json").json()
    path = f"{URL}/{created['id']}"
    body = {"expected_version": created["version"]}
    assert location_client.delete(path, body, content_type="application/json").status_code == 200
    assert location_client.delete(path, body, content_type="application/json").status_code == 200
    assert location_client.get(URL).json()["items"] == []
    update = payload(expected_version=created["version"] + 1)
    update.pop("idempotency_key")
    assert location_client.put(path, update, content_type="application/json").status_code == 404


def test_http_delete_validates_version_and_auth(location_client):
    created = location_client.post(URL, payload(), content_type="application/json").json()
    path = f"{URL}/{created['id']}"
    assert location_client.delete(path, {}, content_type="application/json").status_code == 422
    assert (
        Client().delete(path, {"expected_version": 1}, content_type="application/json").status_code
        == 401
    )
    assert WorkLocation.objects.get().deleted_at is None
