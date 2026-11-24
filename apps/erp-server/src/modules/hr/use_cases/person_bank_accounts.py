"""Read and controlled migration of personnel bank-account sources."""

import hashlib
import hmac
import json

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.storage import default_storage
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..material_intake_form import effective_material_fields
from ..models import Person, PersonBankAccount, PersonBankAccountSource
from .onboarding_access import can_view_person_material_attachments, readable_material_attachments
from .person_dossier import _verified_intake


def _keys():
    ring = getattr(settings, "HR_BANK_ACCOUNT_ENCRYPTION_KEYS", {})
    active = getattr(settings, "HR_BANK_ACCOUNT_ACTIVE_KEY", "")
    lookup = getattr(settings, "HR_BANK_ACCOUNT_LOOKUP_KEY", "")
    if (
        not isinstance(ring, dict)
        or active not in ring
        or not isinstance(lookup, str)
        or len(lookup) < 32
    ):
        raise ValueError("bank_account_keys_unavailable")
    try:
        ciphers = {
            version: Fernet(value.encode() if isinstance(value, str) else value)
            for version, value in ring.items()
        }
    except (TypeError, ValueError):
        raise ValueError("bank_account_keys_unavailable") from None
    return ciphers, active, lookup.encode()


def _canonical(value):
    if not isinstance(value, str):
        return ""
    return "".join(value.split()).replace("-", "")


@sensitive_variables()
def _protect(value):
    ring, active, lookup = _keys()
    canonical = _canonical(value)
    return (
        ring[active].encrypt(canonical.encode()).decode(),
        active,
        hmac.new(lookup, canonical.encode(), hashlib.sha256).hexdigest(),
        canonical[-4:] if canonical else "",
    )


def _person_in_scope(actor, person_id):
    from modules.iam.services import business_permission_scope, business_read_scope

    try:
        scope = business_read_scope(actor, "hr.view_people")
        if not Person.objects.filter(scope.people_filter(), pk=person_id).exists():
            return False
        return business_permission_scope(actor, "annotation.view_bank_accounts") == "all"
    except PermissionDenied:
        return False


def _attachment(intake):
    paths = intake.attachment_paths if isinstance(intake.attachment_paths, dict) else {}
    value = paths.get("bank_file")
    if not isinstance(value, str) or not value:
        return ""
    return value


def _attachment_exists(path):
    if not isinstance(path, str) or not path:
        return False
    try:
        return default_storage.exists(path)
    except OSError:
        return False


def _value_digest(bank_name, branch_name, attachment_reference):
    payload = json.dumps(
        [bank_name or "", branch_name or "", attachment_reference or ""],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _legacy_projection(intake, *, attachment_visible):
    fields = effective_material_fields(intake)
    account = _canonical(fields.get("bank_account"))
    bank_name = fields.get("bank") if isinstance(fields.get("bank"), str) else ""
    branch_name = fields.get("bank_branch") if isinstance(fields.get("bank_branch"), str) else ""
    attachment_reference = _attachment(intake) if attachment_visible else ""
    if not account:
        return {
            "account_id": None,
            "bank_name": bank_name or None,
            "account_number": None,
            "branch_name": branch_name or None,
            "attachment": "已提交" if attachment_reference else "待接入",
            "attachment_url": (
                f"/api/v1/hr/onboarding-materials/{intake.pk}/attachments/bank_file/"
                if attachment_reference
                else None
            ),
            "source": "入职资料",
            "state": "NEEDS_REVIEW",
            "reason": "银行卡号缺失，需核对原始资料",
            "source_records": [f"onboarding-material:{intake.pk}"],
        }
    return {
        "account_id": None,
        "bank_name": bank_name or None,
        "account_number": "*" * max(0, len(account) - 4) + account[-4:],
        "branch_name": branch_name or None,
        "attachment": "已提交" if attachment_reference else "待接入",
        "attachment_url": (
            f"/api/v1/hr/onboarding-materials/{intake.pk}/attachments/bank_file/"
            if attachment_reference
            else None
        ),
        "source": "入职资料",
        "state": "VERIFIED",
        "reason": None,
        "source_records": [f"onboarding-material:{intake.pk}"],
    }


def _account_view(account, *, attachment_visible):
    sources = list(account.sources.order_by("pk").values("source_type", "source_record_key"))
    attachment = next(
        (row.attachment_reference for row in account.sources.all() if row.attachment_reference),
        "",
    )
    first = account.sources.order_by("pk").first()
    intake_id = None
    if (
        first
        and first.source_type == "ONBOARDING_MATERIAL"
        and first.source_record_key.startswith("onboarding-material:")
    ):
        try:
            intake_id = int(first.source_record_key.rsplit(":", 1)[1])
        except ValueError:
            intake_id = None
    return {
        "account_id": account.pk,
        "bank_name": account.bank_name or None,
        "account_number": (
            "*" * (12 if account.account_number_last4 else 0) + account.account_number_last4
        ),
        "branch_name": account.branch_name or None,
        "attachment": "已提交" if attachment else "待接入",
        "attachment_url": (
            f"/api/v1/hr/onboarding-materials/{intake_id}/attachments/bank_file/"
            if attachment
            and intake_id is not None
            and attachment_visible
            and _attachment_exists(attachment)
            else None
        ),
        "source": "结构化银行资料",
        "state": account.state,
        "reason": account.conflict_reason or None,
        "source_records": [f"{row['source_type']}:{row['source_record_key']}" for row in sources],
    }


def person_bank_accounts(actor, person_id):
    if not _person_in_scope(actor, person_id):
        return None
    attachment_visible = can_view_person_material_attachments(actor, person_id)
    rows = list(
        PersonBankAccount.objects.filter(person_id=person_id)
        .prefetch_related("sources")
        .order_by("pk")
    )
    if rows:
        return [_account_view(row, attachment_visible=attachment_visible) for row in rows]
    state, intake = _verified_intake(person_id)
    if intake is None:
        return (
            []
            if state == "NOT_CONNECTED"
            else [
                {
                    "account_id": None,
                    "bank_name": None,
                    "account_number": None,
                    "branch_name": None,
                    "attachment": "待核对",
                    "attachment_url": None,
                    "source": "待核对",
                    "state": "NEEDS_REVIEW",
                    "reason": "入职资料来源待核对",
                    "source_records": [],
                }
            ]
        )
    return [
        _legacy_projection(
            intake,
            attachment_visible=("bank_file" in readable_material_attachments(actor, intake)),
        )
    ]


@transaction.atomic
@sensitive_variables()
def sync_person_bank_account_from_intake(actor, person_id, intake_id):
    """Controlled, idempotent projection of one verified intake bank account."""
    if not _person_in_scope(actor, person_id):
        raise PermissionDenied
    state, intake = _verified_intake(person_id)
    if state != "AVAILABLE" or intake is None or intake.pk != intake_id:
        raise ValueError("bank_source_not_verified")
    fields = effective_material_fields(intake)
    account_value = _canonical(fields.get("bank_account"))
    if not account_value:
        raise ValueError("bank_account_missing")
    ciphertext, key_version, digest, last4 = _protect(account_value)
    bank_name = fields.get("bank") if isinstance(fields.get("bank"), str) else ""
    branch_name = fields.get("bank_branch") if isinstance(fields.get("bank_branch"), str) else ""
    attachment_reference = _attachment(intake)
    source_type = "ONBOARDING_MATERIAL"
    source_key = f"onboarding-material:{intake.pk}"
    source_digest = _value_digest(bank_name, branch_name, attachment_reference)
    source = (
        PersonBankAccountSource.objects.filter(
            source_type=source_type, source_record_key=source_key
        )
        .select_related("account")
        .first()
    )
    account = (
        PersonBankAccount.objects.select_for_update()
        .filter(person_id=person_id, account_number_digest=digest)
        .first()
    )
    if source and source.account_id != (account.pk if account else None):
        source.account.state = PersonBankAccount.State.NEEDS_REVIEW
        source.account.conflict_reason = "同一来源对应多个银行卡号，需人工核对"
        source.account.save(update_fields=["state", "conflict_reason", "updated_at"])
        raise ValueError("bank_source_conflict")
    if account is None:
        account = PersonBankAccount.objects.create(
            person_id=person_id,
            account_number_ciphertext=ciphertext,
            account_number_key_version=key_version,
            account_number_digest=digest,
            account_number_last4=last4,
            bank_name=bank_name,
            branch_name=branch_name,
        )
    elif not source and (
        (account.bank_name and account.bank_name != bank_name)
        or (account.branch_name and account.branch_name != branch_name)
    ):
        account.state = PersonBankAccount.State.NEEDS_REVIEW
        account.conflict_reason = "同一卡号的银行或开户行来源不一致"
        account.save(update_fields=["state", "conflict_reason", "updated_at"])
    if source is None:
        PersonBankAccountSource.objects.create(
            account=account,
            source_type=source_type,
            source_record_key=source_key,
            bank_name=bank_name,
            branch_name=branch_name,
            attachment_reference=attachment_reference,
            observed_at=intake.submitted_at or timezone.now(),
            value_digest=source_digest,
        )
    elif source.value_digest != source_digest:
        source.conflict_reason = "同一来源的银行资料发生变化，需人工核对"
        source.save(update_fields=["conflict_reason"])
        account.state = PersonBankAccount.State.NEEDS_REVIEW
        account.conflict_reason = source.conflict_reason
        account.save(update_fields=["state", "conflict_reason", "updated_at"])
    return _account_view(
        account,
        attachment_visible=can_view_person_material_attachments(actor, person_id),
    )
