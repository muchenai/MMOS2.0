from datetime import timedelta
from hashlib import sha256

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


def test_personnel_source_requires_separate_identity_and_attachment_permissions(
    request, settings, monkeypatch
):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "self")
    grant_operation(r.person, "hr.view_person_material_attachments", "all")
    values = {
        "工作号": [{"name": "公司账号"}],
        "简历汇总": [{"name": "简历.pdf", "file_token": "resume-test-token"}],
        "身份证正反面pdf文件": [{"name": "证件.pdf", "file_token": "identity-test-token"}],
    }
    settings.FEISHU_PERSONNEL_SOURCE = {
        "fields": {
            "工作号": "fixture-user",
            "简历汇总": "fixture-resume",
            "身份证正反面pdf文件": "fixture-id",
        }
    }
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-attachment",
            "fields": values,
            "mapped_fields": len(values),
        },
    )
    result = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    visible = {field["name"]: field["value"] for field in result["fields"]}
    key = sha256(b"resume-test-token").hexdigest()
    link = f"/api/v1/hr/people/{r.person.pk}/feishu-source/attachments/fixture-resume/{key}"
    assert visible == {
        "工作号": None,
        "身份证正反面pdf文件": None,
        "简历汇总": [
            {
                "name": "简历.pdf",
                "download_url": link,
            }
        ],
    }
    denied_url = (
        f"/api/v1/hr/people/{r.person.pk}/feishu-source/attachments/fixture-id/"
        + sha256(b"identity-test-token").hexdigest()
    )
    assert r.client.get(denied_url).status_code == 403
    from unittest.mock import Mock

    reader = Mock()
    reader.download_attachment.return_value = b"test-resume"
    monkeypatch.setattr(personnel_source, "_source", lambda _: object())
    monkeypatch.setattr(personnel_source, "BitableViewReader", lambda *args, **kwargs: reader)
    response = r.client.get(link)
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert b"".join(response.streaming_content) == b"test-resume"
    reader.download_attachment.assert_called_once_with(
        "resume-test-token", "fixture-resume", "rec-attachment", max_bytes=10 * 1024 * 1024
    )
    grant_operation(r.person, "hr.view_person_sensitive_profile", "all")
    result = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    visible = {field["name"]: field["value"] for field in result["fields"]}
    assert visible["工作号"] == values["工作号"]
    assert visible["身份证正反面pdf文件"][0]["name"] == "证件.pdf"
    assert "identity-test-token" not in repr(result)


def test_scoped_material_permission_includes_contact_fields_but_not_id_number(
    request, settings, monkeypatch
):
    r = request.getfixturevalue("display_roster")
    for permission in ("hr.view_people", "hr.view_person_material_attachments"):
        grant_operation(r.person, permission, "departments").departments.add(r.person.organization)
    values = {
        "联系地址": "测试联系地址",
        "紧急联系人": "紧急联系人样本",
        "紧急联系人关系": "亲属",
        "紧急联系人电话号码": "100200300",
        "身份证号": [{"text": "500225199211053311", "type": "text"}],
        "银行卡号 (工商银行)": "6222000000002749",
    }
    settings.FEISHU_PERSONNEL_SOURCE = {"fields": {name: name for name in values}}
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-contact-profile",
            "fields": values,
            "mapped_fields": len(values),
        },
    )

    result = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    fields = {field["name"]: field for field in result["fields"]}

    for name in ("联系地址", "紧急联系人", "紧急联系人关系", "紧急联系人电话号码"):
        assert fields[name]["value"] == values[name]
        assert fields[name]["redacted"] is False
    assert fields["身份证号"]["value"] is None
    assert fields["身份证号"]["redacted"] is True
    assert fields["银行卡号 (工商银行)"]["value"] is None
    assert fields["银行卡号 (工商银行)"]["redacted"] is True

    grant_operation(r.person, "hr.view_person_sensitive_profile", "all")
    grant_operation(r.person, "annotation.view_bank_accounts", "all")
    visible = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    fields = {field["name"]: field for field in visible["fields"]}
    assert fields["身份证号"]["value"] == "**************3311"
    assert fields["银行卡号 (工商银行)"]["value"] == "************2749"
    assert "500225199211053311" not in repr(visible)
    assert "6222000000002749" not in repr(visible)


def test_archived_personnel_versions_survive_source_replacement(
    request, settings, monkeypatch, tmp_path
):
    from django.core.management import call_command

    from modules.integration.models import PersonnelAttachmentArchive
    from modules.integration.use_cases import personnel_attachment_archive as archive

    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "self")
    grant_operation(r.person, "hr.view_person_material_attachments", "all")
    settings.MEDIA_ROOT = tmp_path
    settings.FEISHU_PERSONNEL_SOURCE = {
        "tenant_key": "tenant-test",
        "base_id": "app-test",
        "table_id": "tbl-test",
        "view_id": "view-test",
        "fields": {"简历汇总": "resume"},
    }
    attachment = {"name": "相同文件名.pdf", "file_token": "old-file"}
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "record",
            "fields": {"简历汇总": [attachment]},
            "mapped_fields": 1,
        },
    )
    monkeypatch.setattr(archive, "_source_bytes", lambda row: row.file_token.encode())
    first = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    old = PersonnelAttachmentArchive.objects.get(person=r.person)
    assert first["fields"][0]["value"][0]["state"] == "PENDING"

    save = archive.save_owned_upload

    def unknown_upload_result(*args):
        save(*args)
        raise ConnectionError("response lost after writing the private original")

    monkeypatch.setattr(archive, "save_owned_upload", unknown_upload_result)
    assert not archive.archive_personnel_attachment(old.pk)
    old.refresh_from_db()
    assert old.storage_path and old.state == "PENDING"
    PersonnelAttachmentArchive.objects.filter(pk=old.pk).update(
        next_attempt_at=timezone.now() - timedelta(seconds=1)
    )

    def source_removed(_):
        raise AssertionError("the archive must resume from the owned copy")

    monkeypatch.setattr(archive, "_source_bytes", source_removed)
    assert archive.archive_personnel_attachment(old.pk)
    assert not archive.archive_personnel_attachment(old.pk)
    old.refresh_from_db()
    assert old.state == "ARCHIVED" and not old.file_token

    attachment["file_token"] = "replacement-file"
    latest = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    assert [file["state"] for file in latest["fields"][0]["value"]] == ["PENDING", "ARCHIVED"]
    assert (
        latest["fields"][0]["value"][1]["download_url"]
        == archive.attachment_view(old)["download_url"]
    )
    assert (
        r.client.get(
            archive.attachment_view(old)["download_url"].replace(
                f"/people/{r.person.pk}/", f"/people/{r.outsider.pk}/"
            )
        ).status_code
        == 404
    )

    call_command("backfill_personnel_attachments", apply=True)
    assert PersonnelAttachmentArchive.objects.filter(person=r.person).count() == 2
    response = r.client.get(archive.attachment_view(old)["download_url"])
    assert response.status_code == 200 and response["Cache-Control"] == "private, no-store"
    assert b"".join(response.streaming_content) == b"old-file"


def test_archive_failure_keeps_safe_terminal_state(request, settings, monkeypatch):
    from django.core.management import call_command

    from modules.integration.models import PersonnelAttachmentArchive
    from modules.integration.use_cases import personnel_attachment_archive as archive

    r = request.getfixturevalue("display_roster")
    settings.FEISHU_PERSONNEL_SOURCE = {
        "tenant_key": "tenant-test",
        "fields": {"简历汇总": "resume"},
    }
    FeishuPersonnelSourceSnapshot.objects.create(
        person=r.person,
        employee_no_snapshot=r.person.employee_no,
        source_record_id="old-rec",
        snapshot={"简历汇总": [{"file_token": "test-token"}]},
        mapping_digest=personnel_source._mapping_digest(),
        state="AVAILABLE",
        last_success_at=timezone.now(),
    )
    call_command("backfill_personnel_attachments")
    assert not PersonnelAttachmentArchive.objects.exists()
    call_command("backfill_personnel_attachments", apply=True)
    row = PersonnelAttachmentArchive.objects.get(person=r.person)

    def unavailable(_):
        raise ConnectionError("sensitive-url")

    monkeypatch.setattr(archive, "_source_bytes", unavailable)
    for attempt in range(archive.MAX_ATTEMPTS):
        PersonnelAttachmentArchive.objects.filter(pk=row.pk).update(
            next_attempt_at=timezone.now() - timedelta(seconds=1)
        )
        assert not archive.archive_personnel_attachment(row.pk)
        row.refresh_from_db()
        assert row.attempt_count == attempt + 1
    assert row.state == "FAILED"
    assert row.next_attempt_at is None
    assert row.error_code == "attachment_archive_unavailable"
