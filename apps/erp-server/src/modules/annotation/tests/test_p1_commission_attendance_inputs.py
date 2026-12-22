"""WP 1.5 / 1.9 提成角色与质检产出量、WP 1.6 月度考勤名册：各自只认一个来源。"""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from tests.test_attendance231_changes import month_case as month_case

from modules.annotation import models, services
from modules.hr.models import Person
from modules.payroll.tests.test_profit_commissions import case as case

pytestmark = pytest.mark.django_db


def commission_lines():
    result = services.profit_commission_sources(
        start=date(2026, 10, 20), end_exclusive=date(2026, 11, 20)
    )
    return result["lines"]


def test_auto_member_qa_role_does_not_enter_the_qa_pool(case):
    f = case
    # 成员角色即便是 "QA"（产值同步的旧写法，现已改为 QC），也不能进入 QA 池；
    # 显式指派的 QA 只有 f.qa。
    models.ProjectMember.objects.create(
        project=f.project,
        person=f.qc,
        member_type="INTERNAL",
        project_role="QA",
        status="ACTIVE",
        joined_at=datetime(2026, 10, 1, tzinfo=UTC),
        name_snapshot=f.qc.name,
    )
    (line,) = commission_lines()
    assert line["roles"]["QA"] == {f.qa.pk: 1}
    assert line["roles"]["PA"] == {f.pa.pk: 1, f.pa2.pk: 1}
    # 质检人员仍按质检产出进入 QC 池，不受成员角色影响。
    assert set(line["roles"]["QC"]) == {f.qa.pk, f.qc.pk}
    assert not any(ref.startswith("member:") for ref in line["sources"])


def test_quality_weight_uses_the_effective_quantity_after_acceptance(case):
    f = case
    fact = models.ProjectOutputFact.objects.get(project=f.project, person=f.qc)
    # 同步时尚未验收，落库的有效产出量退回为产出量 10；验收后源表有效产出量为 3，未重新同步。
    fact.normalized_fields = {"有效产出量": "3"}
    fact.output_quantity = Decimal(10)
    fact.effective_quantity = Decimal(10)
    fact.save(update_fields=["normalized_fields", "output_quantity", "effective_quantity"])
    (line,) = commission_lines()
    quantities = {person: Decimal(qty) for _, person, _, qty in line["quality"]}
    assert quantities == {f.qa.pk: Decimal(2), f.qc.pk: Decimal(3)}
    fact.refresh_from_db()
    assert fact.effective_quantity == Decimal(10)  # 只在读取时投影，不改写来源事实


def roster(f, month="2026-10"):
    return {
        item["person_id"]: item
        for item in services.attendance_month_roster(
            f.actor,
            {
                "owner_pm_id": f.owner.pk,
                "target_type": "PROJECT",
                "target_id": f.project.pk,
                "month": month,
            },
        )["items"]
    }


def work(f, person, starts_on, ends_on=None, status=None):
    return models.PersonnelArrangement.objects.create(
        person=person,
        project=f.project,
        manager=f.owner,
        actor=f.actor,
        kind="WORK",
        status=status or ("ACTIVE" if ends_on is None else "ENDED"),
        starts_on=starts_on,
        ends_on=ends_on,
        version=1,
    )


def test_work_arrangement_joins_the_month_roster_without_a_project_member(month_case):
    f = month_case
    scheduled = Person.objects.create(employee_no="ATT231-W1", name="排班员工")
    work(f, scheduled, date(2026, 10, 10))
    item = roster(f)[scheduled.pk]
    assert item["eligible"] is True and item["roles"] == ["MEMBER"]

    f.raw[0].update(employee_no=scheduled.employee_no, name=scheduled.name)
    preview = f.submit()
    assert preview["error_count"] == 0
    assert preview["rows"][0]["person_id"] == scheduled.pk


@pytest.mark.parametrize(
    "starts_on,ends_on,status",
    [
        (date(2026, 9, 1), date(2026, 9, 30), "ENDED"),  # 上月已结束
        (date(2026, 11, 1), None, "ACTIVE"),  # 下月才开始
        (date(2026, 10, 10), None, "SUPERSEDED"),  # 已被更正替代
        (date(2026, 10, 10), None, "CANCELLED"),
    ],
)
def test_work_arrangement_outside_the_month_or_not_effective_is_ignored(
    month_case, starts_on, ends_on, status
):
    f = month_case
    scheduled = Person.objects.create(employee_no="ATT231-W2", name="范围外排班")
    work(f, scheduled, starts_on, ends_on, status)
    assert scheduled.pk not in roster(f)


def test_blank_member_role_no_longer_masks_the_work_arrangement(month_case):
    f = month_case
    # 调配、补录等流程建的成员记录角色为空，同时建了 WORK 安排。
    moved = Person.objects.create(employee_no="ATT231-W3", name="调入员工")
    models.ProjectMember.objects.create(
        project=f.project,
        person=moved,
        member_type="INTERNAL",
        project_role="",
        status="ACTIVE",
        joined_at=datetime(2026, 10, 5, tzinfo=UTC),
        name_snapshot=moved.name,
    )
    work(f, moved, date(2026, 10, 5))
    # 只有空角色成员记录、没有任何其他来源时仍提示缺少项目角色。
    bare = Person.objects.create(employee_no="ATT231-W4", name="无角色员工")
    models.ProjectMember.objects.create(
        project=f.project,
        person=bare,
        member_type="INTERNAL",
        project_role="",
        status="ACTIVE",
        joined_at=datetime(2026, 10, 5, tzinfo=UTC),
        name_snapshot=bare.name,
    )
    # 已有具体角色的人再有 WORK 安排时保留原角色，不会变成多角色。
    work(f, f.person, date(2026, 10, 1))
    items = roster(f)
    assert items[moved.pk]["eligible"] is True and items[moved.pk]["roles"] == ["MEMBER"]
    assert items[bare.pk]["eligible"] is False
    assert items[bare.pk]["reason"] == "no_project_role"
    assert items[f.person.pk]["roles"] == ["ANNOTATOR"]
