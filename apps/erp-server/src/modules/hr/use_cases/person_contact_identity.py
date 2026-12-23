"""Single authoritative read & encrypted identity sync for employee contact/ID fields.

Priority rules:
- ``mobile`` and ``address``:
  1. Approved Feishu ``PERSONAL_INFO_CHANGE`` ledger (``PersonInformationChange``)
  2. Verified onboarding material intake (``_verified_intake`` -> ``effective_material_fields``)
  3. Pending onboarding case's linked intake
     (``OnboardingMaterialReceipt`` -> ``OnboardingMaterialIntake``) and
     ``PendingOnboarding.details``
  4. Feishu personnel roster historical snapshot
     (``integration_services.personnel_contract_source``)
- ``id_number``:
  1. Single encrypted identity master (``PayrollPersonIdentity`` via ``payroll_services``)
  2. Verified onboarding material intake
  3. Pending onboarding case's linked intake and ``PendingOnboarding.details``
  4. Feishu personnel roster historical snapshot

All functions handling plaintext mobile numbers or ID numbers are decorated with
``@sensitive_variables()`` and never log plaintext PII or ciphertext.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from modules.payroll.models import PayrollPersonIdentity

from ..material_intake_form import effective_material_fields
from ..models import (
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PendingOnboarding,
    Person,
)
from .person_dossier import _verified_intake, _verified_intakes
from .personal_information import (
    approved_personal_information,
    approved_personal_information_by_person,
)

logger = logging.getLogger(__name__)


def _clean_text(value: object) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _mask_employee_no(employee_no: str | None) -> str:
    text = _clean_text(employee_no)
    if not text:
        return "-"
    if len(text) <= 4:
        return text[0] + "*" * (len(text) - 1)
    return f"{text[:3]}***{text[-2:]}"


@sensitive_variables()
def _extract_source_contact_identity(source: object) -> tuple[str, str, str]:
    if not isinstance(source, dict) or not isinstance(source.get("fields"), dict):
        return "", "", ""
    fields = source["fields"]
    mobile = _clean_text(
        fields.get("手机号") or fields.get("联系电话") or fields.get("当前联系电话")
    )
    id_number = _clean_text(fields.get("身份证号") or fields.get("证件号码"))
    address = _clean_text(
        fields.get("通讯地址") or fields.get("联系地址") or fields.get("当前联系地址")
    )
    return mobile, id_number, address


@sensitive_variables()
def _decrypt_identity_safe(identity: PayrollPersonIdentity | None, *, person_id: int) -> str:
    if identity is None:
        return ""
    from modules.payroll import services as payroll_services

    try:
        return _clean_text(payroll_services.decrypt_id_number(identity))
    except Exception:
        logger.warning(
            "person_identity_decrypt_fallback person_id=%s key_version=%s",
            person_id,
            getattr(identity, "id_number_key_version", ""),
        )
        return ""


@sensitive_variables()
def _pending_onboarding_contact_identity(
    onboarding: PendingOnboarding | None,
) -> tuple[str, str, str]:
    if onboarding is None:
        return "", "", ""
    mobile = ""
    id_number = ""
    address = ""
    receipt = (
        OnboardingMaterialReceipt.objects.filter(onboarding_id=onboarding.pk)
        .order_by("-pk")
        .first()
    )
    if receipt is not None:
        intake = (
            OnboardingMaterialIntake.objects.filter(receipt_id=receipt.pk).order_by("-pk").first()
        )
        if intake is not None:
            mat = effective_material_fields(intake)
            mobile = _clean_text(mat.get("phone"))
            id_number = _clean_text(mat.get("identity_number"))
            address = _clean_text(mat.get("address"))
    details = onboarding.details if isinstance(onboarding.details, dict) else {}
    mobile = mobile or _clean_text(details.get("mobile") or details.get("phone"))
    id_number = id_number or _clean_text(details.get("id_number") or details.get("identity_number"))
    address = address or _clean_text(details.get("address"))
    return mobile, id_number, address


@sensitive_variables()
def _batch_pending_onboarding_contacts(
    person_ids: list[int],
) -> dict[int, tuple[str, str, str]]:
    if not person_ids:
        return {}
    onboarding_by_person: dict[int, PendingOnboarding] = {}
    for row in PendingOnboarding.objects.filter(person_id__in=person_ids, status="ACTIVE").order_by(
        "person_id", "-pk"
    ):
        if row.person_id is not None and row.person_id not in onboarding_by_person:
            onboarding_by_person[row.person_id] = row
    if not onboarding_by_person:
        return {}

    onboarding_ids = [row.pk for row in onboarding_by_person.values()]
    receipt_by_onboarding: dict[int, int] = {}
    for receipt_id, onboarding_id in (
        OnboardingMaterialReceipt.objects.filter(onboarding_id__in=onboarding_ids)
        .order_by("onboarding_id", "-pk")
        .values_list("id", "onboarding_id")
    ):
        if onboarding_id is not None and onboarding_id not in receipt_by_onboarding:
            receipt_by_onboarding[onboarding_id] = receipt_id

    intake_by_receipt: dict[int, OnboardingMaterialIntake] = {}
    if receipt_by_onboarding:
        for intake in OnboardingMaterialIntake.objects.filter(
            receipt_id__in=list(receipt_by_onboarding.values())
        ).order_by("receipt_id", "-pk"):
            if intake.receipt_id is not None and intake.receipt_id not in intake_by_receipt:
                intake_by_receipt[intake.receipt_id] = intake

    result: dict[int, tuple[str, str, str]] = {}
    for pid, onboarding in onboarding_by_person.items():
        mobile = ""
        id_number = ""
        address = ""
        receipt_id = receipt_by_onboarding.get(onboarding.pk)
        intake = intake_by_receipt.get(receipt_id) if receipt_id is not None else None
        if intake is not None:
            mat = effective_material_fields(intake)
            mobile = _clean_text(mat.get("phone"))
            id_number = _clean_text(mat.get("identity_number"))
            address = _clean_text(mat.get("address"))
        details = onboarding.details if isinstance(onboarding.details, dict) else {}
        mobile = mobile or _clean_text(details.get("mobile") or details.get("phone"))
        id_number = id_number or _clean_text(
            details.get("id_number") or details.get("identity_number")
        )
        address = address or _clean_text(details.get("address"))
        result[pid] = (mobile, id_number, address)
    return result


@sensitive_variables()
def resolve_person_contact_identity(
    *,
    person: Person | None = None,
    onboarding: PendingOnboarding | None = None,
) -> dict[str, str]:
    """Resolve authoritative mobile, id_number, and address for a single person/onboarding."""
    from modules.integration import services as integration_services
    from modules.payroll import services as payroll_services

    mobile = ""
    id_number = ""
    address = ""
    person_id = getattr(person, "pk", None) if person is not None else None

    if person_id is not None:
        # 1a. Approved PERSONAL_INFO_CHANGE ledger for mobile & address
        approved_values, _, _ = approved_personal_information(person_id)
        if isinstance(approved_values, dict):
            mobile = _clean_text(approved_values.get("phone"))
            address = _clean_text(approved_values.get("address"))

        # 1b. Single encrypted identity master for id_number
        if payroll_services.payroll_identity_storage_ready():
            identity_row = PayrollPersonIdentity.objects.filter(person_id=person_id).first()
            id_number = _decrypt_identity_safe(identity_row, person_id=person_id)

        # 2. Verified onboarding material intake
        if not (mobile and id_number and address):
            dossier = _verified_intake(person_id)
            if dossier.intake is not None:
                mat = effective_material_fields(dossier.intake)
                mobile = mobile or _clean_text(mat.get("phone"))
                id_number = id_number or _clean_text(mat.get("identity_number"))
                address = address or _clean_text(mat.get("address"))

    # 3. Pending onboarding case's linked intake and details
    effective_onboarding = onboarding
    if (
        effective_onboarding is None
        and person_id is not None
        and not (mobile and id_number and address)
    ):
        effective_onboarding = (
            PendingOnboarding.objects.filter(person_id=person_id, status="ACTIVE")
            .order_by("-pk")
            .first()
        )
    if effective_onboarding is not None and not (mobile and id_number and address):
        p_mobile, p_id, p_addr = _pending_onboarding_contact_identity(effective_onboarding)
        mobile = mobile or p_mobile
        id_number = id_number or p_id
        address = address or p_addr

    # 4. Feishu personnel roster historical snapshot fallback
    if person_id is not None and not (mobile and id_number and address):
        try:
            source = integration_services.personnel_contract_source(person_id)
        except Exception:
            source = None
        s_mobile, s_id, s_addr = _extract_source_contact_identity(source)
        mobile = mobile or s_mobile
        id_number = id_number or s_id
        address = address or s_addr

    return {"mobile": mobile, "id_number": id_number, "address": address}


@sensitive_variables()
def resolve_people_contact_identities(person_ids: Iterable[int]) -> dict[int, dict[str, str]]:
    """Batched authoritative mobile, id_number, and address lookup without N+1 queries."""
    from modules.integration import services as integration_services
    from modules.payroll import services as payroll_services

    ids = sorted(
        {
            pid
            for pid in person_ids
            if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0
        }
    )
    if not ids:
        return {}

    approved_by_person = approved_personal_information_by_person(ids)
    intakes_by_person = _verified_intakes(ids)
    identities_by_person: dict[int, PayrollPersonIdentity] = {}
    if payroll_services.payroll_identity_storage_ready():
        identities_by_person = {
            row.person_id: row for row in PayrollPersonIdentity.objects.filter(person_id__in=ids)
        }

    result: dict[int, dict[str, str]] = {}
    incomplete_ids: list[int] = []
    for pid in ids:
        approved = approved_by_person.get(pid) or {}
        mobile = _clean_text(approved.get("phone"))
        address = _clean_text(approved.get("address"))
        id_number = _decrypt_identity_safe(identities_by_person.get(pid), person_id=pid)

        intake = intakes_by_person.get(pid)
        if intake is not None and not (mobile and id_number and address):
            mat = effective_material_fields(intake)
            mobile = mobile or _clean_text(mat.get("phone"))
            id_number = id_number or _clean_text(mat.get("identity_number"))
            address = address or _clean_text(mat.get("address"))

        result[pid] = {"mobile": mobile, "id_number": id_number, "address": address}
        if not (mobile and id_number and address):
            incomplete_ids.append(pid)

    if incomplete_ids:
        pending_contacts = _batch_pending_onboarding_contacts(incomplete_ids)
        still_missing: list[int] = []
        for pid in incomplete_ids:
            entry = result[pid]
            p_mobile, p_id, p_addr = pending_contacts.get(pid, ("", "", ""))
            entry["mobile"] = entry["mobile"] or p_mobile
            entry["id_number"] = entry["id_number"] or p_id
            entry["address"] = entry["address"] or p_addr
            if not (entry["mobile"] and entry["id_number"] and entry["address"]):
                still_missing.append(pid)

        for pid in still_missing:
            entry = result[pid]
            try:
                source = integration_services.personnel_contract_source(pid)
            except Exception:
                source = None
            s_mobile, s_id, s_addr = _extract_source_contact_identity(source)
            entry["mobile"] = entry["mobile"] or s_mobile
            entry["id_number"] = entry["id_number"] or s_id
            entry["address"] = entry["address"] or s_addr

    return result


@sensitive_variables()
def resolve_encrypted_person_id_number(person_id: int) -> str:
    """Read authoritative id_number strictly from PayrollPersonIdentity (or empty string)."""
    if not isinstance(person_id, int) or isinstance(person_id, bool) or person_id <= 0:
        return ""
    from modules.payroll import services as payroll_services

    if not payroll_services.payroll_identity_storage_ready():
        return ""
    identity_row = PayrollPersonIdentity.objects.filter(person_id=person_id).first()
    return _decrypt_identity_safe(identity_row, person_id=person_id)


@sensitive_variables()
def sync_person_identity_from_hr(
    *,
    person_id: int,
    id_number: str,
    actor=None,
    overwrite: bool = False,
) -> bool:
    """Safely sync HR-collected ID number into PayrollPersonIdentity using payroll_services."""
    if not isinstance(person_id, int) or isinstance(person_id, bool) or person_id <= 0:
        return False
    from modules.payroll import services as payroll_services

    canonical = payroll_services.canonical_id_number(id_number)
    if not canonical or not payroll_services.ID_CARD_PATTERN.fullmatch(canonical):
        return False
    if not payroll_services.payroll_identity_storage_ready():
        return False
    with transaction.atomic():
        if (
            not overwrite
            and PayrollPersonIdentity.objects.select_for_update()
            .filter(person_id=person_id)
            .exists()
        ):
            return False
        payroll_services.save_person_identity(
            person_id=person_id,
            id_number=canonical,
            actor=actor,
        )
    return True


@sensitive_variables()
def _valid_canonical_id(value: str | None) -> str:
    from modules.payroll import services as payroll_services

    canonical = payroll_services.canonical_id_number(value)
    if not canonical or not payroll_services.ID_CARD_PATTERN.fullmatch(canonical):
        return ""
    return canonical


@sensitive_variables()
def scan_or_backfill_person_identities(*, apply: bool = False) -> dict:
    """Scan internal people for identity master coverage and optionally backfill missing rows.

    Never returns plaintext names, mobiles, or ID numbers.
    """
    from modules.integration import services as integration_services
    from modules.payroll import services as payroll_services

    people = list(
        Person.objects.filter(person_type="INTERNAL")
        .order_by("pk")
        .values_list("pk", "employee_no")
    )
    person_ids = [pid for pid, _ in people]
    storage_ready = payroll_services.payroll_identity_storage_ready()
    existing_by_person = {
        row.person_id: row for row in PayrollPersonIdentity.objects.filter(person_id__in=person_ids)
    }
    intakes_by_person = _verified_intakes(person_ids)
    pending_contacts = _batch_pending_onboarding_contacts(person_ids)

    existing_count = 0
    backfillable_count = 0
    missing_count = 0
    conflict_count = 0
    applied_count = 0
    skipped_count = 0
    conflict_items: list[dict[str, object]] = []

    for pid, employee_no in people:
        existing = existing_by_person.get(pid)

        intake_id = ""
        intake = intakes_by_person.get(pid)
        if intake is not None:
            mat = effective_material_fields(intake)
            intake_id = _valid_canonical_id(mat.get("identity_number"))
        if not intake_id:
            _, p_id, _ = pending_contacts.get(pid, ("", "", ""))
            intake_id = _valid_canonical_id(p_id)

        try:
            source = integration_services.personnel_contract_source(pid)
        except Exception:
            source = None
        _, s_id, _ = _extract_source_contact_identity(source)
        roster_id = _valid_canonical_id(s_id)

        if existing is not None:
            existing_count += 1
            if storage_ready:
                intake_digest = (
                    payroll_services.id_number_digest_for_lookup(intake_id) if intake_id else None
                )
                roster_digest = (
                    payroll_services.id_number_digest_for_lookup(roster_id) if roster_id else None
                )
                if (intake_digest and intake_digest != existing.id_number_digest) or (
                    roster_digest and roster_digest != existing.id_number_digest
                ):
                    conflict_count += 1
                    conflict_items.append(
                        {
                            "person_id": pid,
                            "employee_no_masked": _mask_employee_no(employee_no),
                            "reason": "existing_mismatch",
                        }
                    )
            continue

        if intake_id and roster_id and intake_id != roster_id:
            conflict_count += 1
            conflict_items.append(
                {
                    "person_id": pid,
                    "employee_no_masked": _mask_employee_no(employee_no),
                    "reason": "source_mismatch",
                }
            )
            continue

        candidate_id = intake_id or roster_id
        if candidate_id:
            backfillable_count += 1
            if apply:
                if sync_person_identity_from_hr(
                    person_id=pid,
                    id_number=candidate_id,
                    actor=None,
                    overwrite=False,
                ):
                    applied_count += 1
                else:
                    skipped_count += 1
        else:
            missing_count += 1

    return {
        "mode": "apply" if apply else "dry-run",
        "storage_ready": storage_ready,
        "total_internal": len(people),
        "existing_count": existing_count,
        "backfillable_count": backfillable_count,
        "missing_count": missing_count,
        "conflict_count": conflict_count,
        "applied_count": applied_count,
        "skipped_count": skipped_count,
        "conflicts": conflict_items,
    }
