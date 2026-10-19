"""确认后逐项真实写域服务；Worker 不可重复写、借旧权限写或提前切权威。"""

from copy import deepcopy

import pytest
from django.test import TestCase

from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, User, UserPersonLink
from modules.integration import services
from modules.integration.models import (
    DirectoryImportConfirmation,
    DirectoryImportEntry,
    FeishuPersonMapping,
)
from test_directory_confirmation import ready as confirmation_fixture  # noqa: F401
from test_directory_preview import complete
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_directory_resolution import decide
from test_directory_resolution import decision_roster as decision_fixture  # noqa: F401
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def ready(request):
    return request.getfixturevalue("confirmation_fixture")


def confirmed(r, *, second=False):
    if second:
        source = deepcopy(r.snapshot["users"][-1])
        source.update(open_id="ou-new-2", employee_no="NEW-02", name="第二员工", user_id="u-new-2")
        r.snapshot["users"].append(source)
        r.batch = complete(r, "two-confirmed-people")
        for item in r.batch.sync_items.filter(entity_kind="PERSON", person__isnull=True):
            assert decide(r, item).status_code == 200
        r.batch.refresh_from_db()
    with TestCase.captureOnCommitCallbacks(execute=False):
        services.confirm_directory_import(
            r.actor,
            r.batch.pk,
            dict(
                expected_version=r.batch.version,
                preview_digest=r.batch.preview_digest,
                idempotency_key="worker-confirmation",
            ),
        )
    return DirectoryImportConfirmation.objects.get(batch=r.batch)


def run(r):
    services.execute_directory_import(r.batch.pk)
    r.batch.refresh_from_db()
    r.config.refresh_from_db()


def test_two_writes_advance_own_checkpoint_and_switch_only_when_complete(ready):
    r = ready
    receipt = confirmed(r, second=True)
    before = [m.objects.count() for m in (User, LoginGrant, FeishuIdentity, UserPersonLink)]
    run(r)
    assert r.batch.status == "SUCCEEDED", r.batch.error_code
    assert r.config.authority_mode == "ERP"
    assert set(
        Person.objects.filter(employee_no__in=["NEW-01", "NEW-02"]).values_list("name", flat=True)
    ) == {"新员工", "第二员工"}
    assert (
        EmploymentAssignment.objects.filter(
            person__employee_no__in=["NEW-01", "NEW-02"], is_primary=True, status="ACTIVE"
        ).count()
        == 2
    )
    assert FeishuPersonMapping.objects.filter(open_id__in=["ou-new", "ou-new-2"]).count() == 2
    assert before == [m.objects.count() for m in (User, LoginGrant, FeishuIdentity, UserPersonLink)]
    receipt.refresh_from_db()
    assert not receipt.active and receipt.worker_token is None
    assert receipt.initial_preview_digest == r.batch.preview_digest
    assert receipt.checkpoint_config_version > receipt.initial_config_version
    assert receipt.entries.filter(changed=True, completed_at__isnull=False).count() == 2


def test_duplicate_worker_preserves_success_receipts_and_never_reimports(ready):
    from modules.hr.models import DirectoryPersonImportReceipt

    r = ready
    confirmed(r)
    run(r)
    snapshot = list(DirectoryImportEntry.objects.values())
    counts = [m.objects.count() for m in (Person, EmploymentAssignment, FeishuPersonMapping)]
    version = r.config.version
    run(r)
    assert r.batch.status == "SUCCEEDED"
    assert snapshot == list(DirectoryImportEntry.objects.values())
    assert counts == [
        m.objects.count() for m in (Person, EmploymentAssignment, FeishuPersonMapping)
    ]
    assert r.config.version == version
    receipt = DirectoryPersonImportReceipt.objects.get(
        actor=r.actor, idempotency_key=f"directory-item:{r.item.pk}"
    )
    assert receipt.person.employee_no == "NEW-01"
    assert receipt.person_id == DirectoryImportEntry.objects.get(item=r.item).result_person_id
    assert receipt.result_version == receipt.person.assignment_version


@pytest.mark.parametrize("change", ["unclaimed", "source", "version", "actor", "permission"])
def test_trusted_person_import_requires_stored_confirmed_execution_basis(ready, change):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.integration.use_cases.directory_execution import _claim

    r = ready
    confirmed(r)
    if change != "unclaimed":
        _claim(r.batch.pk)
    item = r.batch.sync_items.get(pk=r.item.pk)
    item.status = "PROCESSING"
    item.version += 1
    if change == "source":
        item.after_snapshot["open_id"] = "ou_forged"
    elif change == "version":
        item.version += 1
    item.save()
    actor = r.actor
    if change == "actor":
        actor = User.objects.create_user(username="foreign-importer")
    elif change == "permission":
        PermissionScope.objects.filter(permission__codename="manage_mapping").delete()
    with pytest.raises((HttpError, PermissionDenied)):
        services.apply_confirmed_directory_person(actor, item.pk)
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    assert not FeishuPersonMapping.objects.filter(open_id__in=["ou-new", "ou_forged"]).exists()


@pytest.mark.parametrize("change", ["master", "permission", "payload", "config", "actor"])
def test_changed_basis_or_revocation_blocks_all_writes(ready, change):
    r = ready
    confirmed(r)
    if change == "master":
        Person.objects.filter(pk=r.person.pk).update(name="人工修改")
    elif change == "permission":
        PermissionScope.objects.filter(
            person=r.person, permission__codename="confirm_import"
        ).delete()
    elif change == "payload":
        r.batch.sync_items.filter(pk=r.item.pk).update(after_snapshot={"name": "篡改"})
    elif change == "actor":
        User.objects.filter(pk=r.actor.pk).update(is_active=False)
    else:
        r.config.version += 1
        r.config.save()
    run(r)
    assert r.batch.status == "FAILED"
    assert r.config.authority_mode == "INITIALIZING"
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    assert r.batch.failures.exists()


def test_mapping_failure_rolls_back_domain_write_and_keeps_authority(ready, monkeypatch):
    from modules.hr.models import DirectoryPersonImportReceipt
    from modules.integration.use_cases import directory_mappings

    r = ready
    confirmed(r)
    reached = []

    def fail(*args, **kwargs):
        # Fail inside the same transaction AFTER the real HR service persisted.
        person = Person.objects.get(employee_no="NEW-01")
        assert EmploymentAssignment.objects.filter(person=person).exists()
        assert DirectoryPersonImportReceipt.objects.filter(person=person).exists()
        reached.append(person.pk)
        raise RuntimeError("sensitive upstream text must not be persisted")

    monkeypatch.setattr(directory_mappings, "_save_mapping", fail)
    run(r)
    assert len(reached) == 1
    assert r.batch.status == "FAILED"
    assert r.config.authority_mode == "INITIALIZING"
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    assert not FeishuPersonMapping.objects.filter(open_id="ou-new").exists()
    assert not EmploymentAssignment.objects.filter(person_id__in=reached).exists()
    assert not DirectoryPersonImportReceipt.objects.filter(person_id__in=reached).exists()
    assert not DirectoryImportEntry.objects.filter(completed_at__isnull=False).exists()
    assert "sensitive" not in str(list(r.batch.failures.values()))


def test_partial_failure_preserves_success_without_switching_authority(ready, monkeypatch):
    r = ready
    confirmed(r, second=True)
    from modules.hr import services as hr

    real = hr.import_directory_person

    def sometimes_fail(actor, command):
        if command.employee_no == "NEW-02":
            raise RuntimeError("domain unavailable")
        return real(actor, command)

    monkeypatch.setattr(hr, "import_directory_person", sometimes_fail)
    run(r)
    assert r.batch.status == "PARTIAL_FAILED"
    assert r.config.authority_mode == "INITIALIZING"
    assert Person.objects.filter(employee_no="NEW-01").exists()
    assert not Person.objects.filter(employee_no="NEW-02").exists()
    assert DirectoryImportEntry.objects.filter(completed_at__isnull=False).count() == 1


def test_live_lease_prevents_a_second_worker_from_writing(ready):
    from datetime import timedelta
    from uuid import uuid4

    from django.utils import timezone

    r = ready
    receipt = confirmed(r)
    receipt.worker_token, receipt.lease_until = uuid4(), timezone.now() + timedelta(minutes=1)
    receipt.save()
    run(r)
    assert r.batch.status == "CONFIRMED"
    assert not Person.objects.filter(employee_no="NEW-01").exists()


def test_department_and_position_commands_keep_own_domain_and_mapping_evidence(ready):
    from modules.organization.models import (
        FeishuDepartmentMapping,
        FeishuPositionMapping,
        Organization,
        Position,
    )

    r = ready
    r.snapshot["departments"].append(
        dict(external_id="od-new", name="新部门", parent_external_id="0")
    )
    r.snapshot["users"][-1]["job_title"] = "新岗位"
    r.batch = complete(r, "organization-commands")
    for item in r.batch.sync_items.exclude(classification="UNCHANGED"):
        assert (
            decide(r, item, "SKIP" if item.classification == "CONFLICT" else "APPLY").status_code
            == 200
        )
    r.batch.refresh_from_db()
    with TestCase.captureOnCommitCallbacks(execute=False):
        services.confirm_directory_import(
            r.actor,
            r.batch.pk,
            dict(
                expected_version=r.batch.version,
                preview_digest=r.batch.preview_digest,
                idempotency_key="organization-confirm",
            ),
        )
    run(r)
    assert r.batch.status == "SUCCEEDED", r.batch.error_code
    department = Organization.objects.get(organization_name="新部门")
    position = Position.objects.get(position_name="新岗位")
    assert department.company_id == r.company.pk and department.parent_id == r.company.pk
    assert position.company_id == r.company.pk
    assert (
        FeishuDepartmentMapping.objects.get(external_id="od-new").organization_id == department.pk
    )
    assert FeishuPositionMapping.objects.get(external_value="新岗位").position_id == position.pk
    assert not Person.objects.filter(employee_no="NEW-01").exists()
    assert DirectoryImportEntry.objects.filter(result_organization=department).count() == 1
    assert DirectoryImportEntry.objects.filter(result_position=position).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_workers_import_once_and_switch_once(ready, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import close_old_connections, connections

    from modules.audit.models import BusinessOperation
    from modules.integration import tasks

    monkeypatch.setattr(tasks.execute_directory_import_task, "delay", lambda *args: None)
    r = ready
    confirmed(r)
    barrier = Barrier(2)

    def execute():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            services.execute_directory_import(r.batch.pk)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(execute) for _ in range(2)]
        for f in futures:
            f.result(timeout=45)
    r.batch.refresh_from_db()
    assert r.batch.status == "SUCCEEDED"
    assert Person.objects.filter(employee_no="NEW-01").count() == 1
    assert (
        BusinessOperation.objects.filter(action="feishu_directory.authority_switched").count() == 1
    )


def test_failed_import_can_be_explicitly_cancelled_without_undoing_success(ready, monkeypatch):
    r = ready
    confirmed(r, second=True)
    from modules.hr import services as hr

    real = hr.import_directory_person

    def fail_second(actor, command):
        if command.employee_no == "NEW-02":
            raise RuntimeError("domain unavailable")
        return real(actor, command)

    monkeypatch.setattr(hr, "import_directory_person", fail_second)
    run(r)
    result = services.cancel_directory_import(
        r.actor, r.batch.pk, dict(expected_version=r.batch.version)
    )
    assert result.status == "CANCELLED"
    assert Person.objects.filter(employee_no="NEW-01").exists()
    assert not Person.objects.filter(employee_no="NEW-02").exists()
    assert not DirectoryImportConfirmation.objects.get(batch=r.batch).active
    assert r.config.authority_mode == "INITIALIZING"
