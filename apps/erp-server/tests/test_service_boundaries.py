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


@pytest.mark.parametrize(
    ("filename", "entry"),
    [
        ("api.py", ""),
        ("tasks.py", ""),
        ("foundation_api.py", ""),
        ("handlers.py", "from ninja import Router as R\nviews = R()\n@views.patch('/item')\n"),
        ("handlers.py", "from ninja.router import Router as R\nviews = R()\n@views.get('/')\n"),
        ("routes.py", "from ninja.main import NinjaAPI as API\nweb = API()\n@web.post('/')\n"),
        ("coverage_tasks.py", "from celery import shared_task as job\n@job(max_retries=2)\n"),
        ("jobs.py", "from celery import Celery as Queue\nworker = Queue()\n@worker.task\n"),
        ("worker.py", "import celery as queue\n@queue.shared_task\n"),
        ("jobs.py", "from project import app\n@app.task()\n"),
    ],
)
def test_entry_modules_use_local_services_even_with_aliases(filename, entry):
    from tests.architecture.boundary_scan import violations

    source = (
        "from modules.hr import services as people\n"
        "from .models import Event as E\n"
        f"{entry}"
        "async def handle():\n"
        "    rows = E.objects.filter(ready=True)\n"
        "    rows.update(done=True)\n"
    )
    errors = violations(source, module="integration", filename=filename)
    assert any("路由和任务必须经本模块 services 调用" in message for message in errors)
    assert any("路由和任务禁止直接写入模型" in message for message in errors)


def test_split_router_can_use_public_types_and_own_services():
    from tests.architecture.boundary_scan import violations

    source = (
        "from modules.hr.types import Payload\n"
        "from . import services\n"
        "@router.post('/items')\n"
        "def add(request, data: Payload):\n"
        "    return services.add(request.auth, data)\n"
    )
    assert not violations(source, module="integration", filename="items_api.py")


def test_business_tasks_without_celery_decorators_are_not_task_entrypoints():
    from tests.architecture.boundary_scan import violations

    source = (
        "from modules.hr import services as people\n"
        "from modules.integration.models import Event\n"
        "def update_tasks():\n"
        "    return Event.objects.create(actor=people.current())\n"
    )
    assert not violations(source, module="integration", filename="coverage_tasks.py")


@pytest.mark.parametrize("method", ["task", "shared_task"])
def test_local_decorator_method_does_not_make_a_service_a_celery_task(method):
    from tests.architecture.boundary_scan import violations

    source = (
        "from modules.hr import services as people\n"
        "from .models import Event\n"
        "class Helper:\n"
        f"    def {method}(self, fn): return fn\n"
        "local = Helper()\n"
        f"@local.{method}\n"
        "def record():\n"
        "    return Event.objects.create(actor=people.current())\n"
    )
    assert not violations(source, module="integration", filename="services.py")
    assert violations(source, module="integration", filename="tasks.py")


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
