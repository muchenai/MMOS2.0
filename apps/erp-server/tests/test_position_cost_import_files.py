"""Cost evidence preserves exact bytes, current authority and atomic replay."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.core.exceptions import PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection
from ninja.errors import HttpError
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from finance_test_helpers import business_values, grant_finance
from modules.iam.models import User
from modules.integration import services as files
from modules.integration.models import FileObject
from modules.payroll import services
from modules.payroll.models import PositionCostChange, PositionCostVersion

pytestmark = pytest.mark.django_db
HEADER = "生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）\n"
CONTENT = HEADER + "2026-07,测试职位,182.73,22.84\n"


@pytest.fixture
def actor(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = str(tmp_path)
    settings.LEGACY_MEDIA_ROOT = str(tmp_path)
    user, person = create_ready_actor(settings)
    attach_company_fixture(person)
    user.is_superuser = True
    user.save(update_fields=["is_superuser"])
    monkeypatch.setattr(
        "modules.payroll.use_cases.position_cost_commands._handoff_position_cost_changes",
        lambda change_ids: None,
    )
    return user


def source(actor, data=None):
    return services.upload_position_cost_import_file(
        actor, SimpleUploadedFile("原件.csv", data or CONTENT.encode(), content_type="text/csv")
    )


def apply(actor, content=CONTENT, archive_id=None, digest=None):
    if digest is None:
        digest = services.import_position_costs(actor, content=content, archive_id=archive_id)[
            "digest"
        ]
    return services.import_position_costs(
        actor, content=content, apply=True, preview_digest=digest, archive_id=archive_id
    )


def bytes_for(file_id):
    with files.open_file_object(file_id) as stream:
        return stream.read()


def test_original_and_edited_content_keep_separate_exact_bytes(actor):
    raw = ("\ufeff" + CONTENT.replace("\n", "\r\n")).encode()
    uploaded = source(actor, raw)
    edited = CONTENT.replace("182.73,22.84", "200.00,25.00")
    result = apply(actor, edited, uploaded["archive_id"])
    assert bytes_for(result["original_file_id"]) == raw
    assert bytes_for(result["submitted_file_id"]) == edited.encode()
    assert result["original_file_id"] != result["submitted_file_id"]
    assert str(PositionCostVersion.objects.get().daily_cost) == "200.00"


def test_text_only_replay_returns_original_receipt_after_later_cost_edit(actor, monkeypatch):
    preview = services.import_position_costs(actor, content=CONTENT)
    first = apply(actor, digest=preview["digest"])
    assert first["original_file_id"] is None
    assert bytes_for(first["submitted_file_id"]) == CONTENT.encode()
    PositionCostVersion.objects.update(daily_cost="300", version=2)

    def unavailable(*args, **kwargs):
        raise OSError("storage unavailable during completed replay")

    monkeypatch.setattr(files, "store_owned_file", unavailable)
    assert apply(actor, digest=preview["digest"]) == first
    assert apply(actor, archive_id=first["archive_id"], digest=preview["digest"]) == first
    assert FileObject.objects.filter(status="READY").count() == 1
    assert PositionCostChange.objects.count() == 1
    assert str(PositionCostVersion.objects.get().daily_cost) == "300.00"


def test_all_unchanged_has_replayable_evidence(actor):
    apply(actor)
    preview = services.import_position_costs(actor, content=CONTENT)
    result = apply(actor, digest=preview["digest"])
    assert result["created_count"] == 0 and result["unchanged_count"] == 1
    assert apply(actor, digest=preview["digest"]) == result
    assert services.list_position_cost_import_archives(actor)["total"] == 2


def test_pre_archive_cost_receipt_replay_keeps_legacy_client_compatible(actor):
    preview = services.import_position_cost_csv(
        actor=actor, content=CONTENT, source_reference="页面导入"
    )
    services.import_position_cost_csv(
        actor=actor,
        content=CONTENT,
        source_reference="页面导入",
        apply=True,
        preview_digest=preview.digest,
    )
    result = apply(actor, digest=preview.digest)
    assert result["original_file_id"] is None
    assert bytes_for(result["submitted_file_id"]) == CONTENT.encode()
    assert PositionCostVersion.objects.count() == PositionCostChange.objects.count() == 1
    assert apply(actor, digest=preview.digest) == result


def test_stale_preview_never_writes_cost_or_file(actor):
    preview = services.import_position_costs(actor, content=CONTENT)
    with pytest.raises(HttpError):
        apply(actor, CONTENT + "\n", digest=preview["digest"])
    assert not PositionCostVersion.objects.exists()
    assert not FileObject.objects.exists()


def test_unmatched_preview_receipt_rejects_without_file_or_cost_writes(actor):
    with pytest.raises(HttpError) as error:
        apply(actor, digest="a" * 64)
    assert error.value.status_code == 422
    assert not PositionCostVersion.objects.exists()
    assert not FileObject.objects.exists()


@pytest.mark.parametrize("original", [True, False])
def test_storage_failure_never_writes_costs_and_retry_is_possible(actor, monkeypatch, original):
    from modules.integration.use_cases import file_uploads

    save = file_uploads.save_owned_upload

    def fail(*args):
        raise OSError("synthetic storage failure")

    monkeypatch.setattr(file_uploads, "save_owned_upload", fail)
    with pytest.raises(HttpError) as error:
        source(actor) if original else apply(actor)
    assert error.value.status_code == 503
    assert not PositionCostVersion.objects.exists()
    assert not FileObject.objects.filter(status="READY").exists()
    monkeypatch.setattr(file_uploads, "save_owned_upload", save)
    result = apply(actor)
    assert result["created_count"] == 1


def test_revoked_during_upload_rejects_publication(actor, monkeypatch):
    from modules.integration.use_cases import file_uploads

    save = file_uploads.save_owned_upload

    def revoke(storage, key, content):
        result = save(storage, key, content)
        User.objects.filter(pk=actor.pk).update(is_active=False)
        return result

    monkeypatch.setattr(file_uploads, "save_owned_upload", revoke)
    with pytest.raises(PermissionDenied):
        apply(actor)
    assert not PositionCostVersion.objects.exists()
    assert not FileObject.objects.filter(status="READY").exists()


def test_failed_apply_then_changed_content_preserves_source_and_prior_attempt(actor, monkeypatch):
    from modules.payroll.use_cases import position_cost_maintenance

    uploaded = source(actor)
    original = position_cost_maintenance._import

    def conflict(*args, **kwargs):
        if kwargs["apply"]:
            raise HttpError(409, "synthetic concurrent change")
        return original(*args, **kwargs)

    monkeypatch.setattr(position_cost_maintenance, "_import", conflict)
    with pytest.raises(HttpError):
        apply(actor, archive_id=uploaded["archive_id"])
    assert not PositionCostVersion.objects.exists()
    monkeypatch.setattr(position_cost_maintenance, "_import", original)
    changed = CONTENT.replace("182.73,22.84", "100.00,12.50")
    result = apply(actor, changed, uploaded["archive_id"])
    assert bytes_for(result["original_file_id"]) == CONTENT.encode()
    assert bytes_for(result["submitted_file_id"]) == changed.encode()
    assert services.list_position_cost_import_archives(actor)["total"] == 1
    assert FileObject.objects.filter(status="READY").count() == 3


def test_current_scope_owner_and_explicit_deny_control_file_read(actor, settings):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    uploaded = source(actor)
    reader, person = create_ready_actor(settings, suffix="reader")
    attach_company_fixture(person)
    activate_granular_permissions()
    grant_finance(person, "position_cost")
    for action in ("view", "import"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(PositionCostVersion),
            codename=f"{action}_position_costs",
        )
        grant_operation(person, f"payroll.{action}_position_costs")
    with pytest.raises(PermissionDenied):
        files.download_file(reader, uploaded["original_file_id"])
    own = source(reader)
    with pytest.raises(PermissionDenied):
        apply(actor, archive_id=own["archive_id"])
    response = files.download_file(actor, own["original_file_id"])
    assert b"".join(response.streaming_content) == CONTENT.encode()
    grant_operation(person, "payroll.import_position_costs", effect="deny")
    with pytest.raises(PermissionDenied):
        files.download_file(reader, own["original_file_id"])
    with pytest.raises(PermissionDenied):
        services.list_position_cost_import_archives(reader)
    actor.is_superuser = False
    actor.save(update_fields=["is_superuser"])
    with pytest.raises(PermissionDenied):
        files.download_file(actor, uploaded["original_file_id"])


def test_same_uploader_loses_file_access_after_company_transfer(actor, settings):
    from django.contrib.auth.models import Permission
    from django.contrib.contenttypes.models import ContentType

    from modules.hr.models import Person
    from modules.organization.models import Organization

    reader, person = create_ready_actor(settings, suffix="scoped")
    attach_company_fixture(person)
    person.position.position_name = "Scoped cost position"
    person.position.save(update_fields=["position_name"])
    activate_granular_permissions()
    grant_finance(person, "position_cost")
    for action in ("view", "import"):
        Permission.objects.get_or_create(
            content_type=ContentType.objects.get_for_model(PositionCostVersion),
            codename=f"{action}_position_costs",
        )
        grant_operation(person, f"payroll.{action}_position_costs")
    uploaded = source(reader)
    result = apply(
        reader, CONTENT.replace("测试职位", "Scoped cost position"), uploaded["archive_id"]
    )
    other_company = Organization.objects.create(
        organization_code="OTHER-COST",
        organization_name="Other company",
        organization_type="COMPANY",
    )
    Person.objects.filter(pk=person.pk).update(company=other_company)
    for file_id in (result["original_file_id"], result["submitted_file_id"]):
        with pytest.raises(PermissionDenied):
            files.download_file(reader, file_id)
    assert services.list_position_cost_import_archives(reader)["total"] == 0
    assert services.list_position_cost_import_archives(actor)["total"] == 1


@pytest.mark.parametrize(
    "name,data",
    [
        ("cost.txt", b"abc"),
        ("cost.csv", b"\xff"),
        ("cost.csv", b"x" * (1024 * 1024 + 1)),
        ("cost.csv", b""),
    ],
    ids=["extension", "encoding", "oversize", "empty"],
)
def test_invalid_source_never_publishes_file(actor, name, data):
    with pytest.raises(HttpError) as error:
        services.upload_position_cost_import_file(actor, SimpleUploadedFile(name, data))
    assert error.value.status_code == 422
    assert not FileObject.objects.exists()


def test_actual_state_change_during_storage_rejects_stale_preview(actor, monkeypatch):
    from modules.integration.use_cases import file_uploads
    from modules.organization.models import Position
    from modules.payroll.models import PositionCostImportArchive

    save = file_uploads.save_owned_upload

    def concurrent_insert(storage, key, content):
        result = save(storage, key, content)
        position = Position.objects.get(position_name="测试职位")
        PositionCostVersion.objects.create(
            position=position,
            position_name=position.position_name,
            effective_month="2026-07-01",
            daily_cost="182.73",
        )
        return result

    monkeypatch.setattr(file_uploads, "save_owned_upload", concurrent_insert)
    with pytest.raises(HttpError):
        apply(actor)
    assert PositionCostVersion.objects.count() == 1
    assert not PositionCostChange.objects.exists()
    assert PositionCostImportArchive.objects.get().status == "STORED"
    assert services.list_position_cost_import_archives(actor)["total"] == 0


def test_completed_archive_cannot_be_repurposed_or_replayed_by_revoked_actor(actor):
    result = apply(actor)
    with pytest.raises(HttpError) as error:
        apply(actor, CONTENT + "\n", result["archive_id"], result["digest"])
    assert error.value.status_code == 409
    User.objects.filter(pk=actor.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        apply(actor, archive_id=result["archive_id"], digest=result["digest"])
    assert PositionCostChange.objects.count() == 1


def test_multipart_api_and_completed_history_are_scoped_metadata(actor, client):
    from modules.iam.models import FeishuIdentity

    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    base = "/api/v1/payroll/position-costs/import"
    uploaded = client.post(
        base + "/file", {"file": SimpleUploadedFile("raw.csv", CONTENT.encode())}
    )
    assert uploaded.status_code == 200
    source_id = uploaded.json()["archive_id"]
    preview = client.post(
        base, {"content": CONTENT, "archive_id": source_id}, content_type="application/json"
    )
    assert preview.status_code == 200
    result = client.post(
        base,
        {
            "content": CONTENT,
            "archive_id": source_id,
            "apply": True,
            "preview_digest": preview.json()["digest"],
        },
        content_type="application/json",
    )
    assert result.status_code == 200
    history = client.get(base + "/archives?limit=1").json()
    assert history["total"] == 1
    assert history["items"][0]["field_access"]["original_file"]["exportable"]
    assert business_values(history["items"][0]) == {
        "id": result.json()["archive_id"],
        "original_name": "raw.csv",
        "created_at": history["items"][0]["created_at"],
        "actor_name": "测试人员",
        "original_file_id": uploaded.json()["original_file_id"],
        "submitted_file_id": result.json()["submitted_file_id"],
    }
    assert client.get(base + "/archives?offset=-1").status_code == 422


@pytest.mark.django_db(transaction=True)
def test_concurrent_apply_has_one_receipt_file_and_cost_and_no_storage_transaction(
    actor, monkeypatch
):
    from modules.integration.use_cases import file_uploads

    preview = services.import_position_costs(actor, content=CONTENT)
    rendezvous = Barrier(2)
    save = file_uploads.save_owned_upload

    def synchronized_save(storage, key, content):
        assert not connection.in_atomic_block
        rendezvous.wait(timeout=20)
        return save(storage, key, content)

    monkeypatch.setattr(file_uploads, "save_owned_upload", synchronized_save)

    def run():
        close_old_connections()
        try:
            return apply(actor, digest=preview["digest"])
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run) for _ in range(2)]
        results = [future.result(timeout=40) for future in futures]
    assert results[0] == results[1]
    assert PositionCostChange.objects.count() == 1
    assert PositionCostVersion.objects.count() == 1
    assert FileObject.objects.filter(status="READY").count() == 1
    assert services.list_position_cost_import_archives(actor)["total"] == 1
