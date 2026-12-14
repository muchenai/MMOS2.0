"""用普通项目 PM 的真实委托、领域权限和内存文件验证 CLI 原件读取边界。"""

from hashlib import sha256
from io import BytesIO
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from tests.granular_helpers import grant_operation
from tests.test_cli_auth import pair, post
from tests.test_controlled_files import PNG
from tests.test_finance_source_fields import fields

from modules.annotation.tests.test_project_personnel_profile import (
    _create_member_with_pii_sources,
    _login_client,
)
from modules.hr.models import OnboardingMaterialIntake
from modules.integration.models import FileObject
from modules.integration.use_cases import controlled_files

pytest_plugins = ["tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db
COMMANDS = "/api/v1/assistant/commands"
EDUCATION_SCOPE = "project:personnel:education-attachment:read"
EDUCATION_DOWNLOAD = f"{COMMANDS}/project.personnel.education-attachment.download/download"
FILE_ROUTES = ("legacy", "file.download", "file.info", "file.preview")


@pytest.fixture
def web(ctx, settings):
    settings.MMOS_CLI_INSTANCE_ID = "p1-file-tests"
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}
    cache.clear()
    assert not ctx.actor.is_superuser
    return _login_client(ctx.actor)


def _headers(client, web, *scopes):
    _, tokens = pair(client, web, list(scopes))
    return {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}


def _file_request(client, route, file_id, headers):
    if route == "legacy":
        return client.get(f"/api/v1/assistant/files/{file_id}/download", **headers)
    key = "id" if route == "file.download" else "file_id"
    transport = "invoke" if route == "file.info" else "download"
    return post(client, f"{COMMANDS}/{route}/{transport}", {"params": {key: file_id}}, **headers)


def _file(ctx, purpose, name, content, content_type):
    key = default_storage.save(f"project-files/{ctx.project.pk}/{name}", ContentFile(content))
    return FileObject.objects.create(
        status="READY",
        owner_kind="PROJECT",
        owner_reference=str(ctx.project.pk),
        project=ctx.project,
        uploader=ctx.actor,
        purpose=purpose,
        storage_key=key,
        original_name=name,
        content_type=content_type,
        size=len(content),
        checksum=sha256(content).hexdigest(),
    )


def _read_bytes(response):
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    return b"".join(response.streaming_content)


def test_education_download_requires_explicit_grant_and_current_project_membership(
    client, ctx, web
):
    view = grant_operation(ctx.person, "annotation.view_project", "self")
    member, _ = _create_member_with_pii_sources(ctx.project, ctx.person, ctx.actor)
    intake = OnboardingMaterialIntake.objects.get(receipt__bound_person=member)
    content = b"%PDF-1.4 synthetic education proof"
    path = f"hr/onboarding-materials/{intake.pk}/{'b' * 32}.pdf"
    intake.attachment_paths = {"education_file": default_storage.save(path, ContentFile(content))}
    intake.save(update_fields=["attachment_paths"])
    params = {
        "project_id": ctx.project.pk,
        "key": f"person:{member.pk}",
        "attachment_key": "intake_education_file",
    }
    web_path = (
        f"/api/v1/annotation-projects/projects/{ctx.project.pk}/personnel/{params['key']}"
        f"/education-attachments/{params['attachment_key']}"
    )
    old = _headers(client, web, "project:personnel:read")
    roster = post(
        client,
        f"{COMMANDS}/project.personnel.list/invoke",
        {"params": {"project_id": ctx.project.pk}},
        **old,
    )
    assert roster.status_code == 200
    assert params["key"] in {row["key"] for row in roster.json()["data"]["items"]}
    with patch(
        "modules.annotation.services.download_project_personnel_education_attachment"
    ) as download:
        denied = post(client, EDUCATION_DOWNLOAD, {"params": params}, **old)
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "SCOPE_DENIED"
        download.assert_not_called()

    explicit = _headers(client, web, EDUCATION_SCOPE)
    assert _read_bytes(post(client, EDUCATION_DOWNLOAD, {"params": params}, **explicit)) == content
    assert _read_bytes(web.get(web_path)) == content
    for change in ({"attachment_key": "bank_file"}, {"key": f"person:{ctx.other_person.pk}"}):
        denied = post(client, EDUCATION_DOWNLOAD, {"params": {**params, **change}}, **explicit)
        assert denied.status_code == 404

    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    assert post(client, EDUCATION_DOWNLOAD, {"params": params}, **explicit).status_code == 404
    ctx.project.pm = ctx.person
    ctx.project.save(update_fields=["pm"])
    view.delete()
    assert post(client, EDUCATION_DOWNLOAD, {"params": params}, **explicit).status_code == 403


@pytest.mark.parametrize("route", FILE_ROUTES)
def test_generic_file_read_hides_output_before_storage_even_for_its_project_pm(
    client, ctx, web, route
):
    grant_operation(ctx.person, "annotation.manage_project_output_configuration", "self")
    content = b"units\n17\n"
    row = _file(ctx, "OUTPUT", "synthetic-output.csv", content, "text/csv")
    assert _read_bytes(web.get(f"/api/v1/integrations/files/{row.pk}/download")) == content
    headers = _headers(client, web, "file:read")
    with patch.object(controlled_files, "get_file_storage") as storage:
        denied = _file_request(client, route, row.pk, headers)
        missing = _file_request(client, route, row.pk + 100000, headers)
        storage.assert_not_called()
    assert denied.status_code == missing.status_code == 404
    assert denied.json()["error"] == missing.json()["error"]
    assert denied.json()["error"]["code"] == "NOT_FOUND"
    assert row.original_name.encode() not in denied.content


@pytest.mark.parametrize("route", FILE_ROUTES)
def test_generic_project_file_keeps_purpose_and_project_permissions(client, ctx, web, route):
    grant_operation(ctx.person, "annotation.view_project", "self")
    read = grant_operation(ctx.person, "annotation.view_acceptance", "self")
    row = _file(ctx, "EVIDENCE", "evidence.png", PNG, "image/png")
    headers = _headers(client, web, "file:read")
    response = _file_request(client, route, row.pk, headers)
    if route == "file.info":
        assert response.status_code == 200
        assert response.json()["data"] == {
            "name": row.original_name,
            "size": len(PNG),
            "content_type": "image/png",
            "preview_kind": "image",
        }
    else:
        assert _read_bytes(response) == PNG

    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    with patch.object(controlled_files, "get_file_storage") as storage:
        assert _file_request(client, route, row.pk, headers).status_code == 404
        ctx.project.pm = ctx.person
        ctx.project.save(update_fields=["pm"])
        read.delete()
        assert _file_request(client, route, row.pk, headers).status_code == 403
        storage.assert_not_called()


@pytest.mark.parametrize("route", FILE_ROUTES)
def test_read_rechecks_purpose_after_open_and_closes_the_original_stream(client, ctx, web, route):
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    row = _file(ctx, "EVIDENCE", "changes-during-open.png", PNG, "image/png")
    headers = _headers(client, web, "file:read")
    stream = BytesIO(PNG)

    def open_and_reclassify(key, mode):
        assert (key, mode) == (row.storage_key, "rb")
        FileObject.objects.filter(pk=row.pk).update(purpose="OUTPUT")
        return stream

    with patch.object(controlled_files, "get_file_storage") as storage:
        storage.return_value.exists.return_value = True
        storage.return_value.open.side_effect = open_and_reclassify
        denied = _file_request(client, route, row.pk, headers)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "NOT_FOUND"
    assert stream.closed


def test_cli_invoice_download_rechecks_finance_fields(client, ctx, web):
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_settlement_invoice", "self")
    fields(ctx.person, "invoice")
    headers = _headers(client, web, "file:read")
    row = _file(ctx, "INVOICE", "invoice.png", PNG, "image/png")
    assert _read_bytes(_file_request(client, "file.download", row.pk, headers)) == PNG
    grant_operation(ctx.person, "iam.fin_invoice_amount_view", effect="deny")
    with patch.object(controlled_files, "get_file_storage") as storage:
        for route in FILE_ROUTES:
            assert _file_request(client, route, row.pk, headers).status_code == 403
        storage.assert_not_called()
