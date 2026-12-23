"""Freeze the actual source and confirmed salary unit without guessing legacy JSON."""

import hashlib
import json
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.integration.services import personnel_contract_source

from ..material_intake_form import effective_material_fields
from .person_contact_identity import resolve_person_contact_identity
from .person_dossier import _verified_intake


def salary_basis_digest(salary):
    return hashlib.sha256(
        json.dumps(
            {
                key: salary.get(key)
                for key in ("amount", "unit", "source_record_id", "mapping_digest")
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()


@sensitive_variables()
def signing_context(person, details, reference, *, require_company=True):
    if require_company and (
        str(person.company_id) != str(getattr(settings, "FADADA_RENEWAL_COMPANY_ID", ""))
        or person.company is None
    ):
        raise HttpError(409, "重庆沐晨续签主体映射尚未核实")
    source = personnel_contract_source(person.pk)
    values = source["fields"] if source and isinstance(source.get("fields"), dict) else {}
    _, intake = _verified_intake(person.pk)
    material = dict(effective_material_fields(intake)) if intake else {}
    resolved = resolve_person_contact_identity(person=person, onboarding=None)
    if resolved["mobile"]:
        material["phone"] = resolved["mobile"]
    if resolved["address"]:
        material["address"] = resolved["address"]
    if resolved["id_number"]:
        material["identity_number"] = resolved["id_number"]
    return {
        "config": {
            "openCorpId": settings.FADADA_OPEN_CORP_ID,
            "ownerOpenId": settings.FADADA_OWNER_OPEN_ID or settings.FADADA_OPEN_CORP_ID,
            "signing_company": person.company.organization_name if person.company else None,
        },
        "person": {
            "id": person.pk,
            "employee_no": person.employee_no,
            "name": person.name,
            "employment_type": person.employment_type,
            "department_name": person.organization.organization_name if person.organization else "",
            "position_name": person.position.position_name if person.position else "",
            "work_location": person.work_location_ref.name
            if person.work_location_ref
            else person.work_location,
        },
        "renewal": {
            key: details.get(key)
            for key in ("renewal_type", "renewal_starts_on", "renewal_ends_on")
        }
        | {"reference": reference},
        "salary": details.get("salary_snapshot") or {},
        "source": values,
        "materials": material,
        "provenance": {
            "source_record_id": source["source_record_id"],
            "mapping_digest": source["mapping_digest"],
            "read_at": source["read_at"],
        }
        if source
        else {},
        "material_version": {"id": intake.pk, "submitted_at": intake.submitted_at.isoformat()}
        if intake
        else None,
    }


@sensitive_variables()
def current_salary(person):
    source = personnel_contract_source(person.pk)
    unit = getattr(settings, "HR_RENEWAL_SALARY_UNIT", "")
    if source is None or unit != "元/天":
        raise HttpError(409, "现有日薪标准或计薪单位尚未核实，请联系人事补齐来源")
    amount = salary_amount(source["fields"].get("薪资"))
    return {
        "amount": amount,
        "unit": unit,
        "source_record_id": source["source_record_id"],
        "mapping_digest": source["mapping_digest"],
        "source_read_at": source["read_at"],
        "captured_at": timezone.now().isoformat(),
    }


@sensitive_variables()
def salary_amount(raw):
    try:
        if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
            raise ValueError
        amount = Decimal(str(raw))
        if (
            not amount.is_finite()
            or amount < 0
            or amount > Decimal("999999999999.99")
            or amount != amount.quantize(Decimal(".01"))
        ):
            raise ValueError
    except (ValueError, InvalidOperation):
        raise HttpError(409, "现有日薪标准缺失或存在歧义，请联系人事核对") from None
    return format(amount, ".2f")
