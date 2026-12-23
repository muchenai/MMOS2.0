"""正式换项、调休恢复同步更新人员主库直属经理的边界测试。"""

from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.hr.types import AssignmentCommand
from modules.iam.models import User
from modules.iam.services import company_assignment_qualification
from modules.organization import services as organization
from modules.organization.models import Organization, WorkLocation
from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

pytestmark = pytest.mark.django_db


@pytest.fixture
def hr_company_fixture():
    activate_granular_permissions()
    actor = User.objects.create(username="hr-manager-sync-admin", is_superuser=True)
    company = organization.save_company(actor, CompanyCommand("重庆沐晨人工智能科技有限公司"))
    department = organization.save_department(
        actor, DepartmentCommand("标注交付部", company.pk, company.pk)
    )
    position = organization.save_position(actor, PositionCommand("标注专员", company.pk))
    location = WorkLocation.objects.create(
        name="重庆总部",
        code="CQ-SYNC",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=actor,
    )
    old_manager = Person.objects.create(
        employee_no="PM-OLD", name="原项目经理", company=company, employment_status="EMPLOYED"
    )
    new_manager = Person.objects.create(
        employee_no="PM-NEW", name="新项目经理", company=company, employment_status="EMPLOYED"
    )
    worker = Person.objects.create(
        employee_no="EMP-SYNC-1",
        name="换项员工",
        company=company,
        organization=department,
        position=position,
        manager=old_manager,
        employment_status="EMPLOYED",
        employment_type="全职",
        job_level="P5",
        work_location_ref=location,
        assignment_version=1,
    )
    assignment = EmploymentAssignment.objects.create(
        person=worker,
        company=company,
        organization=department,
        position=position,
        manager=old_manager,
        employment_type=worker.employment_type,
        job_level=worker.job_level,
        work_location=location,
        work_location_name_snapshot=location.name,
        effective_from=timezone.localdate(),
        is_primary=True,
        status="ACTIVE",
        changed_by=actor,
        change_reason="初始任职",
        company_name_snapshot=company.organization_name,
        department_name_snapshot=department.organization_name,
        position_name_snapshot=position.position_name,
        manager_name_snapshot=old_manager.name,
    )
    return SimpleNamespace(
        actor=actor,
        company=company,
        department=department,
        position=position,
        location=location,
        old_manager=old_manager,
        new_manager=new_manager,
        worker=worker,
        assignment=assignment,
    )


def test_update_person_manager_updates_person_and_active_assignment_in_place(hr_company_fixture):
    # 当前任职与换项生效日同一天开始：原地同步这一段。
    f = hr_company_fixture
    effective_day = f.assignment.effective_from
    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=effective_day,
        transfer_id=501,
    )
    assert result == {
        "changed": True,
        "before_manager_id": f.old_manager.pk,
        "after_manager_id": f.new_manager.pk,
        "assignment_id": f.assignment.pk,
    }
    f.worker.refresh_from_db()
    f.assignment.refresh_from_db()
    assert f.worker.manager_id == f.new_manager.pk
    assert f.worker.assignment_version == 2
    assert EmploymentAssignment.objects.filter(person=f.worker).count() == 1
    assert PersonnelChange.objects.filter(person=f.worker).count() == 0
    assert (
        f.assignment.manager_id,
        f.assignment.manager_name_snapshot,
        f.assignment.company_id,
        f.assignment.organization_id,
        f.assignment.position_id,
        f.assignment.employment_type,
        f.assignment.job_level,
        f.assignment.work_location_id,
        f.assignment.status,
        f.assignment.change_reason,
    ) == (
        f.new_manager.pk,
        f.new_manager.name,
        f.company.pk,
        f.department.pk,
        f.position.pk,
        "全职",
        "P5",
        f.location.pk,
        "ACTIVE",
        "初始任职",
    )
    # 同步后人员主库与主任职投影保持一致，不触发 HR 投影冲突或资格失效。
    assert company_assignment_qualification(f.worker.pk) == "VALID"
    cmd = AssignmentCommand(
        company_id=f.company.pk,
        department_id=f.department.pk,
        position_id=f.position.pk,
        manager_id=f.old_manager.pk,
        expected_version=f.worker.assignment_version,
        idempotency_key="after-transfer-manual-check",
        reason="核验后续手动任职变更不被投影阻断",
    )
    preview = services.preview_assignment(f.actor, f.worker.pk, cmd)
    updated = services.change_primary_assignment(
        f.actor, f.worker.pk, cmd, preview_token=preview["preview_token"]
    )
    assert updated.manager_id == f.old_manager.pk

    log = BusinessOperation.objects.get(
        action="hr.person_manager_updated_by_transfer",
        object_type="person",
        object_id=f.worker.pk,
    )
    assert log.before == {
        "manager_id": f.old_manager.pk,
        "manager_name": f.old_manager.name,
        "assignment_version": 1,
    }
    assert log.after == {
        "manager_id": f.new_manager.pk,
        "manager_name": f.new_manager.name,
        "assignment_id": f.assignment.pk,
        "assignment_version": 2,
        "transfer_id": 501,
        "effective_date": effective_day.isoformat(),
    }


def test_update_person_manager_opens_new_segment_when_assignment_started_earlier(
    hr_company_fixture,
):
    """M2：任职段早于换项生效日开始时，在生效日开新段，旧段保留原经理。"""
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.save(update_fields=["effective_from"])

    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 6, 1),
        transfer_id=507,
    )

    f.worker.refresh_from_db()
    f.assignment.refresh_from_db()
    new = EmploymentAssignment.objects.get(person=f.worker, effective_to__isnull=True)
    assert result == {
        "changed": True,
        "before_manager_id": f.old_manager.pk,
        "after_manager_id": f.new_manager.pk,
        "assignment_id": new.pk,
    }
    assert (
        f.assignment.manager_id,
        f.assignment.manager_name_snapshot,
        f.assignment.effective_to,
        f.assignment.status,
    ) == (f.old_manager.pk, f.old_manager.name, date(2026, 5, 31), "CLOSED")
    assert (
        new.effective_from,
        new.manager_id,
        new.manager_name_snapshot,
        new.company_id,
        new.organization_id,
        new.position_id,
        new.employment_type,
        new.job_level,
        new.work_location_id,
        new.is_primary,
        new.status,
        new.change_reason,
    ) == (
        date(2026, 6, 1),
        f.new_manager.pk,
        f.new_manager.name,
        f.company.pk,
        f.department.pk,
        f.position.pk,
        "全职",
        "P5",
        f.location.pk,
        True,
        "ACTIVE",
        "正式换项生效",
    )
    assert (f.worker.manager_id, f.worker.assignment_version) == (f.new_manager.pk, 2)
    assert PersonnelChange.objects.filter(person=f.worker).count() == 0
    assert company_assignment_qualification(f.worker.pk) == "VALID"
    log = BusinessOperation.objects.get(
        action="hr.person_manager_updated_by_transfer", object_id=f.worker.pk
    )
    assert (log.after["assignment_id"], log.after["effective_date"]) == (new.pk, "2026-06-01")


def test_update_person_manager_refuses_new_segment_over_conflicting_projection(
    hr_company_fixture,
):
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.employment_type = "STUDENT_INTERN"
    f.assignment.save(update_fields=["effective_from", "employment_type"])

    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=date(2026, 6, 1),
            transfer_id=508,
        )

    assert caught.value.code == "ASSIGNMENT_CONFLICT"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk
    assert EmploymentAssignment.objects.filter(person=f.worker).count() == 1
    # 申请、提取时的预校验同样拦下，不必等到生效日才卡住。
    assert (
        services.validate_person_manager_for_project_transfer(f.worker.pk, f.new_manager.pk)
        == "ASSIGNMENT_CONFLICT"
    )


def test_unchanged_manager_is_not_blocked_by_projection_conflict(hr_company_fixture):
    """同一 PM 内的正式换项不改直属经理：即使任职与投影不一致也照常生效，不永久卡住。"""
    f = hr_company_fixture
    f.assignment.employment_type = "STUDENT_INTERN"
    f.assignment.save(update_fields=["employment_type"])

    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.old_manager.pk,
        effective_date=date(2026, 12, 8),
        transfer_id=511,
    )

    assert result["changed"] is False


def test_update_person_manager_on_the_segment_start_day_stays_in_place(hr_company_fixture):
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 6, 1)
    f.assignment.save(update_fields=["effective_from"])

    services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 6, 1),
        transfer_id=510,
    )

    f.assignment.refresh_from_db()
    assert EmploymentAssignment.objects.filter(person=f.worker).count() == 1
    assert (f.assignment.manager_id, f.assignment.effective_to) == (f.new_manager.pk, None)


def test_update_person_manager_backs_off_when_structure_is_busy(hr_company_fixture, monkeypatch):
    """开新段要组织结构锁；调度已持有人员锁，拿不到结构锁时整次不写，留待调度重试。"""
    from modules.hr.use_cases import manager_sync

    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.save(update_fields=["effective_from"])
    monkeypatch.setattr(manager_sync, "try_lock_structure_mutation", lambda: False)

    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=date(2026, 6, 1),
            transfer_id=509,
        )

    assert caught.value.code == "STRUCTURE_BUSY"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk
    assert EmploymentAssignment.objects.filter(person=f.worker).count() == 1


def test_rest_resume_updates_manager_with_its_own_audit(hr_company_fixture):
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.save(update_fields=["effective_from"])

    services.update_person_manager_for_rest_resume(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 6, 1),
        rest_id=88,
    )

    new = EmploymentAssignment.objects.get(person=f.worker, effective_to__isnull=True)
    assert (new.manager_id, new.change_reason) == (f.new_manager.pk, "调休恢复")
    log = BusinessOperation.objects.get(
        action="hr.person_manager_updated_by_rest", object_id=f.worker.pk
    )
    assert log.after["rest_id"] == 88
    assert "transfer_id" not in log.after


def test_update_person_manager_is_idempotent_and_repairs_snapshot(hr_company_fixture):
    f = hr_company_fixture
    f.assignment.manager_name_snapshot = "过期快照"
    f.assignment.save(update_fields=["manager_name_snapshot"])

    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.old_manager.pk,
        effective_date=date(2026, 12, 8),
        transfer_id=502,
    )
    assert result == {
        "changed": False,
        "before_manager_id": f.old_manager.pk,
        "after_manager_id": f.old_manager.pk,
        "assignment_id": f.assignment.pk,
    }
    f.worker.refresh_from_db()
    f.assignment.refresh_from_db()
    assert f.worker.assignment_version == 1
    assert f.assignment.manager_name_snapshot == f.old_manager.name
    assert not BusinessOperation.objects.filter(
        action="hr.person_manager_updated_by_transfer", object_id=f.worker.pk
    ).exists()


def test_update_person_manager_rejects_self_and_reporting_cycle(hr_company_fixture):
    f = hr_company_fixture
    with pytest.raises(services.PersonManagerSyncError) as self_err:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.worker.pk,
            effective_date=date(2026, 12, 8),
            transfer_id=503,
        )
    assert self_err.value.code == "MANAGER_CYCLE"

    subordinate = Person.objects.create(
        employee_no="SUB-1",
        name="下级成员",
        company=f.company,
        manager=f.worker,
        employment_status="EMPLOYED",
    )
    f.new_manager.manager = subordinate
    f.new_manager.save(update_fields=["manager"])
    assert (
        services.validate_person_manager_for_project_transfer(f.worker.pk, f.new_manager.pk)
        == "MANAGER_CYCLE"
    )
    with pytest.raises(services.PersonManagerSyncError) as cycle_err:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=date(2026, 12, 8),
            transfer_id=504,
        )
    assert cycle_err.value.code == "MANAGER_CYCLE"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk


def test_update_person_manager_rejects_inactive_external_or_cross_company_manager(
    hr_company_fixture,
):
    f = hr_company_fixture
    departed = Person.objects.create(
        employee_no="PM-LEFT",
        name="离职经理",
        company=f.company,
        employment_status="LEFT",
    )
    external = Person.objects.create(
        employee_no="PM-EXT",
        name="外部成员",
        company=f.company,
        person_type="EXTERNAL",
        employment_status="EMPLOYED",
    )
    other_company = Organization.objects.create(
        organization_code="COMP-OTHER",
        organization_name="其他公司",
        organization_type="COMPANY",
        status="ACTIVE",
    )
    other_pm = Person.objects.create(
        employee_no="PM-OTHER-COMP",
        name="跨公司经理",
        company=other_company,
        employment_status="EMPLOYED",
    )
    no_company_pm = Person.objects.create(
        employee_no="PM-NO-COMP",
        name="未归属公司经理",
        company=None,
        employment_status="EMPLOYED",
    )
    for bad_manager in (departed, external, other_pm, no_company_pm):
        assert (
            services.validate_person_manager_for_project_transfer(f.worker.pk, bad_manager.pk)
            == "INVALID_MANAGER"
        )
        with pytest.raises(services.PersonManagerSyncError) as caught:
            services.update_person_manager_for_project_transfer(
                f.actor,
                f.worker.pk,
                manager_id=bad_manager.pk,
                effective_date=date(2026, 12, 8),
                transfer_id=505,
            )
        assert caught.value.code == "INVALID_MANAGER"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk


def test_update_person_manager_works_without_assignment_and_never_calls_feishu(
    hr_company_fixture, monkeypatch
):
    f = hr_company_fixture
    worker_no_assignment = Person.objects.create(
        employee_no="EMP-NO-ASSIGN",
        name="无任职记录员工",
        company=f.company,
        manager=f.old_manager,
        employment_status="EMPLOYED",
    )
    feishu_calls = []

    def fail_if_called(*args, **kwargs):
        feishu_calls.append((args, kwargs))
        raise AssertionError("正式换项改写直属经理不得调用飞书同步")

    monkeypatch.setattr(
        "modules.integration.services.FeishuOAuthClient", fail_if_called, raising=False
    )
    result = services.update_person_manager_for_project_transfer(
        f.actor,
        worker_no_assignment.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 12, 8),
        transfer_id=506,
    )
    assert result == {
        "changed": True,
        "before_manager_id": f.old_manager.pk,
        "after_manager_id": f.new_manager.pk,
        "assignment_id": None,
    }
    worker_no_assignment.refresh_from_db()
    assert worker_no_assignment.manager_id == f.new_manager.pk
    assert EmploymentAssignment.objects.filter(person=worker_no_assignment).count() == 0
    assert feishu_calls == []


def test_update_person_manager_refuses_overwriting_newer_hr_assignment(hr_company_fixture):
    """延迟生效的换项/调休不得原地覆写 HR 在生效日之后建立的更新任职段。"""
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 6, 10)
    f.assignment.save(update_fields=["effective_from"])

    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=date(2026, 6, 5),
            transfer_id=512,
        )

    assert caught.value.code == "ASSIGNMENT_CONFLICT"
    f.worker.refresh_from_db()
    f.assignment.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk
    assert f.assignment.manager_id == f.old_manager.pk


def test_update_person_manager_requires_structure_lock_for_all_write_branches(
    hr_company_fixture, monkeypatch
):
    """同日原地改段与无任职写主库同样先取非阻塞组织结构锁，避免锁序倒置与汇报环竞态。"""
    from modules.hr.use_cases import manager_sync

    f = hr_company_fixture
    monkeypatch.setattr(manager_sync, "try_lock_structure_mutation", lambda: False)

    with pytest.raises(services.PersonManagerSyncError) as caught_in_place:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=513,
        )
    assert caught_in_place.value.code == "STRUCTURE_BUSY"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk

    worker_no_assignment = Person.objects.create(
        employee_no="EMP-LOCK-NO-ASSIGN",
        name="无任职锁校验",
        company=f.company,
        manager=f.old_manager,
        employment_status="EMPLOYED",
    )
    with pytest.raises(services.PersonManagerSyncError) as caught_no_assign:
        services.update_person_manager_for_project_transfer(
            f.actor,
            worker_no_assignment.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=514,
        )
    assert caught_no_assign.value.code == "STRUCTURE_BUSY"
    worker_no_assignment.refresh_from_db()
    assert worker_no_assignment.manager_id == f.old_manager.pk


def test_update_person_manager_checks_work_location_and_same_day_projection(hr_company_fixture):
    f = hr_company_fixture
    f.assignment.work_location = None
    f.assignment.save(update_fields=["work_location"])

    assert (
        services.validate_person_manager_for_project_transfer(f.worker.pk, f.new_manager.pk)
        == "ASSIGNMENT_CONFLICT"
    )
    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=515,
        )
    assert caught.value.code == "ASSIGNMENT_CONFLICT"


def test_rest_resume_supports_system_actor_none(hr_company_fixture):
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.save(update_fields=["effective_from"])

    result = services.update_person_manager_for_rest_resume(
        None,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 6, 1),
        rest_id=99,
    )
    assert result["changed"] is True
    assert BusinessOperation.objects.filter(
        action="hr.person_manager_updated_by_rest", object_id=f.worker.pk, actor__isnull=True
    ).exists()


def test_update_person_manager_backs_off_when_manager_row_is_locked_nowait(
    hr_company_fixture, monkeypatch
):
    """目标经理行已被其他多人批量事务锁定时，nowait 立即退避返回 STRUCTURE_BUSY，不形成死锁。"""
    from django.db import OperationalError

    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 1, 1)
    f.assignment.save(update_fields=["effective_from"])

    class FakeLockNotAvailable(Exception):
        sqlstate = "55P03"

    original_select = Person.objects.select_for_update

    def fake_select(*args, **kwargs):
        if kwargs.get("nowait"):
            err = OperationalError("could not obtain lock on row")
            err.__cause__ = FakeLockNotAvailable()
            raise err
        return original_select(*args, **kwargs)

    monkeypatch.setattr(Person.objects, "select_for_update", fake_select)
    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=date(2026, 6, 1),
            transfer_id=516,
        )
    assert caught.value.code == "STRUCTURE_BUSY"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk


def test_unchanged_manager_does_not_silently_overwrite_diverged_assignment_manager(
    hr_company_fixture, monkeypatch
):
    """同经理分支不静默覆盖不一致的任职经理；仅修快照时也需获取组织结构锁。"""
    from modules.hr.use_cases import manager_sync

    f = hr_company_fixture
    f.assignment.manager = f.new_manager
    f.assignment.manager_name_snapshot = f.new_manager.name
    f.assignment.save(update_fields=["manager", "manager_name_snapshot"])

    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.old_manager.pk,
        effective_date=f.assignment.effective_from,
        transfer_id=517,
    )
    assert result["changed"] is False
    f.assignment.refresh_from_db()
    assert f.assignment.manager_id == f.new_manager.pk

    # 任职经理一致但姓名快照过期时，修复快照前须持结构锁。
    f.assignment.manager = f.old_manager
    f.assignment.manager_name_snapshot = "过期快照"
    f.assignment.save(update_fields=["manager", "manager_name_snapshot"])
    monkeypatch.setattr(manager_sync, "try_lock_structure_mutation", lambda: False)
    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.old_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=518,
        )
    assert caught.value.code == "STRUCTURE_BUSY"
