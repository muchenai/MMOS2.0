"""目录确认必须绑定真实预览，投递前不写 HR、不自动开通账号。"""

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam.models import LoginGrant, User
from modules.integration import services
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_directory_resolution import decide
from test_directory_resolution import decision_roster as decision_fixture  # noqa: F401
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def ready(request, settings, monkeypatch):
    from dataclasses import replace

    from modules.iam.permission_catalog import BUSINESS_CATALOG

    settings.FEISHU_DIRECTORY_IMPORT_ENABLED = True
    # 先验证未来调用者；交付前不能把 pending 动作标成 integrated。
    definition = BUSINESS_CATALOG["integration.confirm_import"]
    monkeypatch.setitem(
        BUSINESS_CATALOG,
        "integration.confirm_import",
        replace(definition, integration_status="integrated"),
    )
    r = request.getfixturevalue("decision_fixture")
    assert decide(r).status_code == 200
    r.batch.refresh_from_db()
    r.confirm_payload = dict(
        expected_version=r.batch.version,
        preview_digest=r.batch.preview_digest,
        idempotency_key="confirmation-1",
    )
    return r


def confirm(r, payload=None):
    return services.confirm_directory_import(r.actor, r.batch.pk, payload or r.confirm_payload)


def test_confirmation_records_evidence_before_business_writes(
    ready, django_capture_on_commit_callbacks
):
    r = ready
    counts = tuple(model.objects.count() for model in (Person, User, LoginGrant))
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        result = confirm(r)
    assert result.status == "CONFIRMED"
    assert result.confirmed_by_id == r.actor.pk
    assert len(callbacks) == 1
    assert counts == tuple(model.objects.count() for model in (Person, User, LoginGrant))
    assert r.config.authority_mode == "INITIALIZING"


def test_duplicate_confirmation_does_not_enqueue_twice(ready, django_capture_on_commit_callbacks):
    r = ready
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        first = confirm(r)
        second = confirm(r)
    assert first.pk == second.pk
    assert len(callbacks) == 1


def test_stale_confirmation_cannot_write(ready):
    r = ready
    with pytest.raises(HttpError) as error:
        confirm(r, {**r.confirm_payload, "expected_version": r.batch.version - 1})
    assert error.value.status_code == 409
    assert not Person.objects.filter(employee_no="NEW-01").exists()


def test_confirm_permission_is_not_inferred_from_preview(ready):
    from modules.iam.models import PermissionScope

    r = ready
    PermissionScope.objects.filter(person=r.person, permission__codename="confirm_import").delete()
    with pytest.raises(PermissionDenied):
        confirm(r)


def test_development_switch_is_closed_by_default(ready, settings):
    settings.FEISHU_DIRECTORY_IMPORT_ENABLED = False
    with pytest.raises(HttpError) as error:
        confirm(ready)
    assert error.value.status_code == 503


def test_http_confirm_and_preflight_use_typed_confirmation_protocol(ready):
    r = ready
    base = f"/api/v1/integrations/feishu/directory/batches/{r.batch.pk}"
    response = r.client.post(
        base + "/preflight",
        data=dict(expected_version=r.batch.version, preview_digest=r.batch.preview_digest),
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json()["can_confirm"] is True
    response = r.client.post(
        base + "/confirm", data=r.confirm_payload, content_type="application/json"
    )
    assert response.status_code == 200, response.content
    assert response.json()["status"] == "CONFIRMED"
    assert not Person.objects.filter(employee_no="NEW-01").exists()


def test_person_import_requires_mapping_edit_permission_as_well(ready):
    from modules.iam.models import PermissionScope

    r = ready
    PermissionScope.objects.filter(person=r.person, permission__codename="edit_person").delete()
    with pytest.raises(PermissionDenied):
        confirm(r)


@pytest.mark.parametrize("batch_id", [True, "1", 0, -1])
def test_public_confirmation_rejects_invalid_batch_id_before_receipt(ready, batch_id):
    with pytest.raises(HttpError) as error:
        services.confirm_directory_import(ready.actor, batch_id, ready.confirm_payload)
    assert error.value.status_code == 422


def test_cancel_is_still_available_after_emergency_import_switch_off(ready, settings):
    r = ready
    result = confirm(r)
    settings.FEISHU_DIRECTORY_IMPORT_ENABLED = False
    cancelled = services.cancel_directory_import(
        r.actor, result.pk, dict(expected_version=result.version)
    )
    assert cancelled.status == "CANCELLED"
    assert not Person.objects.filter(employee_no="NEW-01").exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_identical_confirmations_have_one_receipt_and_one_enqueue(ready, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.integration import tasks
    from modules.integration.models import DirectoryImportConfirmation

    r = ready
    queued = []
    monkeypatch.setattr(tasks.execute_directory_import_task, "delay", queued.append)
    barrier = Barrier(2)

    def submit():
        close_old_connections()
        try:
            actor = User.objects.get(pk=r.actor.pk)
            barrier.wait(timeout=10)
            return services.confirm_directory_import(actor, r.batch.pk, r.confirm_payload).pk
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        assert [f.result(timeout=30) for f in futures] == [r.batch.pk, r.batch.pk]
    assert queued == [r.batch.pk]
    assert DirectoryImportConfirmation.objects.filter(batch=r.batch).count() == 1
    assert not Person.objects.filter(employee_no="NEW-01").exists()
