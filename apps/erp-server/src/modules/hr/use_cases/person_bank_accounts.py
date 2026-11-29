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

from modules.integration.services import personnel_bank_source

from ..material_intake_form import effective_material_fields
from ..models import Person, PersonBankAccount, PersonBankAccountSource
from .onboarding_access import can_view_person_material_attachments, readable_material_attachments
from .person_dossier import _verified_intake

SOURCE_BANK_FIELDS = (
    ("中国银行", "中国银行卡号", "中国银行开户行信息", "中国银行卡正反面pdf文件"),
    ("浙商银行", "浙商银行卡号", "浙商银行开户行信息", "浙商银行卡正反面pdf文件"),
    ("招商银行", "招商银行卡号", "招商银行开户行信息", "招商银行卡正反面pdf文件"),
    ("工商银行", "银行卡号（工商银行）", "开户行信息（工商银行）", ""),
    ("其他银行", "其他银行卡号", "其他银行开户行信息", "其他银行卡正反面pdf文件"),
)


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


def bank_account_storage_ready():
    try:
        _keys()
    except ValueError:
        return False
    return True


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


def _account_view(account, *, attachment_visible, approval_files=None):
    sources = sorted(account.sources.all(), key=lambda row: row.pk)
    details = []
    primary_url = None
    for row in sources:
        reference = f"{row.source_type}:{row.source_record_key}"
        files = []
        if row.source_type == "FEISHU_PERSONAL_APPROVAL":
            files = (approval_files or {}).get(row.source_record_key, [])
        elif (
            row.source_type == "ONBOARDING_MATERIAL"
            and attachment_visible
            and row.source_record_key.startswith("onboarding-material:")
            and _attachment_exists(row.attachment_reference)
        ):
            intake_id = row.source_record_key.rsplit(":", 1)[-1]
            if intake_id.isdecimal():
                url = f"/api/v1/hr/onboarding-materials/{intake_id}/attachments/bank_file/"
                files = [{"name": "入职资料银行卡附件", "download_url": url}]
                primary_url = primary_url or url
        details.append(
            _source_detail(
                reference,
                row.bank_name,
                row.branch_name,
                files,
                row.observed_at,
            )
        )
    return {
        "account_id": account.pk,
        "bank_name": account.bank_name or None,
        "account_number": (
            "*" * (12 if account.account_number_last4 else 0) + account.account_number_last4
        ),
        "branch_name": account.branch_name or None,
        "attachment": "已提交" if any(row["has_attachment"] for row in details) else "待接入",
        "attachment_url": primary_url,
        "source": "结构化银行资料",
        "state": account.state,
        "reason": account.conflict_reason or None,
        "source_records": [row["reference"] for row in details],
        "source_details": details,
    }


def _bank_source_text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return _bank_source_text(value.get("text") or value.get("value"))
    if isinstance(value, list) and len(value) == 1:
        return _bank_source_text(value[0])
    return ""


def _full_card_number(value):
    return value.isascii() and value.isdigit() and 12 <= len(value) <= 32


def _source_detail(reference, bank_name, branch_name, attachment, read_at):
    return {
        "reference": reference,
        "bank_name": bank_name or None,
        "branch_name": branch_name or None,
        "has_attachment": bool(attachment),
        "attachments": attachment if isinstance(attachment, list) else [],
        "read_at": read_at,
    }


@sensitive_variables()
def _merge_bank_source(row, source):
    existing = row.setdefault("source_details", [])
    if not existing:
        existing.extend(
            _source_detail(
                key, row["bank_name"], row["branch_name"], row.get("attachment_url"), None
            )
            for key in row["source_records"]
        )
    existing.append(source)
    row["source_records"].append(source["reference"])
    row["source"] = "多来源账户"
    for group in ("bank_name", "branch_name"):
        if row[group] and source[group] and row[group] != source[group]:
            row["state"] = "NEEDS_REVIEW"
            row["reason"] = "同一卡号的银行名称或开户行不一致，请核对来源"
        elif not row[group]:
            row[group] = source[group]
    if source["has_attachment"] and not row.get("attachment_url"):
        row["attachment"] = "飞书来源有附件"


@sensitive_variables()
def _project_feishu_accounts(actor, person_id, result, by_key):
    source = personnel_bank_source(actor, person_id)
    if not source:
        return
    fields = source["fields"]
    try:
        _, _, lookup = _keys()
    except ValueError:
        lookup = None
    for bank, number_field, branch_field, attachment_field in SOURCE_BANK_FIELDS:
        number = _canonical(_bank_source_text(fields.get(number_field)))
        branch = _bank_source_text(fields.get(branch_field))
        attachment = fields.get(attachment_field) if attachment_field else None
        if (
            not number
            and not branch
            and not attachment
            and fields.get(number_field) in (None, "", [])
        ):
            continue
        full = _full_card_number(number)
        key = (
            hmac.new(lookup, number.encode(), hashlib.sha256).hexdigest()
            if full and lookup
            else number
        )
        reference = f"feishu:{source['source_record_id']}:{number_field}"
        detail = _source_detail(reference, bank, branch, attachment, source["read_at"])
        if full and key in by_key:
            _merge_bank_source(by_key[key], detail)
            continue
        stale = source["state"] != "AVAILABLE"
        row = {
            "account_id": None,
            "bank_name": bank,
            "account_number": "****" + number[-4:]
            if full or number[-4:].isdigit() and len(number) >= 4
            else None,
            "branch_name": branch or None,
            "attachment": "飞书来源有附件" if attachment else None,
            "attachment_url": None,
            "source": "飞书人员主库",
            "state": "VERIFIED" if full and not stale else "NEEDS_REVIEW",
            "reason": "银行卡号缺失或不完整"
            if not full
            else "沿用最近成功的飞书资料"
            if stale
            else None,
            "source_records": [reference],
            "source_details": [detail],
        }
        result.append(row)
        if full:
            by_key[key] = row

    history = source.get("unlinked_attachments", [])
    if history:
        reference = "feishu:unlinked-bank-attachments"
        result.append(
            {
                "account_id": None,
                "bank_name": None,
                "account_number": None,
                "branch_name": None,
                "attachment": "有历史附件",
                "attachment_url": None,
                "source": "飞书人员主库",
                "state": "NEEDS_REVIEW",
                "reason": "历史附件与当前账户的完整卡号无法匹配",
                "source_records": [reference],
                "source_details": [_source_detail(reference, "", "", history, None)],
            }
        )


@sensitive_variables()
def person_bank_accounts(actor, person_id):
    if not _person_in_scope(actor, person_id):
        return None
    attachment_visible = can_view_person_material_attachments(actor, person_id)
    rows = list(
        PersonBankAccount.objects.filter(person_id=person_id)
        .prefetch_related("sources")
        .order_by("pk")
    )
    files = {}
    if attachment_visible and rows:
        from modules.integration.services import personnel_approval_attachments

        for event_id, field, attachment in personnel_approval_attachments(actor, person_id):
            if field == "bank_card_pdf":
                files.setdefault(f"approval:{event_id}", []).append(attachment)
    result = [
        _account_view(row, attachment_visible=attachment_visible, approval_files=files)
        for row in rows
    ]
    keys = {row.account_number_digest: view for row, view in zip(rows, result, strict=True)}
    state, intake = _verified_intake(person_id)
    if intake:
        number = _canonical(effective_material_fields(intake).get("bank_account"))
        key = None
        if _full_card_number(number):
            try:
                _, _, lookup = _keys()
            except ValueError:
                key = number
            else:
                key = hmac.new(lookup, number.encode(), hashlib.sha256).hexdigest()
        if key is None or key not in keys:
            view = _legacy_projection(
                intake,
                attachment_visible=("bank_file" in readable_material_attachments(actor, intake)),
            )
            result.append(view)
            if key:
                keys[key] = view
    elif state == "NEEDS_REVIEW" and not result:
        result.append(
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
        )
    _project_feishu_accounts(actor, person_id, result, keys)
    return result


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


@sensitive_variables()
def register_approved_bank_account(person, evidence, bank):
    """Called under the person write lock; keep each verified source as a separate revision."""
    number = _canonical(bank["bank_account"])
    if not _full_card_number(number):
        raise ValueError("personal_info_bank_account_invalid")
    ciphertext, key_version, digest, last4 = _protect(number)
    name, branch = bank["bank_name"], bank["bank_branch"]
    account, _ = PersonBankAccount.objects.select_for_update().get_or_create(
        person=person,
        account_number_digest=digest,
        defaults={
            "account_number_ciphertext": ciphertext,
            "account_number_key_version": key_version,
            "account_number_last4": last4,
            "bank_name": name,
            "branch_name": branch,
        },
    )
    # Link a pre-existing verified intake even when it has only been projected until now.
    _, intake = _verified_intake(person.pk)
    if intake:
        original = effective_material_fields(intake)
        if number == _canonical(original.get("bank_account")):
            original_attachment = _attachment(intake)
            original_name = original.get("bank") or ""
            original_branch = original.get("bank_branch") or ""
            PersonBankAccountSource.objects.get_or_create(
                account=account,
                source_type="ONBOARDING_MATERIAL",
                source_record_key=f"onboarding-material:{intake.pk}",
                defaults={
                    "bank_name": original_name,
                    "branch_name": original_branch,
                    "attachment_reference": original_attachment,
                    "observed_at": intake.submitted_at,
                    "value_digest": _value_digest(
                        original_name, original_branch, original_attachment
                    ),
                },
            )
    reason = "同一卡号的银行或开户行来源不一致"
    if (
        any(
            (source.bank_name and source.bank_name != name)
            or (source.branch_name and source.branch_name != branch)
            for source in account.sources.all()
        )
        or (account.bank_name and account.bank_name != name)
        or (account.branch_name and account.branch_name != branch)
    ):
        account.state, account.conflict_reason = account.State.NEEDS_REVIEW, reason
        account.save(update_fields=["state", "conflict_reason", "updated_at"])
    return PersonBankAccountSource.objects.create(
        account=account,
        source_type="FEISHU_PERSONAL_APPROVAL",
        source_record_key=f"approval:{evidence.event_id}",
        bank_name=name,
        branch_name=branch,
        observed_at=evidence.effective_at,
        value_digest=_value_digest(name, branch, ""),
    )
