import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from tests.granular_helpers import (
    activate_granular_permissions,
    attach_company_fixture,
    create_ready_actor,
    grant_operation,
)

from modules.hr import services
from modules.hr.models import (
    Candidate,
    CandidateNumberReservation,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    PersonBankAccount,
    PersonBankAccountSource,
)
from modules.hr.use_cases.person_bank_accounts import _protect

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def bank_keys(settings):
    settings.HR_BANK_ACCOUNT_ENCRYPTION_KEYS = {"test-v1": Fernet.generate_key().decode()}
    settings.HR_BANK_ACCOUNT_ACTIVE_KEY = "test-v1"
    settings.HR_BANK_ACCOUNT_LOOKUP_KEY = "synthetic-bank-lookup-key-0000000000"


def intake_for(person, issuer, account="62220001", bank="招商银行", branch="测试支行"):
    source = f"feishu-candidate:{'b' * 64}:bank-{person.pk}"
    number = f"BANK-{person.pk}"
    candidate = Candidate.objects.create(source_key=source)
    CandidateNumberReservation.objects.create(
        employee_no=person.employee_no,
        sequence=710000 + person.pk,
        source_key=source,
        person=person,
    )
    case = PendingOnboarding.objects.create(person=person)
    receipt = OnboardingMaterialReceipt.objects.create(
        source_submission_key=number,
        recruitment_number=number,
        candidate=candidate,
        onboarding=case,
        bound_person=person,
        match_status=OnboardingMaterialReceipt.MatchStatus.MATCHED,
    )
    intake = OnboardingMaterialIntake.objects.create(
        candidate=candidate,
        recruitment_number=number,
        token_digest=f"{person.pk:064x}",
        issued_by=issuer,
        expires_at=timezone.now(),
        receipt=receipt,
        submitted_at=timezone.now(),
        materials={"bank": bank, "bank_account": account, "bank_branch": branch},
        attachment_paths={"bank_file": f"hr/onboarding-materials/{person.pk}/bank.pdf"},
    )
    receipt.source_submission_key = f"public-form:{intake.pk}"
    receipt.save(update_fields=["source_submission_key"])
    case.details = {
        "formal_candidate_source": source,
        "recruitment_number": number,
        "employee_no": person.employee_no,
        "formal_registration": {
            "state": "registered",
            "person_id": person.pk,
            "receipt_id": receipt.pk,
        },
    }
    case.save(update_fields=["details"])
    return intake


def grant_bank_access(person):
    grant_operation(person, "hr.view_people", "department")
    grant_operation(person, "hr.view_person_bank_summary", "department")


def test_same_source_is_idempotent_and_keeps_one_account(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-idempotent")
    attach_company_fixture(person)
    grant_bank_access(person)
    grant_operation(person, "annotation.view_bank_accounts")
    intake = intake_for(person, actor)
    first = services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    second = services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    assert first["account_id"] == second["account_id"]
    assert PersonBankAccount.objects.filter(person=person).count() == 1
    assert (
        PersonBankAccountSource.objects.filter(
            source_record_key=f"onboarding-material:{intake.pk}"
        ).count()
        == 1
    )
    assert services.person_bank_accounts(actor, person.pk)[0]["account_number"].endswith("0001")


def test_different_cards_are_separate_rows(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-different")
    attach_company_fixture(person)
    grant_bank_access(person)
    first = _protect("62220001")
    second = _protect("62220002")
    PersonBankAccount.objects.create(
        person=person,
        account_number_ciphertext=first[0],
        account_number_key_version=first[1],
        account_number_digest=first[2],
        account_number_last4=first[3],
        bank_name="招商银行",
    )
    PersonBankAccount.objects.create(
        person=person,
        account_number_ciphertext=second[0],
        account_number_key_version=second[1],
        account_number_digest=second[2],
        account_number_last4=second[3],
        bank_name="招商银行",
    )
    assert len(services.person_bank_accounts(actor, person.pk)) == 2


def test_same_card_changed_bank_source_is_needs_review(settings):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-conflict")
    attach_company_fixture(person)
    grant_bank_access(person)
    grant_operation(person, "annotation.view_bank_accounts")
    intake = intake_for(person, actor, bank="招商银行", branch="支行一")
    services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    intake.materials["bank_branch"] = "支行二"
    intake.save(update_fields=["materials"])
    services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    account = PersonBankAccount.objects.get(person=person)
    assert account.state == PersonBankAccount.State.NEEDS_REVIEW
    assert "发生变化" in account.conflict_reason


@pytest.mark.parametrize(
    "permission", [None, "annotation.view_bank_accounts", "hr.view_person_bank_summary"]
)
def test_bank_sync_rejects_without_migration_and_summary_permissions(settings, permission):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-denied")
    attach_company_fixture(person)
    grant_operation(person, "hr.view_people", "department")
    if permission:
        grant_operation(person, permission)
    intake = intake_for(person, actor)
    with pytest.raises(PermissionDenied):
        services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    assert not PersonBankAccount.objects.filter(person=person).exists()


def test_feishu_accounts_merge_only_complete_card_numbers_and_retain_conflicts(
    settings, monkeypatch
):
    from modules.integration.use_cases import personnel_source

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-feishu")
    attach_company_fixture(person)
    grant_bank_access(person)
    card = "6222000000000001"
    intake = intake_for(person, actor, account=card, branch="入职支行")
    fields = {
        "招商银行卡号": {"value": [{"text": card}]},
        "招商银行开户行信息": "历史支行",
        "招商银行卡正反面pdf文件": [{"file_token": "protected-attachment"}],
        "中国银行卡号": "6223000000000001",
        "其他银行卡号": "****0001",
    }
    settings.FEISHU_PERSONNEL_SOURCE = {"fields": dict.fromkeys(fields, "fixture")}
    monkeypatch.setattr(
        personnel_source,
        "read_personnel_record",
        lambda employee_no, transport=None: {
            "source_record_id": "rec-bank-test",
            "fields": fields,
            "mapped_fields": len(fields),
        },
    )
    personnel_source.refresh_personnel_source(actor, person.pk)
    with override_settings(HR_BANK_ACCOUNT_LOOKUP_KEY=""):
        summaries = services.person_bank_accounts(actor, person.pk)
        assert len(summaries) == 3 and card not in repr(summaries)
        matched = next(row for row in summaries if row["source"] == "多来源账户")
        assert {item["branch_name"] for item in matched["source_details"]} == {
            "入职支行",
            "历史支行",
        }
    migration = grant_operation(person, "annotation.view_bank_accounts")
    account = services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    migration.delete()
    rows = services.person_bank_accounts(actor, person.pk)
    assert len(rows) == 3
    merged = next(row for row in rows if row["account_id"] == account["account_id"])
    assert merged["state"] == "NEEDS_REVIEW"
    assert {item["branch_name"] for item in merged["source_details"]} == {"入职支行", "历史支行"}
    assert not any(item["has_attachment"] for item in merged["source_details"])
    assert rows[-1]["state"] == "NEEDS_REVIEW"
    assert card not in repr(rows) and "protected-attachment" not in repr(rows)
    assert len(services.person_bank_accounts(actor, person.pk)) == 3
    assert PersonBankAccount.objects.filter(person=person).count() == 1
    person.employee_no = "MCE90000001"
    person.save(update_fields=["employee_no"])
    assert personnel_source._verified_personnel_source(person.pk) is None
    assert services.person_bank_accounts(actor, person.pk) is None


def test_structured_bank_attachment_uses_current_verified_intake_even_without_material_review(
    settings, client
):
    from modules.iam.models import FeishuIdentity

    activate_granular_permissions()
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    settings.ONBOARDING_MATERIALS_ENABLED = True
    actor, person = create_ready_actor(settings, suffix="bank-original")
    attach_company_fixture(person)
    grant_bank_access(person)
    migration = grant_operation(person, "annotation.view_bank_accounts")
    grant_operation(person, "hr.view_person_material_attachments", "department")
    intake = intake_for(
        person, actor, account="0011223344556789", branch="测试支行 0011223344556789"
    )
    file_path = reverse("onboarding-material-attachment", args=[intake.pk, "bank_file"])
    payload = b"synthetic bank file 0011223344556789"
    intake.attachment_paths["bank_file"] = default_storage.save(
        f"hr/onboarding-materials/{intake.pk}/{'a' * 32}.pdf", ContentFile(payload)
    )
    intake.save(update_fields=["attachment_paths"])
    synced = services.sync_person_bank_account_from_intake(actor, person.pk, intake.pk)
    assert synced["branch_name"] == "测试支行 ************6789"
    assert synced["source_details"][0]["branch_name"] == synced["branch_name"]
    assert "0011223344556789" not in repr(synced)
    assert synced["attachment_url"] is None and not synced["source_details"][0]["has_attachment"]
    migration.delete()
    client.force_login(actor)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=actor).pk
    session["iam_auth_version"] = actor.auth_version
    session.save()
    assert client.get(f"/api/v1/hr/onboarding-materials/{intake.pk}/").status_code == 403
    assert client.get(file_path).status_code == 403
    missing = reverse("onboarding-material-attachment", args=[0, "bank_file"])
    assert client.get(missing).status_code == 403
    grant_operation(person, "hr.view_person_bank_details", "department")
    (row,) = services.person_bank_accounts(actor, person.pk)
    assert row["attachment_url"] == file_path
    assert row["source_details"][0]["attachments"][0]["download_url"] == file_path
    assert b"".join(client.get(file_path).streaming_content) == payload
    assert "0011223344556789" not in repr(row)

    source = PersonBankAccountSource.objects.get(account_id=synced["account_id"])
    source.source_record_key = "onboarding-material:0"
    source.save(update_fields=["source_record_key"])
    (row,) = services.person_bank_accounts(actor, person.pk)
    assert row["attachment_url"] is None and row["source_details"][0]["attachments"] == []
    assert "attachments/bank_file/" not in repr(row)


def test_bank_source_survives_feishu_mapping_change_and_matches_nested_archive(settings):
    from django.utils import timezone

    from modules.integration import services as integration_services
    from modules.integration.models import FeishuPersonnelSourceSnapshot, PersonnelAttachmentArchive
    from modules.integration.use_cases.personnel_attachment_archive import account_fingerprint

    activate_granular_permissions()
    actor, person = create_ready_actor(settings, suffix="bank-stale-source")
    attach_company_fixture(person)
    actor.is_superuser = True
    actor.save(update_fields=["is_superuser"])
    grant_bank_access(person)

    settings.FEISHU_PERSONNEL_SOURCE = {
        "enabled": True,
        "app_token": "app_token",
        "table_id": "tbl_new_100",
        "employee_no_field_id": "fld_emp",
        "fields": {},
        "tenant_key": "tenant-copy",
    }
    full_card = "6222000188887777"
    FeishuPersonnelSourceSnapshot.objects.create(
        person=person,
        employee_no_snapshot=person.employee_no,
        source_record_id="rec-stale-1",
        snapshot={
            "招商银行卡号": full_card,
            "招商银行开户行信息": "深圳南山支行",
            "招商银行卡正反面pdf文件": [{"name": "bank.pdf", "file_token": "tok-old"}],
        },
        mapped_field_count=3,
        mapping_digest="0" * 64,
        state=FeishuPersonnelSourceSnapshot.State.AVAILABLE,
        last_attempt_at=timezone.now(),
        last_success_at=timezone.now(),
    )
    archive = PersonnelAttachmentArchive.objects.create(
        person=person,
        employee_no=person.employee_no,
        tenant_key="tenant-copy",
        source_digest="0" * 64,
        source_record_id="rec-stale-1",
        field_name="招商银行卡正反面pdf文件",
        field_id="fld_old_bank",
        version_key="ver-1",
        fingerprint="fp-1",
        account_fingerprint=account_fingerprint({"value": [{"text": full_card}]}),
        name="bank.pdf",
        observed_at=timezone.now(),
        state=PersonnelAttachmentArchive.State.ARCHIVED,
        storage_path="hr/archive/bank.pdf",
    )

    feishu = integration_services.personnel_bank_source(actor, person.pk)
    assert feishu is not None
    assert feishu["state"] == "STALE"
    assert feishu["fields"]["招商银行卡号"].endswith("7777")
    assert full_card not in repr(feishu) and feishu["account_match_keys"]["招商银行卡号"]
    assert feishu["fields"]["招商银行卡正反面pdf文件"][0]["download_url"].endswith(
        f"/{archive.field_id}/{archive.version_key}"
    )

    accounts = services.person_bank_accounts(actor, person.pk)
    assert accounts is not None and len(accounts) == 1
    assert accounts[0]["account_number"] == "****7777"
    assert accounts[0]["bank_name"] == "招商银行"
    assert accounts[0]["branch_name"] == "深圳南山支行"
    assert accounts[0]["source_details"][0]["has_attachment"] is True

    person.employee_no = f"{person.employee_no}-MOVED"
    person.save(update_fields=["employee_no"])
    assert integration_services.personnel_bank_source(actor, person.pk) is None
    assert services.person_bank_accounts(actor, person.pk) == []
