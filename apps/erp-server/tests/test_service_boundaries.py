"""检出别名、查询集和实例写入绕过所属模块服务。"""

from pathlib import Path

import pytest


@pytest.mark.parametrize(
    "source",
    [
        "from modules.hr.models import Person as P\nP.objects.create()",
        "from modules.hr import models as people\npeople.Person.objects.update()",
        "import modules.hr.models as people\npeople.Person.objects.filter(pk=1).delete()",
        "from modules.hr.models import Person\n"
        "q = Person.objects.filter(pk=1)\nq.update(status='X')",
        "from modules.hr.models import Person\np = Person.objects.get(pk=1)\np.save()",
        "from modules.hr.models import Person\np, made = Person.objects.get_or_create(pk=1)",
        "from modules.approval.dispatcher import process_approval",
        "import modules.hr.use_cases.probation as probation",
    ],
)
def test_scanner_rejects_cross_module_bypasses(source):
    from tests.architecture.boundary_scan import violations

    assert violations(source, module="integration", filename="services.py")


@pytest.mark.parametrize(
    "source",
    [
        "from modules.hr.models import Person\nPerson.objects.filter(pk=1).exists()",
        "from modules.hr import services\nservices.apply_probation_approval({})",
        "from modules.approval.types import NormalizedApproval",
        "from modules.integration.models import IntegrationInboxEvent as Event\n"
        "Event.objects.create()",
    ],
)
def test_scanner_allows_read_only_queries_and_public_services(source):
    from tests.architecture.boundary_scan import violations

    assert not violations(source, module="integration", filename="services.py")


def test_runtime_modules_respect_service_boundaries():
    from tests.architecture.boundary_scan import violations

    root = Path(__file__).resolve().parents[1] / "src" / "modules"
    found = []
    for file in root.rglob("*.py"):
        path = file.relative_to(root)
        if "migrations" in path.parts or "tests" in path.parts:
            continue
        found.extend(
            f"{path}:{message}"
            for message in violations(
                file.read_text(encoding="utf-8"),
                module=path.parts[0],
                filename=file.name,
                package="modules." + ".".join(path.parts[:-1]),
            )
        )
    assert not found, "\n".join(found)


def test_public_approval_routing_type_preserves_shared_schema_identity():
    from modules.annotation.schemas import ApplicationOut
    from modules.approval.routing_schemas import (
        RoutingAssignmentOut as InternalRoutingAssignmentOut,
    )
    from modules.approval.types import RoutingAssignmentOut

    assert RoutingAssignmentOut is InternalRoutingAssignmentOut
    assert issubclass(ApplicationOut, RoutingAssignmentOut)
    assert RoutingAssignmentOut.model_fields.keys() <= ApplicationOut.model_fields.keys()


@pytest.mark.django_db
def test_public_approval_failure_rolls_back_hr_transaction():
    from modules.approval import services
    from modules.approval.types import NormalizedApproval
    from modules.hr.models import Person, PersonnelChange

    person = Person.objects.create(employee_no="ARCH-1", name="合成员工", status="RESIGNED")
    approval = NormalizedApproval(
        instance_code="arch-probation",
        approval_type="PROBATION_CONVERSION",
        status="APPROVED",
        employee_no="ARCH-1",
        payload={
            "employee_no": "ARCH-1",
            "instance_code": "arch-probation",
            "effective_date": "2026-09-17",
        },
    )
    assert hasattr(services, "process_approval"), "缺少审批模块公开处理入口"
    from ninja.errors import HttpError

    with pytest.raises(HttpError) as error:
        services.process_approval(approval)
    assert error.value.status_code == 503
    person.refresh_from_db()
    assert person.status == "RESIGNED"
    assert not PersonnelChange.objects.exists()


@pytest.mark.django_db
def test_event_task_rejects_unverified_placeholder_processing():
    from modules.integration.models import IntegrationInboxEvent
    from modules.integration.tasks import sync_feishu_approval_event

    event = IntegrationInboxEvent.objects.create(event_id="arch-event", status="RECEIVED")
    from ninja.errors import HttpError

    with pytest.raises(HttpError) as error:
        sync_feishu_approval_event.run(event.pk)
    event.refresh_from_db()
    assert error.value.status_code == 503
    assert event.status == "RECEIVED"
