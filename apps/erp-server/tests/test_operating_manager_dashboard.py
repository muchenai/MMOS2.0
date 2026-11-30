"""验收 A3：周五至周四，周一交接。用普通权限而不是超级管理员验证。"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from tests.granular_helpers import grant_operation
from tests.test_operating_amount_permissions import snapshot
from tests.test_operating_groups import BASE
from tests.test_operating_groups import tree as group_tree

from modules.annotation.models import (
    OperatingWeeklyReport,
    PersonnelScheduleEvidence,
    Project,
    SchedulingProjectManagerPeriod,
)

pytestmark = pytest.mark.django_db
tree = group_tree
START = date(2026, 11, 13)


@pytest.fixture
def handoff(tree, monkeypatch):
    monkeypatch.setattr(timezone, "now", lambda: datetime(2026, 11, 20, 5, tzinfo=UTC))
    # 组夹具的会话创建于十月；调钟后重新登录，不让会话到期干扰权限断言。
    from modules.iam.models import FeishuIdentity

    tree.client.force_login(tree.actor)
    session = tree.client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=tree.actor).pk
    session["iam_auth_version"] = tree.actor.auth_version
    session.save()
    old, new = tree.child.pm, tree.foreign.pm
    Project.objects.filter(pk=tree.child.pk).update(pm=new)
    Project.objects.filter(pk=tree.main.pk).update(status="ENDED", ended_on=date(2026, 10, 31))
    transfer = START + timedelta(days=3)
    evidence = PersonnelScheduleEvidence.objects.create(
        source_system="project_pm_change",
        source_key=str(tree.child.pk),
        source_version="2",
        verified=True,
        snapshot={
            "previous_pm_id": old.pk,
            "manager_id": new.pk,
            "starts_on": transfer.isoformat(),
        },
    )
    SchedulingProjectManagerPeriod.objects.create(
        project=tree.child,
        manager=new,
        starts_on=transfer,
        confirmed_by=tree.actor,
        evidence=evidence,
    )
    result = snapshot()
    result.update(output_value="50000", total_cost="10000", profit="40000")
    result["source_snapshot"].update(cutoff="2026-11-19", business_effective_quantities=True)
    for i, row in enumerate(result["daily"]):
        share = 10000 if i not in (1, 2) else 0
        row.update(
            day=(START + timedelta(days=i)).isoformat(),
            value=str(50000 if i == 6 else 0),
            cost=str(share // 5),
            operating_allocated_value_exact=[share, 1],
        )
    OperatingWeeklyReport.objects.create(
        project=tree.child,
        week_start=START,
        first_submitted_at=timezone.now(),
        created_by=tree.actor,
        idempotency_key="group-handover",
        calculation_status="SUCCEEDED",
        calculation_version=1,
        desired_version=1,
        result=result,
    )
    return old, new


def summary(tree, **kwargs):
    response = tree.client.get(
        BASE + "/dashboard/read",
        {
            "kind": "week",
            "selected_date": START.isoformat(),
            "project_ids": str(tree.child.pk),
            **kwargs,
        },
    )
    assert response.status_code == 200, response.content
    return response.json()["summary"]


def amounts(summary):
    return tuple(Decimal(summary["totals"][k]["value"]) for k in ("value", "cost"))


def test_handoff_day_is_new_managers_first_day(tree, handoff):
    old, new = handoff
    for code in ("reports", "value", "cost", "profit"):
        grant_operation(old, "annotation.view_operating_" + code, "all")
    for manager, expected in [(old, (10000, 2000)), (new, (40000, 8000))]:
        result = summary(tree, pm_id=manager.pk)
        assert result["project_count"] == 1 and amounts(result) == expected
        assert result["totals"]["value"]["scope_label"] == "筛选范围小计"
    assert amounts(summary(tree)) == (50000, 10000)


def test_former_manager_cannot_expand_dates_by_changing_filter_or_panel(tree, handoff):
    _, new = handoff
    own = summary(tree)
    assert amounts(own) == (10000, 2000)
    assert own["totals"]["value"]["scope_label"] == "筛选范围小计"
    assert summary(tree, pm_id=new.pk)["project_count"] == 0
    assert own["quick"]["day"]["value"]["value"] == "0"
    for path in ("/summary", "/trend", "/comparison", "/comparison-periods", "/explanations"):
        response = tree.client.get(
            BASE + path,
            {"kind": "week", "selected_date": "2026-11-27", "project_ids": str(tree.child.pk)},
        )
        assert response.status_code in (200, 403)
        assert "50000" not in response.content.decode()
