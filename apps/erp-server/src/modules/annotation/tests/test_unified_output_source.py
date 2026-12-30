import hashlib
import json

import pytest
from django.contrib.auth.models import Permission
from django.utils import timezone
from ninja.errors import HttpError

from modules.annotation.models import (
    ProjectFlowCommand,
    ProjectRequirement,
    ProjectStartupLink,
    ProjectWorkItem,
)
from modules.annotation.tests.test_output_effective_policy import accepted
from modules.annotation.use_cases import project_startup, project_work_items


def startup(f):
    f.project.flow_revision = 7
    f.project.status = "WAITING_START"
    f.project.is_legacy = False
    f.project.requirement = ProjectRequirement.objects.create(
        name="Startup", customer=f.project.customer, status="AVAILABLE", is_legacy=False
    )
    f.project.save(update_fields=["flow_revision", "status", "is_legacy", "requirement"])
    f.actor.user_permissions.add(
        Permission.objects.get(codename="view_project", content_type__app_label="annotation")
    )
    return f


def test_validated_save_publishes_canonical_startup_and_work_in_same_transaction(output_fixture):
    f = startup(output_fixture)
    project_work_items.ensure_startup_work_items(f.project)
    result = f.configure()
    link = ProjectStartupLink.objects.get(project=f.project, kind="OUTPUT")
    assert link.url == result["table_url"]
    item = ProjectWorkItem.objects.get(project=f.project, kind="OUTPUT_REPAIR")
    assert item.status == "DONE"
    assert item.evidence["source_version"] == 1
    projected = project_startup.project_startup(f.actor, f.project.pk)
    assert projected["links"]["OUTPUT"]["validated"] is True
    assert "OUTPUT" not in projected["missing_conditions"]


def test_deferred_pricing_still_requires_validation_then_tracks_the_missing_link(output_fixture):
    from modules.annotation.models import ProjectOutputConfiguration
    from modules.annotation.use_cases.delivery import _transition
    from modules.annotation.use_cases.quotation_timing import DEFERRED

    f = startup(output_fixture)
    f.configure()
    assert not project_startup.evaluate_project_startup(f.project.pk)
    assert project_startup.project_startup(f.actor, f.project.pk)["missing_conditions"] == [
        "QUOTATION"
    ]
    f.project.quotation_timing = DEFERRED
    f.project.save(update_fields=["quotation_timing"])
    configs = ProjectOutputConfiguration.objects.filter(project=f.project)
    configs.update(validated_at=None)
    assert not project_startup.evaluate_project_startup(f.project.pk)
    assert project_startup.project_startup(f.actor, f.project.pk)["missing_conditions"] == [
        "OUTPUT"
    ]
    tasks = ProjectWorkItem.objects.filter(project=f.project, kind="STARTUP_MANAGEMENT")
    assert not tasks.exists()
    configs.update(validated_at=timezone.now())
    assert project_startup.evaluate_project_startup(f.project.pk)
    assert tasks.get().status == "OPEN"
    f.project.refresh_from_db()
    _transition(f.actor, f.project, "CLOSED", "结束", {})
    item = tasks.get()
    assert item.status == "RETIRED" and item.completed_at is None


def test_history_alone_is_unvalidated_and_cannot_complete_work(output_fixture):
    f = startup(output_fixture)
    ProjectStartupLink.objects.create(
        project=f.project,
        kind="OUTPUT",
        url="https://example.com/old",
        submitted_by=f.actor,
        submitted_at=timezone.now(),
    )
    project_work_items.ensure_startup_work_items(f.project)
    projected = project_startup.project_startup(f.actor, f.project.pk)
    assert projected["links"]["OUTPUT"]["validated"] is False
    assert "OUTPUT" in projected["missing_conditions"]
    assert ProjectWorkItem.objects.get(project=f.project, kind="OUTPUT_REPAIR").status == "OPEN"


def test_historical_done_work_is_preserved_and_not_projected_as_pending(output_fixture):
    f = startup(output_fixture)
    ProjectWorkItem.objects.create(
        project=f.project,
        source_key=f"startup:{f.project.pk}:OUTPUT",
        kind="STARTUP_OUTPUT",
        title="产出表",
        assignee=f.person,
        status="DONE",
        completed_at=timezone.now(),
    )
    page = project_work_items.project_work_items(f.actor, pending_startup=True)
    assert page["count"] == 0
    assert ProjectWorkItem.objects.get(project=f.project).status == "DONE"


def test_new_raw_output_submit_is_rejected_without_writing_evidence(output_fixture):
    f = startup(output_fixture)
    with pytest.raises(HttpError) as error:
        project_startup.submit_project_startup_link(
            f.actor,
            f.project.pk,
            dict(
                kind="OUTPUT",
                url="https://example.com/raw",
                version=f.project.version,
                idempotency_key="new",
            ),
        )
    assert error.value.status_code == 422
    assert not ProjectStartupLink.objects.filter(project=f.project, kind="OUTPUT").exists()


def test_old_successful_idempotent_replay_does_not_replace_canonical_binding(output_fixture):
    f = startup(output_fixture)
    f.configure()
    old = "https://example.com/old"
    digest = hashlib.sha256(
        json.dumps({"kind": "OUTPUT", "url": old}, sort_keys=True).encode()
    ).hexdigest()
    ProjectFlowCommand.objects.create(
        project=f.project, actor=f.actor, operation="STARTUP_LINK", key="old", payload_hash=digest
    )
    result = project_startup.submit_project_startup_link(
        f.actor,
        f.project.pk,
        dict(kind="OUTPUT", url=old, version=f.project.version, idempotency_key="old"),
    )
    assert result["links"]["OUTPUT"]["url"] == "https://tenant.feishu.cn/sheets/doc1?sheet=tab1"


def test_invalid_replacement_retains_startup_binding_and_completion(output_fixture, monkeypatch):
    f = startup(output_fixture)
    project_work_items.ensure_startup_work_items(f.project)
    f.configure()
    from modules.annotation.use_cases import output_sources

    monkeypatch.setattr(
        output_sources.integration,
        "read_project_table_source",
        lambda *args, **kwargs: output_sources.integration.ProjectTableSnapshot(
            ("wrong",), (), True, "SCHEMA", ()
        ),
    )
    with pytest.raises(HttpError):
        f.configure(version=1)
    assert ProjectStartupLink.objects.get(project=f.project, kind="OUTPUT").url.endswith(
        "sheet=tab1"
    )
    assert ProjectWorkItem.objects.get(project=f.project, kind="OUTPUT_REPAIR").status == "DONE"


@pytest.mark.parametrize("state", ["OPERATING", "CLOSED"])
def test_later_source_edit_never_regresses_project_state(output_fixture, state):
    f = startup(output_fixture)
    f.project.status = state
    f.project.save(update_fields=["status"])
    f.configure()
    f.project.refresh_from_db()
    assert f.project.status == state


def test_sync_discovers_added_supported_column_and_records_current_schema(sync_fixture):
    f = sync_fixture
    # Source 有效产出量 only replaces 产出量 inside an accepted period.
    accepted(f)
    # Headers follow each row, so the second read is the first to carry 有效产出量.
    first = f.sync([f.row()], headers=tuple(f.row().values))
    second = f.sync([f.row(有效产出量="7")], headers=tuple(f.row(有效产出量="7").values))
    from modules.annotation.models import ProjectOutputFact

    assert ProjectOutputFact.objects.get(project=f.project).effective_quantity == 7
    assert "有效产出量" not in first.schema_attempts[0]["actual_columns"]
    assert "有效产出量" in second.schema_attempts[0]["actual_columns"]
    assert second.schema_attempts[0]["status"] == "VALIDATED"


def test_structural_failure_keeps_facts_and_records_failed_attempt_schema(sync_fixture):
    f = sync_fixture
    f.sync([f.row()])
    failed = f.sync([f.row()], headers=("姓名", "产出量"))
    from modules.annotation.models import ProjectOutputFact

    assert failed.status == "FAILED"
    assert ProjectOutputFact.objects.get(project=f.project).output_quantity == 10
    assert failed.schema_attempts[0]["actual_columns"] == ["姓名", "产出量"]
    assert failed.schema_attempts[0]["error_code"] == "invalid_output_headers"


def test_retry_reads_fresh_headers_without_reusing_frozen_config(sync_fixture, monkeypatch):
    f = sync_fixture
    from modules.annotation import services
    from modules.annotation.use_cases import output_sources

    def unavailable(*args, **kwargs):
        raise output_sources.integration.ProjectTableSourceError("feishu_unavailable")

    monkeypatch.setattr(output_sources.integration, "read_project_table_source", unavailable)
    job = f.job()
    services.execute_output_sync(job.pk)
    # Fresh headers differ from the frozen configuration but carry every required column.
    headers = ("有效产出量", "日期", "工号", "姓名", "工作类型", "出勤工时", "产出量", "项目名称")
    snapshot = output_sources.integration.ProjectTableSnapshot(
        headers,
        (f.row(有效产出量="8"),),
        True,
        "SOURCE",
        (),
    )
    monkeypatch.setattr(
        output_sources.integration, "read_project_table_source", lambda *args, **kwargs: snapshot
    )
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "SUCCEEDED"
    assert len(job.schema_attempts) == 2
    assert job.schema_attempts[0]["status"] == "FAILED"
    assert job.schema_attempts[1]["actual_columns"] == list(headers)


def test_source_options_need_same_management_authority_before_external_reads(
    output_fixture, monkeypatch
):
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.annotation.use_cases import output_sources
    from modules.iam.models import User

    f = output_fixture

    def unexpected(*args):
        pytest.fail("source discovery must authorize before external IO")

    monkeypatch.setattr(output_sources.integration, "project_table_source_options", unexpected)
    with pytest.raises(PermissionDenied):
        services.output_source_options(
            User.objects.create_user(username="no-source-access"),
            f.project.pk,
            "https://tenant.feishu.cn/sheets/book",
        )


def test_failed_latest_schema_is_separate_from_validated_source_binding(sync_fixture):
    from modules.annotation.use_cases import output_sources

    f = sync_fixture
    f.sync([f.row()], headers=("wrong",))
    configuration = output_sources.output_configuration(f.actor, f.project.pk)
    assert configuration["status"] == "CONFIGURED"
    assert configuration["schema_status"] == "FAILED"
    assert configuration["schema_error_code"] == "invalid_output_headers"


def test_read_only_reconciliation_reports_history_conflict_without_mutation(output_fixture):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputConfigurationEvent

    f = output_fixture
    ProjectStartupLink.objects.create(
        project=f.project,
        kind="OUTPUT",
        url="https://tenant.feishu.cn/sheets/old",
        submitted_by=f.actor,
        submitted_at=timezone.now(),
    )
    before = ProjectOutputConfigurationEvent.objects.count()
    report = services.reconcile_output_sources()
    assert report["items"][0]["classification"] == "MISSING_SELECTION"
    assert report["items"][0]["binding_case"] == "STARTUP_ONLY"
    assert (
        ProjectStartupLink.objects.get(project=f.project).url
        == "https://tenant.feishu.cn/sheets/old"
    )
    assert ProjectOutputConfigurationEvent.objects.count() == before


def test_read_only_reconciliation_compares_selected_resource_ids(output_fixture):
    from modules.annotation import services

    f = output_fixture
    f.configure()
    assert services.reconcile_output_sources()["items"][0]["classification"] == "SAME_BINDING"
    ProjectStartupLink.objects.filter(project=f.project).update(
        url="https://tenant.feishu.cn/sheets/other?sheet=tab1"
    )
    assert services.reconcile_output_sources()["items"][0]["classification"] == "CONFLICT"


def test_base_removed_optional_column_preserves_facts_and_present_blank_clears(
    sync_fixture, monkeypatch
):
    from modules.annotation.models import ProjectOutputFact
    from modules.integration import services as integration

    f = sync_fixture
    # Source 有效产出量 only replaces 产出量 inside an accepted period.
    accepted(f)
    f.config.locator = dict(kind="BASE", document_id="base", table_id="table", view_id="view")
    f.config.save()
    monkeypatch.setattr(
        integration,
        "verify_project_table_records",
        lambda *args: integration.ProjectTableDeletionEvidence((), ()),
    )
    assert (
        f.sync([integration.ProjectTableRow("record1", f.row(有效产出量="8").values)]).status
        == "SUCCEEDED"
    )
    removed = integration.ProjectTableRow("record1", f.row().values)
    assert f.sync([removed], headers=tuple(removed.values)).status == "SUCCEEDED"
    fact = ProjectOutputFact.objects.get(project=f.project)
    assert fact.effective_quantity is None
    assert "有效产出量" in fact.missing_columns
    assert fact.normalized_fields["有效产出量"] == "8"
    assert (
        f.sync([integration.ProjectTableRow("record1", f.row(有效产出量="").values)]).status
        == "SUCCEEDED"
    )
    fact = ProjectOutputFact.objects.get(project=f.project)
    assert fact.normalized_fields["有效产出量"] == "0"
    assert fact.effective_quantity == 0
    assert fact.output_quantity == 10


def test_mapped_column_rename_fails_without_guessing_or_replacing_facts(sync_fixture):
    from modules.annotation.models import ProjectOutputFact

    f = sync_fixture
    f.sync([f.row()])
    f.config.field_mapping = {"产出量": "原始产量"}
    f.config.save()
    renamed = f.sync([f.row()], headers=("日期", "工号", "新产量"))
    assert renamed.status == "FAILED"
    assert renamed.error_code == "invalid_field_mapping"
    assert ProjectOutputFact.objects.get(project=f.project).output_quantity == 10
    assert renamed.schema_attempts[0]["actual_columns"] == ["日期", "工号", "新产量"]


@pytest.mark.parametrize("fence", ["expiry", "version", "token"])
@pytest.mark.parametrize("read_raises", [False, True])
def test_lost_schema_evidence_lease_cannot_finish_or_replace_current_attempt(
    sync_fixture, monkeypatch, fence, read_raises
):
    from datetime import timedelta

    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.integration import services as integration

    f = sync_fixture
    job = f.job()

    def read(*args, **kwargs):
        updates = (
            {"lease_expires_at": timezone.now() - timedelta(seconds=1)}
            if fence == "expiry"
            else {"version": 99}
            if fence == "version"
            else {"lease_token": "replacement"}
        )
        ProjectOutputSyncJob.objects.filter(pk=job.pk).update(**updates)
        if read_raises:
            raise integration.ProjectTableSourceError("feishu_unavailable")
        return integration.ProjectTableSnapshot(
            tuple(f.row().values), (f.row(),), True, "SOURCE", ()
        )

    monkeypatch.setattr(integration, "read_project_table_source", read)
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "RUNNING"
    assert job.error_code == ""
    assert job.schema_attempts[0]["actual_columns"] is None
    assert not ProjectOutputFact.objects.filter(project=f.project).exists()


def test_failed_first_validation_keeps_historical_output_projection(output_fixture, monkeypatch):
    from modules.annotation.models import ProjectOutputConfiguration
    from modules.integration import services as integration

    f = startup(output_fixture)
    ProjectStartupLink.objects.create(
        project=f.project,
        kind="OUTPUT",
        url="https://example.com/historical",
        submitted_by=f.actor,
        submitted_at=timezone.now(),
    )
    project_work_items.ensure_startup_work_items(f.project)

    def failed(*args, **kwargs):
        raise integration.ProjectTableSourceError("feishu_unavailable")

    monkeypatch.setattr(integration, "read_project_table_source", failed)
    with pytest.raises(HttpError):
        f.configure()
    placeholder = ProjectOutputConfiguration.objects.get(project=f.project)
    assert placeholder.version == 0 and placeholder.source_status == "UNCONFIGURED"
    output = project_startup.project_startup(f.actor, f.project.pk)["links"]["OUTPUT"]
    assert output["url"] == "https://example.com/historical"
    assert output["source_kind"] == "HISTORICAL" and output["validated"] is False


def test_deliberately_disabled_source_does_not_restore_old_history(output_fixture):
    from modules.annotation.use_cases import output_sources

    f = startup(output_fixture)
    saved = f.configure()
    output_sources.save_output_source(f.actor, f.project.pk, dict(version=1, table_url=""))
    output = project_startup.project_startup(f.actor, f.project.pk)["links"]["OUTPUT"]
    # Confirmed 2026-11-12: disabling only changes status and keeps the saved link.
    # It must stay the configured source rather than fall back to historical links.
    assert output["url"] == saved["table_url"] and output["source_kind"] == "FEISHU"
    assert output["validated"] is False


def test_reconciliation_keeps_original_completion_times_and_updates_canonical_evidence(
    output_fixture,
):
    from datetime import timedelta

    f = startup(output_fixture)
    project_work_items.ensure_startup_work_items(f.project)
    ProjectStartupLink.objects.create(
        project=f.project,
        kind="MANAGEMENT",
        url="https://example.com/management",
        submitted_by=f.actor,
        submitted_at=timezone.now(),
    )
    f.configure()
    original = timezone.now() - timedelta(days=1)
    ProjectWorkItem.objects.filter(project=f.project).update(completed_at=original)
    project_work_items.ensure_startup_work_items(f.project)
    f.configure(version=1)
    items = {item.kind: item for item in ProjectWorkItem.objects.filter(project=f.project)}
    assert "STARTUP_MANAGEMENT" not in items
    assert items["OUTPUT_REPAIR"].completed_at == original
    assert items["OUTPUT_REPAIR"].evidence["source_version"] == 2


def test_reopened_output_work_gets_new_completion_time_on_validated_save(output_fixture):
    from datetime import timedelta

    from modules.annotation.use_cases import output_sources

    f = startup(output_fixture)
    f.configure()
    original = timezone.now() - timedelta(days=1)
    ProjectWorkItem.objects.filter(project=f.project, kind="OUTPUT_REPAIR").update(
        completed_at=original
    )
    output_sources.save_output_source(f.actor, f.project.pk, dict(version=1, table_url=""))
    reopened = ProjectWorkItem.objects.get(project=f.project, kind="OUTPUT_REPAIR")
    assert reopened.status == "OPEN" and reopened.completed_at is None
    f.configure(version=2)
    reopened.refresh_from_db()
    assert reopened.status == "DONE" and reopened.completed_at > original


def test_version_changed_during_base_proof_cannot_publish_facts(sync_fixture, monkeypatch):
    from modules.annotation import services
    from modules.annotation.models import ProjectOutputFact, ProjectOutputSyncJob
    from modules.integration import services as integration

    f = sync_fixture
    f.config.locator = dict(kind="BASE", document_id="base", table_id="table", view_id="view")
    f.config.save()
    job = f.job()
    snapshot = integration.ProjectTableSnapshot(
        tuple(f.row().values),
        (integration.ProjectTableRow("record1", f.row().values),),
        True,
        "SOURCE",
        (),
    )
    monkeypatch.setattr(integration, "read_project_table_source", lambda *args, **kwargs: snapshot)

    def proof(*args, **kwargs):
        ProjectOutputSyncJob.objects.filter(pk=job.pk).update(version=99)
        return integration.ProjectTableDeletionEvidence((), ())

    monkeypatch.setattr(integration, "verify_project_table_records", proof)
    services.execute_output_sync(job.pk)
    job.refresh_from_db()
    assert job.status == "RUNNING" and job.version == 99
    assert not ProjectOutputFact.objects.filter(project=f.project).exists()
