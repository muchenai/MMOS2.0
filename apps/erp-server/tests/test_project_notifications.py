import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError
from tests.test_settlements import ledger_project  # noqa: F401, F811

from modules.annotation.use_cases.project_notifications import (
    notification_list,
    notification_read,
    output_configuration,
    record_project_notification,
    update_output_configuration,
)
from modules.iam.models import User

pytestmark = pytest.mark.django_db


def test_pmo_notifications_are_durable_and_reads_are_per_user(ledger_project):  # noqa: F811
    actor, project, _ = ledger_project
    second = User.objects.create_superuser(username="second-pmo", password="test")
    row = record_project_notification(
        actor=actor, project_id=project.pk, event="PAUSE", reason="等客户资料"
    )
    assert notification_list(actor)["unread_count"] == 1
    notification_read(actor, row.pk)
    notification_read(actor, row.pk)
    assert notification_list(actor)["unread_count"] == 0
    assert notification_list(second)["unread_count"] == 1
    outsider = User.objects.create_user(username="outsider")
    with pytest.raises(PermissionDenied):
        notification_list(outsider)


def test_output_configuration_validates_source_and_version(ledger_project, monkeypatch):  # noqa: F811
    actor, project, _ = ledger_project
    from types import SimpleNamespace

    from modules.annotation.use_cases import output_sources
    from modules.integration.dto.project_tables import OUTPUT_COLUMNS

    monkeypatch.setattr(
        output_sources.integration,
        "resolve_project_output_source",
        lambda url: (
            SimpleNamespace(kind="BASE", document_id="abc", table_id="tbl1", view_id="v1")
            if "feishu.cn" in url
            else (_ for _ in ()).throw(ValueError("invalid"))
        ),
    )
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *args, **kw: SimpleNamespace(
            headers=OUTPUT_COLUMNS, missing_columns=(), complete=True, errors=()
        ),
    )
    row = update_output_configuration(
        actor,
        project.pk,
        {"version": 0, "table_url": "https://company.feishu.cn/base/abc?table=tbl1"},
    )
    assert row["version"] == 1
    assert row["collection_status"] == "NOT_CONNECTED"
    with pytest.raises(HttpError) as error:
        update_output_configuration(actor, project.pk, {"version": 0, "table_url": ""})
    assert error.value.status_code == 409
    with pytest.raises(HttpError):
        update_output_configuration(
            actor, project.pk, {"version": 1, "table_url": "https://evil.test/base/a"}
        )
    assert output_configuration(actor, project.pk)["table_url"].endswith("table=tbl1&view=v1")
    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *args, **kw: SimpleNamespace(
            headers=(), missing_columns=(), complete=True, errors=()
        ),
    )
    with pytest.raises(HttpError) as error:
        update_output_configuration(
            actor,
            project.pk,
            {"version": 1, "table_url": "https://company.feishu.cn/base/abc?table=tbl2"},
        )
    assert error.value.status_code == 422
    preserved = output_configuration(actor, project.pk)
    assert preserved["version"] == 1
    assert preserved["table_url"].endswith("table=tbl1&view=v1")
