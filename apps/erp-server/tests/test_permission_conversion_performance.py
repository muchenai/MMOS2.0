"""切换必须枚举所有人员，但不能为每个操作重复读取完整授权上下文。"""

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from granular_helpers import attach_company_fixture, create_ready_actor
from modules.iam.models import BusinessPermissionCutover, User
from modules.iam.use_cases.permission_conversion import _compare_at

pytestmark = pytest.mark.django_db


def test_comparison_batches_context_reads_without_granting_unconfigured_users():
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    for index in range(8):
        User.objects.create(username=f"comparison-unconfigured-{index}")
    with CaptureQueriesContext(connection) as queries:
        comparisons, differences = _compare_at([], timezone.now())
    assert comparisons == []
    assert differences == []
    assert len(queries) <= 90, f"无授权用户的预览重复读取上下文，SQL 数={len(queries)}"


def test_comparison_batches_linked_people_mode_and_legacy_permission_reads(settings):
    for index in range(8):
        actor, person = create_ready_actor(settings, suffix=f"comparison-linked-{index}")
        attach_company_fixture(person)
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    with CaptureQueriesContext(connection) as queries:
        comparisons, differences = _compare_at([], timezone.now())
    assert comparisons == []
    assert differences == []
    assert len(queries) <= 65, f"有效身份的预览重复读取上下文，SQL 数={len(queries)}"
    permission_reads = sum('FROM "auth_permission"' in query["sql"] for query in queries)
    assert permission_reads <= 3, f"权限查询随人员增长，SQL 数={permission_reads}"
