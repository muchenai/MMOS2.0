"""Durable approved facts; never change payment or production estimates."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from modules.integration import services as integration
from modules.integration.dto.finance_approval_source import FinanceApprovalSourceError
from modules.integration.models import FinanceApprovalRecord

from ..models import PartTimeApprovalCost, PartTimeApprovalCostProcessing

MAX_ATTEMPTS = 4
CLAIM_TTL = timedelta(minutes=5)


def _lock():
    from ..services import lock_finance_settlement

    lock_finance_settlement()


def _identity(snapshot):
    return {
        key: snapshot["source"][key]
        for key in ("app_id", "tenant_key", "approval_code", "instance_code")
    }


def _date(snapshot):
    stamp = snapshot.get("approved_at")
    if type(stamp) is not int or stamp <= 0:
        return None
    return datetime.fromtimestamp(stamp / 1000, tz=UTC).astimezone(ZoneInfo("Asia/Shanghai")).date()


def _adopt_fact(fact, snapshot):
    """Validate all immutable fields and persist only a missing native date."""
    day = _date(snapshot)
    if (
        fact.amount != Decimal(snapshot["approved_amount"])
        or fact.currency != snapshot["currency"]
        or fact.project_id != snapshot["project_id"]
        or fact.source_identity != _identity(snapshot)
        or fact.cost_date is not None
        and day is not None
        and fact.cost_date != day
    ):
        raise FinanceApprovalSourceError("part_time_cost_conflict")
    if fact.cost_date is None and day is not None:
        fact.cost_date = day
        fact.save(update_fields=["cost_date"])


@transaction.atomic
def _save_fact(record_id, generation, token):
    _lock()
    if not _owns(record_id, generation, token):
        return False
    snapshot = integration.part_time_source_snapshot(record_id, generation=generation)
    if not snapshot["eligible"]:
        raise FinanceApprovalSourceError("part_time_cost_ineligible")
    amount, currency = Decimal(snapshot["approved_amount"]), snapshot["currency"]
    if not amount.is_finite() or amount < 0 or not currency:
        raise FinanceApprovalSourceError("part_time_cost_ineligible")
    fact = PartTimeApprovalCost.objects.select_for_update().filter(record_id=record_id).first()
    day = _date(snapshot)
    if fact:
        _adopt_fact(fact, snapshot)
        return True
    PartTimeApprovalCost.objects.create(
        record_id=record_id,
        project_id=snapshot["project_id"],
        amount=amount,
        currency=currency,
        cost_date=day,
        generation=generation,
        source_identity=_identity(snapshot),
        source_digest=snapshot["digest"],
    )

    return True


def _owns(record_id, generation, token):
    return PartTimeApprovalCostProcessing.objects.filter(
        record_id=record_id, generation=generation, lease=token, state="PROCESSING"
    ).exists()


def _expire_exhausted(marker):
    if marker.state in {"QUEUED", "PROCESSING"}:
        marker.state, marker.error_code = "FAILED", "part_time_cost_exhausted"
        marker.lease = marker.lease_until = None
        marker.save()


@transaction.atomic
def _claim(record_id, generation):
    _lock()
    if not FinanceApprovalRecord.objects.filter(
        pk=record_id, approved_generation=generation
    ).exists():
        return None
    marker, _ = PartTimeApprovalCostProcessing.objects.get_or_create(
        record_id=record_id, defaults={"generation": generation}
    )
    previously_complete = marker.generation == generation and marker.state == "SUCCEEDED"
    if marker.generation > generation:
        return None
    if marker.generation != generation:
        marker.generation, marker.attempts = generation, 0
        marker.lease = marker.lease_until = None
    if marker.state == "PROCESSING" and marker.lease_until and marker.lease_until > timezone.now():
        return None
    # Committed facts can repair their marker after an interrupted last attempt;
    # exhausted fresh monetary processing is never entered again.
    adopt_only = marker.attempts >= MAX_ATTEMPTS
    if adopt_only and not (
        marker.error_code in {"", "part_time_cost_unavailable"}
        and PartTimeApprovalCost.objects.filter(record_id=record_id).exists()
    ):
        _expire_exhausted(marker)
        return None
    marker.state, marker.lease = "PROCESSING", uuid4()
    marker.lease_until = timezone.now() + CLAIM_TTL
    if not adopt_only:
        marker.attempts += 1
    marker.save()
    return marker.lease, adopt_only, previously_complete


@transaction.atomic
def _complete(record_id, generation, token, *, previously_complete):
    _lock()
    if not _owns(record_id, generation, token):
        return
    snapshot = integration.part_time_source_snapshot(record_id, generation=generation)
    fact = PartTimeApprovalCost.objects.select_for_update().get(record_id=record_id)
    if not snapshot["eligible"]:
        raise FinanceApprovalSourceError("part_time_cost_conflict")
    # Marker repair can adopt an older fact after the last attempt failed before
    # date enrichment. Persist that permitted supplement before declaring this
    # generation complete, in the same transaction as the completion marker.
    _adopt_fact(fact, snapshot)
    PartTimeApprovalCostProcessing.objects.filter(record_id=record_id, lease=token).update(
        state="SUCCEEDED",
        error_code="",
        attempts=0,
        lease=None,
        lease_until=None,
        updated_at=timezone.now(),
    )
    if not previously_complete:
        from ..services import invalidate_operating_sources

        # An adopted, formerly undated generation may have blocked every week.
        day = fact.cost_date if fact.generation == generation else None
        invalidate_operating_sources(fact.project_id, date_from=day, date_to=day)


def ensure_part_time_approval_cost(record_id, *, generation):
    """Reserve finite processing budget before any fresh monetary work."""
    claim = _claim(record_id, generation)
    if claim is None:
        return
    token, adopt_only, previously_complete = claim
    try:
        if not adopt_only and not _save_fact(record_id, generation, token):
            return
        _complete(record_id, generation, token, previously_complete=previously_complete)
    except Exception as exc:
        code = (
            exc.code
            if isinstance(exc, FinanceApprovalSourceError)
            else "part_time_cost_unavailable"
        )
        with transaction.atomic():
            _lock()
            changed = PartTimeApprovalCostProcessing.objects.filter(
                record_id=record_id, generation=generation, lease=token
            ).update(
                state="FAILED",
                error_code=code,
                lease=None,
                lease_until=None,
                updated_at=timezone.now(),
            )
            if changed and previously_complete:
                from ..services import invalidate_operating_sources

                fact = PartTimeApprovalCost.objects.filter(record_id=record_id).first()
                if fact:
                    invalidate_operating_sources(
                        fact.project_id, date_from=fact.cost_date, date_to=fact.cost_date
                    )


def part_time_cost_projection(record_ids):
    """Internal batch only; callers authorize source IDs before exposing values."""
    facts = {
        row.record_id: row for row in PartTimeApprovalCost.objects.filter(record_id__in=record_ids)
    }
    markers = {
        row.record_id: row
        for row in PartTimeApprovalCostProcessing.objects.filter(record_id__in=record_ids)
    }
    result = {}
    for record_id in record_ids:
        fact, marker = facts.get(record_id), markers.get(record_id)
        result[record_id] = {
            "status": "SUCCEEDED"
            if fact
            and not (
                marker
                and marker.error_code in {"part_time_cost_conflict", "part_time_source_stale"}
            )
            else ("PENDING" if marker.state in {"QUEUED", "PROCESSING"} else marker.state)
            if marker
            else "PENDING",
            "amount": str(fact.amount) if fact else None,
            "currency": fact.currency if fact else None,
            "project_id": fact.project_id if fact else None,
            "cost_date": fact.cost_date if fact else None,
            "error_code": marker.error_code if marker else "",
            "generation": fact.generation if fact else None,
        }
    return result


@transaction.atomic
def _queue_claim(record_id, generation):
    _lock()
    record = (
        FinanceApprovalRecord.objects.filter(pk=record_id, approved_generation=generation)
        .only("project_id", "approved_snapshot", "approval_type", "conclusion")
        .first()
    )
    if record is None:
        return False
    marker, created = PartTimeApprovalCostProcessing.objects.get_or_create(
        record_id=record_id, defaults={"generation": generation}
    )
    newly_queued = created or marker.generation != generation
    if marker.generation > generation:
        return False
    if marker.generation == generation:
        if marker.state == "SUCCEEDED":
            return False
        if marker.lease_until and marker.lease_until > timezone.now():
            return False
        if marker.attempts >= MAX_ATTEMPTS and not (
            marker.error_code in {"", "part_time_cost_unavailable"}
            and PartTimeApprovalCost.objects.filter(record_id=record_id).exists()
        ):
            _expire_exhausted(marker)
            return False
    else:
        marker.generation, marker.attempts = generation, 0
    marker.state, marker.lease = "QUEUED", uuid4()
    marker.lease_until = timezone.now() + CLAIM_TTL
    marker.save()
    if (
        newly_queued
        and record.project_id
        and record.approval_type == "PROJECT_PAYMENT"
        and record.conclusion == "APPROVED"
    ):
        from ..services import invalidate_operating_sources
        from .operations.approved_settlement import _approval_day

        stamp = record.approved_snapshot.get("application", {}).get("source_end_time")
        day = _approval_day(stamp)
        invalidate_operating_sources(record.project_id, date_from=day, date_to=day)
    return True


def queue_part_time_approval_cost(record_id, *, generation):
    from ..tasks import ensure_part_time_approval_cost_task

    if _queue_claim(record_id, generation):
        # A broker failure or lost delivery retains a recoverable expiring claim.
        transaction.on_commit(
            lambda: ensure_part_time_approval_cost_task.delay(record_id, generation=generation),
            robust=True,
        )


@transaction.atomic
def reset_part_time_cost_failures(record_id):
    """Trusted caller has already locked and authorized the approval snapshot."""
    _lock()
    PartTimeApprovalCostProcessing.objects.filter(record_id=record_id, state="FAILED").update(
        attempts=0,
        state="PENDING",
        error_code="",
        lease=None,
        lease_until=None,
        updated_at=timezone.now(),
    )


def recover_part_time_approval_costs(*, limit=100):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("invalid_limit")
    rows = (
        FinanceApprovalRecord.objects.filter(
            approval_type="PROJECT_PAYMENT", approved_generation__gt=0
        )
        .filter(
            Q(parttimeapprovalcostprocessing__isnull=True)
            | ~Q(parttimeapprovalcostprocessing__generation=F("approved_generation"))
            | Q(parttimeapprovalcostprocessing__lease_until__lte=timezone.now())
            | Q(parttimeapprovalcostprocessing__state="PENDING")
            | Q(
                parttimeapprovalcostprocessing__state="FAILED",
                parttimeapprovalcostprocessing__attempts__lt=MAX_ATTEMPTS,
            )
            | Q(
                parttimeapprovalcostprocessing__state="FAILED",
                parttimeapprovalcostprocessing__error_code="part_time_cost_unavailable",
                parttimeapprovalcost__isnull=False,
            )
        )
        .order_by("parttimeapprovalcostprocessing__updated_at", "pk")[:limit]
    )
    ids = list(rows.values_list("pk", "approved_generation"))
    for record_id, generation in ids:
        queue_part_time_approval_cost(record_id, generation=generation)
    return len(ids)
