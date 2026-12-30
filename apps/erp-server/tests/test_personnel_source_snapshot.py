import hmac
from datetime import timedelta
from hashlib import sha256
from unittest.mock import Mock

import pytest
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from django.utils.crypto import salted_hmac

from granular_helpers import grant_operation
from modules.integration.feishu.approval_field_mapping import MAPPINGS
from modules.integration.models import FeishuPersonnelSourceSnapshot, PersonnelAttachmentArchive
from modules.integration.use_cases import personnel_source
from test_hr_display import event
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


def test_payroll_source_fields_require_person_scoped_salary_read(request, settings, monkeypatch):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "self")
    cost = grant_operation(r.person, "payroll.view_current_position_costs", "all")
    grant_operation(r.person, "hr.record_renewal_salary", "all")
    salary = grant_operation(r.person, "hr.view_person_salary", "people")
    salary.people.add(r.outsider)
    settings.FEISHU_PERSONNEL_SOURCE = {
        "fields": {
            "员工编号": "employee",
            "薪资": "salary",
            "晨星计划结算岗位成本": "position-cost-reference",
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
                "晨星计划结算岗位成本": "合成成本参考",
                "社保购买停止日期": "2026-12-31",
                "雇主责任险": "已购买",
            },
            "mapped_fields": 5,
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

    assert fields["晨星计划结算岗位成本"]["value"] == "合成成本参考"
    cost.delete()
    salary.people.add(r.person)
    visible = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    visible_fields = {field["name"]: field for field in visible["fields"]}
    assert visible_fields["晨星计划结算岗位成本"]["redacted"]
    assert visible_fields["晨星计划结算岗位成本"]["value"] is None
    for name, expected in {
        "薪资": "不得外泄",
        "社保购买停止日期": "2026-12-31",
        "雇主责任险": "已购买",
    }.items():
        assert visible_fields[name]["value"] == expected
        assert visible_fields[name]["redacted"] is False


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
    grant_operation(r.person, "annotation.view_bank_accounts", "all")
    values = {
        "联系地址": "测试联系地址",
        "紧急联系人": "紧急联系人样本",
        "紧急联系人关系": "亲属",
        "紧急联系人电话号码": "100200300",
        "身份证号": [{"text": "500225199211053311", "type": "text"}],
        "银行卡号 (工商银行)": "6222000000002749",
        "工商银行卡号": {"value": [{"text": "6222000000002749"}]},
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
    for name in ("银行卡号 (工商银行)", "工商银行卡号"):
        assert fields[name]["value"] is None
        assert fields[name]["redacted"] is True

    grant_operation(r.person, "hr.view_person_sensitive_profile", "all")
    grant_operation(r.person, "hr.view_person_bank_summary", "self")
    visible = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    fields = {field["name"]: field for field in visible["fields"]}
    assert fields["身份证号"]["value"] == "**************3311"
    for name in ("银行卡号 (工商银行)", "工商银行卡号"):
        assert fields[name]["value"] == "************2749"
    assert "500225199211053311" not in repr(visible)
    assert "6222000000002749" not in repr(visible)


BANK_NUMBER = "中国银行卡号"
BANK_FILE = "中国银行卡正反面pdf文件"
CARD = "6200000000001234"
OTHER_CARD = "6300000000001234"
FILE_TOKEN = "bank-file-fixture"


def _bank_snapshot(settings, person):
    values = {
        BANK_NUMBER: {"value": [{"text": CARD}]},
        "招商银行卡号": OTHER_CARD,
        "其他银行卡号": "****1234",
        "中国银行开户行信息": [{"text": "测试支行 6200-0000 0000-1234", "extra": CARD}],
        BANK_FILE: [{"name": "银行卡扫描件.pdf", "file_token": FILE_TOKEN}],
        "薪资": "125.50",
    }
    settings.FEISHU_PERSONNEL_SOURCE = {
        "tenant_key": "test-tenant",
        "fields": {name: f"field-{index}" for index, name in enumerate(values)},
    }
    return FeishuPersonnelSourceSnapshot.objects.create(
        person=person,
        employee_no_snapshot=person.employee_no,
        source_record_id=f"record-{person.pk}",
        mapping_digest=personnel_source._mapping_digest(),
        snapshot=values,
        state="AVAILABLE",
        mapped_field_count=len(values),
        last_success_at=timezone.now(),
    )


def test_bank_source_only_returns_scoped_masked_values_and_exact_match_keys(request, settings):
    r = request.getfixturevalue("display_roster")
    assert not r.actor.is_superuser
    grant_operation(r.person, "hr.view_people", "all")
    grant_operation(r.person, "annotation.view_bank_accounts", "all")
    grant_operation(r.person, "hr.view_person_material_attachments", "all")
    grant_operation(r.person, "hr.view_person_bank_summary", "self")
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = "account-matching-fixture-" * 2
    snapshot = _bank_snapshot(settings, r.person)
    _bank_snapshot(settings, r.outsider)
    historical = PersonnelAttachmentArchive.objects.create(
        person=r.person,
        employee_no=r.person.employee_no,
        tenant_key=r.tenant.tenant_key,
        source_record_id="older-record",
        source_digest=snapshot.mapping_digest,
        field_id="old-bank-file",
        field_name=BANK_FILE,
        version_key=sha256(b"older-version").hexdigest(),
        fingerprint=sha256(b"older-file").hexdigest(),
        name="历史银行卡.pdf",
        observed_at=timezone.now(),
    )

    with pytest.raises(PermissionDenied):
        personnel_source.personnel_bank_source(r.actor, r.outsider.pk)
    source = personnel_source.personnel_bank_source(r.actor, r.person.pk)
    assert source["fields"] == {
        BANK_NUMBER: "************1234",
        "招商银行卡号": "************1234",
        "其他银行卡号": "****1234",
        "中国银行开户行信息": "测试支行 ************1234",
    }
    lookup = settings.HR_BANK_ACCOUNT_LOOKUP_KEY.encode()
    assert source["account_match_keys"] == {
        name: hmac.digest(lookup, card.encode(), "sha256").hex()
        for name, card in [(BANK_NUMBER, CARD), ("招商银行卡号", OTHER_CARD)]
    }
    assert source["unlinked_attachments"] == []
    assert all(value not in repr(source) for value in (CARD, OTHER_CARD, FILE_TOKEN, "125.50"))
    projection = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    assert "account_match_keys" not in projection
    assert all(key not in repr(projection) for key in source["account_match_keys"].values())
    assert all(value not in repr(projection) for value in (CARD, OTHER_CARD, historical.name))
    grant_operation(r.person, "hr.view_person_bank_details", "self")
    with_files = personnel_source.personnel_bank_source(r.actor, r.person.pk)
    assert with_files["fields"][BANK_FILE][0]["name"] == "银行卡扫描件.pdf"
    assert [file["name"] for file in with_files["unlinked_attachments"]] == [historical.name]
    assert with_files["fields"][BANK_NUMBER] == source["fields"][BANK_NUMBER]
    assert CARD not in repr(with_files)
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = ""
    fallback = personnel_source.personnel_bank_source(r.actor, r.person.pk)
    assert fallback["account_match_keys"] == {
        name: salted_hmac("personnel-attachment-account", card, algorithm="sha256").hexdigest()
        for name, card in [(BANK_NUMBER, CARD), ("招商银行卡号", OTHER_CARD)]
    }
    assert CARD not in repr(fallback)

    grant_operation(r.person, "hr.view_people", "people", effect="deny").people.add(r.person)
    with pytest.raises(PermissionDenied):
        personnel_source.personnel_bank_source(r.actor, r.person.pk)


@pytest.mark.parametrize("origin", ["live", "pending_master", "master_archive", "approval_archive"])
def test_bank_file_list_and_download_require_both_scopes_through_delivery(
    request, settings, monkeypatch, origin
):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "all")
    grant_operation(r.person, "annotation.view_bank_accounts", "all")
    summary = grant_operation(r.person, "hr.view_person_bank_summary", "self")
    expires = timezone.now() + timedelta(minutes=5)
    details = grant_operation(
        r.person, "hr.view_person_bank_details", "people", valid_until=expires
    )
    details.people.add(r.outsider)
    materials = grant_operation(r.person, "hr.view_person_material_attachments", "departments")
    materials.departments.add(r.person.organization_id)
    snapshot = _bank_snapshot(settings, r.person)
    field_id = settings.FEISHU_PERSONNEL_SOURCE["fields"][BANK_FILE]
    key = sha256(FILE_TOKEN.encode()).hexdigest()
    if origin != "live":
        is_approval = origin == "approval_archive"
        archive = PersonnelAttachmentArchive.objects.create(
            person=r.person,
            employee_no=r.person.employee_no,
            tenant_key=r.tenant.tenant_key,
            approval_event=event(
                r,
                instance=snapshot.source_record_id,
                approval_code=MAPPINGS["PERSONAL_INFO_CHANGE"].approval_code,
            )
            if is_approval
            else None,
            field_name="approval:bank_card_pdf" if is_approval else BANK_FILE,
            field_id=field_id,
            source_record_id=snapshot.source_record_id,
            source_digest=snapshot.mapping_digest,
            fingerprint=key,
            version_key=sha256(origin.encode()).hexdigest(),
            name="银行卡扫描件.pdf",
            observed_at=timezone.now(),
            state="PENDING" if origin == "pending_master" else "ARCHIVED",
        )
        key = archive.version_key
    if origin in {"live", "pending_master"}:
        reader = Mock()
        read_file = reader.download_attachment
        monkeypatch.setattr(personnel_source, "BitableViewReader", lambda *a, **kw: reader)
        monkeypatch.setattr(personnel_source, "_source", lambda _: object())
    else:
        read_file = Mock()
        monkeypatch.setattr(personnel_source, "read_archived_bytes", read_file)
    url = f"/api/v1/hr/people/{r.person.pk}/feishu-source/attachments/{field_id}/{key}"
    read_file.return_value = f"sample bank card {CARD}".encode()

    def links():
        if origin == "approval_archive":
            files = personnel_source.personnel_approval_attachments(r.actor, r.person.pk)
            return [file for _, _, file in files]
        snapshot = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
        return next(field["value"] for field in snapshot["fields"] if field["name"] == BANK_FILE)

    assert not links()
    assert r.client.get(url).status_code == 403
    details.people.add(r.person)
    materials.departments.set([r.other])
    assert not links()
    assert r.client.get(url).status_code == 403
    read_file.assert_not_called()

    materials.departments.add(r.person.organization_id)
    summary.delete()
    assert [file["download_url"] for file in links()] == [url]
    projection = personnel_source.personnel_source_snapshot(r.actor, r.person.pk)
    assert next(field for field in projection["fields"] if field["name"] == BANK_NUMBER)["redacted"]
    response = r.client.get(url)
    assert response.status_code == 200
    assert response["Cache-Control"] == "private, no-store"
    assert b"".join(response.streaming_content) == read_file.return_value

    # Let the grant expire without any write on the GET's database connection.
    with monkeypatch.context() as clock:

        def expire_grant(*args, **kwargs):
            clock.setattr(timezone, "now", lambda: expires + timedelta(seconds=1))
            return read_file.return_value

        read_file.side_effect = expire_grant
        denied = r.client.get(url)
        assert read_file.call_count == 2
        assert denied.status_code == 403
        assert read_file.return_value not in denied.content

    def reassign_source(*args, **kwargs):
        if origin == "live":
            FeishuPersonnelSourceSnapshot.objects.filter(pk=snapshot.pk).update(
                person=r.outsider, employee_no_snapshot=r.outsider.employee_no
            )
        else:
            PersonnelAttachmentArchive.objects.filter(pk=archive.pk).update(
                person=r.outsider, employee_no=r.outsider.employee_no
            )
        return read_file.return_value

    read_file.side_effect = reassign_source
    moved = r.client.get(url)
    assert read_file.call_count == 3
    assert moved.status_code == (404 if origin == "live" else 403)
    assert read_file.return_value not in moved.content


def test_refresh_redacts_revoked_fields_and_still_reserves_verified_raw_input(
    request, settings, monkeypatch
):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "all")
    grant_operation(r.person, "hr.view_person_material_attachments", "all")
    grants = [
        grant_operation(r.person, code, "all")
        for code in (
            "hr.view_person_salary",
            "hr.view_person_bank_summary",
            "hr.view_person_bank_details",
        )
    ]
    before = _bank_snapshot(settings, r.person)

    def read_and_revoke(employee_no, *, transport):
        assert employee_no == r.person.employee_no
        for grant in grants:
            grant.delete()
        return {
            "source_record_id": before.source_record_id,
            "fields": before.snapshot,
            "mapped_fields": len(before.snapshot),
        }

    monkeypatch.setattr(personnel_source, "read_personnel_record", read_and_revoke)
    result = personnel_source.refresh_personnel_source(r.actor, r.person.pk)
    assert result["state"] == "AVAILABLE"
    assert all(field["redacted"] and field["value"] is None for field in result["fields"])
    assert personnel_source.personnel_contract_source(r.person.pk)["fields"] == before.snapshot
    archive = PersonnelAttachmentArchive.objects.get(person=r.person)
    assert archive.field_name == BANK_FILE
    assert archive.file_token == FILE_TOKEN
    assert archive.state == "PENDING"


def test_refresh_refuses_person_transfer_during_read(request, settings, monkeypatch):
    r = request.getfixturevalue("display_roster")
    grant_operation(r.person, "hr.view_people", "all")
    grant_operation(r.person, "hr.view_person_salary", "all")
    before = _bank_snapshot(settings, r.outsider)

    def read_and_transfer(employee_no, *, transport):
        assert employee_no == r.outsider.employee_no
        r.outsider.organization = r.person.organization
        r.outsider.save(update_fields=["organization"])
        return {"source_record_id": "replacement", "fields": {"薪资": "175.50"}, "mapped_fields": 1}

    monkeypatch.setattr(personnel_source, "read_personnel_record", read_and_transfer)
    response = r.client.post(f"/api/v1/hr/people/{r.outsider.pk}/feishu-source/refresh")
    assert response.status_code == 409
    assert b"175.50" not in response.content
    before.refresh_from_db()
    assert before.source_record_id == f"record-{r.outsider.pk}"
    assert not PersonnelAttachmentArchive.objects.filter(person=r.outsider).exists()


def test_legacy_personnel_sources_keep_existing_denial(request, settings, monkeypatch):
    from django.contrib.auth.models import Permission

    from modules.iam.models import BusinessPermissionCutover

    r = request.getfixturevalue("display_roster")
    snapshot = _bank_snapshot(settings, r.person)
    for code in (
        "hr.view_people",
        "hr.view_person_salary",
        "hr.view_person_bank_summary",
        "hr.view_person_bank_details",
        "hr.view_person_material_attachments",
        "annotation.view_bank_accounts",
        "payroll.view_current_position_costs",
    ):
        grant_operation(r.person, code)
    r.actor.user_permissions.add(
        Permission.objects.get(content_type__app_label="hr", codename="manage_people")
    )
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    read = Mock(side_effect=AssertionError("unexpected remote read"))
    monkeypatch.setattr(personnel_source, "read_personnel_record", read)
    for operation in (
        personnel_source.personnel_source_snapshot,
        personnel_source.refresh_personnel_source,
        personnel_source.personnel_bank_source,
        personnel_source.personnel_approval_attachments,
    ):
        with pytest.raises(PermissionDenied):
            operation(r.actor, r.person.pk)
    with pytest.raises(PermissionDenied):
        personnel_source.personnel_source_attachment(
            r.actor,
            r.person.pk,
            settings.FEISHU_PERSONNEL_SOURCE["fields"][BANK_FILE],
            sha256(FILE_TOKEN.encode()).hexdigest(),
        )
    read.assert_not_called()
    assert personnel_source.personnel_contract_source(r.person.pk)["fields"] == snapshot.snapshot


def test_archived_personnel_versions_survive_source_replacement(
    request, settings, monkeypatch, tmp_path
):
    from django.core.management import call_command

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


def test_personnel_source_sync_backfills_dates_stage_and_preserves_mmos_confirmations(
    settings, monkeypatch
):
    from datetime import date

    from django.contrib.auth import get_user_model

    from modules.hr.models import Person, ProbationConversion
    from modules.integration.services import personnel_snapshot_resignation_dates
    from modules.integration.use_cases import personnel_source_preflight

    settings.FEISHU_HR_APP_ID = "sample-hr"
    settings.FEISHU_HR_APP_SECRET = "sample-secret"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["tenant"]
    fields = {
        "员工编号": "emp",
        "入职日期": "hire",
        "试用期开始日期": "prob_start",
        "人员阶段": "stage",
        "用工类型": "emp_type",
        "最后工作日": "leave",
    }
    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": fields}

    p_prob = Person.objects.create(
        name="老员工甲",
        employee_no="MCE1001",
        employment_type="",
        employment_status="EMPLOYED",
    )
    p_left = Person.objects.create(
        name="离职老员工",
        employee_no="MCE1002",
        employment_status="LEFT",
    )
    p_mmos = Person.objects.create(
        name="转正审批员工",
        employee_no="MCE1003",
        hire_date=date(2025, 1, 10),
        employment_type="FULL_TIME",
        probation_status="REGULAR",
        employment_status="EMPLOYED",
    )
    ProbationConversion.objects.create(
        person=p_mmos, status="APPLIED", conversion_date=date(2025, 4, 10)
    )
    admin = get_user_model().objects.create_superuser("sync_dates_hr", "hr@example.test", "pass")

    monkeypatch.setattr(
        personnel_source_preflight,
        "_valid_id",
        lambda v: True,
    )
    monkeypatch.setattr(
        personnel_source,
        "read_all_personnel_records",
        lambda transport=None: {
            "total_records": 3,
            "mapped_fields": len(fields),
            "is_auto_number": False,
            "exact_ambiguous": set(),
            "numeric_ambiguous": set(),
            "numeric_records": {},
            "exact_records": {
                "MCE1001": {
                    "source_record_id": "r-1001",
                    "fields": {
                        "员工编号": "MCE1001",
                        "试用期开始日期": "2026-03-01",
                        "人员阶段": "试用期",
                        "用工类型": "全职",
                    },
                },
                "MCE1002": {
                    "source_record_id": "r-1002",
                    "fields": {
                        "员工编号": "MCE1002",
                        "入职日期": "2024-06-01",
                        "最后工作日": "2026-10-15",
                        "人员阶段": "已转正",
                    },
                },
                "MCE1003": {
                    "source_record_id": "r-1003",
                    "fields": {
                        "员工编号": "MCE1003",
                        "入职日期": "2024-01-01",
                        "人员阶段": "试用期",
                    },
                },
            },
        },
    )

    personnel_source.sync_all_personnel_sources(admin)
    p_prob.refresh_from_db()
    p_left.refresh_from_db()
    p_mmos.refresh_from_db()

    assert p_prob.hire_date == date(2026, 3, 1)
    assert p_prob.probation_start_date == date(2026, 3, 1)
    assert p_prob.employment_type == "FULL_TIME"
    assert p_prob.probation_status == "PROBATION"
    assert p_left.hire_date == date(2024, 6, 1)
    assert p_left.probation_status == "REGULAR"
    # MMOS confirmed hire_date & applied probation conversion must not be overwritten.
    assert p_mmos.hire_date == date(2025, 1, 10)
    assert p_mmos.probation_status == "REGULAR"
    assert personnel_snapshot_resignation_dates([p_left.pk]) == {p_left.pk: date(2026, 10, 15)}


def test_scheduled_personnel_sync_failure_reports_reason_and_columns(settings, monkeypatch, caplog):
    """O1：定时同步失败要留下原因和对不上的列；手工同步的报错同样带出列名。"""
    from django.contrib.auth import get_user_model
    from ninja.errors import HttpError

    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": {"员工编号": "emp"}}
    problems = ["锚点列找不到：feishu_user", "列改名：人员出勤状态同步 → （辅助）人员出勤状态同步"]

    def fail(transport=None):
        raise PersonnelFieldsNotVerified(problems)

    monkeypatch.setattr(personnel_source, "read_all_personnel_records", fail)
    with caplog.at_level("WARNING", logger=personnel_source.__name__):
        result = personnel_source.sync_all_personnel_sources()

    assert (result["state"], result["reason"], result["field_problems"]) == (
        "failed",
        "personnel_fields_not_verified",
        problems,
    )
    assert "personnel_source_sync_failed reason=personnel_fields_not_verified" in caplog.text
    assert "列改名：人员出勤状态同步" in caplog.text

    admin = get_user_model().objects.create_superuser("sync_fail_hr", "hr@example.test", "pass")
    caplog.clear()
    with (
        caplog.at_level("WARNING", logger=personnel_source.__name__),
        pytest.raises(HttpError) as caught,
    ):
        personnel_source.sync_all_personnel_sources(admin)
    assert caught.value.status_code == 503
    message = str(caught.value.message)
    assert "共 2 处" in message and "锚点列找不到：feishu_user" in message
    # 手工同步同样留日志，日志里是完整列表。
    assert "manual=True" in caplog.text

    # 后台任务只保存 256 字：问题很多时报错截短并注明总数，完整列表看日志。
    many = [f"列找不到：第{index}列人员资料字段" for index in range(30)]
    monkeypatch.setattr(
        personnel_source,
        "read_all_personnel_records",
        lambda transport=None: (_ for _ in ()).throw(PersonnelFieldsNotVerified(many)),
    )
    with pytest.raises(HttpError) as caught:
        personnel_source.sync_all_personnel_sources(admin)
    message = str(caught.value.message)
    assert len(message) <= 256
    assert "共 30 处" in message and "完整列表见同步日志" in message


def test_personnel_sync_job_keeps_bounded_reason_for_hr(settings, monkeypatch):
    """经后台任务落库的报错（人员页展示）同样带原因和列摘要，且不超过 256 字。"""
    from django.contrib.auth import get_user_model

    from modules.integration.models import HrBackgroundSyncJob
    from modules.integration.use_cases.hr_background_sync import run_hr_background_sync
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": {"员工编号": "emp"}}
    many = [f"列找不到或重复：第{index}列人员资料字段" for index in range(30)]

    def fail(transport=None):
        raise PersonnelFieldsNotVerified(many)

    monkeypatch.setattr(personnel_source, "read_all_personnel_records", fail)
    admin = get_user_model().objects.create_superuser("sync_job_hr", "hr2@example.test", "pass")
    kind = HrBackgroundSyncJob.Kind.PERSONNEL_SOURCE
    manual = HrBackgroundSyncJob.objects.create(kind=kind, requested_by_id=admin.pk)
    system = HrBackgroundSyncJob.objects.create(kind=kind, requested_by_id=None)

    run_hr_background_sync(manual.pk)
    run_hr_background_sync(system.pk)

    manual.refresh_from_db()
    system.refresh_from_db()
    assert manual.error_message.startswith("飞书人员主库读取失败：personnel_fields_not_verified")
    assert system.error_message.startswith(
        "人员资料同步状态：failed（personnel_fields_not_verified）"
    )
    for job in (manual, system):
        assert job.state == HrBackgroundSyncJob.State.FAILED
        assert len(job.error_message) <= 256
        assert "共 30 处" in job.error_message and "完整列表见同步日志" in job.error_message


def test_single_refresh_failure_logs_column_problems_and_keeps_short_reason(
    settings, monkeypatch, caplog
):
    """O1：单人刷新列校验失败时记录 warning 日志带出列问题，同时保留短 failure_reason。"""
    from django.contrib.auth import get_user_model

    from modules.hr.models import Person
    from modules.integration.models import FeishuPersonnelSourceSnapshot
    from modules.integration.use_cases.personnel_source_preflight import (
        PersonnelFieldsNotVerified,
    )

    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": {"员工编号": "emp"}}
    admin = get_user_model().objects.create_superuser("refresh_fail_hr", "rf@example.test", "pass")
    person = Person.objects.create(employee_no="MCE9001", name="单人刷新")
    problems = ["列找不到或重复：企业账号", "列改名：人员出勤状态同步 → （辅助）人员出勤状态同步"]

    def fail(employee_no, *, transport=None):
        raise PersonnelFieldsNotVerified(problems)

    monkeypatch.setattr(personnel_source, "read_personnel_record", fail)
    with caplog.at_level("WARNING", logger=personnel_source.__name__):
        personnel_source.refresh_personnel_source(admin, person.pk)

    row = FeishuPersonnelSourceSnapshot.objects.get(person=person)
    assert row.state == FeishuPersonnelSourceSnapshot.State.FAILED
    assert row.failure_reason == "personnel_fields_not_verified"
    assert (
        f"personnel_source_refresh_failed person_id={person.pk} "
        "reason=personnel_fields_not_verified"
    ) in caplog.text
    assert "列找不到或重复：企业账号" in caplog.text


def test_problem_summary_boundary_and_non_field_sync_failure(settings, monkeypatch, caplog):
    """O1：短摘要在紧张剩余空间下仍保留；超长单列名不越界；非列校验失败不附空摘要。"""
    from django.contrib.auth import get_user_model
    from ninja.errors import HttpError

    prefix = "x" * 240
    short = personnel_source._problem_summary(["缺列"], prefix)
    assert short == "（共 1 处：缺列）"
    assert len(prefix + short) <= personnel_source.SYNC_ERROR_MESSAGE_LIMIT

    huge = personnel_source._problem_summary(["列" * 300], "飞书人员主库读取失败：err")
    assert len("飞书人员主库读取失败：err" + huge) <= personnel_source.SYNC_ERROR_MESSAGE_LIMIT
    assert "完整列表见同步日志" in huge

    settings.FEISHU_PERSONNEL_SOURCE = {"tenant_key": "tenant", "fields": {"员工编号": "emp"}}
    monkeypatch.setattr(
        personnel_source,
        "read_all_personnel_records",
        lambda transport=None: (_ for _ in ()).throw(ValueError("personnel_source_unavailable")),
    )
    with caplog.at_level("WARNING", logger=personnel_source.__name__):
        result = personnel_source.sync_all_personnel_sources()
    assert (result["state"], result["reason"], result["field_problems"]) == (
        "failed",
        "personnel_source_unavailable",
        [],
    )
    assert "personnel_source_sync_failed reason=personnel_source_unavailable" in caplog.text

    admin = get_user_model().objects.create_superuser("sync_unavail", "su@example.test", "pass")
    with pytest.raises(HttpError) as caught:
        personnel_source.sync_all_personnel_sources(admin)
    assert caught.value.status_code == 503
    assert str(caught.value.message) == "飞书人员主库读取失败：personnel_source_unavailable"


def test_personnel_snapshot_resignation_dates_supports_official_and_estimated_fallback():
    """飞书主库快照支持「最后工作日期」，正式列缺失时降级读取预计列，绝不覆盖正式日期。"""
    from datetime import date

    from modules.hr.models import Person

    p_official = Person.objects.create(employee_no="MCE-RD-1", name="正式列员工")
    p_estimated = Person.objects.create(employee_no="MCE-RD-2", name="预计列兜底员工")
    p_both = Person.objects.create(employee_no="MCE-RD-3", name="正式与预计共存员工")
    p_invalid_emp = Person.objects.create(employee_no="MCE-RD-4", name="工号漂移员工")
    p_not_available = Person.objects.create(employee_no="MCE-RD-5", name="失败快照员工")

    now = timezone.now()
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_official,
        source=personnel_source.SOURCE,
        employee_no_snapshot=p_official.employee_no,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=now,
        snapshot={"最后工作日期": "2026-08-15"},
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_estimated,
        source=personnel_source.SOURCE,
        employee_no_snapshot=p_estimated.employee_no,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=now,
        snapshot={
            "最后工作日期": {"type": 5, "value": []},
            "预计最后工作日期（来自审批同步数据）": "2026-08-20",
        },
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_both,
        source=personnel_source.SOURCE,
        employee_no_snapshot=p_both.employee_no,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=now,
        snapshot={
            "预计最后工作日期（来自审批同步数据）": "2026-08-28",
            "最后工作日期": "2026-08-18",
        },
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_invalid_emp,
        source=personnel_source.SOURCE,
        employee_no_snapshot="MCE-OLD-4",
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_success_at=now,
        snapshot={"最后工作日期": "2026-08-22"},
    )
    FeishuPersonnelSourceSnapshot.objects.create(
        person=p_not_available,
        source=personnel_source.SOURCE,
        employee_no_snapshot=p_not_available.employee_no,
        state=FeishuPersonnelSourceSnapshot.State.FAILED,
        last_success_at=now,
        snapshot={"最后工作日期": "2026-08-23"},
    )

    result = personnel_source.personnel_snapshot_resignation_dates(
        [p_official.pk, p_estimated.pk, p_both.pk, p_invalid_emp.pk, p_not_available.pk]
    )

    assert result == {
        p_official.pk: date(2026, 8, 15),
        p_estimated.pk: date(2026, 8, 20),
        p_both.pk: date(2026, 8, 18),
    }
