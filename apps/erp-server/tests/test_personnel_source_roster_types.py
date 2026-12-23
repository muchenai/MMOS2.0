"""E1：看板读取花名册员工类型与批量回填加锁。"""

import pytest
from django.utils import timezone

from modules.integration.use_cases import personnel_source

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "snapshot",
    [
        {"员工类型": "在校实习生"},
        {"员工类型": "未知类型", "人员阶段": "实习"},
        {"员工类型": "", "员工 类型": "往届实习生"},
        {"人员 阶段": "实习"},
        {"人员阶段": "已转正"},
    ],
)
def test_roster_type_reader_matches_backfill_extraction(snapshot):
    """E1：看板只取类型列的快速路径，与回填对整份快照的提取结论完全相同。"""
    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.integration.services import personnel_snapshot_employment_types

    person = Person.objects.create(employee_no="RT-1", name="类型核对")
    FeishuPersonnelSourceSnapshot.objects.create(
        person=person,
        source="FEISHU_PERSONNEL_MASTER",
        employee_no_snapshot="RT-1",
        state="AVAILABLE",
        last_success_at=timezone.now(),
        snapshot=snapshot,
    )

    expected = personnel_source._extract_snapshot_employment_type(snapshot)
    assert personnel_snapshot_employment_types([person.pk]).get(person.pk) == expected


def test_bulk_backfill_takes_the_structure_lock(settings, monkeypatch):
    """E1：批量回填与单人刷新一样在组织结构锁下写人员字段，不与 HR 任职变更交错。"""
    from django.contrib.auth import get_user_model

    from modules.hr.models import Person
    from modules.integration.use_cases import personnel_source_preflight
    from modules.organization import services as organization_services

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    fields = {"员工编号": "emp", "用工类型": "emp_type"}
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": fields}
    Person.objects.create(name="锁核对", employee_no="MCE2001", employment_status="EMPLOYED")
    admin = get_user_model().objects.create_superuser("sync_lock_hr", "hr3@example.test", "pass")
    monkeypatch.setattr(personnel_source_preflight, "_valid_id", lambda v: True)
    monkeypatch.setattr(
        personnel_source,
        "read_all_personnel_records",
        lambda transport=None: {
            "total_records": 1,
            "mapped_fields": len(fields),
            "is_auto_number": False,
            "exact_ambiguous": set(),
            "numeric_ambiguous": set(),
            "numeric_records": {},
            "exact_records": {
                "MCE2001": {
                    "source_record_id": "r-2001",
                    "fields": {"员工编号": "MCE2001", "用工类型": "全职"},
                }
            },
        },
    )
    calls = []
    original = organization_services.lock_structure_mutation

    def spy():
        calls.append("lock")
        return original()

    monkeypatch.setattr(organization_services, "lock_structure_mutation", spy)

    assert personnel_source.sync_all_personnel_sources(admin)["state"] == "completed"
    assert calls == ["lock"]
