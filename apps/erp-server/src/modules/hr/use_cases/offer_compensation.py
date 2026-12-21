"""MMOS 2.18.0 闭环 B：Offer 薪酬清洗快照落库与入职单镜像。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from ..models import OfferCompensationSnapshot, PendingOnboarding


def _decimal_str(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"{Decimal(str(value)).quantize(Decimal('0.01')):.2f}"


def serialize_offer_compensation_snapshot(snapshot: OfferCompensationSnapshot) -> dict[str, Any]:
    return {
        "recruitment_number": snapshot.recruitment_number,
        "feishu_record_id": snapshot.feishu_record_id,
        "approval_status": snapshot.approval_status,
        "source_created_at": (
            snapshot.source_created_at.isoformat() if snapshot.source_created_at else None
        ),
        "department_label": snapshot.department_label,
        "employment_nature": snapshot.employment_nature,
        "position_category": snapshot.position_category,
        "position_title": snapshot.position_title,
        "grade_level": snapshot.grade_level,
        "regular_p": _decimal_str(snapshot.regular_p),
        "regular_a": _decimal_str(snapshot.regular_a),
        "regular_m": _decimal_str(snapshot.regular_m),
        "regular_base_salary": _decimal_str(snapshot.regular_base_salary),
        "performance_v_raw": snapshot.performance_v_raw,
        "probation_p": _decimal_str(snapshot.probation_p),
        "probation_a": _decimal_str(snapshot.probation_a),
        "probation_m": _decimal_str(snapshot.probation_m),
        "probation_base_salary": _decimal_str(snapshot.probation_base_salary),
        "inferred_pay_unit": snapshot.inferred_pay_unit,
        "probation_salary_raw": snapshot.probation_salary_raw,
        "regular_salary_raw": snapshot.regular_salary_raw,
        "salary_parse_error": snapshot.salary_parse_error,
        "synced_at": snapshot.synced_at.isoformat() if snapshot.synced_at else None,
        "updated_at": snapshot.updated_at.isoformat() if snapshot.updated_at else None,
    }


@sensitive_variables()
@transaction.atomic
def apply_offer_compensation_snapshots(records: list[dict[str, Any]]) -> dict[str, int]:
    """Upsert approved Offer compensation snapshots and mirror into PendingOnboarding.details."""

    synced = 0
    parse_errors = 0
    mirrored_onboardings = 0
    now = timezone.now()
    snapshots_by_rn: dict[str, OfferCompensationSnapshot] = {}

    for rec in records:
        rn = str(rec.get("recruitment_number") or "").strip()
        if not rn or rec.get("approval_status") != "通过":
            continue
        defaults = {
            "feishu_record_id": str(rec.get("feishu_record_id") or "")[:128],
            "approval_status": "通过",
            "source_created_at": rec.get("source_created_at"),
            "department_label": str(rec.get("department_label") or "")[:128],
            "employment_nature": str(rec.get("employment_nature") or "")[:64],
            "position_category": str(rec.get("position_category") or "")[:128],
            "position_title": str(rec.get("position_title") or "")[:128],
            "grade_level": str(rec.get("grade_level") or "")[:64],
            "regular_p": rec.get("regular_p"),
            "regular_a": rec.get("regular_a"),
            "regular_m": rec.get("regular_m"),
            "regular_base_salary": rec.get("regular_base_salary"),
            "performance_v_raw": str(rec.get("performance_v_raw") or "")[:255],
            "probation_p": rec.get("probation_p"),
            "probation_a": rec.get("probation_a"),
            "probation_m": rec.get("probation_m"),
            "probation_base_salary": rec.get("probation_base_salary"),
            "inferred_pay_unit": str(rec.get("inferred_pay_unit") or "")[:24],
            "probation_salary_raw": str(rec.get("probation_salary_raw") or "")[:255],
            "regular_salary_raw": str(rec.get("regular_salary_raw") or "")[:255],
            "salary_parse_error": str(rec.get("salary_parse_error") or "")[:255],
            "raw_payload": rec.get("raw_payload")
            if isinstance(rec.get("raw_payload"), dict)
            else {},
            "synced_at": now,
        }
        snapshot, _ = OfferCompensationSnapshot.objects.update_or_create(
            recruitment_number=rn,
            defaults=defaults,
        )
        snapshots_by_rn[rn] = snapshot
        synced += 1
        if snapshot.salary_parse_error:
            parse_errors += 1

    if snapshots_by_rn:
        matching_cases = PendingOnboarding.objects.select_for_update().filter(
            status="ACTIVE",
            details__recruitment_number__in=list(snapshots_by_rn.keys()),
        )
        for case in matching_cases:
            details = case.details if isinstance(case.details, dict) else {}
            rn = str(details.get("recruitment_number") or "").strip()
            snap = snapshots_by_rn.get(rn)
            if snap is None:
                continue
            mirrored = serialize_offer_compensation_snapshot(snap)
            if details.get("offer_compensation_snapshot") != mirrored:
                case.details = {**details, "offer_compensation_snapshot": mirrored}
                case.save(update_fields=["details", "updated_at"])
                mirrored_onboardings += 1

    return {
        "synced": synced,
        "parse_errors": parse_errors,
        "mirrored_onboardings": mirrored_onboardings,
    }
