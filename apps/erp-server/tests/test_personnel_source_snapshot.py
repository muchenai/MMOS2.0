from datetime import timedelta

import pytest
from django.utils import timezone

from granular_helpers import grant_operation
from modules.integration.models import FeishuPersonnelSourceSnapshot
from modules.integration.use_cases import personnel_source
from test_hr_display import roster as display_roster  # noqa: F401 -- shared HR fixture
from test_sync_queries import sync_roster  # noqa: F401 -- dependency of shared HR fixture

pytestmark = pytest.mark.django_db


def test_failed_personnel_refresh_preserves_last_successful_snapshot(
    request, settings, monkeypatch
):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "self")
    settings.FEISHU_PERSONNEL_SOURCE = {"fields": {"员工编号": "employee"}}
    successful_at = timezone.now() - timedelta(minutes=1)
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-success",
            "fields": {"员工编号": employee_no, "薪资": "不得外泄"},
            "mapped_fields": 1,
        },
    )

    first = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    row = FeishuPersonnelSourceSnapshot.objects.get(person=r.person)
    row.last_success_at = successful_at
    row.save(update_fields=["last_success_at"])

    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: (_ for _ in ()).throw(
            ValueError("personnel_source_unavailable")
        ),
    )
    failed = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    row.refresh_from_db()

    assert first["state"] == "AVAILABLE"
    assert failed["state"] == "STALE"
    assert failed["failure_reason"] == "personnel_source_unavailable"
    assert row.snapshot == {"员工编号": r.person.employee_no, "薪资": "不得外泄"}
    assert row.source_record_id == "rec-success"
    assert row.last_success_at == successful_at


def test_payroll_source_fields_are_redacted_without_payroll_permission(
    request, settings, monkeypatch
):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "self")
    settings.FEISHU_PERSONNEL_SOURCE = {
        "fields": {
            "员工编号": "employee",
            "薪资": "salary",
            "社保购买停止日期": "social-security-end",
            "雇主责任险": "employer-liability-insurance",
        }
    }
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-sensitive",
            "fields": {
                "员工编号": employee_no,
                "薪资": "不得外泄",
                "社保购买停止日期": "2026-12-31",
                "雇主责任险": "已购买",
            },
            "mapped_fields": 4,
        },
    )

    result = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    fields = {field["name"]: field for field in result["fields"]}

    assert fields["员工编号"] == {
        "name": "员工编号",
        "field_id": "employee",
        "value": r.person.employee_no,
        "redacted": False,
    }
    for name in ("薪资", "社保购买停止日期", "雇主责任险"):
        assert fields[name]["value"] is None
        assert fields[name]["redacted"] is True

    grant_operation(r.person, "payroll.view_current_position_costs", "all")
    visible = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    insurance = next(field for field in visible["fields"] if field["name"] == "雇主责任险")
    assert insurance["value"] == "已购买"
    assert insurance["redacted"] is False
