import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.exceptions import PermissionDenied

import test_finance_approval_records as fixtures
from test_part_time_settlement_identity import identity_keys as identity_keys
from test_part_time_settlement_import import prepare

config = fixtures.config
configure = fixtures.configure
pytestmark = pytest.mark.django_db


def test_confirmed_new_same_name_document_is_created_once(config, monkeypatch, identity_keys):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import (
        ExternalWorkSubject,
        PartTimeIdentity,
        PartTimeSettlementLine,
    )
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    original = resolve_identity("合成", "111111111111111111", complete=True, ambiguous=False)
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    assert line.subject_id is None
    actor = get_user_model().objects.create_superuser(
        username="confirmed-new", password="synthetic"
    )
    data = {
        "subject_id": None,
        "confirmed": True,
        "confirmation_result": "PMO确认无可复用人员",
        "version": line.version,
        "idempotency_key": "confirmed-new",
    }
    for invalid in [
        {**data, "confirmed": False},
        {**data, "confirmation_result": ""},
        {key: value for key, value in data.items() if key != "subject_id"},
    ]:
        with pytest.raises(HttpError):
            services.link_part_time_settlement_person(actor, line.pk, invalid)
    assert ExternalWorkSubject.objects.count() == 1
    result = services.link_part_time_settlement_person(actor, line.pk, data)
    assert services.link_part_time_settlement_person(actor, line.pk, data) == result
    created = ExternalWorkSubject.objects.get(pk=result["subject_id"])
    assert created.pk != original.pk
    assert created.display_name == line.name
    assert created.subject_code == f"EXT{created.pk:010d}"
    assert created.source_system == "PART_TIME_SETTLEMENT"
    assert created.identity_status == "UNVERIFIED"
    assert created.subject_type == "UNKNOWN_EXTERNAL_PERSON"
    assert PartTimeIdentity.objects.count() == 2
    assert ExternalWorkSubject.objects.count() == 2
    line.refresh_from_db()
    assert line.subject_id == created.pk


def test_confirmed_new_rejects_occupied_document(config, monkeypatch, identity_keys):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import ExternalWorkSubject, PartTimeSettlementLine

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    actor = get_user_model().objects.create_superuser(username="occupied-new", password="synthetic")
    with pytest.raises(HttpError):
        services.link_part_time_settlement_person(
            actor,
            line.pk,
            {
                "subject_id": None,
                "confirmed": True,
                "confirmation_result": "PMO确认",
                "version": line.version,
                "idempotency_key": "occupied-new",
            },
        )
    assert ExternalWorkSubject.objects.count() == 1


@pytest.mark.parametrize(
    "role_permission", ["view_part_time_settlements_all", "manage_external_people"]
)
def test_confirmed_new_requires_finance_scope(config, monkeypatch, identity_keys, role_permission):
    from modules.annotation import services
    from modules.annotation.models import ExternalWorkSubject, PartTimeSettlementLine

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    actor = get_user_model().objects.create_user(username=role_permission)
    grant(actor, role_permission)
    grant(actor, "link_part_time_settlement_person")
    with pytest.raises(PermissionDenied):
        services.link_part_time_settlement_person(
            actor,
            line.pk,
            {
                "subject_id": None,
                "confirmed": True,
                "confirmation_result": "PMO确认",
                "version": line.version,
                "idempotency_key": "wrong-role",
            },
        )
    assert ExternalWorkSubject.objects.count() == 1


def grant(user, code):
    user.user_permissions.add(
        Permission.objects.get(content_type__app_label="annotation", codename=code)
    )


def test_module_identity_access_is_scoped(config, monkeypatch, identity_keys):
    from modules.annotation import services

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    user = get_user_model().objects.create_user(username="module-hr")
    with pytest.raises(PermissionDenied):
        services.part_time_settlement_rows(user)
    grant(user, "view_part_time_settlements_all")
    rows = list(services.part_time_settlement_rows(user))
    assert len(rows) == 1
    line = rows[0]
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_identity(user, line.pk)
    grant(user, "reveal_part_time_identity")
    assert (
        services.reveal_part_time_identity(user, line.pk)["identity_number"] == "000000000000000000"
    )
    with pytest.raises(PermissionDenied):
        services.link_part_time_settlement_person(user, line.pk, {})
    user.is_active = False
    user.save()
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_identity(user, line.pk)


def test_manual_link_requires_confirmation_and_same_identity(config, monkeypatch, identity_keys):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import PartTimeSettlementLine

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    actor = get_user_model().objects.create_superuser(
        username="finance-admin", password="synthetic"
    )
    target = services.create_external_subject("人工目标")
    data = {
        "subject_id": target.pk,
        "confirmed": False,
        "confirmation_result": "PMO已确认同一人员",
        "version": line.version,
        "idempotency_key": "test-link",
    }
    with pytest.raises(HttpError):
        services.link_part_time_settlement_person(actor, line.pk, data)
    # Exact identity was already assigned automatically, so a different blank
    # target cannot steal the globally unique identity.
    data["confirmed"] = True
    with pytest.raises(HttpError):
        services.link_part_time_settlement_person(actor, line.pk, data)
    data["subject_id"] = line.subject_id
    response = services.link_part_time_settlement_person(actor, line.pk, data)
    assert services.link_part_time_settlement_person(actor, line.pk, data) == response
    assert "000000000000000000" not in repr(response)


def test_reveal_reauthorizes_after_decryption(config, monkeypatch, identity_keys):
    from modules.annotation import services
    from modules.annotation.use_cases import part_time_settlement_access as access

    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    actor = get_user_model().objects.create_superuser(username="revoked", password="synthetic")
    line = services.part_time_settlement_rows(actor).get()
    original = access.reveal_identity

    def slow(*args):
        value = original(*args)
        get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
        return value

    monkeypatch.setattr(access, "reveal_identity", slow)
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_identity(actor, line.pk)


def test_archived_download_reauthorizes_after_slow_read(config, monkeypatch, identity_keys):
    from modules.integration import services

    record = prepare(config, monkeypatch, copies=1)
    actor = get_user_model().objects.create_superuser(
        username="download-revoked", password="synthetic"
    )

    def slow(*args, **kwargs):
        get_user_model().objects.filter(pk=actor.pk).update(is_active=False)
        return b"original"

    monkeypatch.setattr(services, "read_part_time_attachment", slow)
    with pytest.raises(PermissionDenied):
        services.finance_approval_attachment(actor, record.pk, 0)


def test_manual_confirmed_blank_target_and_audit_are_protected(config, monkeypatch, identity_keys):
    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentityLink, PartTimeSettlementLine
    from modules.audit.models import BusinessOperation

    first = services.create_external_subject("合成")
    services.create_external_subject("合成")
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    assert line.subject_id is None
    actor = get_user_model().objects.create_superuser(username="manual-fill", password="synthetic")
    result = services.link_part_time_settlement_person(
        actor,
        line.pk,
        {
            "subject_id": first.pk,
            "confirmed": True,
            "confirmation_result": "PMO已确认",
            "version": line.version,
            "idempotency_key": "manual-blank",
        },
    )
    assert result["subject_id"] == first.pk
    assert "PMO已确认" not in PartTimeIdentityLink.objects.get().confirmation_ciphertext
    assert "000000000000000000" not in repr(list(BusinessOperation.objects.values()))


def test_manual_binding_cannot_bypass_changed_lookup_key(
    config, monkeypatch, identity_keys, settings
):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine
    from modules.annotation.use_cases.part_time_settlement_identity import resolve_identity

    resolve_identity("既有", "000000000000000000", complete=True, ambiguous=False)
    settings.PART_TIME_IDENTITY_LOOKUP_KEY = "synthetic-changed-lookup-key-000000000"
    blank = services.create_external_subject("空白目标")
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    actor = get_user_model().objects.create_superuser(
        username="key-change-finance", password="synthetic"
    )
    with pytest.raises(HttpError):
        services.link_part_time_settlement_person(
            actor,
            line.pk,
            {
                "subject_id": blank.pk,
                "confirmed": True,
                "confirmation_result": "PMO已确认",
                "version": line.version,
                "idempotency_key": "key-change",
            },
        )
    assert PartTimeIdentity.objects.count() == 1
    line.refresh_from_db()
    assert line.subject_id is None


def test_manual_binding_rejects_inconsistent_persisted_line_digest(
    config, monkeypatch, identity_keys
):
    from ninja.errors import HttpError

    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentity, PartTimeSettlementLine

    blank = services.create_external_subject("合成")
    services.create_external_subject("合成")
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    PartTimeSettlementLine.objects.filter(pk=line.pk).update(identity_digest="0" * 64)
    actor = get_user_model().objects.create_superuser(
        username="bad-line-digest", password="synthetic"
    )
    with pytest.raises(HttpError):
        services.link_part_time_settlement_person(
            actor,
            line.pk,
            {
                "subject_id": blank.pk,
                "confirmed": True,
                "confirmation_result": "PMO已确认",
                "version": line.version,
                "idempotency_key": "bad-line",
            },
        )
    assert not PartTimeIdentity.objects.exists()


def test_part_time_reveal_and_link_require_finance_attachment_field_permission(
    config, configure, monkeypatch, identity_keys, settings
):
    from django.contrib.auth.models import Permission
    from django.core.exceptions import PermissionDenied
    from tests.granular_helpers import create_ready_actor, grant_operation

    from finance_test_helpers import grant_finance
    from modules.annotation import services
    from modules.annotation.models import PartTimeIdentityLink, PartTimeSettlementLine
    from modules.iam.models import BusinessPermissionCutover

    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "GRANULAR"})
    first = services.create_external_subject("合成")
    services.create_external_subject("合成")
    record = prepare(config, monkeypatch, copies=1)
    services.import_part_time_attachment(
        record.pk,
        record.part_time_archives.get().occurrence_key,
        generation=record.approved_generation,
    )
    line = PartTimeSettlementLine.objects.get()
    superuser = get_user_model().objects.create_superuser(
        username="pt-link-seed", password="synthetic"
    )
    link_result = services.link_part_time_settlement_person(
        superuser,
        line.pk,
        {
            "subject_id": first.pk,
            "confirmed": True,
            "confirmation_result": "PMO核对",
            "version": line.version,
            "idempotency_key": "pt-field-seed",
        },
    )
    link = PartTimeIdentityLink.objects.get(line=line, subject_id=link_result["subject_id"])
    actor, person = create_ready_actor(settings, suffix="pt-attach-denied")
    person.company = config.company
    person.save(update_fields=["company"])
    person.organization.company = config.company
    person.organization.parent = config.company
    person.organization.save(update_fields=["company", "parent"])
    person.assignments.update(company=config.company)
    grant_finance(person, "finance_approval")
    grant_operation(person, "integration.view_finance_approval", "all")
    grant_operation(person, "annotation.reveal_part_time_identity", "all")
    grant_operation(person, "annotation.link_part_time_settlement_person", "all")
    grant_operation(person, "iam.fin_finance_approval_attachments_view", effect="deny")
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_identity(actor, line.pk)
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_remark(actor, line.pk)
    with pytest.raises(PermissionDenied):
        services.reveal_part_time_confirmation(actor, link.pk)
    with pytest.raises(PermissionDenied):
        services.part_time_settlement_candidates(actor, line.pk)
    with pytest.raises(PermissionDenied):
        services.link_part_time_settlement_person(
            actor,
            line.pk,
            {
                "subject_id": first.pk,
                "confirmed": True,
                "confirmation_result": "越权尝试",
                "version": line.version + 1,
                "idempotency_key": "pt-field-denied",
            },
        )
    # Authority accounts and deactivated persons are also denied by part_time_settlement_actor.
    from datetime import timedelta

    from django.utils import timezone

    from modules.iam.models import IntegrationAuthorityGrant
    from modules.iam.services import part_time_settlement_actor

    authority_user = get_user_model().objects.create_user(username="pt-authority-user")
    authority_user.user_permissions.add(
        Permission.objects.get(
            content_type__app_label="annotation", codename="reveal_part_time_identity"
        )
    )
    IntegrationAuthorityGrant.objects.create(
        principal=authority_user,
        app_id="cli_pt_test",
        tenant_key="tenant_pt_test",
        company=config.company,
        operation="RESIGNATION",
        is_active=True,
        valid_until=timezone.now() + timedelta(days=30),
        version=1,
    )
    with pytest.raises(PermissionDenied):
        part_time_settlement_actor(authority_user, capability="reveal_part_time_identity")
    person.status = "INACTIVE"
    person.save(update_fields=["status"])
    with pytest.raises(PermissionDenied):
        part_time_settlement_actor(actor, capability="reveal_part_time_identity")
