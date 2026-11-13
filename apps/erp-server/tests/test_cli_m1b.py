import pytest
from tests.test_cli_auth import pair, post

pytest_plugins = ["tests.test_cli_auth", "tests.test_granular_project_operations"]
pytestmark = pytest.mark.django_db


def test_m1b_registry_and_scope_before_domain(client, employee, mocker):
    from modules.assistant.services import command_specs

    assert {"approval.list", "approval.count", "approval.get", "file.download"} <= set(
        command_specs()
    )
    _, browser = employee
    _, tokens = pair(client, browser)
    headers = {"HTTP_AUTHORIZATION": "Bearer " + tokens["access_token"]}
    query = mocker.patch("modules.approval.services.todos")
    response = post(
        client, "/api/v1/assistant/commands/approval.list/invoke", {"params": {}}, **headers
    )
    assert response.status_code == 403
    query.assert_not_called()
    download = mocker.patch("modules.integration.services.download_file")
    response = client.get("/api/v1/assistant/files/1/download", **headers)
    assert response.status_code == 403
    download.assert_not_called()


def test_approval_projection_preserves_unknown_type_without_payload(mocker):
    from modules.approval.services import cli_read

    mocker.patch(
        "modules.approval.services.todo_detail",
        return_value={
            "id": 5,
            "type": "FUTURE_KIND",
            "status": "FUTURE_STATUS",
            "title": "安全标题",
            "created_at": "2026-11-12T00:00:00Z",
            "can_review": True,
            "submitted_snapshot": {"secret": "private"},
            "future_payload": {"secret": "private"},
        },
    )
    from modules.assistant.services import command_specs

    output = (
        command_specs()["approval.get"]
        .output_schema.model_validate(cli_read(None, "approval.get", {"id": 5}))
        .model_dump(mode="json")
    )
    assert output["type"] == "FUTURE_KIND"
    assert output["effective_actions"] == []
    assert output["submitted_snapshot"] is None
    assert "future_payload" not in output


@pytest.mark.parametrize(
    "kind,key",
    [
        ("PROJECT_MONTHLY_ATTENDANCE", "attendance_request"),
        ("PM_MONTH_ATTENDANCE", "attendance_month_change"),
    ],
)
def test_approval_known_nullable_detail(kind, key, mocker):
    from modules.approval.services import cli_read
    from modules.assistant.services import command_specs

    mocker.patch(
        "modules.approval.services.todo_detail",
        return_value={
            "id": 5,
            "type": kind,
            "status": "PENDING",
            "title": "出勤",
            "created_at": "2026-11-12T00:00:00Z",
            "can_review": True,
            key: None,
            "submitted_snapshot": {"project_name": "已批准字段", "secret": "private"},
        },
    )
    output = (
        command_specs()["approval.get"]
        .output_schema.model_validate(cli_read(None, "approval.get", {"id": 5}))
        .model_dump(mode="json")
    )
    assert output[key] is None
    assert output["submitted_snapshot"]["project_name"] == "已批准字段"
    assert "secret" not in output["submitted_snapshot"]


def test_download_json_invoke_requires_stream(mocker):
    from erp_server.cli import CliError
    from modules.integration.services import cli_read

    query = mocker.patch("modules.integration.services.download_file")
    with pytest.raises(CliError) as error:
        cli_read(None, "file.download", {"id": 1})
    assert error.value.code == "STREAM_REQUIRED"
    query.assert_not_called()


def test_download_unknown_length_is_bounded(mocker):
    from django.http import StreamingHttpResponse

    from erp_server.cli import CliError
    from modules.integration.services import cli_download

    response = StreamingHttpResponse(iter([b"a" * 50_000_001, b"b" * 50_000_000]))
    mocker.patch("modules.integration.services.download_file", return_value=response)
    download = cli_download(None, 1)
    stream = iter(download.streaming_content)
    assert len(next(stream)) == 50_000_001
    with pytest.raises(CliError):
        next(stream)
    assert download["Cache-Control"] == "private, no-store"
    download.close()


def test_real_download_rechecks_project_and_purpose(client, ctx, settings, tmp_path):
    from io import BytesIO

    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client
    from PIL import Image

    from granular_helpers import grant_operation
    from modules.iam.models import FeishuIdentity
    from modules.integration import services

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    settings.MMOS_CLI_INSTANCE_ID = "m1b-files"
    browser = Client()
    browser.force_login(ctx.actor)
    session = browser.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.actor).pk
    session["iam_auth_version"] = ctx.actor.auth_version
    session.save()
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.create_acceptance", "self")
    read = grant_operation(ctx.person, "annotation.view_acceptance", "self")
    image = BytesIO()
    Image.new("RGB", (2, 2), "white").save(image, format="PNG")
    content = image.getvalue()
    row = services.upload_file(
        ctx.actor, ctx.project.pk, "EVIDENCE", SimpleUploadedFile("凭证.png", content, "image/png")
    )
    _, token = pair(client, browser, ["file:read"])
    headers = {"HTTP_AUTHORIZATION": "Bearer " + token["access_token"]}
    response = client.get(f"/api/v1/assistant/files/{row.pk}/download", **headers)
    assert response.status_code == 200
    assert b"".join(response.streaming_content) == content
    assert response["Cache-Control"] == "private, no-store"
    read.delete()
    response = client.get(f"/api/v1/assistant/files/{row.pk}/download", **headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"
    grant_operation(ctx.person, "annotation.view_acceptance", "self")
    ctx.project.pm = ctx.other_person
    ctx.project.save(update_fields=["pm"])
    response = client.get(f"/api/v1/assistant/files/{row.pk}/download", **headers)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_all_read_scopes_pair_and_invoke_real_domain(client, employee, mocker):
    from modules.iam.use_cases.cli_credentials import SCOPES

    _, browser = employee
    _, tokens = pair(client, browser, sorted(SCOPES))
    mocker.patch("modules.approval.services.todo_count", return_value={"count": 3})
    response = post(
        client,
        "/api/v1/assistant/commands/approval.count/invoke",
        {"params": {}},
        HTTP_AUTHORIZATION="Bearer " + tokens["access_token"],
    )
    assert response.status_code == 200
    assert response.json()["data"]["count"] == 3


def test_project_output_keeps_unknown_enum_without_actions(ctx):
    from modules.annotation import services
    from modules.assistant.services import command_specs

    ctx.actor.is_superuser = True
    ctx.actor.save(update_fields=["is_superuser"])
    value = services.project_detail(ctx.actor, ctx.project.pk)
    value["project_type"] = "FUTURE_PROJECT_TYPE"
    projected = command_specs()["project.get"].output_schema.model_validate(value)
    assert projected.project_type == "FUTURE_PROJECT_TYPE"
    assert projected.effective_actions == []
