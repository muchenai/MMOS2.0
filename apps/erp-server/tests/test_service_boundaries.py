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


def test_retired_legacy_approval_entrypoints_are_removed():
    from modules.approval import services as approval_services
    from modules.hr import services as hr_services
    from modules.integration import services as integration_services
    from modules.integration import tasks as integration_tasks

    assert not hasattr(approval_services, "process_approval")
    assert not hasattr(integration_tasks, "sync_feishu_approval_event")
    assert not hasattr(integration_services, "ingest_feishu_approval_event")
    assert not hasattr(integration_services, "mark_approval_event_processing")
    assert not hasattr(hr_services, "apply_lifecycle_approval")
    assert not hasattr(hr_services, "apply_probation_approval")
    assert not hasattr(hr_services, "apply_assignment_approval")


def test_cli_handlers_reference_existing_module_service_entrypoints():
    import ast
    import importlib

    root = Path(__file__).resolve().parents[1] / "src" / "modules"
    missing = []
    for file in sorted(root.rglob("cli*.py")):
        rel = file.relative_to(root)
        if "tests" in rel.parts:
            continue
        mod_name = rel.parts[0]
        if not (root / mod_name / "services.py").exists():
            continue
        tree = ast.parse(file.read_text(encoding="utf-8"))
        imports_services = any(
            isinstance(node, ast.ImportFrom)
            and node.level == 1
            and node.module is None
            and any((alias.asname or alias.name) == "services" for alias in node.names)
            for node in ast.walk(tree)
        )
        if not imports_services:
            continue
        service_module = importlib.import_module(f"modules.{mod_name}.services")
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "services"
                and not hasattr(service_module, node.attr)
            ):
                missing.append(
                    f"{rel.as_posix()}:{node.lineno}: modules.{mod_name}.services.{node.attr}"
                )
    assert not missing, "\n".join(missing)
