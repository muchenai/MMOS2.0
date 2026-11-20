"""Idempotent source coordinates, protected observations, and independent matching."""

from collections import defaultdict
from dataclasses import asdict
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from modules.audit.services import record_business_operation
from modules.integration import services as integration
from modules.integration.models import PartTimeAttachmentArchive
from modules.organization.services import lock_structure_mutation

from ..models import PartTimeSettlementImport, PartTimeSettlementLine
from .part_time_settlement_identity import (
    protect_identity,
    resolve_identity,
    reveal_identity,
    validate_identity_integrity,
)
from .part_time_settlement_parser import parse_settlement_workbook

PARSED_STATES = {"PARSED", "PARTIAL", "FORMAT_ERROR"}


def _error_code(error, fallback):
    known = {
        "identity_keys_unavailable",
        "identity_key_unavailable",
        "identity_lookup_key_changed",
        "identity_line_digest_mismatch",
    }
    return str(error) if isinstance(error, ValueError) and str(error) in known else fallback


def reset_part_time_import_failures(record_id):
    """Reset failed/expired stages only, retaining successful source evidence."""
    rows = PartTimeSettlementImport.objects.filter(attachment__record_id=record_id)
    now = timezone.now()
    count = rows.filter(
        Q(state__in=["FAILED", "EXHAUSTED"]) | Q(state="PARSING", parse_lease_until__lte=now)
    ).update(state="PENDING", attempts=0, error_code="", parse_lease=None, parse_lease_until=None)
    count += rows.filter(
        Q(match_state__in=["FAILED", "EXHAUSTED"])
        | Q(match_state="RUNNING", match_lease_until__lte=now)
    ).update(
        match_state="PENDING",
        match_attempts=0,
        match_error_code="",
        match_lease=None,
        match_lease_until=None,
    )
    return count


@sensitive_variables()
def import_part_time_attachment(record_id, attachment_id, *, generation):
    archive = PartTimeAttachmentArchive.objects.get(
        record_id=record_id, occurrence_key=attachment_id, state="ARCHIVED"
    )
    batch, _ = PartTimeSettlementImport.objects.get_or_create(
        attachment=archive, defaults={"generation": generation}
    )
    token = uuid4()
    with transaction.atomic():
        batch = PartTimeSettlementImport.objects.select_for_update().get(pk=batch.pk)
        parse_needed = batch.state not in PARSED_STATES
        if parse_needed:
            now = timezone.now()
            if batch.parse_lease_until and batch.parse_lease_until > now:
                return
            if batch.attempts >= 4:
                batch.state, batch.error_code = "EXHAUSTED", "part_time_parse_exhausted"
                batch.parse_lease = batch.parse_lease_until = None
                batch.save()
                return
            batch.state, batch.parse_lease = "PARSING", token
            batch.parse_lease_until = now + timedelta(minutes=5)
            batch.attempts += 1
            batch.save()
    if parse_needed:
        try:
            content = integration.read_part_time_attachment(
                record_id, attachment_id, generation=generation
            )
            parsed = parse_settlement_workbook(content)
            protected = {
                row.row_number: protect_identity(row.identity_number) for row in parsed.identities
            }
            with transaction.atomic():
                integration.part_time_source_snapshot(record_id, generation=generation)
                batch = PartTimeSettlementImport.objects.select_for_update().get(pk=batch.pk)
                if batch.parse_lease != token:
                    return
                money = {line.row_number: line for line in parsed.lines}
                for observation in parsed.identities:
                    cipher, key, digest, mask = protected[observation.row_number]
                    line = money.get(observation.row_number)
                    PartTimeSettlementLine.objects.get_or_create(
                        import_batch=batch,
                        sheet_name=parsed.sheet_name,
                        row_number=observation.row_number,
                        defaults={
                            "name": observation.name,
                            "identity_ciphertext": cipher,
                            "identity_key_version": key,
                            "identity_digest": digest,
                            "identity_mask": mask,
                            "amount": line.amount if line else None,
                            "remark": line.remark if line else "",
                        },
                    )
                batch.state = (
                    "PARSED"
                    if not parsed.issues
                    else "PARTIAL"
                    if parsed.identities
                    else "FORMAT_ERROR"
                )
                batch.identity_scan_complete = parsed.identity_scan_complete
                batch.issues = [asdict(issue) for issue in parsed.issues]
                batch.detail_total = (
                    sum((line.amount for line in parsed.lines), Decimal("0"))
                    if parsed.lines and not parsed.issues
                    else None
                )
                batch.generation, batch.error_code = generation, ""
                batch.parse_lease = batch.parse_lease_until = None
                batch.save()
        except Exception as error:
            PartTimeSettlementImport.objects.filter(pk=batch.pk, parse_lease=token).update(
                state="FAILED",
                error_code=_error_code(error, "part_time_import_failed"),
                parse_lease=None,
                parse_lease_until=None,
            )
            return
    _match_batch(batch.pk, record_id, generation)


def _match_batch(batch_id, record_id, generation):
    token = uuid4()
    with transaction.atomic():
        batch = PartTimeSettlementImport.objects.select_for_update().get(pk=batch_id)
        now = timezone.now()
        if batch.match_lease_until and batch.match_lease_until > now:
            return
        if batch.match_attempts >= 4:
            batch.match_state, batch.match_error_code = "EXHAUSTED", "part_time_match_exhausted"
            batch.match_lease = batch.match_lease_until = None
            batch.save()
            return
        batch.match_state, batch.match_lease = "RUNNING", token
        # Earlier imports used error_code for both stages. A retained parsed state
        # is authoritative evidence that such a marker belongs to matching.
        batch.error_code = ""
        batch.match_lease_until = now + timedelta(minutes=5)
        batch.match_attempts += 1
        batch.save()
    try:
        match_part_time_settlement_people(record_id, generation=generation)
    except Exception as error:
        PartTimeSettlementImport.objects.filter(pk=batch_id, match_lease=token).update(
            match_state="FAILED",
            match_error_code=_error_code(error, "part_time_match_failed"),
            match_lease=None,
            match_lease_until=None,
        )
        return
    PartTimeSettlementImport.objects.filter(pk=batch_id, match_lease=token).update(
        match_state="SUCCEEDED",
        match_error_code="",
        match_attempts=0,
        match_lease=None,
        match_lease_until=None,
        generation=generation,
    )


@transaction.atomic
@sensitive_variables()
def match_part_time_settlement_people(record_id, *, generation):
    lock_structure_mutation()
    snapshot = integration.part_time_source_snapshot(record_id, generation=generation)
    if snapshot["status"] != "APPROVED":
        return
    expected = {item["occurrence_key"] for item in snapshot["attachments"]}
    batches = list(
        PartTimeSettlementImport.objects.filter(
            attachment__record_id=record_id, attachment__occurrence_key__in=expected
        )
    )
    complete = (
        snapshot["completeness"].get("attachments", False)
        and len(batches) == len(expected)
        and all(batch.identity_scan_complete and batch.state in PARSED_STATES for batch in batches)
    )
    lines = list(
        PartTimeSettlementLine.objects.select_for_update()
        .filter(import_batch__in=batches)
        .order_by("pk")
    )
    identities = defaultdict(set)
    for line in lines:
        identities[line.name].add(line.identity_digest)
    for line in lines:
        if line.subject_id:
            continue
        value = reveal_identity(line.identity_ciphertext, line.identity_key_version)
        validate_identity_integrity(value, persisted_digest=line.identity_digest)
        subject = resolve_identity(
            line.name, value, complete=complete, ambiguous=len(identities[line.name]) != 1
        )
        if subject:
            line.subject, line.match_status = subject, "MATCHED"
            line.version += 1
            line.save(update_fields=["subject", "match_status", "version"])
            record_business_operation(
                actor=None,
                action="part_time_identity.matched",
                object_type="part_time_identity",
                object_id=line.pk,
                after={"version": line.version, "subject_id": subject.pk, "result": "SUCCEEDED"},
            )
