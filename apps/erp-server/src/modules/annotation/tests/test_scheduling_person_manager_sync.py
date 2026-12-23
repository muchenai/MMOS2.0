"""在项人员直属经理直读人员主库；正式换项生效、调休被其他 PM 提取恢复时同步改直属经理，
借调不改的端到端测试。"""

from datetime import timedelta

import pytest
from tests.granular_helpers import create_ready_actor, grant_operation

from modules.annotation import services
from modules.annotation.models import (
    PersonnelManagementPeriod,
    Project,
    ProjectMember,
    ProjectRoleAssignment,
)
from modules.audit.models import BusinessOperation
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam.services import company_assignment_qualification
from modules.organization.models import Organization, Position

from . import test_intern_rests as rests
from . import test_personnel_loans as loans
from .test_intern_rests import intern as intern
from .test_personnel_loans import loan_roster as loan_roster
from .test_personnel_transfers import (
    TODAY,
    TOMORROW,
    decide,
    release,
    request,
    set_date,
)
from .test_personnel_transfers import roster as roster
from .test_scheduling_workspace import ROOT, authenticated_client

pytestmark = pytest.mark.django_db


def _attach_primary_assignment(f):
    """给测试员工补齐真实公司主任职，验证换项在生效日开新任职段且不触发投影冲突。"""
    company = Organization.objects.filter(organization_type="COMPANY", status="ACTIVE").first()
    if company is None:
        company = Organization.objects.create(
            organization_code="COMP-SYNC",
            organization_name="换项测试公司",
            organization_type="COMPANY",
            status="ACTIVE",
        )
    department = Organization.objects.filter(
        organization_type="DEPARTMENT", company=company, status="ACTIVE"
    ).first()
    if department is None:
        department = Organization.objects.create(
            organization_code="DEPT-SYNC",
            organization_name="换项测试部门",
            organization_type="DEPARTMENT",
            company=company,
            parent=company,
            status="ACTIVE",
        )
    for pm in (f.original_person, f.receiver_person):
        if pm.company_id != company.pk or pm.organization_id != department.pk:
            pm.company = company
            pm.organization = department
            pm.save(update_fields=["company", "organization"])
    position = Position.objects.create(
        company=company,
        position_code="POS-TRANSFER-SYNC",
        position_name="标注专员-换项同步",
        status="ACTIVE",
    )
    f.worker.company = company
    f.worker.organization = department
    f.worker.position = position
    f.worker.manager = f.original_person
    f.worker.employment_type = "全职"
    f.worker.assignment_version = 1
    f.worker.save(
        update_fields=[
            "company",
            "organization",
            "position",
            "manager",
            "employment_type",
            "assignment_version",
        ]
    )
    return EmploymentAssignment.objects.create(
        person=f.worker,
        company=company,
        organization=department,
        position=position,
        manager=f.original_person,
        employment_type="全职",
        job_level=f.worker.job_level,
        effective_from=TODAY,
        is_primary=True,
        status="ACTIVE",
        changed_by=f.original,
        change_reason="初始任职",
        company_name_snapshot=company.organization_name,
        department_name_snapshot=department.organization_name,
        position_name_snapshot=position.position_name,
        manager_name_snapshot=f.original_person.name,
    )


def test_long_term_transfer_reads_and_updates_person_manager_without_management_periods(
    roster, monkeypatch
):
    f = roster
    # 模拟线上真实数据形态：人员调配管理期间表为空，仅人员主库有直属经理与主任职。
    PersonnelManagementPeriod.objects.all().delete()
    assignment = _attach_primary_assignment(f)

    # 1. 在项人员直接读取人员主库直属经理并允许办理释放。
    source_rows = authenticated_client(f.original).get(
        ROOT + "rows",
        {"view": "roster", "project_id": f.source.pk, "search": f.worker.employee_no},
    )
    assert source_rows.status_code == 200
    (row,) = source_rows.json()["items"]
    assert row["manager_id"] == f.original_person.pk
    assert row["manager_name"] == f.original_person.name
    assert row["classification_reason"] == ""
    assert "publish" in row["actions"]

    # 2. 办理 PM 均无 hr.change_primary_assignment 权限，仍可正常发布、申请和审批长期使用。
    published = release(f)
    assert published["status"] == "SUCCEEDED"
    pending = request(f, published, starts_on=TOMORROW)
    assert pending["status"] == "SUCCEEDED"
    confirmed = decide(f, pending, decision="APPROVE")
    assert confirmed["status"] == "SUCCEEDED"

    # 3. 正式换项尚未到生效日时，人员主库与主任职直属经理均不得提前改写。
    f.worker.refresh_from_db()
    assignment.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    assert f.worker.assignment_version == 1
    assert assignment.manager_id == f.original_person.pk

    # 4. 到达生效日执行正式换项生效：在生效日开新任职段只换直属经理，旧段保留原经理，
    #    不新建 HR 人事异动，HR 投影保持有效。
    set_date(monkeypatch, TOMORROW)
    activated = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert activated["status"] == "ACTIVE"

    f.worker.refresh_from_db()
    assignment.refresh_from_db()
    new = EmploymentAssignment.objects.get(person=f.worker, effective_to__isnull=True)
    assert f.worker.manager_id == f.receiver_person.pk
    assert f.worker.assignment_version == 2
    assert EmploymentAssignment.objects.filter(person=f.worker).count() == 2
    assert PersonnelChange.objects.filter(person=f.worker).count() == 0
    assert (assignment.manager_id, assignment.effective_to, assignment.status) == (
        f.original_person.pk,
        TODAY,
        "CLOSED",
    )
    assert (new.effective_from, new.manager_id, new.manager_name_snapshot) == (
        TOMORROW,
        f.receiver_person.pk,
        f.receiver_person.name,
    )
    assert new.organization_id == f.original_person.organization_id
    assert company_assignment_qualification(f.worker.pk) == "VALID"

    # 5. 目标项目在项列表立即展示新项目经理，且审计记录完整。
    target_rows = authenticated_client(f.receiver).get(
        ROOT + "rows",
        {"view": "roster", "project_id": f.target.pk, "search": f.worker.employee_no},
    )
    assert target_rows.status_code == 200
    (target_row,) = target_rows.json()["items"]
    assert target_row["manager_id"] == f.receiver_person.pk
    assert target_row["manager_name"] == f.receiver_person.name
    assert BusinessOperation.objects.filter(
        action="hr.person_manager_updated_by_transfer",
        object_type="person",
        object_id=f.worker.pk,
    ).exists()
    transfer_audit = BusinessOperation.objects.get(
        action="personnel_schedule.transfer_activated",
        object_type="personnel_schedule",
        object_id=confirmed["result"]["arrangement_id"],
    )
    assert transfer_audit.after["person_manager_changed"] is True
    assert transfer_audit.after["person_manager_before_id"] == f.original_person.pk
    assert transfer_audit.after["person_manager_after_id"] == f.receiver_person.pk


def test_short_term_loan_never_modifies_person_manager(loan_roster):
    f = loan_roster
    PersonnelManagementPeriod.objects.all().delete()
    assignment = _attach_primary_assignment(f)

    published = release(f, starts_on=TODAY.isoformat())
    assert published["status"] == "SUCCEEDED"
    pending = loans.request(f, published)
    assert pending["status"] == "SUCCEEDED", pending
    confirmed = loans.decide(f, pending, decision="APPROVE")
    assert confirmed["status"] == "SUCCEEDED"
    started = loans.start(confirmed)
    assert started["status"] == "ACTIVE"

    f.worker.refresh_from_db()
    assignment.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    assert f.worker.assignment_version == 1
    assert assignment.manager_id == f.original_person.pk

    returned = loans.return_loan(f, started)
    assert returned["status"] == "SUCCEEDED"

    f.worker.refresh_from_db()
    assignment.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    assert f.worker.assignment_version == 1
    assert assignment.manager_id == f.original_person.pk
    assert not BusinessOperation.objects.filter(
        action="hr.person_manager_updated_by_transfer", object_id=f.worker.pk
    ).exists()


def test_intern_rest_resumed_by_other_pm_moves_person_manager(intern):
    """M10（2026-12-23 用户口径）：调休被其他 PM 提取并恢复后，人员主库直属经理改为提取方 PM。"""
    f = intern
    PersonnelManagementPeriod.objects.all().delete()

    planned = rests.plan(f, starts_on=TODAY)
    assert planned["status"] == "SUCCEEDED"
    started = rests.start(planned)
    assert started["status"] == "ACTIVE"
    claimed = rests.claim(f, started, starts_on=TODAY, local=False)
    assert claimed["status"] == "SUCCEEDED"
    # 提取已确认、尚未恢复：直属经理不提前改。
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk
    resumed = rests.resume(claimed)
    assert resumed["status"] == "ACTIVE"
    assert resumed["person_manager_changed"] is True
    assert resumed["person_manager_after_id"] == f.receiver_person.pk

    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.receiver_person.pk
    assert ProjectMember.objects.filter(project=f.target, person=f.worker, status="ACTIVE").exists()
    log = BusinessOperation.objects.get(
        action="hr.person_manager_updated_by_rest", object_type="person", object_id=f.worker.pk
    )
    assert log.after["rest_id"] == claimed["result"]["arrangement_id"]

    # 恢复后的在项名单展示提取方 PM 为直属经理。
    grant_operation(f.receiver_person, "annotation.leave_personnel_schedule", scope="self")
    target_rows = authenticated_client(f.receiver).get(
        ROOT + "rows",
        {"view": "roster", "project_id": f.target.pk, "search": f.worker.employee_no},
    )
    assert target_rows.status_code == 200
    (target_row,) = target_rows.json()["items"]
    assert target_row["manager_id"] == f.receiver_person.pk
    assert target_row["manager_name"] == f.receiver_person.name
    assert "rest" in target_row["actions"]


def test_intern_rest_resume_opens_assignment_segment_for_new_direct_manager(intern):
    f = intern
    PersonnelManagementPeriod.objects.all().delete()
    assignment = _attach_primary_assignment(f)
    # 调休只办理实习生：任职与人员主库保持同一实习生类型。
    for row in (f.worker, assignment):
        row.employment_type = "在校实习生"
        row.save(update_fields=["employment_type"])
    assignment.effective_from = TODAY - timedelta(days=30)
    assignment.save(update_fields=["effective_from"])

    started = rests.start(rests.plan(f, starts_on=TODAY))
    claimed = rests.claim(f, started, starts_on=TODAY, local=False)
    assert rests.resume(claimed)["status"] == "ACTIVE"

    assignment.refresh_from_db()
    new = EmploymentAssignment.objects.get(person=f.worker, effective_to__isnull=True)
    assert (assignment.manager_id, assignment.effective_to) == (
        f.original_person.pk,
        TODAY - timedelta(days=1),
    )
    assert (new.effective_from, new.manager_id, new.employment_type, new.change_reason) == (
        TODAY,
        f.receiver_person.pk,
        "在校实习生",
        "调休恢复",
    )
    assert company_assignment_qualification(f.worker.pk) == "VALID"


def test_intern_rest_claim_rejects_pm_that_cannot_be_direct_manager(intern):
    f = intern
    PersonnelManagementPeriod.objects.all().delete()
    started = rests.start(rests.plan(f, starts_on=TODAY))
    # 提取方 PM 若成为直属经理会形成汇报环路：提取时即拦截，不等到恢复日。
    f.receiver_person.manager = f.worker
    f.receiver_person.save(update_fields=["manager"])

    claimed = rests.claim(f, started, starts_on=TODAY, local=False)

    assert (claimed["status"], claimed["error_code"]) == ("FAILED", "MANAGER_CYCLE")
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk


def test_manual_person_manager_change_reflects_in_roster_and_blocks_stale_plans(
    roster, settings, monkeypatch
):
    f = roster
    PersonnelManagementPeriod.objects.all().delete()
    _, third_pm = create_ready_actor(settings, suffix="third-pm")

    published = release(f)
    pending = request(f, published, starts_on=TOMORROW)
    confirmed = decide(f, pending, decision="APPROVE")
    assert confirmed["status"] == "SUCCEEDED"

    # HR 手工修改人员主库直属经理为第三方经理。
    f.worker.manager = third_pm
    f.worker.save(update_fields=["manager"])

    # 在项人员立即展示第三方经理，并禁止原项目 PM 继续对其发起释放。
    rows = authenticated_client(f.original).get(
        ROOT + "rows",
        {"view": "roster", "project_id": f.source.pk, "search": f.worker.employee_no},
    )
    assert rows.status_code == 200
    (row,) = rows.json()["items"]
    assert row["manager_id"] == third_pm.pk
    assert row["manager_name"] == third_pm.name
    assert "publish" not in row["actions"]

    # 既有待生效换项到点时识别归属已变化，拒绝生效并保留手工修改后的直属经理。
    set_date(monkeypatch, TOMORROW)
    blocked = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert blocked["status"] == "BLOCKED"
    assert blocked["error_code"] == "OWNERSHIP_CHANGED"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == third_pm.pk

    # 旧释放记录在直属经理变更后不能被用来发起新调配申请。
    stale_request = request(f, published, key="stale-after-hr-change", starts_on=TOMORROW)
    assert stale_request["status"] == "FAILED"
    assert stale_request["error_code"] == "FORBIDDEN"


def test_transfer_rejects_manager_cycle_and_invalid_target_pm(roster, settings, monkeypatch):
    f = roster
    PersonnelManagementPeriod.objects.all().delete()

    published = release(f)
    # 1. 目标 PM 形成汇报环路时，在申请阶段即被拦截。
    f.receiver_person.manager = f.worker
    f.receiver_person.save(update_fields=["manager"])
    cycle_req = request(f, published, key="req-cycle", starts_on=TOMORROW)
    assert cycle_req["status"] == "FAILED"
    assert cycle_req["error_code"] == "MANAGER_CYCLE"

    # 2. 审批后、生效前才形成汇报环路时，在生效阶段阻断且不改写直属经理。
    f.receiver_person.manager = None
    f.receiver_person.save(update_fields=["manager"])
    pending = request(f, published, key="req-valid", starts_on=TOMORROW)
    confirmed = decide(f, pending, decision="APPROVE")
    assert confirmed["status"] == "SUCCEEDED"

    f.receiver_person.manager = f.worker
    f.receiver_person.save(update_fields=["manager"])
    set_date(monkeypatch, TOMORROW)
    blocked = services.activate_personnel_transfer(
        confirmed["result"]["arrangement_id"], version=confirmed["version"]
    )
    assert blocked["status"] == "BLOCKED"
    assert blocked["error_code"] == "MANAGER_CYCLE"
    f.worker.refresh_from_db()
    assert f.worker.manager_id == f.original_person.pk

    # 3. 目标项目 PM 已离职时，由该项目 PA 发起申请也会被拦截。
    f.receiver_person.manager = None
    f.receiver_person.save(update_fields=["manager"])
    left_pm = Person.objects.create(
        employee_no="PM-LEFT-TARGET",
        name="离职目标经理",
        company=f.receiver_person.company,
        employment_status="LEFT",
    )
    left_project = Project.objects.create(
        project_code="TRANSFER-LEFT-PM",
        project_name="离职PM项目",
        customer=f.source.customer,
        pm=left_pm,
        status="OPERATING",
    )
    pa_actor, pa_person = create_ready_actor(settings, suffix="left-pm-pa")
    ProjectRoleAssignment.objects.create(project=left_project, person=pa_person, role="PA")
    grant_operation(pa_person, "annotation.request_personnel_schedule", scope="self")
    set_date(monkeypatch, TODAY)
    departed_req = services.request_personnel_transfers(
        pa_actor,
        request_key="req-left-pm",
        rows=[
            {
                "person_id": f.worker.pk,
                "original_project_id": f.source.pk,
                "project_id": left_project.pk,
                "represented_pm_id": left_pm.pk,
                "release_id": published["result"]["arrangement_id"],
                "starts_on": TOMORROW.isoformat(),
            }
        ],
    )[0]
    assert departed_req["status"] == "FAILED"
    assert departed_req["error_code"] == "INVALID_MANAGER"


def test_hr_manager_reassignment_after_intern_rest_resume_controls_scheduling_ownership(
    intern, settings
):
    """M10 退役旧兜底：实习生调休恢复后若被 HR 改派给新直属经理，排班归属与调休权限须认新经理。"""
    f = intern
    PersonnelManagementPeriod.objects.all().delete()
    started = rests.start(rests.plan(f, starts_on=TODAY))
    claimed = rests.claim(f, started, starts_on=TODAY, local=False)
    assert rests.resume(claimed)["status"] == "ACTIVE"

    # 模拟 HR 将该实习生的直属经理改派给第三位 PM（未动旧调休管理期间）。
    pm3_actor, pm3_person = create_ready_actor(settings, suffix="intern-hr-pm3")
    pm3_person.company = f.worker.company
    pm3_person.organization = f.worker.organization
    pm3_person.save(update_fields=["company", "organization"])
    grant_operation(pm3_person, "annotation.read_personnel_schedule", scope="self")
    grant_operation(pm3_person, "annotation.leave_personnel_schedule", scope="self")
    grant_operation(f.receiver_person, "annotation.read_personnel_schedule", scope="self")
    grant_operation(f.receiver_person, "annotation.leave_personnel_schedule", scope="self")
    pm3_project = Project.objects.create(
        project_code="INTERN-HR-PM3",
        project_name="HR改派新项目",
        customer=f.source.customer,
        pm=pm3_person,
        status="OPERATING",
    )
    from django.utils import timezone

    ProjectMember.objects.create(
        project=pm3_project,
        person=f.worker,
        status="ACTIVE",
        project_role="MEMBER",
        joined_at=timezone.now(),
    )
    from modules.annotation.models import PersonnelArrangement

    PersonnelArrangement.objects.create(
        person=f.worker,
        project=pm3_project,
        manager=pm3_person,
        actor=pm3_actor,
        kind="WORK",
        status="ACTIVE",
        starts_on=TODAY,
        version=1,
    )
    f.worker.manager = pm3_person
    f.worker.save(update_fields=["manager"])

    pm3_rows = authenticated_client(pm3_actor).get(
        ROOT + "rows",
        {"view": "roster", "project_id": pm3_project.pk, "search": f.worker.employee_no},
    )
    assert pm3_rows.status_code == 200
    (pm3_row,) = pm3_rows.json()["items"]
    assert pm3_row["manager_id"] == pm3_person.pk
    assert "rest" in pm3_row["actions"]

    old_receiver_rows = authenticated_client(f.receiver).get(
        ROOT + "rows",
        {"view": "roster", "project_id": f.target.pk, "search": f.worker.employee_no},
    )
    assert old_receiver_rows.status_code == 200
    (old_row,) = old_receiver_rows.json()["items"]
    assert "rest" not in old_row["actions"]

    denied_old = services.plan_intern_rests(
        f.receiver,
        request_key="old-receiver-rest-denied",
        rows=[
            {
                "person_id": f.worker.pk,
                "project_id": f.target.pk,
                "represented_pm_id": f.receiver_person.pk,
                "starts_on": TOMORROW.isoformat(),
            }
        ],
    )[0]
    assert denied_old["status"] == "FAILED"
    assert denied_old["error_code"] == "FORBIDDEN"

    planned_by_pm3 = services.plan_intern_rests(
        pm3_actor,
        request_key="pm3-rest-allowed",
        rows=[
            {
                "person_id": f.worker.pk,
                "project_id": pm3_project.pk,
                "represented_pm_id": pm3_person.pk,
                "starts_on": TOMORROW.isoformat(),
            }
        ],
    )[0]
    assert planned_by_pm3["status"] == "SUCCEEDED"
