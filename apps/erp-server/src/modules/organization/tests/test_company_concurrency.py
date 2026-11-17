"""独立 PostgreSQL 连接验证公司结构锁，不用 mock 模拟并发。"""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import close_old_connections, connections
from ninja.errors import HttpError
from tests.granular_helpers import activate_granular_permissions

from modules.audit.models import BusinessOperation
from modules.iam.models import User
from modules.organization import services
from modules.organization.models import Organization
from modules.organization.types import CompanyCommand

pytestmark = pytest.mark.django_db(transaction=True)


def execute_pair(actor, commands, company_id=None):
    barrier = Barrier(2)

    def save(command):
        close_old_connections()
        try:
            operator = User.objects.get(pk=actor.pk)
            barrier.wait(timeout=10)
            try:
                return ("saved", services.save_company(operator, command, company_id).pk)
            except HttpError as error:
                return ("error", error.status_code)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(save, commands))


def test_concurrent_initialization_creates_only_one_company():
    activate_granular_permissions()
    actor = User.objects.create(username="concurrent-init", is_superuser=True)
    results = execute_pair(actor, [CompanyCommand("公司甲"), CompanyCommand("公司乙")])
    assert sum(kind == "saved" for kind, _ in results) == 1
    assert results.count(("error", 409)) == 1
    assert Organization.objects.filter(organization_type="COMPANY").count() == 1
    assert BusinessOperation.objects.filter(action="company.created").count() == 1


def test_concurrent_edit_only_one_expected_version_wins():
    activate_granular_permissions()
    actor = User.objects.create(username="concurrent-edit", is_superuser=True)
    company = services.save_company(actor, CompanyCommand("初始名称"))
    results = execute_pair(
        actor,
        [
            CompanyCommand("第一次改名", expected_version=0),
            CompanyCommand("第二次改名", expected_version=0),
        ],
        company.pk,
    )
    assert sum(kind == "saved" for kind, _ in results) == 1
    assert results.count(("error", 409)) == 1
    company.refresh_from_db()
    assert company.version == 1 and company.organization_name in {"第一次改名", "第二次改名"}
    assert BusinessOperation.objects.filter(action="company.updated").count() == 1


def test_success_id_409_is_not_counted_as_http_conflict():
    activate_granular_permissions()
    actor = User.objects.create(username="concurrent-id-409", is_superuser=True)
    company = Organization.objects.create(
        organization_id=409,
        organization_code="CONCURRENT-409",
        organization_name="初始公司",
        organization_type="COMPANY",
    )
    results = execute_pair(
        actor,
        [
            CompanyCommand("修改甲", expected_version=0),
            CompanyCommand("修改乙", expected_version=0),
        ],
        company.pk,
    )
    assert results.count(("saved", 409)) == 1
    assert results.count(("error", 409)) == 1
