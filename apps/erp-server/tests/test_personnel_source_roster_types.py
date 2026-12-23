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
        {"员工类型": "未知类型", "人员 阶段": "实习"},
        {"员工 类型": "全职", "人员阶段": "实习"},
        {"员工类型": "", "员工 类型": "往届实习生"},
        {"员工类型": {"text": "在校实习生"}},
        {"人员 阶段": "实习"},
        {"人员阶段": "已转正"},
        {},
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
    """E1：快照写完后，人员字段回填在组织结构锁下单独进行，不与 HR 任职变更交错，
    也不在改写快照期间占锁。"""
    from django.contrib.auth import get_user_model

    from modules.audit import services as audit_services
    from modules.audit.models import BusinessOperation
    from modules.hr.models import Person
    from modules.organization import services as organization_services

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    fields = {"员工编号": "emp", "用工类型": "emp_type"}
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": fields}
    person = Person.objects.create(
        name="锁核对", employee_no="MCE2001", employment_type="", employment_status="EMPLOYED"
    )
    admin = get_user_model().objects.create_superuser("sync_lock_hr", "hr3@example.test", "pass")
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
    original_lock = organization_services.lock_structure_mutation
    original_reserve = personnel_source._reserve_master_attachments
    original_backfill = personnel_source._sync_person_fields_from_snapshots
    original_audit = audit_services.record_business_operation

    def lock():
        calls.append("lock")
        return original_lock()

    def reserve(row):
        calls.append("snapshot")
        return original_reserve(row)

    def backfill(person_snapshots, *, now):
        calls.append(("backfill", [p.pk for p, _ in person_snapshots]))
        return original_backfill(person_snapshots, now=now)

    def record_audit(**kwargs):
        calls.append("audit")
        return original_audit(**kwargs)

    monkeypatch.setattr(organization_services, "lock_structure_mutation", lock)
    monkeypatch.setattr(personnel_source, "_reserve_master_attachments", reserve)
    monkeypatch.setattr(personnel_source, "_sync_person_fields_from_snapshots", backfill)
    monkeypatch.setattr(audit_services, "record_business_operation", record_audit)

    assert personnel_source.sync_all_personnel_sources(admin)["state"] == "completed"

    # 先写快照（不取结构锁），再取锁，再回填本次写入的人员，最后记审计。
    assert calls == ["snapshot", "lock", ("backfill", [person.pk]), "audit"]
    person.refresh_from_db()
    assert person.employment_type == "FULL_TIME"
    assert BusinessOperation.objects.filter(action="feishu_personnel_source.batch_synced").exists()


def test_bulk_backfill_skips_person_refreshed_before_lock(settings, monkeypatch):
    """E1：若在快照落库后、回填取到结构锁前已有较新的单人刷新写过快照，不拿旧事实覆盖。"""
    from datetime import timedelta

    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.organization import services as organization_services

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    fields = {"员工编号": "emp", "用工类型": "emp_type"}
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": fields}
    person = Person.objects.create(
        name="并发单人刷新",
        employee_no="MCE2002",
        employment_type="",
        employment_status="EMPLOYED",
    )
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
                "MCE2002": {
                    "source_record_id": "r-2002",
                    "fields": {"员工编号": "MCE2002", "用工类型": "全职"},
                }
            },
        },
    )
    backfilled_ids = []
    original_lock = organization_services.lock_structure_mutation
    original_backfill = personnel_source._sync_person_fields_from_snapshots

    def lock_after_concurrent_refresh():
        FeishuPersonnelSourceSnapshot.objects.filter(person=person).update(
            last_success_at=timezone.now() + timedelta(seconds=1)
        )
        return original_lock()

    def backfill(person_snapshots, *, now):
        backfilled_ids.append([p.pk for p, _ in person_snapshots])
        return original_backfill(person_snapshots, now=now)

    monkeypatch.setattr(
        organization_services, "lock_structure_mutation", lock_after_concurrent_refresh
    )
    monkeypatch.setattr(personnel_source, "_sync_person_fields_from_snapshots", backfill)

    assert personnel_source.sync_all_personnel_sources()["state"] == "completed"
    assert backfilled_ids == [[]]
    person.refresh_from_db()
    assert person.employment_type == ""


def test_bulk_backfill_skips_rebound_employee_no_and_failed_single_refresh(settings, monkeypatch):
    """E1：Tx 1 与 Tx 2 之间发生工号换绑或更新的失败单人刷新时，回填必须跳过该人员。"""
    from datetime import timedelta

    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.organization import services as organization_services

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    fields = {"员工编号": "emp", "用工类型": "emp_type"}
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": fields}
    rebound = Person.objects.create(
        name="工号换绑",
        employee_no="MCE2003",
        employment_type="",
        employment_status="EMPLOYED",
    )
    failed_refresh = Person.objects.create(
        name="失败刷新",
        employee_no="MCE2004",
        employment_type="",
        employment_status="EMPLOYED",
    )
    monkeypatch.setattr(
        personnel_source,
        "read_all_personnel_records",
        lambda transport=None: {
            "total_records": 2,
            "mapped_fields": len(fields),
            "is_auto_number": False,
            "exact_ambiguous": set(),
            "numeric_ambiguous": set(),
            "numeric_records": {},
            "exact_records": {
                "MCE2003": {
                    "source_record_id": "r-2003",
                    "fields": {"员工编号": "MCE2003", "用工类型": "全职"},
                },
                "MCE2004": {
                    "source_record_id": "r-2004",
                    "fields": {"员工编号": "MCE2004", "用工类型": "全职"},
                },
            },
        },
    )
    backfilled_ids = []
    original_lock = organization_services.lock_structure_mutation
    original_backfill = personnel_source._sync_person_fields_from_snapshots

    def lock_after_concurrent_changes():
        Person.objects.filter(pk=rebound.pk).update(employee_no="MCE2003-NEW")
        FeishuPersonnelSourceSnapshot.objects.filter(person=failed_refresh).update(
            state=FeishuPersonnelSourceSnapshot.State.FAILED,
            failure_reason="personnel_record_ambiguous",
            last_attempt_at=timezone.now() + timedelta(seconds=1),
        )
        return original_lock()

    def backfill(person_snapshots, *, now):
        backfilled_ids.append([p.pk for p, _ in person_snapshots])
        return original_backfill(person_snapshots, now=now)

    monkeypatch.setattr(
        organization_services, "lock_structure_mutation", lock_after_concurrent_changes
    )
    monkeypatch.setattr(personnel_source, "_sync_person_fields_from_snapshots", backfill)

    assert personnel_source.sync_all_personnel_sources()["state"] == "completed"
    assert backfilled_ids == [[]]
    rebound.refresh_from_db()
    failed_refresh.refresh_from_db()
    assert rebound.employment_type == ""
    assert failed_refresh.employment_type == ""
