"""A rejected save has one safe durable project event and no published changes."""

import pytest
from django.db import connection, transaction
from ninja.errors import HttpError

from modules.annotation import models, services
from modules.annotation.use_cases import output_sources
from modules.audit.models import BusinessOperation
from modules.integration import services as integration

ACTION = "project.output_source_validation_failed"


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "code,missing",
    [
        ("empty_output_file", []),
        ("invalid_headers", []),
        (
            "invalid_output_headers",
            [
                column
                for column in integration.OUTPUT_COLUMNS
                if column
                not in {
                    "项目名称",
                    "子任务名称",
                    "备注",
                    "特殊人员备注",
                    "质检通过量",
                    "外部人员类型",
                }
            ],
        ),
    ],
)
def test_rejected_save_persists_safe_audit_and_releases_lease(
    output_fixture, monkeypatch, code, missing
):
    f = output_fixture
    good = f.configure()

    def reject(*args, **kwargs):
        if code == "invalid_output_headers":
            return integration.ProjectTableSnapshot(("项目名称",), (), True, "SCHEMA", ())
        raise integration.ProjectTableSourceError(code)

    monkeypatch.setattr(integration, "read_project_table_source", reject)
    for attempt in (1, 2):
        with pytest.raises(HttpError) as error:
            f.configure(version=1)
        assert error.value.status_code == 422
        assert not connection.in_atomic_block
        events = BusinessOperation.objects.filter(action=ACTION, object_id=f.project.pk)
        assert events.count() == attempt
        event = events.latest("id")
        assert event.actor_id == f.actor.pk
        assert event.object_type == "project"
        assert event.after == {
            "source_kind": "FEISHU",
            "error_code": code,
            "missing_columns": missing,
        }
        assert event.reason == output_sources.SOURCE_ERROR_MESSAGES[code]
        assert services.project_output_configuration(f.actor, f.project.pk) == good
        assert not models.ProjectOutputSyncJob.objects.exists()
        assert models.ProjectOutputConfigurationEvent.objects.count() == 1
        row = models.ProjectOutputConfiguration.objects.get(project=f.project)
        assert row.validation_token == "" and row.validation_expires_at is None


@pytest.mark.django_db(transaction=True)
def test_failed_publish_rollback_audits_after_transaction_exit(output_fixture, monkeypatch):
    f = output_fixture
    from modules.annotation.use_cases import output_binding

    def reject(*args):
        assert connection.in_atomic_block
        raise integration.ProjectTableSourceError("invalid_headers")

    monkeypatch.setattr(output_binding, "publish_output_binding", reject)
    with pytest.raises(HttpError):
        f.configure()
    assert not connection.in_atomic_block
    event = BusinessOperation.objects.get(action=ACTION)
    assert event.after["error_code"] == "invalid_headers"
    assert models.ProjectOutputConfiguration.objects.get(project=f.project).version == 0
    assert not models.ProjectOutputConfigurationEvent.objects.exists()


def test_preview_does_not_create_save_failure_audit(output_fixture, monkeypatch):
    f = output_fixture

    def reject(*args, **kwargs):
        raise integration.ProjectTableSourceError("empty_output_file")

    monkeypatch.setattr(integration, "read_project_table_source", reject)
    with pytest.raises(HttpError):
        services.preview_output_source(f.actor, f.project.pk, dict(version=0, table_url="url"))
    assert not BusinessOperation.objects.filter(action=ACTION).exists()


@pytest.mark.django_db(transaction=True)
def test_nested_outer_transaction_rejected_before_source_io(output_fixture, monkeypatch):
    f = output_fixture

    def unexpected(*args, **kwargs):
        pytest.fail("a caller-owned transaction cannot contain source IO or durable failure audit")

    monkeypatch.setattr(integration, "read_project_table_source", unexpected)
    with transaction.atomic(), pytest.raises(RuntimeError, match="durable"):
        f.configure()
    assert not models.ProjectOutputConfiguration.objects.exists()
    assert not BusinessOperation.objects.filter(action=ACTION).exists()


@pytest.mark.django_db(transaction=True)
def test_startup_documents_rejection_records_once_outside_all_transactions(
    output_fixture, monkeypatch
):
    from modules.annotation.tests.test_unified_output_source import startup
    from modules.annotation.use_cases.project_startup_documents import (
        submit_project_startup_documents,
    )

    f = startup(output_fixture)

    def reject(*args, **kwargs):
        assert not connection.in_atomic_block
        raise integration.ProjectTableSourceError("empty_output_file")

    monkeypatch.setattr(integration, "read_project_table_source", reject)
    with pytest.raises(HttpError, match="文件为空"):
        submit_project_startup_documents(
            f.actor,
            f.project.pk,
            {
                "version": f.project.version,
                "idempotency_key": "failed-startup",
                "management_url": "https://example.com/management",
                "output": {
                    "version": 0,
                    "table_url": "https://tenant.feishu.cn/sheets/doc?sheet=s",
                },
            },
        )
    assert not connection.in_atomic_block
    assert BusinessOperation.objects.filter(action=ACTION).count() == 1
    f.project.refresh_from_db()
    assert f.project.management_document_url == ""
    assert not models.ProjectOutputConfigurationEvent.objects.exists()


def test_untrusted_error_details_never_enter_failure_audit(output_fixture, monkeypatch):
    f = output_fixture

    def reject(*args, **kwargs):
        raise integration.ProjectTableSourceError(
            "https://secret.example/?token=private-person-details",
            missing_columns=("private-person-details",),
        )

    monkeypatch.setattr(integration, "read_project_table_source", reject)
    with pytest.raises(HttpError) as error:
        f.configure()
    assert "private" not in str(error.value)
    event = BusinessOperation.objects.get(action=ACTION)
    assert event.after == {
        "source_kind": "FEISHU",
        "error_code": "source_validation_failed",
        "missing_columns": [],
    }
    assert "private" not in event.reason


@pytest.mark.parametrize(
    "mapping", [{"日期": "private-missing-column"}, {"姓名": "产出量"}, {"有效产出量": "产出量"}]
)
def test_mapping_rejection_has_one_safe_audit_and_preserves_response(output_fixture, mapping):
    f = output_fixture
    good = f.configure()
    with pytest.raises(HttpError) as error:
        f.configure(version=1, field_mapping=mapping, mapping_confirmed=True)
    assert error.value.status_code == 422
    assert str(error.value) in {
        "字段映射包含不存在的列或不支持的目标",
        "来源已包含标准列，请使用原字段",
        "同一来源列不能映射到多个目标",
    }
    event = BusinessOperation.objects.get(action=ACTION)
    assert event.after == {
        "source_kind": "FEISHU",
        "error_code": "invalid_field_mapping",
        "missing_columns": [],
    }
    assert "private" not in event.reason
    assert services.project_output_configuration(f.actor, f.project.pk) == good
    assert models.ProjectOutputConfigurationEvent.objects.count() == 1


def test_incomplete_schema_rejection_has_one_safe_audit(output_fixture, monkeypatch):
    f = output_fixture
    monkeypatch.setattr(
        integration,
        "read_project_table_source",
        lambda *a, **kw: integration.ProjectTableSnapshot(
            (), (), False, "SCHEMA", ("private-upstream-body",)
        ),
    )
    with pytest.raises(HttpError):
        f.configure()
    event = BusinessOperation.objects.get(action=ACTION)
    assert event.after["error_code"] == "source_validation_failed"
    assert "private" not in event.reason
    assert not models.ProjectOutputConfigurationEvent.objects.exists()
