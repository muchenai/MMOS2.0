"""Work avatars never provision users or change the login decision."""

import json
from io import BytesIO, StringIO

import httpx
import pytest
from django.core.files.storage import default_storage
from django.core.management import call_command
from django.db import transaction
from PIL import Image

from granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)
from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant, UserPersonLink
from modules.iam.services import provision_access
from modules.integration import services
from modules.integration.models import FeishuAvatar, FeishuPersonMapping, FeishuTenant
from modules.integration.tasks import refresh_avatars_task
from test_person_link_api import session_client
from test_sso import begin, complete, profile, sso_settings  # noqa: F401

pytestmark = pytest.mark.django_db


def image_bytes(color="red"):
    output = BytesIO()
    Image.new("RGB", (240, 240), color).save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def directory(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.FEISHU_HR_APP_ID = "hr-app"
    settings.FEISHU_HR_APP_SECRET = "test-only"
    tenant = FeishuTenant.objects.create(tenant_key="tenant-test")
    person = Person.objects.create(employee_no="E001", name="张三", employment_status="EMPLOYED")
    mapping = FeishuPersonMapping.objects.create(
        tenant=tenant,
        person=person,
        app_id="test-app",
        open_id="ou_one",
        employee_no_snapshot="E001",
    )
    row = dict(
        tenant_key="tenant-test",
        employee_no="E001",
        open_id="ou_one",
        avatar={"avatar_240": "https://s1-imfile.feishucdn.com/avatar.png?temporary=private"},
        status=dict(
            is_activated=True, is_resigned=False, is_exited=False, is_frozen=False, is_unjoin=False
        ),
    )
    upstream = dict(mapping=mapping, rows=[row], png=image_bytes(), requested=[], apps=[], cdn=[])

    def respond(request):
        if request.url.path.endswith("tenant_access_token/internal"):
            upstream["apps"].append(json.loads(request.content)["app_id"])
            return httpx.Response(200, json={"code": 0, "tenant_access_token": "fake"})
        if request.url.path.endswith("/users/batch"):
            upstream["requested"].append(request.url.params.get_list("user_ids"))
            rows = upstream["rows"]
            if len(rows) > 1:
                rows = [r for r in rows if r["open_id"] in upstream["requested"][-1]]
            return httpx.Response(200, json={"code": 0, "data": {"items": rows}})
        upstream["cdn"].append(request)
        return httpx.Response(200, content=upstream["png"], headers={"content-type": "image/png"})

    monkeypatch.setattr(
        httpx.HTTPTransport,
        "handle_request",
        lambda self, request: httpx.MockTransport(respond).handle_request(request),
    )
    return upstream


def test_one_time_backfill_never_logged_in_dry_run_and_idempotence(directory):
    output = StringIO()
    call_command("backfill_feishu_avatars", stdout=output)
    assert not directory["requested"]
    assert "missing=1" in output.getvalue()
    call_command("backfill_feishu_avatars", "--apply", stdout=output)
    call_command("backfill_feishu_avatars", "--apply", stdout=output)
    assert directory["requested"] == [["ou_one"]]
    assert "authorization" not in directory["cdn"][0].headers
    assert not LoginGrant.objects.exists()
    assert not UserPersonLink.objects.exists()
    assert not FeishuIdentity.objects.exists()
    urls = services.person_avatar_urls([directory["mapping"].person_id])
    url = urls[directory["mapping"].person_id]
    assert url.startswith("/api/v1/") and "private" not in url and "ou_one" not in url


def test_grant_waits_for_commit_and_fetches_without_login(
    directory, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        grant = provision_access(tenant_key="tenant-test", employee_no="E001", display_name="张三")
        assert not directory["requested"]
    assert grant.user.last_login is None
    assert directory["requested"] == [["ou_one"]]
    assert not FeishuIdentity.objects.exists()
    assert not UserPersonLink.objects.exists()


def test_person_link_without_login_and_app_scoping(directory, django_capture_on_commit_callbacks):
    mapping = directory["mapping"]
    mapping.app_id = "hr-app"
    mapping.save()
    with django_capture_on_commit_callbacks(execute=True):
        services.queue_person_avatars([mapping.person_id])
    assert directory["apps"] == ["hr-app"]
    assert services.person_avatar_urls([mapping.person_id])
    mapping.open_id = "ou_another"
    mapping.save()
    assert services.person_avatar_urls([mapping.person_id]) == {}
    assert not LoginGrant.objects.exists()


@pytest.mark.parametrize("failure", ["tenant", "employee", "open_id", "retired", "url", "image"])
def test_mismatch_or_invalid_avatar_keeps_last_good_image(directory, failure):
    person_id = directory["mapping"].person_id
    services.refresh_avatars([person_id])
    before = services.person_avatar_urls([person_id])
    assert before
    row = directory["rows"][0]
    if failure == "tenant":
        row["tenant_key"] = "different"
    elif failure == "employee":
        row["employee_no"] = "another"
    elif failure == "open_id":
        row["open_id"] = "ou_unexpected"
    elif failure == "retired":
        row["status"]["is_resigned"] = True
    elif failure == "url":
        row["avatar"]["avatar_240"] = "https://feishucdn.com.invalid/fake.png"
    else:
        directory["png"] = b"<html>not an image</html>"
    result = services.refresh_avatars([person_id], force=True)
    assert result["failed"] == [person_id]
    assert services.person_avatar_urls([person_id]) == before
    assert len(directory["cdn"]) == (2 if failure == "image" else 1)


@pytest.mark.usefixtures("profile")
def test_sso_refresh_private_delivery_change_and_duplicate(
    client, directory, django_capture_on_commit_callbacks
):
    mapping = directory["mapping"]
    mapping.open_id = directory["rows"][0]["open_id"] = "open-test"
    mapping.save()
    provision_access(tenant_key="tenant-test", employee_no="E001", display_name="张三")
    with django_capture_on_commit_callbacks(execute=True):
        assert complete(client, begin(client)).status_code == 302
    url = client.get("/api/v1/iam/session").json()["user"]["avatar_url"]
    response = client.get(url)
    assert response.status_code == 200 and "private" in response["Cache-Control"]
    assert Image.open(BytesIO(b"".join(response.streaming_content))).size == (240, 240)
    with django_capture_on_commit_callbacks(execute=True):
        assert complete(client, begin(client)).status_code == 302
    assert client.get("/api/v1/iam/session").json()["user"]["avatar_url"] == url
    directory["png"] = image_bytes("blue")
    with django_capture_on_commit_callbacks(execute=True):
        assert complete(client, begin(client)).status_code == 302
    new_url = client.get("/api/v1/iam/session").json()["user"]["avatar_url"]
    assert new_url != url
    assert client.get(url).status_code == 404
    person_url = services.person_avatar_urls([mapping.person_id])[mapping.person_id]
    assert client.get(person_url).status_code in {403, 404}
    client.logout()
    assert client.get(new_url).status_code == 401
    assert default_storage.exists("avatars")


@pytest.mark.usefixtures("profile")
def test_first_session_indicates_if_login_refresh_is_still_pending(
    client, directory, django_capture_on_commit_callbacks
):
    directory["rows"][0]["open_id"] = "open-test"
    provision_access(tenant_key="tenant-test", employee_no="E001", display_name="张三")
    with django_capture_on_commit_callbacks(execute=True):
        assert complete(client, begin(client)).status_code == 302
        session = client.get("/api/v1/iam/session").json()["user"]
        assert session["avatar_refresh_pending"] and session["avatar_url"] is None
    updated = client.get("/api/v1/iam/session").json()["user"]
    assert not updated["avatar_refresh_pending"] and updated["avatar_url"]


@pytest.mark.usefixtures("profile")
def test_broker_failure_does_not_break_login(
    client, directory, mocker, django_capture_on_commit_callbacks
):
    provision_access(tenant_key="tenant-test", employee_no="E001", display_name="张三")
    send = mocker.patch(
        "modules.integration.tasks.refresh_avatars_task.apply_async", side_effect=ConnectionError
    )
    with django_capture_on_commit_callbacks(execute=True):
        assert complete(client, begin(client)).status_code == 302
    assert send.called
    assert client.get("/api/v1/iam/session").json()["authenticated"] is True


def test_rollback_and_unverified_grant_never_enqueue(directory, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        with transaction.atomic():
            services.queue_person_avatars([directory["mapping"].person_id])
            transaction.set_rollback(True)
        provision_access(tenant_key="tenant-test", employee_no="other", display_name="张三")
    assert not directory["requested"]


def test_batch_limit_partial_failure_and_repair(directory):
    ids = [directory["mapping"].person_id]
    for i in range(50):
        code, account = f"B{i}", f"ou_batch{i}"
        person = Person.objects.create(employee_no=code, name="同名", employment_status="EMPLOYED")
        ids.append(person.pk)
        FeishuPersonMapping.objects.create(
            tenant=directory["mapping"].tenant,
            person=person,
            app_id="test-app",
            open_id=account,
            employee_no_snapshot=code,
        )
        directory["rows"].append(dict(directory["rows"][0], employee_no=code, open_id=account))
    directory["rows"][0]["employee_no"] = "reassigned"
    result = services.refresh_avatars(ids)
    assert result["failed"] == ids[:1]
    assert [len(group) for group in directory["requested"]] == [50, 1]
    assert FeishuAvatar.objects.count() == 50
    directory["rows"][0]["employee_no"] = "E001"
    result = services.refresh_avatars(ids)
    assert result["updated"] == 1 and result["existing"] == 50
    assert directory["requested"][-1] == ["ou_one"]


def test_conflicting_app_mappings_are_skipped(directory):
    mapping = directory["mapping"]
    mapping.user_id = "first"
    mapping.save()
    FeishuPersonMapping.objects.create(
        tenant=mapping.tenant,
        person=mapping.person,
        app_id="hr-app",
        open_id="ou_hr",
        user_id="second",
        employee_no_snapshot="E001",
    )
    assert services.avatar_backfill_scope() == (1, [], [])
    assert not directory["requested"]


def test_directory_cannot_show_another_login_identity_for_a_linked_person(directory):
    mapping = directory["mapping"]
    assert services.refresh_avatars([mapping.person_id])["updated"] == 1
    user = provision_access(tenant_key="tenant-test", employee_no="E001", display_name="张三").user
    UserPersonLink.objects.create(user=user, person=mapping.person, created_by=user)
    FeishuIdentity.objects.create(
        user=user,
        app_id="test-app",
        open_id="ou_other",
        tenant_key="tenant-test",
        employee_no="E001",
    )
    assert services.person_avatar_urls([mapping.person_id]) == {}
    assert services.avatar_backfill_scope() == (1, [], [])


def test_failed_avatar_has_bounded_retries_and_manual_refresh(directory):
    person_id = directory["mapping"].person_id
    services.refresh_avatars([person_id])
    before = services.person_avatar_urls([person_id])
    directory["png"] = image_bytes("green")
    call_command("backfill_feishu_avatars", "--apply", "--refresh", "--person-id", str(person_id))
    assert services.person_avatar_urls([person_id]) != before
    mapping = directory["mapping"]
    mapping.open_id = directory["rows"][0]["open_id"] = "ou_new"
    mapping.save()
    directory["requested"].clear()
    directory["png"] = b"invalid"
    task = refresh_avatars_task.apply(args=[[person_id]], throw=False)
    assert task.failed() and len(directory["requested"]) == 3
    assert not services.person_avatar_urls([person_id])


def test_scoped_reader_gets_directory_and_image_then_loses_access(settings, directory):
    activate_granular_permissions()
    actor, owner = create_ready_actor(settings)
    client = session_client(actor)
    mapping = directory["mapping"]
    mapping.person.company = attach_company_fixture(owner)
    mapping.person.save(update_fields=["company"])
    mapping.app_id = settings.FEISHU_CLIENT_ID
    mapping.tenant.tenant_key = settings.FEISHU_ALLOWED_TENANT_KEYS[0]
    mapping.tenant.save()
    mapping.save()
    directory["rows"][0]["tenant_key"] = mapping.tenant.tenant_key
    assert services.refresh_avatars([mapping.person_id])["updated"] == 1
    url = services.person_avatar_urls([mapping.person_id])[mapping.person_id]
    grant = grant_operation(owner, "hr.view_people", "people")
    grant.people.add(owner)
    assert client.get(url).status_code == 404
    grant.people.add(mapping.person)
    page = client.get("/api/v1/hr/people", {"search": "E001"})
    assert page.status_code == 200 and page.json()["items"][0]["avatar_url"] == url
    detail = client.get(f"/api/v1/hr/people/{mapping.person_id}")
    assert detail.status_code == 200 and detail.json()["avatar_url"] == url
    image = client.get(url)
    assert image.status_code == 200 and image["Content-Type"] == "image/png"
    assert b"".join(image.streaming_content).startswith(b"\x89PNG")
    grant.people.remove(mapping.person)
    assert client.get(url).status_code == 404
    assert len(directory["requested"]) == 1


def test_storage_failure_preserves_working_file_and_retry_can_replace(directory, mocker):
    ids = [directory["mapping"].person_id]
    services.refresh_avatars(ids)
    previous = FeishuAvatar.objects.get()
    directory["png"] = image_bytes("yellow")
    save = mocker.patch.object(default_storage, "save", side_effect=OSError)
    assert services.refresh_avatars(ids, force=True)["failed"] == ids
    assert FeishuAvatar.objects.get().storage_name == previous.storage_name
    assert default_storage.exists(previous.storage_name)
    mocker.stop(save)
    assert services.refresh_avatars(ids, force=True)["updated"] == 1
    assert FeishuAvatar.objects.get().storage_name != previous.storage_name
