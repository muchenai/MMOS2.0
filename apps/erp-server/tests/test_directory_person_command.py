"""导入 Worker 的 HR 公开边界：人员、任职和回执必须原子且不得开账号。"""

from dataclasses import replace

import pytest
from django.core.exceptions import PermissionDenied
from ninja.errors import HttpError

from granular_helpers import grant_operation
from modules.audit.models import BusinessOperation
from modules.hr import services, types
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import FeishuIdentity, LoginGrant, PermissionScope, User, UserPersonLink
from test_directory_preview import preview_roster as preview_fixture  # noqa: F401
from test_sync_queries import sync_roster as query_roster  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.fixture
def roster(request):
    r = request.getfixturevalue("preview_fixture")
    for code in ("hr.create_person", "hr.edit_person", "hr.change_primary_assignment"):
        grant_operation(r.person, code, "all")
    return r


def command(r, **changes):
    assert hasattr(types, "DirectoryPersonCommand"), "缺少受控人员导入命令"
    return replace(
        types.DirectoryPersonCommand(
            company_id=r.company.pk,
            employee_no="DIR-NEW-01",
            name="导入人员",
            department_id=r.person.organization_id,
            position_id=r.position.pk,
            idempotency_key="batch-101:item-7",
        ),
        **changes,
    )


def execute(r, data=None):
    assert hasattr(services, "import_directory_person"), "缺少 HR 受控导入服务"
    return services.import_directory_person(r.actor, data or command(r))


def identity_counts():
    return [m.objects.count() for m in (User, LoginGrant, FeishuIdentity, UserPersonLink)]


def test_create_sets_company_and_current_assignment_without_login_or_mapping(roster):
    r = roster
    before = identity_counts()
    result = execute(r)
    person = Person.objects.get(pk=result.person_id)
    assert (person.employee_no, person.name, person.company_id) == (
        "DIR-NEW-01",
        "导入人员",
        r.company.pk,
    )
    assert person.organization_id == r.person.organization_id
    assert person.position_id == r.position.pk
    assert person.assignment_version == 1
    assert person.employment_status is None  # 不把通讯录 ACTIVE 推断为入职结论。
    assignment = EmploymentAssignment.objects.get(pk=result.assignment_id)
    assert assignment.person_id == person.pk and assignment.company_id == r.company.pk
    assert assignment.changed_by_id == r.actor.pk
    assert result.changed is True and result.result_version == 1
    assert identity_counts() == before
    from modules.integration.models import FeishuPersonMapping

    assert not FeishuPersonMapping.objects.filter(person=person).exists()
    assert BusinessOperation.objects.filter(action="directory_person.applied").count() == 1


def test_same_request_replays_original_result_without_new_history(roster):
    r = roster
    data = command(r)
    first = execute(r, data)
    counts = (
        Person.objects.count(),
        EmploymentAssignment.objects.count(),
        BusinessOperation.objects.count(),
    )
    assert execute(r, data) == first
    assert counts == (
        Person.objects.count(),
        EmploymentAssignment.objects.count(),
        BusinessOperation.objects.count(),
    )


def test_key_reuse_with_different_payload_is_rejected(roster):
    r = roster
    execute(r)
    with pytest.raises(HttpError) as error:
        execute(r, command(r, name="不允许覆盖"))
    assert error.value.status_code == 409
    assert Person.objects.get(employee_no="DIR-NEW-01").name == "导入人员"


def test_existing_employee_number_is_not_adopted_by_new_command(roster):
    r = roster
    with pytest.raises(HttpError) as error:
        execute(r, command(r, employee_no=r.person.employee_no))
    assert error.value.status_code == 409
    assert not BusinessOperation.objects.filter(action="directory_person.applied").exists()


def existing_command(r, **changes):
    target = r.outsider
    return command(
        r,
        person_id=target.pk,
        employee_no=target.employee_no,
        expected_version=target.assignment_version,
        before_name=target.name,
        before_department_id=target.organization_id,
        before_position_id=target.position_id,
        **changes,
    )


def test_update_requires_explicit_id_preserves_lifecycle_and_records_assignment(roster):
    r = roster
    result = execute(r, existing_command(r))
    r.outsider.refresh_from_db()
    assert result.person_id == r.outsider.pk
    assert r.outsider.name == "导入人员"
    assert r.outsider.company_id == r.company.pk
    assert r.outsider.organization_id == r.person.organization_id
    assert r.outsider.employment_status is None
    assert EmploymentAssignment.objects.filter(person=r.outsider, status="ACTIVE").count() == 1
    assert EmploymentAssignment.objects.filter(person=r.outsider, status="CLOSED").count() == 1


@pytest.mark.parametrize(
    "changes",
    [{"expected_version": 99}, {"before_name": "错误旧姓名"}, {"before_department_id": 99999}],
)
def test_stale_evidence_cannot_overwrite_person(roster, changes):
    r = roster
    data = replace(existing_command(r), **changes)
    with pytest.raises(HttpError) as error:
        execute(r, data)
    assert error.value.status_code == 409
    r.outsider.refresh_from_db()
    assert r.outsider.name == "隐藏姓名"
    assert r.outsider.organization_id == r.other.pk


def test_assignment_failure_rolls_back_new_person_and_all_audit(roster):
    r = roster
    r.position.status = "INACTIVE"
    r.position.save()
    counts = (Person.objects.count(), BusinessOperation.objects.count())
    with pytest.raises(HttpError):
        execute(r)
    assert counts == (Person.objects.count(), BusinessOperation.objects.count())
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_revoked_permission_blocks_idempotent_replay(roster):
    r = roster
    execute(r)
    PermissionScope.objects.filter(person=r.person, permission__codename="create_person").delete()
    with pytest.raises(PermissionDenied):
        execute(r)


def test_denied_target_department_does_not_leave_new_person(roster):
    r = roster
    deny = grant_operation(r.person, "hr.change_primary_assignment", "departments", effect="deny")
    deny.departments.add(r.person.organization)
    with pytest.raises((PermissionDenied, HttpError)):
        execute(r)
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_audit_failure_rolls_back_person_assignment_and_receipt(roster, monkeypatch):
    r = roster
    from modules.audit import services as audit

    original = audit.record_business_operation

    def fail_final(**kwargs):
        if kwargs["action"] == "directory_person.applied":
            raise RuntimeError("audit unavailable")
        return original(**kwargs)

    monkeypatch.setattr(audit, "record_business_operation", fail_final)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        execute(r)
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()
    assert not BusinessOperation.objects.filter(action="directory_person.applied").exists()


@pytest.mark.parametrize("status", ["LEAVING", "LEFT"])
def test_lifecycle_ineligible_people_cannot_be_reactivated(roster, status):
    r = roster
    r.outsider.employment_status = status
    r.outsider.save()
    with pytest.raises(HttpError) as error:
        execute(r, existing_command(r))
    assert error.value.status_code == 409
    r.outsider.refresh_from_db()
    assert r.outsider.employment_status == status and r.outsider.name == "隐藏姓名"


def test_noop_preserves_assignment_version_and_returns_no_actual_change(roster):
    r = roster
    data = replace(
        existing_command(r),
        name=r.outsider.name,
        department_id=r.outsider.organization_id,
        position_id=r.outsider.position_id,
    )
    counts = EmploymentAssignment.objects.count()
    result = execute(r, data)
    assert result.changed is False and result.result_version == r.outsider.assignment_version
    assert EmploymentAssignment.objects.count() == counts
    assert execute(r, data) == result


def test_explicit_id_does_not_allow_overwriting_other_employee_number(roster):
    r = roster
    data = replace(existing_command(r), employee_no="not-the-target")
    with pytest.raises(HttpError) as error:
        execute(r, data)
    assert error.value.status_code == 409
    r.outsider.refresh_from_db()
    assert r.outsider.name == "隐藏姓名"


def test_self_assignment_cannot_be_changed_by_import(roster):
    r = roster
    data = command(
        r,
        person_id=r.person.pk,
        employee_no=r.person.employee_no,
        expected_version=r.person.assignment_version,
        before_name=r.person.name,
        before_department_id=r.person.organization_id,
        before_position_id=r.person.position_id,
        department_id=r.other.pk,
    )
    with pytest.raises(PermissionDenied):
        execute(r, data)
    r.person.refresh_from_db()
    assert r.person.name == "测试人员"


def test_legacy_permission_mode_cannot_execute_import(roster):
    from modules.iam.models import BusinessPermissionCutover

    r = roster
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    with pytest.raises(PermissionDenied):
        execute(r)
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_replay_after_later_assignment_returns_original_result_version(roster):
    from modules.hr.types import AssignmentCommand

    r = roster
    first = execute(r)
    data = AssignmentCommand(
        r.company.pk,
        r.other.pk,
        r.position.pk,
        None,
        first.result_version,
        "later-manual-assignment",
        "后续人工调部门",
    )
    preview = services.preview_assignment(r.actor, first.person_id, data)
    services.change_primary_assignment(
        r.actor, first.person_id, data, preview_token=preview["preview_token"]
    )
    assert Person.objects.get(pk=first.person_id).assignment_version == 2
    assert execute(r) == first
    assert Person.objects.get(pk=first.person_id).organization_id == r.other.pk


@pytest.mark.parametrize(
    "changes",
    [
        {"company_id": True},
        {"employee_no": "BAD NO"},
        {"idempotency_key": "BAD KEY"},
        {"before_name": "unexpected"},
    ],
)
def test_malformed_new_command_is_rejected_without_writes(roster, changes):
    r = roster
    with pytest.raises(HttpError) as error:
        execute(r, command(r, **changes))
    assert error.value.status_code == 422
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_existing_manager_is_not_replaced_by_directory_import(roster):
    r = roster
    r.outsider.manager = r.person
    r.outsider.save()
    r.outsider.assignments.update(manager=r.person)
    execute(r, existing_command(r))
    r.outsider.refresh_from_db()
    assert r.outsider.manager_id == r.person.pk


def test_receipt_unique_key_and_digest_are_database_enforced(roster):
    from django.db import IntegrityError, transaction

    from modules.hr.models import DirectoryPersonImportReceipt

    r = roster
    result = execute(r)
    original = DirectoryPersonImportReceipt.objects.get(person_id=result.person_id)
    fields = {
        name: getattr(original, name)
        for name in (
            "actor_id",
            "idempotency_key",
            "request_digest",
            "person_id",
            "assignment_id",
            "result_version",
            "changed",
        )
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        DirectoryPersonImportReceipt.objects.create(**fields)
    with pytest.raises(IntegrityError), transaction.atomic():
        DirectoryPersonImportReceipt.objects.create(
            **{**fields, "idempotency_key": "bad-digest", "request_digest": "not-a-digest"}
        )


def test_missing_edit_permission_rolls_back_existing_person(roster):
    r = roster
    PermissionScope.objects.filter(person=r.person, permission__codename="edit_person").delete()
    with pytest.raises(PermissionDenied):
        execute(r, existing_command(r))
    r.outsider.refresh_from_db()
    assert r.outsider.name == "隐藏姓名" and r.outsider.organization_id == r.other.pk


@pytest.mark.parametrize("code", ["view_people", "change_primary_assignment", "create_person"])
def test_missing_create_prerequisite_is_denied_without_writes(roster, code):
    r = roster
    PermissionScope.objects.filter(person=r.person, permission__codename=code).delete()
    with pytest.raises(PermissionDenied):
        execute(r)
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_import_cannot_grant_target_future_permissions_above_operator_ceiling(roster):
    from datetime import timedelta

    from django.contrib.auth.models import Group, Permission
    from django.utils import timezone

    from modules.iam.models import AuthorizationBinding, RoleProfile

    r = roster
    permission = Permission.objects.get(
        content_type__app_label="iam", codename="view_permission_management"
    )
    role = RoleProfile.objects.create(group=Group.objects.create(name="未来受保护岗位"))
    role.permissions.add(permission)
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type="position",
        position=r.position,
        valid_from=timezone.now() + timedelta(days=1),
        reason="未来岗位授权",
    )
    PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    with pytest.raises(PermissionDenied):
        execute(r)
    assert not Person.objects.filter(employee_no="DIR-NEW-01").exists()


def test_name_only_change_requires_edit_permission_but_not_assignment_permission(roster):
    r = roster
    data = replace(
        existing_command(r),
        department_id=r.outsider.organization_id,
        position_id=r.outsider.position_id,
    )
    PermissionScope.objects.filter(
        person=r.person, permission__codename="change_primary_assignment"
    ).delete()
    before = EmploymentAssignment.objects.count()
    result = execute(r, data)
    r.outsider.refresh_from_db()
    assert r.outsider.name == "导入人员"
    assert result.changed is True and result.result_version == 0
    assert EmploymentAssignment.objects.count() == before
    assert execute(r, data) == result


@pytest.mark.django_db(transaction=True)
def test_concurrent_same_command_creates_one_person_assignment_and_receipt(roster):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from django.db import connections

    from modules.hr.models import DirectoryPersonImportReceipt

    r = roster
    data = command(r)
    barrier = Barrier(2)

    def import_one():
        try:
            actor = User.objects.get(pk=r.actor.pk)
            barrier.wait(timeout=15)
            return services.import_directory_person(actor, data)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(import_one) for _ in range(2)]
        results = [f.result(timeout=30) for f in futures]
    assert results[0] == results[1]
    assert Person.objects.filter(employee_no="DIR-NEW-01").count() == 1
    assert EmploymentAssignment.objects.filter(person_id=results[0].person_id).count() == 1
    assert DirectoryPersonImportReceipt.objects.filter(actor=r.actor).count() == 1
    assert BusinessOperation.objects.filter(action="directory_person.applied").count() == 1
