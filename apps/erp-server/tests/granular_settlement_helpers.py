"""Disposable-test settlement facts with only project-read authorization."""

from decimal import Decimal
from types import SimpleNamespace

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation.models import Customer, Project, ProjectRequirement
from modules.annotation.models.acceptance import AcceptanceBatch


def create_settlement_context(settings, *, suffix="settlement") -> SimpleNamespace:
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix=suffix)
    other, other_person = create_ready_actor(settings, suffix=suffix + "-other")
    customer = Customer.objects.create(
        customer_code="C-" + suffix,
        customer_name="测试客户",
        customer_full_name="合成财务测试客户有限公司",
        taxpayer_id="SYNTHETIC-GRANULAR-TAX",
        project_prefix="GSI",
    )
    requirement = ProjectRequirement.objects.create(
        name="测试需求",
        customer=customer,
        business_type="标注",
        pricing_method="按条",
        status="AVAILABLE",
        is_legacy=False,
    )
    project = Project.objects.create(
        project_code="P-" + suffix,
        project_name="测试项目",
        customer=customer,
        requirement=requirement,
        pm=person,
        status="OPERATING",
        is_legacy=False,
    )
    batch = AcceptanceBatch.objects.create(
        project=project,
        sequence=1,
        title="第一期",
        delivery_scope="测试交付范围",
        amount=Decimal("100.00"),
        recorded_by=actor,
    )
    grant_operation(person, "annotation.view_project", "all")
    return SimpleNamespace(
        actor=actor,
        person=person,
        other=other,
        other_person=other_person,
        project=project,
        batch=batch,
    )
