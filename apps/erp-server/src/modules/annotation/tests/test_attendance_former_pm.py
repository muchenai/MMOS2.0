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
