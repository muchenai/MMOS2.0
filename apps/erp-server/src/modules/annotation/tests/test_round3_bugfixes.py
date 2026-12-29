from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from tests.granular_helpers import activate_granular_permissions

from modules.annotation import services
from modules.annotation.models import (
    PersonnelOutputCase,
    PersonnelScheduleNotice,
    ProjectOutputFact,
    ProjectRoleAssignment,
)
from modules.annotation.use_cases.personnel_reconciliation import (
    CLOCKIN_WITHOUT_OUTPUT,
    OUTPUT_WITHOUT_CLOCKIN,
    SETTLEMENT_EXCEEDS_ATTENDANCE,
)
from modules.hr.models import (
    Candidate,
    EmploymentAssignment,
    PendingOnboarding,
    Person,
    ProjectTrainingEnrollment,
    TrainingCheckout,
)
from modules.hr.services import change_primary_assignment, preview_assignment
from modules.hr.types import AssignmentCommand
from modules.hr.use_cases.assignment_write import replace_assignment
from modules.integration.models import FeishuPersonalAttendanceRead
from modules.integration.use_cases import personal_attendance as pa
from modules.organization.models import Organization, Position, WorkLocation

from . import test_personnel_loans as loans
from .test_personnel_reconciliation import configure, publish
from .test_personnel_transfers import TODAY
from .test_personnel_transfers import roster as roster

pytestmark = pytest.mark.django_db


def test_hxfp177_cross_day_transfer_closes_previous_day_and_same_day_preserves_day(monkeypatch):
    """HXFP-177: 11-20 调岗旧任职截至 11-19、新任职自 11-20 起，快照完整；同日换岗保留当日。"""
    activate_granular_permissions()
    actor = get_user_model().objects.create_superuser(username="hr-177", password="unused")
    company = Organization.objects.create(
        organization_code="C177", organization_name="原公司名", organization_type="COMPANY"
    )
    dept_old = Organization.objects.create(
        organization_code="D177A", organization_name="原部门名", company=company, parent=company
    )
    dept_new = Organization.objects.create(
        organization_code="D177B", organization_name="新部门名", company=company, parent=company
    )
    dept_same_day = Organization.objects.create(
        organization_code="D177C", organization_name="同日二调部门", company=company, parent=company
    )
    pos_old = Position.objects.create(
        position_code="P177A", position_name="原岗位名", company=company
    )
    pos_new = Position.objects.create(
        position_code="P177B", position_name="新岗位名", company=company
    )
    mgr_old = Person.objects.create(employee_no="M177A", name="原经理名", company=company)
    mgr_new = Person.objects.create(employee_no="M177B", name="新经理名", company=company)
    loc_old = WorkLocation.objects.create(
        name="原地点名",
        code="LOC-177A",
        status="IN_USE",
        validity_mode="ALWAYS_ENABLED",
        creation_key=uuid4(),
        created_by=actor,
    )
    person = Person.objects.create(
        employee_no="E177",
        name="调岗员工",
        company=company,
        organization=dept_old,
        position=pos_old,
        manager=mgr_old,
        work_location_ref=loc_old,
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    first = replace_assignment(
        actor=actor,
        person=person,
        current=None,
        company=company,
        department=dept_old,
        position=pos_old,
        manager=mgr_old,
        date=date(2026, 11, 1),
        reason="初始入职",
    )

    # 基础资料改名后执行 11-20 调岗，旧任职快照必须保持原名且结束日为 11-19
    dept_old.organization_name = "改名后的原部门"
    dept_old.save(update_fields=["organization_name"])
    pos_old.position_name = "改名后的原岗位"
    pos_old.save(update_fields=["position_name"])
    mgr_old.name = "改名后的原经理"
    mgr_old.save(update_fields=["name"])
    loc_old.name = "改名后的原地点"
    loc_old.save(update_fields=["name"])

    monkeypatch.setattr(timezone, "localdate", lambda value=None, timezone=None: date(2026, 11, 20))
    cmd = AssignmentCommand(
        company.pk,
        dept_new.pk,
        pos_new.pk,
        mgr_new.pk,
        person.assignment_version,
        str(uuid4()),
        "11月20日调岗",
    )
    token = preview_assignment(actor, person.pk, cmd)["preview_token"]
    second = change_primary_assignment(actor, person.pk, cmd, preview_token=token)

    first.refresh_from_db()
    assert first.status == "CLOSED"
    assert first.effective_from == date(2026, 11, 1)
    assert first.effective_to == date(2026, 11, 19)
    assert (
        first.department_name_snapshot,
        first.position_name_snapshot,
        first.manager_name_snapshot,
        first.work_location_name_snapshot,
    ) == ("原部门名", "原岗位名", "原经理名", "原地点名")

    assert second.status == "ACTIVE"
    assert second.effective_from == date(2026, 11, 20)
    assert second.effective_to is None
    assert (
        second.department_name_snapshot,
        second.position_name_snapshot,
        second.manager_name_snapshot,
        second.work_location_name_snapshot,
    ) == ("新部门名", "新岗位名", "新经理名", "改名后的原地点")

    # 同日再次换岗：保留 11-20 当日满足 effective_to >= effective_from
    person.refresh_from_db()
    cmd_same = AssignmentCommand(
        company.pk,
        dept_same_day.pk,
        pos_new.pk,
        mgr_new.pk,
        person.assignment_version,
        str(uuid4()),
        "同日二次换岗",
    )
    token_same = preview_assignment(actor, person.pk, cmd_same)["preview_token"]
    third = change_primary_assignment(actor, person.pk, cmd_same, preview_token=token_same)
    second.refresh_from_db()
    assert second.status == "CLOSED"
    assert second.effective_from == second.effective_to == date(2026, 11, 20)
    assert third.status == "ACTIVE" and third.effective_from == date(2026, 11, 20)
    assert EmploymentAssignment.objects.filter(person=person).count() == 3


def test_hxfp185_settlement_exceeds_attendance_allows_save_creates_case_and_notifies_pm_pa(roster):
    """HXFP-185: 结算工时 > 出勤工时不拦截保存与同步，自动生成异常并通知项目 PM 与 PA（去重）。"""
    f = roster
    configure(f)
    ProjectOutputFact.objects.all().delete()
    pa_person = Person.objects.create(
        name="项目PA",
        employee_no="PA-185",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    ProjectRoleAssignment.objects.create(project=f.target, person=pa_person, role="PA")

    fact = loans.create_hours(f, f.target, "8", day=TODAY)
    fact.settlement_hours = Decimal("13")
    fact.save(update_fields=["settlement_hours"])

    reviews = publish(fact)(f.receiver, project_id=f.target.pk)
    fact.refresh_from_db()
    assert fact.settlement_hours == Decimal("13.000000")
    exceed_cases = [r for r in reviews if r["reason"] == SETTLEMENT_EXCEEDS_ATTENDANCE]
    assert len(exceed_cases) == 1
    case_id = exceed_cases[0]["case_id"]

    notices = list(
        PersonnelScheduleNotice.objects.filter(
            event__action="settlement_exceeds_attendance",
            event__payload__case_id=case_id,
        ).values_list("person_id", flat=True)
    )
    assert set(notices) == {f.receiver_person.pk, pa_person.pk}
    assert len(notices) == 2

    # 更正结算工时回 8h 后异常自动关闭
    fact.settlement_hours = Decimal("8")
    fact.save(update_fields=["settlement_hours"])
    after_fix = publish(fact)(f.receiver, project_id=f.target.pk)
    assert not [r for r in after_fix if r["reason"] == SETTLEMENT_EXCEEDS_ATTENDANCE]


def test_hxfp190_output_without_clockin_flags_normal_worker_and_skips_training(roster):
    """HXFP-190: 有产出无打卡生成异常并通知 PM/PA；培训期样本不按缺卡处理。"""
    f = roster
    configure(f)
    pa_person = Person.objects.create(
        name="项目PA-190",
        employee_no="PA-190",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    ProjectRoleAssignment.objects.create(project=f.target, person=pa_person, role="PA")

    # 1. 普通员工：当月飞书打卡已同步但当日无打卡 -> 生成 OUTPUT_WITHOUT_CLOCKIN 并通知 PM/PA
    month = TODAY.replace(day=1)
    pa.save_attendance_result(
        f.worker,
        month,
        result={
            "source_user_id": "u-worker",
            "source_employee_type": "employee_id",
            "daily": [],
            "total_hours": "0.000",
            "total_days": "0.000",
            "source_snapshot": {},
            "mapping": {"duration_mode": "STATS"},
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.MANUAL,
        attempted_at=timezone.make_aware(datetime(2026, 12, 2, 10, 0)),
    )
    normal_fact = loans.create_hours(f, f.target, "8", day=TODAY)
    reviews = publish(normal_fact)(f.receiver, project_id=f.target.pk)
    assert any(r["reason"] == OUTPUT_WITHOUT_CLOCKIN for r in reviews)
    notice_recipients = set(
        PersonnelScheduleNotice.objects.filter(
            event__action="output_without_clockin",
            event__payload__person_id=f.worker.pk,
        ).values_list("person_id", flat=True)
    )
    assert notice_recipients == {f.receiver_person.pk, pa_person.pk}

    # 2. 培训期样本（ProjectTrainingEnrollment 覆盖 TODAY）：有产出无打卡不按缺卡处理
    trainee = Person.objects.create(
        name="培训新人",
        employee_no="TR-190",
        employment_type="FULL_TIME",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    cand = Candidate.objects.create(source_key="cand-tr-190", training_project=f.target)
    PendingOnboarding.objects.create(
        person=trainee,
        details={"local_training_candidate_id": cand.pk},
    )
    checkout = TrainingCheckout.objects.create(
        identity_key="chk-190",
        identity_app_id="app",
        identity_tenant="t1",
        identity_open_id="ou-190",
        name="培训新人",
        phone="13800000190",
        training_location="重庆",
        intention=TrainingCheckout.Intention.PARTICIPATE,
        business_date=TODAY,
        match_state=TrainingCheckout.MatchState.MATCHED,
        candidate=cand,
    )
    ProjectTrainingEnrollment.objects.create(
        candidate=cand,
        checkout=checkout,
        project=f.target,
        started_on=TODAY - timedelta(days=1),
        deadline_on=TODAY + timedelta(days=2),
        state=ProjectTrainingEnrollment.State.TRAINING,
    )
    pa.save_attendance_result(
        trainee,
        month,
        result={
            "source_user_id": "u-trainee",
            "source_employee_type": "employee_id",
            "daily": [],
            "total_hours": "0.000",
            "total_days": "0.000",
            "source_snapshot": {},
            "mapping": {"duration_mode": "STATS"},
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.MANUAL,
        attempted_at=timezone.make_aware(datetime(2026, 12, 2, 10, 0)),
    )
    trainee_fact = ProjectOutputFact.objects.create(
        project=f.target,
        logical_source_id="time-source",
        source_record_key="rec-trainee-190",
        business_key="bk-trainee-190",
        source_version=1,
        last_job=normal_fact.last_job,
        person=trainee,
        person_key=f"emp:{trainee.employee_no}",
        employee_no=trainee.employee_no,
        person_name=trainee.name,
        person_type="内部",
        person_type_snapshot={"kind": "internal", "source_kind": "internal"},
        work_date=TODAY,
        work_type="标注",
        confirmation_status="已确认",
        attendance_hours=Decimal("8"),
    )
    services.reconcile_personnel_output_fact(trainee_fact.pk)
    assert not PersonnelOutputCase.objects.filter(
        person_id=trainee.pk, reason=OUTPUT_WITHOUT_CLOCKIN, closed_at__isnull=True
    ).exists()

    # 3. 工作类型为「培训」的样本同样不按缺卡生成异常
    normal_fact.work_type = "培训"
    normal_fact.save(update_fields=["work_type"])
    services.reconcile_personnel_output_fact(normal_fact.pk)
    assert not PersonnelOutputCase.objects.filter(
        person_id=f.worker.pk, reason=OUTPUT_WITHOUT_CLOCKIN, closed_at__isnull=True
    ).exists()

    # 4. 恢复为「标注」但补齐当日有效打卡快照后，有产出无打卡异常自动消除
    normal_fact.work_type = "标注"
    normal_fact.save(update_fields=["work_type"])
    pa.save_attendance_result(
        f.worker,
        month,
        result={
            "source_user_id": "u-worker",
            "source_employee_type": "employee_id",
            "daily": [
                {"date": TODAY.isoformat(), "status": "Normal", "values": {"hours": "8.000"}}
            ],
            "total_hours": "8.000",
            "total_days": "1.000",
            "source_snapshot": {},
            "mapping": {"duration_mode": "STATS"},
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.REREAD,
        attempted_at=timezone.make_aware(datetime(2026, 12, 2, 12, 0)),
    )
    services.reconcile_personnel_output_fact(normal_fact.pk)
    assert not PersonnelOutputCase.objects.filter(
        person_id=f.worker.pk, reason=OUTPUT_WITHOUT_CLOCKIN, closed_at__isnull=True
    ).exists()


def test_hxfp191_clockin_without_output_creates_case_and_notifies_pm_pa_without_zero_fill(roster):
    """HXFP-191: 有打卡无产出生成异常并通知 PM/PA，不自动填零；补齐产出后关闭。"""
    f = roster
    configure(f)
    pa_person = Person.objects.create(
        name="项目PA-191",
        employee_no="PA-191",
        employment_status=Person.EmploymentStatus.EMPLOYED,
    )
    ProjectRoleAssignment.objects.create(project=f.source, person=pa_person, role="PA")
    ProjectOutputFact.objects.filter(person=f.worker).delete()

    month = TODAY.replace(day=1)
    pa.save_attendance_result(
        f.worker,
        month,
        result={
            "source_user_id": "u-191",
            "source_employee_type": "employee_id",
            "daily": [
                {"date": TODAY.isoformat(), "status": "Normal", "values": {"hours": "8.000"}}
            ],
            "total_hours": "8.000",
            "total_days": "1.000",
            "source_snapshot": {},
            "mapping": {"duration_mode": "STATS"},
        },
        failure_reason="",
        read_mode=FeishuPersonalAttendanceRead.ReadMode.MANUAL,
        attempted_at=timezone.make_aware(datetime(2026, 12, 2, 11, 0)),
    )

    services.refresh_output_cases(f.worker.pk)
    cases = list(
        PersonnelOutputCase.objects.filter(
            project=f.source,
            person_id=f.worker.pk,
            reason=CLOCKIN_WITHOUT_OUTPUT,
            closed_at__isnull=True,
        )
    )
    assert len(cases) == 1
    assert cases[0].project_id == f.source.pk
    # 不自动填零或伪造产出记录
    assert not ProjectOutputFact.objects.filter(person=f.worker).exists()

    recipients = set(
        PersonnelScheduleNotice.objects.filter(
            event__action="clockin_without_output",
            event__payload__case_id=cases[0].pk,
        ).values_list("person_id", flat=True)
    )
    expected_pas = set(
        ProjectRoleAssignment.objects.filter(project=f.source, role="PA").values_list(
            "person_id", flat=True
        )
    )
    assert pa_person.pk in expected_pas
    assert recipients == {f.original_person.pk, *expected_pas}

    # 产出同步补齐后，有打卡无产出异常自动关闭
    ProjectOutputFact.objects.update_or_create(
        project=f.source,
        logical_source_id="src-191",
        source_record_key="rec-191",
        defaults={
            "business_key": "bk-191",
            "source_version": 1,
            "last_job": loans.create_hours(f, f.source, "8", day=TODAY).last_job,
            "person": f.worker,
            "person_key": f"emp:{f.worker.employee_no}",
            "employee_no": f.worker.employee_no,
            "person_name": f.worker.name,
            "person_type": "内部",
            "person_type_snapshot": {"kind": "internal", "source_kind": "internal"},
            "work_date": TODAY,
            "work_type": "标注",
            "confirmation_status": "已确认",
            "attendance_hours": Decimal("8"),
        },
    )
    services.refresh_output_cases(f.worker.pk)
    assert not PersonnelOutputCase.objects.filter(
        person_id=f.worker.pk, reason=CLOCKIN_WITHOUT_OUTPUT, closed_at__isnull=True
    ).exists()
