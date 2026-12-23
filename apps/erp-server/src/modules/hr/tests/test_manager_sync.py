"""正式换项、调休恢复同步更新人员主库直属经理的边界测试。"""

from datetime import date, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.utils import timezone
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.hr import services
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.hr.types import AssignmentCommand
from modules.iam.models import AuthorizationRevision, User, UserPersonLink
from modules.iam.services import assignment_authorization_stamp, company_assignment_qualification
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
    # 当前任职今天才开始，与换项生效日同天：原地同步这一段。
    f = hr_company_fixture
    rev_before = assignment_authorization_stamp()["revision"]
    result = services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=f.assignment.effective_from,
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
    change = PersonnelChange.objects.get(person=f.worker)
    assert change.status == "APPLIED"
    assert change.details["source"] == "SCHEDULE_TRANSFER_SYNC"
    assert f.assignment.source_change_id == change.pk
    assert assignment_authorization_stamp()["revision"] > rev_before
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
        "effective_date": f.assignment.effective_from.isoformat(),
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
    change = PersonnelChange.objects.get(person=f.worker)
    assert (change.status, change.details["source"], new.source_change_id) == (
        "APPLIED",
        "SCHEDULE_TRANSFER_SYNC",
        change.pk,
    )
    history = services.assignment_history(f.actor, f.worker.pk)["items"]
    assert [row["change_source"] for row in history] == ["正式换项联动", "入职建档"]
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
        effective_date=f.assignment.effective_from,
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
        effective_date=f.assignment.effective_from,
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
            effective_date=f.assignment.effective_from,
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
            effective_date=f.assignment.effective_from,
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
    for bad_manager, expected_code in (
        (departed, "INVALID_MANAGER"),
        (external, "INVALID_MANAGER"),
        (other_pm, "CROSS_COMPANY_MANAGER"),
        (no_company_pm, "INVALID_MANAGER"),
    ):
        assert (
            services.validate_person_manager_for_project_transfer(f.worker.pk, bad_manager.pk)
            == expected_code
        )
        with pytest.raises(services.PersonManagerSyncError) as caught:
            services.update_person_manager_for_project_transfer(
                f.actor,
                f.worker.pk,
                manager_id=bad_manager.pk,
                effective_date=f.assignment.effective_from,
                transfer_id=505,
            )
        assert caught.value.code == expected_code
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk


def test_update_person_manager_blocks_missing_initial_assignment_and_never_calls_feishu(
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
    assert (
        services.validate_person_manager_for_project_transfer(
            worker_no_assignment.pk, f.new_manager.pk
        )
        == "NO_CURRENT_ASSIGNMENT"
    )
    with pytest.raises(services.PersonManagerSyncError) as caught:
        services.update_person_manager_for_project_transfer(
            f.actor,
            worker_no_assignment.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=506,
        )
    assert caught.value.code == "NO_CURRENT_ASSIGNMENT"
    worker_no_assignment.refresh_from_db()
    assert worker_no_assignment.manager_id == f.old_manager.pk
    assert EmploymentAssignment.objects.filter(person=worker_no_assignment).count() == 0

    services.update_person_manager_for_project_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=f.assignment.effective_from,
        transfer_id=5060,
    )
    assert feishu_calls == []


def test_hr_assignment_locks_direct_manager_for_scheduled_frontline_staff_only(hr_company_fixture):
    """PRD 案例 2：项目调配纳管的一线交付人员在人事端锁定直属经理只读，仍可改部门/岗位；
    非项目职能岗、项目 PM、部门负责人不受锁定。"""
    from ninja.errors import HttpError

    from modules.annotation.models import Customer, PersonnelArrangement, Project, ProjectMember

    f = hr_company_fixture
    other_dept = organization.save_department(
        f.actor, DepartmentCommand("标注二部", f.company.pk, f.company.pk)
    )
    customer = Customer.objects.create(customer_name="案例二客户")
    project = Project.objects.create(
        project_code="LOCK-PROJ-1",
        project_name="直属经理锁定项目",
        customer=customer,
        pm=f.old_manager,
        status="OPERATING",
    )
    ProjectMember.objects.create(
        project=project,
        member_type="INTERNAL",
        person=f.worker,
        status="ACTIVE",
        joined_at=timezone.now(),
        name_snapshot=f.worker.name,
    )
    PersonnelArrangement.objects.create(
        project=project,
        person=f.worker,
        actor=f.actor,
        manager=f.old_manager,
        kind="WORK",
        status="ACTIVE",
        starts_on=timezone.localdate(),
    )

    opts = services.assignment_options(f.actor, f.worker.pk)
    assert opts["manager_locked"] is True
    assert opts["current_manager_id"] == f.old_manager.pk
    assert opts["current_manager_name"] == f.old_manager.name
    assert "项目调配管理归属" in (opts["manager_lock_reason"] or "")

    # 1. 人事端尝试更改一线交付人员的直属经理：预览与直接提交均返回 409。
    change_mgr_cmd = AssignmentCommand(
        company_id=f.company.pk,
        department_id=f.department.pk,
        position_id=f.position.pk,
        manager_id=f.new_manager.pk,
        expected_version=f.worker.assignment_version,
        idempotency_key="lock-case2-reject",
        reason="尝试手动改直属经理",
    )
    with pytest.raises(HttpError) as preview_err:
        services.preview_assignment(f.actor, f.worker.pk, change_mgr_cmd)
    assert preview_err.value.status_code == 409
    assert "不可在此手动更改" in preview_err.value.message

    with pytest.raises(HttpError) as submit_err:
        services.change_primary_assignment(
            f.actor, f.worker.pk, change_mgr_cmd, preview_token="any"
        )
    assert submit_err.value.status_code == 409

    # 2. 保持直属经理不变、只修改部门：正常预览与提交成功。
    change_dept_cmd = AssignmentCommand(
        company_id=f.company.pk,
        department_id=other_dept.pk,
        position_id=f.position.pk,
        manager_id=f.old_manager.pk,
        expected_version=f.worker.assignment_version,
        idempotency_key="lock-case2-dept-ok",
        reason="调整所属部门",
    )
    preview = services.preview_assignment(f.actor, f.worker.pk, change_dept_cmd)
    updated = services.change_primary_assignment(
        f.actor, f.worker.pk, change_dept_cmd, preview_token=preview["preview_token"]
    )
    assert updated.organization_id == other_dept.pk
    assert updated.manager_id == f.old_manager.pk

    # 3. 非项目职能岗员工 F2001：manager_locked=False，可正常在人事端修改直属经理。
    functional = Person.objects.create(
        employee_no="F2001",
        name="人事专员",
        company=f.company,
        organization=f.department,
        position=f.position,
        manager=f.old_manager,
        employment_status="EMPLOYED",
        employment_type="全职",
        assignment_version=1,
    )
    EmploymentAssignment.objects.create(
        person=functional,
        company=f.company,
        organization=f.department,
        position=f.position,
        manager=f.old_manager,
        employment_type="全职",
        effective_from=timezone.localdate(),
        is_primary=True,
        status="ACTIVE",
        changed_by=f.actor,
        change_reason="初始任职",
        company_name_snapshot=f.company.organization_name,
        department_name_snapshot=f.department.organization_name,
        position_name_snapshot=f.position.position_name,
        manager_name_snapshot=f.old_manager.name,
    )
    func_opts = services.assignment_options(f.actor, functional.pk)
    assert func_opts["manager_locked"] is False
    func_cmd = AssignmentCommand(
        company_id=f.company.pk,
        department_id=f.department.pk,
        position_id=f.position.pk,
        manager_id=f.new_manager.pk,
        expected_version=1,
        idempotency_key="func-f2001-mgr-ok",
        reason="职能岗汇报线调整",
    )
    func_preview = services.preview_assignment(f.actor, functional.pk, func_cmd)
    func_updated = services.change_primary_assignment(
        f.actor, functional.pk, func_cmd, preview_token=func_preview["preview_token"]
    )
    assert func_updated.manager_id == f.new_manager.pk

    # 4. 本人为部门负责人或项目 PM 时，即使挂在项目成员里也不锁定直属经理。
    dept_mgr_user = User.objects.create(username="dept-mgr-user")
    UserPersonLink.objects.create(user=dept_mgr_user, person=f.worker, created_by=f.actor)
    other_dept.manager_user = dept_mgr_user
    other_dept.save(update_fields=["manager_user"])
    assert services.assignment_options(f.actor, f.worker.pk)["manager_locked"] is False


def test_historical_transfer_sync_skips_when_superseded_by_later_change(hr_company_fixture):
    """PRD 案例 4：历史换项生效日之后已有更晚任职或换项时，绝不倒改当前直属经理。"""
    f = hr_company_fixture
    f.assignment.effective_from = date(2026, 5, 1)
    f.assignment.save(update_fields=["effective_from"])

    skipped = services.sync_person_manager_for_historical_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 3, 15),
        transfer_id=901,
        has_later_management_period=False,
    )
    assert skipped["changed"] is False
    assert skipped["skipped_reason"] == "SUPERSEDED_BY_LATER_CHANGE"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk
    assert BusinessOperation.objects.filter(
        action="hr.historical_transfer_manager_review_noted", object_id=f.worker.pk
    ).exists()

    # 若之后无任何更晚任职/换项，正常切分主任职并记录正式换项补办联动。
    applied = services.sync_person_manager_for_historical_transfer(
        f.actor,
        f.worker.pk,
        manager_id=f.new_manager.pk,
        effective_date=date(2026, 6, 1),
        transfer_id=902,
        has_later_management_period=False,
    )
    assert applied["changed"] is True
    assert applied["skipped_reason"] == ""
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.new_manager.pk
    change = PersonnelChange.objects.get(person=f.worker)
    assert change.details["source"] == "SCHEDULE_TRANSFER_BACKFILL_SYNC"
    assert AuthorizationRevision.objects.exists()


def test_update_person_manager_rejects_overwriting_newer_assignment_segment(hr_company_fixture):
    f = hr_company_fixture
    with pytest.raises(services.PersonManagerSyncError) as exc_info:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from - timedelta(days=2),
            transfer_id=5019,
        )
    assert exc_info.value.code == "ASSIGNMENT_CONFLICT"
    f.worker.refresh_from_db()
    f.assignment.refresh_from_db()
    assert f.worker.manager_id == f.old_manager.pk
    assert f.assignment.manager_id == f.old_manager.pk


def test_projection_conflict_detects_work_location_drift(hr_company_fixture):
    f = hr_company_fixture
    f.worker.work_location_ref = None
    f.worker.save(update_fields=["work_location_ref", "updated_at"])
    assert (
        services.validate_person_manager_for_project_transfer(f.worker.pk, f.new_manager.pk)
        == "ASSIGNMENT_CONFLICT"
    )
    with pytest.raises(services.PersonManagerSyncError) as exc_info:
        services.update_person_manager_for_project_transfer(
            f.actor,
            f.worker.pk,
            manager_id=f.new_manager.pk,
            effective_date=f.assignment.effective_from,
            transfer_id=5020,
        )
    assert exc_info.value.code == "ASSIGNMENT_CONFLICT"
