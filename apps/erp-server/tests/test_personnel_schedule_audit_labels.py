"""R25-07: 操作留痕把 personnel_schedule 底层对象与动作转为业务可读中文。"""

from datetime import date

import pytest

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer, PersonnelArrangement, Project
from modules.audit.api import OperationFilters
from modules.audit.models import BusinessOperation
from modules.audit.services import operation_page
from modules.audit.use_cases.labels import ACTION_LABELS, action_label_zh
from modules.hr.models import Person

pytestmark = pytest.mark.django_db


def test_r25_07_personnel_schedule_audit_labels_resolve_chinese_object_and_action(settings):
    activate_granular_permissions()
    user, pm = create_ready_actor(settings, suffix="r25-07")
    pm.name = "张经理"
    pm.save(update_fields=["name"])
    worker = Person.objects.create(
        name="李同学", employee_no="WK-R25-07", organization=pm.organization, manager=pm
    )
    grant_operation(pm, "annotation.read_personnel_schedule", "all")

    customer = Customer.objects.create(
        customer_code="CUST-R25-07",
        customer_name="调配测试客户",
    )
    project = Project.objects.create(
        project_code="PRJ-R25-07",
        project_name="语音转写标注项目",
        customer=customer,
        pm=pm,
        status="IN_PROGRESS",
    )
    arrangement = PersonnelArrangement.objects.create(
        person=worker,
        project=project,
        manager=pm,
        actor=user,
        kind="SECONDMENT",
        status="PENDING",
        starts_on=date(2026, 11, 20),
        ends_on=date(2026, 11, 25),
    )

    # 覆盖历史遗留的笼统中文（办理人员调配）与空/英文动作快照
    BusinessOperation.objects.create(
        actor=user,
        actor_name_snapshot=pm.name,
        on_behalf_of_person_id=pm.pk,
        on_behalf_of_name_snapshot=pm.name,
        domain="PROJECT",
        action="personnel_schedule.loan_requested",
        action_label_zh="办理人员调配",
        object_type="personnel_schedule",
        object_id=arrangement.pk,
        object_label_snapshot=f"personnel_schedule #{arrangement.pk}",
        project_id=project.pk,
        before={},
        after={"status": "PENDING"},
    )
    BusinessOperation.objects.create(
        actor=user,
        actor_name_snapshot=pm.name,
        on_behalf_of_person_id=pm.pk,
        on_behalf_of_name_snapshot=pm.name,
        domain="PROJECT",
        action="personnel_schedule.loan_confirmed",
        action_label_zh="",
        object_type="personnel_schedule",
        object_id=arrangement.pk,
        object_label_snapshot="",
        project_id=project.pk,
        before={"status": "PENDING"},
        after={"status": "CONFIRMED"},
    )

    criteria = OperationFilters(
        source="OBJECT",
        object_type="personnel_schedule",
        object_id=arrangement.pk,
    ).model_dump()
    page = operation_page(user, criteria)

    assert page["total"] == 2
    actions = {item["action_code"]: item["action"] for item in page["items"]}
    assert actions["personnel_schedule.loan_requested"] == "申请短期使用"
    assert actions["personnel_schedule.loan_confirmed"] == "同意短期使用"
    assert all("personnel_schedule" not in item["label"] for item in page["items"])
    assert all(
        item["label"] == f"短期使用 · {worker.name} · {project.project_name}"
        for item in page["items"]
    )


def test_r25_07_all_personnel_schedule_action_labels_are_specific_chinese():
    schedule_actions = [k for k in ACTION_LABELS if k.startswith("personnel_schedule.")]
    assert len(schedule_actions) >= 25
    for code in schedule_actions:
        label = action_label_zh(code)
        assert label and label != "办理人员调配"
        assert "personnel_schedule" not in label
        assert "." not in label
