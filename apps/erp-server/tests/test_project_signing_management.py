"""Project signing is independent of quotations and guarded by current PMO scope."""

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests import test_granular_project_operations as granular
from tests.test_controlled_files import PNG

from granular_helpers import grant_operation
from modules.annotation import services
from modules.annotation.models import ProjectFlowEvent, ProjectQuote
from modules.integration import services as files

pytestmark = pytest.mark.django_db
ctx = granular.ctx


@pytest.fixture
def signing(ctx, settings, tmp_path):
    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    ctx.customer.requires_quotation_signing = True
    ctx.customer.save()
    grant_operation(ctx.person, "annotation.view_project", "self")
    granular.reviewer(ctx)
    for code in ("view_project", "view_project_signing", "manage_project_signing"):
        grant_operation(ctx.other_person, "annotation." + code)
    return ctx


def payload(ctx, **changes):
    file = files.upload_file(
        ctx.other, ctx.project.pk, "SIGNING", SimpleUploadedFile("signed.png", PNG)
    )
    return {
        "version": 1,
        "idempotency_key": "signing-first",
        "signing_confirmed_at": "2026-10-28T10:00:00+08:00",
        "signing_file_id": file.pk,
        **changes,
    }


def test_signing_service_available_without_any_quote():
    assert callable(getattr(services, "project_signing", None))


def test_non_required_project_rejects_signing_save(signing):
    ctx = signing
    ctx.customer.requires_quotation_signing = False
    ctx.customer.save(update_fields=["requires_quotation_signing"])
    row = services.ensure_project_signing(ctx.project)
    assert row.required is False and row.state == "NOT_REQUIRED"
    data = payload(ctx)
    with pytest.raises(HttpError) as exc:
        services.update_project_signing(ctx.other, ctx.project.pk, data)
    assert exc.value.status_code == 422
    assert services.project_signing(ctx.other, ctx.project.pk)["state"] == "NOT_REQUIRED"
    assert services.project_signing(ctx.other, ctx.project.pk)["history"] == []


def test_without_quote_pmo_confirms_and_pm_reads_frozen_requirement(signing):
    ctx = signing
    services.ensure_project_signing(ctx.project)
    before = services.project_signing(ctx.other, ctx.project.pk)
    assert before["state"] == "PENDING" and before["can_manage"]
    ctx.customer.requires_quotation_signing = False
    ctx.customer.save()
    result = services.update_project_signing(ctx.other, ctx.project.pk, payload(ctx))
    assert result["required"] and result["state"] == "CONFIRMED"
    assert result["version"] == 2 and len(result["history"]) == 1
    assert result["aidp_project_id"] == "" and result["aidp_subproject_id"] == ""
    assert not ProjectQuote.objects.exists()
    assert not services.project_signing(ctx.actor, ctx.project.pk)["can_manage"]
    assert services.signing_todo_count(ctx.other) == 0


@pytest.mark.parametrize("role", ("PA", "QA"))
def test_member_signing_read_is_project_scoped_and_excludes_evidence(signing, settings, role):
    from tests.granular_helpers import create_ready_actor

    from modules.annotation.models import Project

    ctx = signing
    actor, person = create_ready_actor(settings, suffix="signing-" + role)
    assignment = ctx.project.role_assignments.create(role=role, person=person)
    other = Project.objects.create(
        project_code="SIGN-OTHER",
        project_name="其他项目",
        customer=ctx.customer,
        pm=ctx.person,
        is_legacy=False,
        project_origin="HISTORICAL_IMPORT",
    )
    services.ensure_project_signing(ctx.project)
    assert services.project_signing(actor, ctx.project.pk)["state"] == "PENDING"
    data = payload(ctx, aidp_project_id="TEST-AIDP")
    services.update_project_signing(ctx.other, ctx.project.pk, data)
    detail = services.project_signing(actor, ctx.project.pk)
    summary = services.project_detail(actor, ctx.project.pk)["signing_summary"]
    for projection in (summary, detail):
        assert projection["state"] == "CONFIRMED"
        assert projection["aidp_project_id"] == "TEST-AIDP"
        assert not projection["can_manage"] and not projection["can_view_quotation"]
        assert projection["signing_file_id"] is None and projection["signing_file_name"] == ""
    assert detail["history"] == []
    assert detail["evidence_restricted"] is True
    with pytest.raises((PermissionDenied, Http404)):
        services.project_signing(actor, other.pk)
    with pytest.raises((PermissionDenied, Http404)):
        services.project_file_access(
            actor, ctx.project.pk, purpose="SIGNING", file_id=data["signing_file_id"]
        )
    with pytest.raises((PermissionDenied, Http404)):
        services.update_project_signing(actor, ctx.project.pk, data)
    grant_operation(person, "annotation.view_project", "all")
    assert not services.project_detail(actor, ctx.project.pk).get("member_only_read")
    restricted = services.project_signing(actor, ctx.project.pk)
    assert restricted["evidence_restricted"] is True
    assert restricted["signing_file_id"] is None and restricted["history"] == []
    assignment.permission_overrides = {"signing_read": False}
    assignment.save(update_fields=["permission_overrides"])
    assert services.project_detail(actor, ctx.project.pk)["signing_summary"] is None
    with pytest.raises((PermissionDenied, Http404)):
        services.project_signing(actor, ctx.project.pk)
    grant_operation(person, "annotation.view_project_signing", "all")
    full = services.project_signing(actor, ctx.project.pk)
    assert full["evidence_restricted"] is False
    assert full["signing_file_id"] == data["signing_file_id"] and full["history"]


def test_pmo_todos_created_once_and_closed_for_terminal_project(signing):
    ctx = signing
    services.ensure_project_signing(ctx.project)
    services.sync_project_signing_work(ctx.project)
    services.sync_project_signing_work(ctx.project)
    assert services.signing_todo_count(ctx.other) == 1
    assert services.signing_todos(ctx.other)["count"] == 1
    assert services.signing_todo_count(ctx.actor) == 0
    ctx.project.status = "CANCELLED"
    ctx.project.save()
    services.sync_project_signing_work(ctx.project)
    assert services.signing_todo_count(ctx.other) == 0
    assert services.signing_todos(ctx.other, status="CANCELLED")["count"] == 1
    assert (
        services.update_project_signing(ctx.other, ctx.project.pk, payload(ctx))["state"]
        == "CONFIRMED"
    )


def test_signing_operator_uses_person_name_when_login_full_name_is_blank(signing):
    ctx = signing
    ctx.other.username = "feishu_technical_user_001"
    ctx.other.first_name = ""
    ctx.other.last_name = ""
    ctx.other.save(update_fields=["username", "first_name", "last_name"])
    ctx.other_person.name = "签单维护人周敏"
    ctx.other_person.save(update_fields=["name"])
    result = services.update_project_signing(ctx.other, ctx.project.pk, payload(ctx))
    assert result["updated_by_name"] == "签单维护人周敏"
    assert result["history"][0]["actor_name"] == "签单维护人周敏"


def test_manage_permission_without_pmo_qualification_cannot_upload_or_save(signing):
    ctx = signing
    grant_operation(ctx.person, "annotation.manage_project_signing")
    with pytest.raises(PermissionDenied):
        files.upload_file(ctx.actor, ctx.project.pk, "SIGNING", SimpleUploadedFile("x.png", PNG))
    assert services.signing_todo_count(ctx.actor) == 0
    data = payload(ctx)
    with pytest.raises(PermissionDenied):
        services.update_project_signing(ctx.actor, ctx.project.pk, data)


def test_retry_is_idempotent_and_changes_need_reason_and_current_version(signing):
    ctx = signing
    data = payload(ctx)
    first = services.update_project_signing(ctx.other, ctx.project.pk, data)
    assert services.update_project_signing(ctx.other, ctx.project.pk, data) == first
    for change in ({"remarks": "changed"}, {"idempotency_key": "next"}):
        with pytest.raises(HttpError) as exc:
            services.update_project_signing(ctx.other, ctx.project.pk, {**data, **change})
        assert exc.value.status_code == 409
    with pytest.raises(HttpError) as exc:
        services.update_project_signing(
            ctx.other, ctx.project.pk, {**data, "version": 2, "idempotency_key": "next"}
        )
    assert exc.value.status_code == 422
    updated = services.update_project_signing(
        ctx.other,
        ctx.project.pk,
        {
            **data,
            "version": 2,
            "idempotency_key": "next",
            "reason": "客户更正",
            "remarks": "已核对",
        },
    )
    assert updated["version"] == 3 and len(updated["history"]) == 2
    assert updated["history"][-1]["reason"] == "客户更正"


@pytest.mark.parametrize("during_probe", [False, True], ids=["existing", "after-probe"])
def test_signing_replay_preserves_failed_startup_budget(signing, monkeypatch, during_probe):
    from modules.annotation.use_cases import project_signing_management, project_startup

    ctx = signing
    project = ctx.project
    project.flow_revision = 7
    project.status = "WAITING_START"
    project.save(update_fields=["flow_revision", "status"])
    data = payload(ctx)
    event = ProjectFlowEvent.objects.create(
        project=project,
        kind="STARTUP",
        source_key=f"startup:{project.pk}",
        status="FAILED",
        attempts=3,
        error_code="STARTUP_DISPATCH_FAILED",
        processed_at=timezone.now(),
    )
    queued = []
    monkeypatch.setattr(project_startup, "enqueue_project_startup", queued.append)

    def save_once(prepared=None):
        services.update_project_signing(ctx.other, project.pk, data, prepared=prepared)
        event.refresh_from_db()
        assert (event.status, event.attempts, event.error_code, event.processed_at) == (
            "PENDING",
            0,
            "",
            None,
        )
        assert queued == [project.pk]
        event.status = "FAILED"
        event.attempts = 3
        event.error_code = "STARTUP_PROGRESSION_FAILED"
        event.save(update_fields=["status", "attempts", "error_code"])

    if during_probe:
        # Another request commits the same command between the two locked reads.
        prepare = project_signing_management.prepare_file_reference

        def probe(*args, **kwargs):
            prepared = prepare(*args, **kwargs)
            save_once(prepared)
            return prepared

        monkeypatch.setattr(project_signing_management, "prepare_file_reference", probe)
    else:
        save_once()

    replay = services.update_project_signing(ctx.other, project.pk, data)
    assert replay["version"] == 2 and len(replay["history"]) == 1
    event.refresh_from_db()
    assert (event.status, event.attempts, event.error_code) == (
        "FAILED",
        3,
        "STARTUP_PROGRESSION_FAILED",
    )
    assert queued == [project.pk]


@pytest.mark.parametrize("change", ["none", "file", "revoke"])
def test_signing_storage_probe_is_outside_lock_and_rechecks_state(signing, monkeypatch, change):
    from django.db import connection

    from modules.integration.models import FileObject
    from modules.integration.use_cases import controlled_files

    ctx = signing
    services.ensure_project_signing(ctx.project)
    data = payload(ctx)
    depth = len(connection.atomic_blocks)
    observed = []
    storage = controlled_files.get_file_storage(FileObject.objects.get(pk=data["signing_file_id"]))
    original_exists = storage.exists

    def exists(key):
        observed.append(len(connection.atomic_blocks))
        if change == "file":
            FileObject.objects.filter(pk=data["signing_file_id"]).update(checksum="f" * 64)
        if change == "revoke":
            grant_operation(ctx.other_person, "annotation.manage_project_signing", effect="deny")
        return original_exists(key)

    monkeypatch.setattr(controlled_files, "get_file_storage", lambda row: storage)
    monkeypatch.setattr(storage, "exists", exists)
    if change == "none":
        result = services.update_project_signing(ctx.other, ctx.project.pk, data)
        assert result["state"] == "CONFIRMED"
    else:
        with pytest.raises((HttpError, PermissionDenied)):
            services.update_project_signing(ctx.other, ctx.project.pk, data)
        assert services.project_signing(ctx.other, ctx.project.pk)["state"] != "CONFIRMED"
    assert observed == [depth]


def test_signing_replay_and_missing_proof_never_probe_inside_lock(signing, monkeypatch):
    from django.db import transaction

    from modules.integration.use_cases import controlled_files

    ctx = signing
    services.ensure_project_signing(ctx.project)
    data = payload(ctx)
    first = services.update_project_signing(ctx.other, ctx.project.pk, data)
    monkeypatch.setattr(
        controlled_files, "get_file_storage", lambda *a: pytest.fail("unexpected storage probe")
    )
    assert services.update_project_signing(ctx.other, ctx.project.pk, data) == first
    with transaction.atomic(), pytest.raises(HttpError) as missing:
        files.validate_file_reference(
            ctx.other,
            data["signing_file_id"],
            project_id=ctx.project.pk,
            purpose="SIGNING",
        )
    assert missing.value.status_code == 409


def test_signing_replay_reads_state_and_history_under_same_short_lock(signing, monkeypatch):
    from django.db import connection
    from django.db.models.query import QuerySet

    from modules.annotation.models import ProjectSigning

    services.ensure_project_signing(signing.project)
    data = payload(signing)
    original = QuerySet.first
    armed = True
    returned_without_lock = []
    committed = []
    depth = len(connection.atomic_blocks)

    def first(query):
        nonlocal armed
        row = original(query)
        if armed and query.model is ProjectSigning:
            armed = False
            returned_without_lock.append(not query.query.select_for_update)
            if not query.query.select_for_update:
                committed.append(
                    services.update_project_signing(signing.other, signing.project.pk, data)
                )
            else:
                assert len(connection.atomic_blocks) == depth + 1
        return row

    monkeypatch.setattr(QuerySet, "first", first)
    response = services.update_project_signing(signing.other, signing.project.pk, data)
    assert returned_without_lock == [False]
    assert response["state"] == "CONFIRMED"
    assert response["version"] == response["history"][-1]["version"]


@pytest.mark.parametrize(
    "change",
    [
        {"signing_file_id": None},
        {"signing_confirmed_at": None},
        {"signing_confirmed_at": "2026-10-28T10:00:00"},
    ],
)
def test_incomplete_or_naive_confirmation_rejected(signing, change):
    with pytest.raises(HttpError) as exc:
        services.update_project_signing(
            signing.other, signing.project.pk, payload(signing, **change)
        )
    assert exc.value.status_code == 422


def test_explicit_scope_deny_revokes_todos_save_and_attachment_access(signing):
    ctx = signing
    services.ensure_project_signing(ctx.project)
    data = payload(ctx)
    grant_operation(ctx.other_person, "annotation.manage_project_signing", effect="deny")
    assert services.signing_todo_count(ctx.other) == 0
    with pytest.raises(PermissionDenied):
        services.update_project_signing(ctx.other, ctx.project.pk, data)
    grant_operation(ctx.other_person, "annotation.view_project", effect="deny")
    with pytest.raises((PermissionDenied, Http404)):
        files.download_file(ctx.other, data["signing_file_id"])


def test_signing_read_deny_also_bars_pmo_write_and_global_capability(signing):
    ctx = signing
    grant_operation(ctx.other_person, "annotation.view_project_signing", effect="deny")
    assert not services.capabilities(ctx.other)["can_manage_project_signing"]
    assert services.signing_todo_count(ctx.other) == 0
    with pytest.raises(PermissionDenied):
        files.upload_file(ctx.other, ctx.project.pk, "SIGNING", SimpleUploadedFile("x.png", PNG))


def test_http_contract_returns_history_and_scoped_pending_pool(signing, client, settings):
    from modules.iam.models import FeishuIdentity

    ctx = signing
    settings.SESSION_COOKIE_SECURE = False
    client.force_login(ctx.other)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=ctx.other).pk
    session["iam_auth_version"] = ctx.other.auth_version
    session.save()
    services.ensure_project_signing(ctx.project)
    path = f"/api/v1/annotation-projects/projects/{ctx.project.pk}/signing"
    assert client.get(path).json()["required"]
    todo_page = client.get("/api/v1/annotation-projects/project-signing-todos").json()
    assert todo_page["count"] == 1
    assert todo_page["items"][0]["target_url"] == f"/projects/{ctx.project.pk}/signing"
    response = client.put(path, payload(ctx), content_type="application/json")
    assert response.status_code == 200, response.content
    assert response.json()["history"][0]["after"]["state"] == "CONFIRMED"
    assert response.json()["history"][0]["before"]["state"] == "PENDING"


def test_revision_cannot_be_changed_by_raw_database_write(signing):
    from django.db import DatabaseError, connection, transaction

    result = services.update_project_signing(signing.other, signing.project.pk, payload(signing))
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "UPDATE project_signing_revision SET reason = %s WHERE id = %s",
            ["tampered", result["history"][0]["id"]],
        )
    assert services.project_signing(signing.other, signing.project.pk)["history"][0]["reason"] == ""


@pytest.mark.parametrize("invalid", ["purpose", "ready", "missing_storage", "different_project"])
def test_invalid_attachment_cannot_confirm_or_close_todo(signing, invalid):
    from django.core.files.storage import default_storage

    from modules.annotation.models import Project, ProjectSigning
    from modules.integration.models import FileObject

    ctx = signing
    services.ensure_project_signing(ctx.project)
    data = payload(ctx)
    file = FileObject.objects.get(pk=data["signing_file_id"])
    if invalid == "purpose":
        file.purpose = "PROFIT"
    elif invalid == "ready":
        file.status = "ACTIVE"
    elif invalid == "missing_storage":
        default_storage.delete(file.storage_key)
    else:
        other = Project.objects.get(pk=ctx.project.pk)
        other.pk = None
        other.project_code = "OTHER-SIGNING"
        other.project_name = "其他项目"
        other.save()
        file.project = other
    file.save()
    with pytest.raises((HttpError, Http404)):
        services.update_project_signing(ctx.other, ctx.project.pk, data)
    assert ProjectSigning.objects.get(project=ctx.project).state == "PENDING"
    assert services.signing_todo_count(ctx.other) == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_edit_has_one_winner_and_one_revision(signing):
    from concurrent.futures import ThreadPoolExecutor

    from django.db import close_old_connections

    from modules.annotation.models import ProjectSigningRevision
    from modules.iam.models import User

    ctx = signing
    data = payload(ctx)
    actor_id, project_id = ctx.other.pk, ctx.project.pk

    def save(key):
        close_old_connections()
        try:
            actor = User.objects.get(pk=actor_id)
            return services.update_project_signing(
                actor, project_id, {**data, "idempotency_key": key}
            )["state"]
        except HttpError as exc:
            return exc.status_code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ["parallel-a", "parallel-b"]))
    assert set(results) == {"CONFIRMED", 409}
    assert ProjectSigningRevision.objects.count() == 1


@pytest.mark.parametrize("evidence", ["valid", "wrong_project", "not_ready", "missing_file"])
def test_migration_preserves_quotes_and_only_confirms_valid_references(signing, evidence):
    from importlib import import_module
    from types import SimpleNamespace

    from django.apps import apps
    from django.db import connection
    from django.utils import timezone

    from modules.annotation.models import (
        Project,
        ProjectSigning,
        ProjectSigningRevision,
        ProjectTrialResultRevision,
    )
    from modules.integration.models import FileObject

    ctx = signing
    ctx.other.first_name = ""
    ctx.other.last_name = ""
    ctx.other.save(update_fields=["first_name", "last_name"])
    ctx.other_person.name = "历史签单人陈宁"
    ctx.other_person.save(update_fields=["name"])
    data = payload(ctx)
    file = FileObject.objects.get(pk=data["signing_file_id"])
    if evidence == "wrong_project":
        other = Project.objects.get(pk=ctx.project.pk)
        other.pk = None
        other.project_code = "MIGRATE-OTHER"
        other.project_name = "历史外部项目"
        other.status = "CANCELLED"
        other.save()
        file.project = other
    elif evidence == "not_ready":
        file.status = "ACTIVE"
    file.save()
    revision = ProjectTrialResultRevision.objects.create(
        trial=ctx.trial,
        revision=1,
        result="SUCCESS",
        recorded_by=ctx.actor,
        recorded_at=timezone.now(),
    )
    quote = ProjectQuote.objects.create(
        project=ctx.project,
        trial_result_revision=revision,
        round=1,
        status="SUCCEEDED",
        pricing_method="计件",
        unit_price=1,
        is_legacy=False,
        created_by=ctx.actor,
        submitted_by=ctx.actor,
        submitted_at=timezone.now(),
        updated_by=ctx.other,
        signing_required_at_review=True,
        signing_confirmation_result="CONFIRMED",
        signing_confirmed_at=timezone.now(),
        signing_file=file if evidence != "missing_file" else None,
    )
    old = (quote.signing_file_id, quote.signing_confirmed_at, quote.signing_confirmation_result)
    migration = import_module("modules.annotation.migrations.0089_project_signing")
    migration.migrate_project_signing(apps, SimpleNamespace(connection=connection))
    row = ProjectSigning.objects.get(project=ctx.project)
    assert row.state == ("CONFIRMED" if evidence == "valid" else "HISTORICAL")
    assert row.source_quote_id == quote.pk
    assert ProjectSigningRevision.objects.get(signing=row).source_quote_id == quote.pk
    assert ProjectSigningRevision.objects.get(signing=row).actor_name == "历史签单人陈宁"
    assert services.signing_todo_count(ctx.other) == (0 if evidence == "valid" else 1)
    quote.refresh_from_db()
    assert (
        quote.signing_file_id,
        quote.signing_confirmed_at,
        quote.signing_confirmation_result,
    ) == old


def test_quote_view_remains_available_with_signing_read_denied(signing):
    ctx = signing
    grant_operation(ctx.person, "annotation.view_quotation", "self")
    grant_operation(ctx.person, "annotation.view_project_signing", "self", effect="deny")
    result = services.project_detail(ctx.actor, ctx.project.pk)
    assert result["signing_summary"] is None
    assert result.get("quotation_summary") == {
        "is_supplementary": False,
        "submitted_by_name": None,
        "quote_id": None,
        "quote_round": None,
        "latest_quote_status": None,
        "has_newer_quote": False,
        "pricing_method": None,
        "unit_price": None,
    }


def test_approved_quote_pricing_is_hidden_without_quotation_permission(signing):
    from modules.annotation.models import ProjectTrialResultRevision

    ctx = signing
    revision = ProjectTrialResultRevision.objects.create(
        trial=ctx.trial,
        revision=1,
        result="SUCCESS",
        recorded_by=ctx.actor,
        recorded_at=timezone.now(),
    )
    ProjectQuote.objects.create(
        project=ctx.project,
        trial_result_revision=revision,
        round=1,
        status="SUCCEEDED",
        pricing_method="计件",
        unit_price="12.500000",
        is_legacy=False,
        created_by=ctx.actor,
        submitted_by=ctx.actor,
        submitted_at=timezone.now(),
        updated_by=ctx.actor,
    )
    grant_operation(ctx.person, "annotation.view_quotation", "self")
    visible = services.project_detail(ctx.actor, ctx.project.pk)
    assert visible["quotation_summary"]["pricing_method"] == "计件"
    assert str(visible["quotation_summary"]["unit_price"]) == "12.500000"

    grant_operation(ctx.person, "annotation.view_quotation", "self", effect="deny")
    hidden = services.project_detail(ctx.actor, ctx.project.pk)
    assert hidden["quotation_summary"] is None


def test_signing_todos_supports_keyword_search(signing):
    ctx = signing
    services.ensure_project_signing(ctx.project)
    matched = services.signing_todos(ctx.other, search=ctx.project.project_code)
    assert matched["count"] == 1
    assert matched["items"][0]["project_id"] == ctx.project.pk
    missed = services.signing_todos(ctx.other, search="不存在的关键词XYZ")
    assert missed["count"] == 0
