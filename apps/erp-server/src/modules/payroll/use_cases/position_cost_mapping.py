"""Administrative, exact-name migration; never guesses an ambiguous company."""

import hashlib
import json
from collections import defaultdict

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.organization.models import Organization, Position

from ..models import PositionCostMappingRequest, PositionCostMappingTarget, PositionCostVersion
from .position_cost_access import cost_actor


def _preview():
    positions = list(
        Position.objects.order_by("pk").values(
            "pk",
            "position_name",
            "company_id",
            "company__organization_type",
            "status",
            "version",
            "updated_at",
        )
    )
    rows = list(
        PositionCostVersion.objects.order_by("pk").values(
            "pk",
            "position_id",
            "position_name",
            "effective_month",
            "daily_cost",
            "source_reference",
            "version",
            "deleted_at",
            "change_kind",
            "change_reference",
            "restores_id",
            "updated_at",
        )
    )
    digest = hashlib.sha256(
        json.dumps(
            {"positions": positions, "rows": rows},
            sort_keys=True,
            default=str,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    by_name = defaultdict(list)
    by_id = {selected["pk"]: selected for selected in positions}
    for selected in positions:
        by_name[selected["position_name"]].append(selected["pk"])
    occupied = {
        (row["position_id"], row["effective_month"])
        for row in rows
        if row["position_id"] and row["deleted_at"] is None
    }
    mappings, anomalies = [], []
    for row in rows:
        if row["position_id"] is not None or row["deleted_at"] is not None:
            continue
        candidates = by_name[row["position_name"]]
        reason = "no_position" if not candidates else "ambiguous_position"
        if len(candidates) == 1:
            key = (candidates[0], row["effective_month"])
            selected = by_id[candidates[0]]
            if selected["company_id"] is None:
                reason = "position_company_missing"
            elif selected["company__organization_type"] != "COMPANY":
                reason = "position_company_invalid"
            elif key not in occupied:
                mappings.append({"row_id": row["pk"], "position_id": candidates[0]})
                occupied.add(key)
                continue
            else:
                reason = "position_month_conflict"
        anomalies.append({"row_id": row["pk"], "reason": reason, "candidate_ids": candidates})
    return {"digest": digest, "mappings": mappings, "anomalies": anomalies}


def preview_position_cost_mapping(*, actor):
    actor = cost_actor(actor)
    if not actor.is_superuser:
        raise PermissionDenied
    return _preview()


@transaction.atomic
def apply_position_cost_mapping(*, actor, preview_digest):
    actor = cost_actor(actor, lock=True)
    if not actor.is_superuser:
        raise PermissionDenied
    with connection.cursor() as cursor:
        # Serialize legacy imports, absent keys and catalogue changes until commit.
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [7163820051])
        for model, mode in (
            (Organization, "SHARE"),
            (Position, "SHARE"),
            (PositionCostVersion, "SHARE ROW EXCLUSIVE"),
        ):
            cursor.execute(
                f"LOCK TABLE {connection.ops.quote_name(model._meta.db_table)} IN {mode} MODE"
            )
    preview = _preview()
    if preview_digest != preview["digest"]:
        raise ValueError("Mapping preview changed; preview again")
    for item in preview["mappings"]:
        PositionCostVersion.objects.filter(pk=item["row_id"]).update(
            position_id=item["position_id"],
            version=F("version") + 1,
            updated_at=timezone.now(),
        )
    if preview["mappings"]:
        request = PositionCostMappingRequest.objects.create(digest=preview["digest"])
        identities = []
        for item in preview["mappings"]:
            row = PositionCostVersion.objects.select_related("position").get(pk=item["row_id"])
            end = (
                PositionCostVersion.objects.filter(
                    position_id=row.position_id,
                    deleted_at__isnull=True,
                    effective_month__gt=row.effective_month,
                )
                .order_by("effective_month")
                .values_list("effective_month", flat=True)
                .first()
            )
            PositionCostMappingTarget.objects.create(
                request=request,
                position_id=row.position_id,
                company_id=row.position.company_id,
                month=row.effective_month,
                end=end,
            )
            identities.append(
                {
                    "position_id": row.position_id,
                    "company_id": row.position.company_id,
                    "month": row.effective_month.isoformat(),
                }
            )
        transaction.on_commit(lambda: _handoff_mapping(preview["digest"], identities, 1))
    result = {
        "mapped_count": len(preview["mappings"]),
        "anomaly_count": len(preview["anomalies"]),
        "digest": preview["digest"],
    }
    if result["mapped_count"]:
        record_business_operation(
            actor=actor,
            action="position_cost_mapping.applied",
            object_type="position_cost_mapping",
            object_id=preview["mappings"][0]["row_id"],
            after=result,
        )
    return result


def _handoff_mapping(digest, mappings, generation):
    import logging

    from modules.annotation import services

    try:
        services.invalidate_position_cost_mapping(
            mapping_digest=digest, mappings=mappings, generation=generation
        )
    except Exception:
        logging.getLogger(__name__).warning("Position cost mapping finalization failed")
        try:
            record_position_cost_mapping_failure(mapping_digest=digest, generation=generation)
        except Exception:
            logging.getLogger(__name__).warning("Position cost mapping failure status pending")


def position_cost_mapping_intent(*, mapping_digest, lock=False):
    rows = PositionCostMappingRequest.objects
    if lock:
        rows = rows.select_for_update()
    request = rows.get(digest=mapping_digest)
    targets = list(
        request.targets.order_by("position_id", "month").values(
            "position_id", "company_id", "month", "end"
        )
    )
    return {
        "digest": request.digest,
        "status": request.status,
        "generation": request.generation,
        "targets": targets,
    }


def finish_position_cost_mapping_intent(*, mapping_digest, generation):
    return bool(
        PositionCostMappingRequest.objects.filter(
            digest=mapping_digest, generation=generation, status__in=["PENDING", "FINALIZED"]
        ).update(status="FINALIZED")
    )


def pending_position_cost_mapping_intents(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError("Invalid batch limit")
    return list(
        PositionCostMappingRequest.objects.filter(status="PENDING")
        .order_by("pk")
        .values_list("digest", flat=True)[:limit]
    )


@transaction.atomic
def record_position_cost_mapping_failure(*, mapping_digest, generation):
    request = PositionCostMappingRequest.objects.select_for_update().get(digest=mapping_digest)
    if request.status != "PENDING" or request.generation != generation:
        return
    request.attempts = min(request.attempts + 1, 3)
    request.error_code = "FINALIZATION_FAILED"
    if request.attempts >= 3:
        request.status = "FAILED"
    request.save(update_fields=["attempts", "error_code", "status"])


@transaction.atomic
def retry_position_cost_mapping_finalization(*, actor, mapping_digest):
    from django.core.exceptions import PermissionDenied

    from .position_cost_access import cost_actor

    actor = cost_actor(actor, lock=True)
    if not actor.is_superuser:
        raise PermissionDenied
    request = PositionCostMappingRequest.objects.select_for_update().get(digest=mapping_digest)
    if request.status != "FAILED":
        raise ValueError("Mapping does not need retry")
    request.status = "PENDING"
    request.generation += 1
    request.attempts = 0
    request.error_code = ""
    request.save(update_fields=["status", "generation", "attempts", "error_code"])
    mappings = [
        dict(position_id=row.position_id, company_id=row.company_id, month=row.month.isoformat())
        for row in request.targets.order_by("position_id", "month")
    ]
    transaction.on_commit(lambda: _handoff_mapping(mapping_digest, mappings, request.generation))
    return {"status": "PENDING"}


@transaction.atomic
def retry_position_cost_identity_job(*, actor, kind, identity):
    """Administrative retry of trusted mapping/cutover membership only."""
    from django.core.exceptions import PermissionDenied

    from modules.annotation import services as annotation

    from .position_cost_access import cost_actor

    actor = cost_actor(actor, lock=True)
    if not actor.is_superuser:
        raise PermissionDenied
    if kind not in {"MAPPING", "CUTOVER"}:
        raise ValueError("Invalid identity job kind")
    if (
        kind == "MAPPING"
        and not PositionCostMappingRequest.objects.filter(
            digest=identity, status="FINALIZED"
        ).exists()
    ):
        raise ValueError("Mapping intent not finalized")
    return annotation.retry_position_cost_identity_job(kind=kind, identity=identity)
