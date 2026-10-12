"""不同连接验证公司资源版本与互相移层，不用 mock 模拟锁。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.iam.models import User
from modules.organization import services
from modules.organization.types import CompanyCommand, DepartmentCommand, PositionCommand

pytestmark = pytest.mark.django_db(transaction=True)


def run_pair(actor, commands, save):
    barrier = Barrier(2)

    def run(item):
        close_old_connections()
        try:
            operator = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=10)
            try:
                saved = save(operator, item[0], item[1])
                return (200, saved.pk)
            except HttpError as error:
                return (error.status_code, None)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(run, commands))


@pytest.mark.parametrize("kind", ["department", "position"])
def test_same_resource_version_can_only_be_updated_once(kind):
    activate_granular_permissions()
    actor = User.objects.create(username="resource-concurrent", is_superuser=True)
    company = services.save_company(actor, CompanyCommand("公司"))
    if kind == "department":
        save = services.save_department
        resource = save(actor, DepartmentCommand("原部门", company.pk, company.pk))
        commands = [
            (DepartmentCommand(name, company.pk, company.pk, expected_version=0), resource.pk)
            for name in ["甲", "乙"]
        ]
    else:
        save = services.save_position
        resource = save(actor, PositionCommand("原职位", company.pk))
        commands = [
            (PositionCommand(name, company.pk, expected_version=0), resource.pk)
            for name in ["甲", "乙"]
        ]
    results = run_pair(actor, commands, save)
    assert sorted(result[0] for result in results) == [200, 409]
    resource.refresh_from_db()
    assert resource.version == 1
    assert BusinessOperation.objects.filter(action=f"{kind}.updated").count() == 1


def test_concurrent_reparent_never_forms_cycle():
    activate_granular_permissions()
    actor = User.objects.create(username="resource-tree-concurrent", is_superuser=True)
    company = services.save_company(actor, CompanyCommand("公司"))
    first = services.save_department(actor, DepartmentCommand("甲", company.pk, company.pk))
    second = services.save_department(actor, DepartmentCommand("乙", company.pk, company.pk))
    results = run_pair(
        actor,
        [
            (DepartmentCommand("甲", company.pk, second.pk, expected_version=0), first.pk),
            (DepartmentCommand("乙", company.pk, first.pk, expected_version=0), second.pk),
        ],
        services.save_department,
    )
    assert sorted(result[0] for result in results) == [200, 409]
    first.refresh_from_db()
    second.refresh_from_db()
    assert not (first.parent_id == second.pk and second.parent_id == first.pk)
    assert BusinessOperation.objects.filter(action="department.reparented").count() == 1
