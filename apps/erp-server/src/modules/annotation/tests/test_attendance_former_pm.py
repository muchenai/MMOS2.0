"""M4（2026-12-23 用户口径）：项目改派后，前任 PM 仍可提交和查看自己任期覆盖月份的月度出勤；
当前 PM 的范围不变。"""

from datetime import date, datetime, time
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    create_ready_actor,
    grant_operation,
)

from modules.annotation import models
from modules.annotation.attendance_month_access import authorized_targets
from modules.annotation.attendance_month_queries import (
    owner_ids,
    submittable_months,
    visible_effectives,
)
from modules.annotation.use_cases.personnel_reconciliation import record_project_pm_change
from modules.hr.models import Person

pytestmark = pytest.mark.django_db

OCTOBER, NOVEMBER, DECEMBER = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)
CHANGE_DAY = date(2026, 11, 16)


@pytest.fixture
def reassigned(db, settings, monkeypatch):
    activate_granular_permissions()
    old_actor, old_pm = create_ready_actor(settings, suffix="former-old")
    new_actor, new_pm = create_ready_actor(settings, suffix="former-new")
    pa_actor, pa = create_ready_actor(settings, suffix="former-pa")
    for person in (old_pm, new_pm, pa):
        grant_operation(person, "annotation.view_monthly_attendance", "self")
        grant_operation(person, "annotation.submit_monthly_attendance", "self")
    customer = models.Customer.objects.create(
        customer_code="FPM-C", customer_name="Former PM Customer"
    )
    project = models.Project.objects.create(
        project_code="FPM-P", project_name="Former PM Project", customer=customer, pm=old_pm
    )
    project.role_assignments.create(person=pa, role="PA")
    # 11-16 PMO 改派：reassign_project 对 PM 字段做的两步（改 Project.pm，记 PM 任期）。
    instant = datetime.combine(CHANGE_DAY, time(10), ZoneInfo("Asia/Shanghai"))
    with monkeypatch.context() as patch:
        patch.setattr(timezone, "now", lambda: instant)
        before = {"pm_id": project.pm_id}
        project.pm = new_pm
        project.save(update_fields=["pm"])
        record_project_pm_change(project, before, new_actor)
    return SimpleNamespace(
        old_actor=old_actor,
        old_pm=old_pm,
        new_actor=new_actor,
        new_pm=new_pm,
        pa_actor=pa_actor,
        pa=pa,
        project=project,
        key=("PROJECT", project.pk),
    )


def _targets(actor, owner, month):
    return authorized_targets(actor, owner.pk, month, submit=True)[2]


def _owners(actor, month):
    return set(owner_ids(actor, month, submit=True).values_list("pk", flat=True))


def test_former_pm_keeps_only_months_covered_by_tenure(reassigned):
    f = reassigned
    # 前任 PM：任期到 11-15 为止，10 月、11 月仍可提交，12 月不行。
    assert f.key in _targets(f.old_actor, f.old_pm, OCTOBER)
    assert f.key in _targets(f.old_actor, f.old_pm, NOVEMBER)
    assert f.key not in _targets(f.old_actor, f.old_pm, DECEMBER)
    # 当前 PM 的范围保持现状：各个月份都可提交。
    for month in (OCTOBER, NOVEMBER, DECEMBER):
        assert f.key in _targets(f.new_actor, f.new_pm, month)


def test_former_pm_is_a_month_owner_only_within_tenure(reassigned):
    f = reassigned
    assert f.old_pm.pk in _owners(f.old_actor, NOVEMBER)
    assert f.old_pm.pk not in _owners(f.old_actor, DECEMBER)
    # 项目 PA 能为本月做过 PM 的每一位提交。
    assert {f.old_pm.pk, f.new_pm.pk} <= _owners(f.pa_actor, NOVEMBER)
    assert f.old_pm.pk not in _owners(f.pa_actor, DECEMBER)
    assert f.key in authorized_targets(f.pa_actor, f.old_pm.pk, NOVEMBER, submit=True)[2]


def _effective(month, actor, worker, project):
    change = models.AttendanceMonthChange.objects.create(
        month=month,
        actor=actor,
        submitted_at=timezone.now(),
        idempotency_key=uuid4(),
        status="APPLIED",
    )
    values = {"attendance_days": "10"}
    row = models.AttendanceMonthRow.objects.create(
        change=change, ordinal=1, person=worker, values=values, project=project
    )
    return models.AttendanceMonthEffective.objects.create(
        month=month,
        person=worker,
        row=row,
        values=values,
        effective_at=timezone.now(),
        submitted_at=change.submitted_at,
        project=project,
    )


def _visible(actor, month=None):
    return set(visible_effectives(actor, month).values_list("pk", flat=True))


def _submittable(actor):
    query = submittable_months(actor, models.AttendanceMonth.objects.all())
    return set(query.values_list("pk", flat=True))


def test_former_pm_month_stays_submittable_and_its_rows_visible(reassigned, settings):
    f = reassigned
    worker = Person.objects.create(employee_no="FPM-W", name="出勤人员")
    november = models.AttendanceMonth.objects.create(owner_pm=f.old_pm, month=NOVEMBER)
    december = models.AttendanceMonth.objects.create(owner_pm=f.old_pm, month=DECEMBER)
    in_tenure = _effective(november, f.old_actor, worker, f.project)
    after_tenure = _effective(december, f.old_actor, worker, f.project)

    # 前任 PM 与项目 PA：任期内的月份可提交、可见；任期之后的不行（不传月份也一样）。
    for actor in (f.old_actor, f.pa_actor):
        assert november.pk in _submittable(actor)
        assert december.pk not in _submittable(actor)
        assert in_tenure.pk in _visible(actor, NOVEMBER)
        assert in_tenure.pk in _visible(actor)
        assert after_tenure.pk not in _visible(actor)
    # 当前 PM 不因此看到前任 PM 名下的月份。
    assert in_tenure.pk not in _visible(f.new_actor, NOVEMBER)
    # 别的项目的 PA 什么也看不到。
    stranger_actor, stranger = create_ready_actor(settings, suffix="former-stranger")
    grant_operation(stranger, "annotation.view_monthly_attendance", "self")
    grant_operation(stranger, "annotation.submit_monthly_attendance", "self")
    other = models.Project.objects.create(
        project_code="FPM-O", project_name="Other", customer=f.project.customer, pm=f.new_pm
    )
    other.role_assignments.create(person=stranger, role="PA")
    assert in_tenure.pk not in _visible(stranger_actor, NOVEMBER)
    assert november.pk not in _submittable(stranger_actor)


def test_reassignment_on_the_first_leaves_that_month_to_the_new_pm(reassigned, monkeypatch):
    f = reassigned
    project = models.Project.objects.create(
        project_code="FPM-1ST", project_name="Month start", customer=f.project.customer, pm=f.old_pm
    )
    instant = datetime.combine(DECEMBER, time(10), ZoneInfo("Asia/Shanghai"))
    with monkeypatch.context() as patch:
        patch.setattr(timezone, "now", lambda: instant)
        before = {"pm_id": project.pm_id}
        project.pm = f.new_pm
        project.save(update_fields=["pm"])
        record_project_pm_change(project, before, f.new_actor)

    assert ("PROJECT", project.pk) in _targets(f.old_actor, f.old_pm, NOVEMBER)
    assert ("PROJECT", project.pk) not in _targets(f.old_actor, f.old_pm, DECEMBER)


def test_departed_former_pm_is_not_offered_as_a_submission_owner(reassigned):
    f = reassigned
    f.old_pm.status = "INACTIVE"
    f.old_pm.save(update_fields=["status"])

    assert f.old_pm.pk not in _owners(f.pa_actor, NOVEMBER)
    # 查看时仍可选到，便于核对历史月份。
    assert f.old_pm.pk in set(
        owner_ids(f.pa_actor, NOVEMBER, submit=False).values_list("pk", flat=True)
    )


def test_partial_pa_cannot_submit_online_full_month_missing_former_pm_project(
    reassigned, settings, monkeypatch
):
    """M4：局部 PA 仅负责前任 PM 的部分项目时，不得绕过完整月表权限校验提交 ONLINE 整表。"""
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services
    from modules.annotation.use_cases import attendance_month_changes as changes
    from modules.integration import services as integration

    f = reassigned
    current_project = models.Project.objects.create(
        project_code="FPM-CUR",
        project_name="Old PM Still Owns",
        customer=f.project.customer,
        pm=f.old_pm,
    )
    partial_pa_actor, partial_pa = create_ready_actor(settings, suffix="partial-pa")
    grant_operation(partial_pa, "annotation.view_monthly_attendance", "self")
    grant_operation(partial_pa, "annotation.submit_monthly_attendance", "self")
    current_project.role_assignments.create(person=partial_pa, role="PA")

    now = datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Shanghai"))
    locator = integration.ProjectTableLocator("SHEETS", "synthetic-doc", "sheet")
    monkeypatch.setattr(changes, "attendance_now", lambda real_now=None: now)
    monkeypatch.setattr(integration, "resolve_project_table_source", lambda url: locator)
    monkeypatch.setattr(changes, "enqueue_attendance_month_change", lambda *args: None)

    payload = {
        "owner_pm_id": f.old_pm.pk,
        "month": "2026-11",
        "idempotency_key": uuid4(),
        "source_url": "https://example.feishu.cn/sheets/doc?sheet=tab",
    }
    with pytest.raises(PermissionDenied, match="完整月表需要全部归集对象的提报权限"):
        services.create_attendance_month_change(partial_pa_actor, payload)

    # 覆盖全部归集对象（包含前任 PM 任期项目）时，完整月表提报正常创建。
    created = services.create_attendance_month_change(
        f.old_actor, {**payload, "idempotency_key": uuid4()}
    )
    assert created["status"] == "QUEUED"


def test_hr_left_former_pm_blocked_for_submit_but_kept_in_month_owners_for_history_view(
    reassigned,
):
    """M4：HR 审批离职（status=ACTIVE, employment_status=LEFT）的前任 PM 不可提报，
    但历史月份已有出勤记录时，兼具查看和提报权限的 PA 仍可在 month_owners 选到查看。"""
    from django.core.exceptions import PermissionDenied

    from modules.annotation.attendance_month_queries import month_owners

    f = reassigned
    f.old_pm.employment_status = "LEFT"
    f.old_pm.save(update_fields=["employment_status"])

    with pytest.raises(PermissionDenied):
        authorized_targets(f.pa_actor, f.old_pm.pk, NOVEMBER, submit=True)
    assert f.old_pm.pk not in _owners(f.pa_actor, NOVEMBER)
    assert f.old_pm.pk not in {
        item["id"] for item in month_owners(f.pa_actor, {"month": "2026-11"})["items"]
    }

    october = models.AttendanceMonth.objects.create(owner_pm=f.old_pm, month=OCTOBER)
    assert october.pk not in _submittable(f.pa_actor)
    assert f.old_pm.pk in {
        item["id"] for item in month_owners(f.pa_actor, {"month": "2026-10"})["items"]
    }


def test_former_pm_is_included_in_split_month_project_roster_for_self_reporting(
    reassigned, monkeypatch
):
    """M4：拆分月改派后，前任 PM 虽不再是 project.pm 且无成员行，仍留在名册内便于填报本人出勤。"""
    from modules.annotation import attendance_month_queries as queries

    f = reassigned
    # 当月（11-20）与次月窗口（12-02 填报 11 月）名册均包含前任 PM 与新 PM。
    for now in (
        datetime(2026, 11, 20, 10, tzinfo=ZoneInfo("Asia/Shanghai")),
        datetime(2026, 12, 2, 10, tzinfo=ZoneInfo("Asia/Shanghai")),
    ):
        monkeypatch.setattr(queries, "attendance_now", lambda now=now: now)
        roster = queries.month_roster(
            f.old_actor,
            {
                "owner_pm_id": f.old_pm.pk,
                "month": "2026-11",
                "target_type": "PROJECT",
                "target_id": f.project.pk,
            },
        )["items"]
        by_id = {item["person_id"]: item for item in roster}
        assert f.old_pm.pk in by_id and "PM" in by_id[f.old_pm.pk]["roles"]
        assert f.new_pm.pk in by_id and "PM" in by_id[f.new_pm.pk]["roles"]

    # 12 月已不在前任 PM 任期内：12 月名册不再包含前任 PM。
    dec_now = datetime(2026, 12, 2, 10, tzinfo=ZoneInfo("Asia/Shanghai"))
    monkeypatch.setattr(queries, "attendance_now", lambda: dec_now)
    dec_roster = queries.month_roster(
        f.new_actor,
        {
            "owner_pm_id": f.new_pm.pk,
            "month": "2026-12",
            "target_type": "PROJECT",
            "target_id": f.project.pk,
        },
    )["items"]
    dec_ids = {item["person_id"] for item in dec_roster}
    assert f.new_pm.pk in dec_ids
    assert f.old_pm.pk not in dec_ids
