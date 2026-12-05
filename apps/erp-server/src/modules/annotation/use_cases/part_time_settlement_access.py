"""Module-scoped projections and explicit audited identity actions."""

import hashlib
import json

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.iam.services import (
    finance_field_access,
    part_time_settlement_actor,
    part_time_settlement_all_allowed,
)
from modules.integration import services as integration
from modules.organization.services import lock_structure_mutation

from ..models import (
    ExternalWorkSubject,
    PartTimeIdentity,
    PartTimeIdentityLink,
    PartTimeSettlementLine,
)
from .part_time_settlement_identity import (
    bind_identity,
    canonical_subject,
    protect_identity,
    reveal_identity,
    validate_identity_integrity,
)


def part_time_settlement_records(actor, *, write=False):
    return integration.part_time_settlement_records(actor, write=write)


def part_time_settlement_rows(actor):
    return PartTimeSettlementLine.objects.filter(
        import_batch__attachment__record__in=part_time_settlement_records(actor)
    )


def _require_attachment_field_access(actor):
    if integration.part_time_settlement_is_finance(actor) and not part_time_settlement_all_allowed(
        actor
    ):
        fields = finance_field_access(actor, "finance_approval")
        if fields["approval_type"]["read"] != "full" or fields["attachments"]["read"] != "full":
            raise PermissionDenied


def _audit(actor, line, action, result):
    record_business_operation(
        actor=actor,
        action="part_time_identity." + action,
        object_type="part_time_identity",
        object_id=line.pk,
        after={"result": result, "version": line.version, "subject_id": line.subject_id},
    )


@sensitive_variables()
def reveal_part_time_identity(actor, line_id):
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    line = get_object_or_404(part_time_settlement_rows(actor), pk=line_id)
    value = reveal_identity(line.identity_ciphertext, line.identity_key_version)
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    get_object_or_404(part_time_settlement_rows(actor), pk=line_id)
    _audit(actor, line, "revealed", "SUCCEEDED")
    return {"id": line.pk, "identity_number": value}


def part_time_settlement_candidates(actor, line_id):
    actor = part_time_settlement_actor(actor, capability="link_part_time_settlement_person")
    _require_attachment_field_access(actor)
    line = get_object_or_404(
        PartTimeSettlementLine.objects.filter(
            import_batch__attachment__record__in=part_time_settlement_records(actor, write=True)
        ),
        pk=line_id,
    )
    return [
        {"id": row.pk, "subject_code": row.subject_code, "name": row.display_name}
        for row in ExternalWorkSubject.objects.filter(
            display_name=line.name, merged_into__isnull=True
        ).exclude(identity_status="MERGED")
    ]


@sensitive_variables()
def link_part_time_settlement_person(actor, line_id, data):
    actor = part_time_settlement_actor(actor, capability="link_part_time_settlement_person")
    _require_attachment_field_access(actor)
    records = part_time_settlement_records(actor, write=True)
    line = get_object_or_404(
        PartTimeSettlementLine.objects.filter(import_batch__attachment__record__in=records),
        pk=line_id,
    )
    try:
        return _link(actor, line, data)
    except (HttpError, ValueError, IntegrityError):
        _audit(actor, line, "linked", "FAILED")
        raise HttpError(409, "人员关联冲突") from None


@transaction.atomic
def _link(actor, line, data):
    if (
        set(data)
        != {"subject_id", "confirmed", "confirmation_result", "version", "idempotency_key"}
        or data["confirmed"] is not True
        or (
            data["subject_id"] is not None
            and (type(data["subject_id"]) is not int or data["subject_id"] < 1)
        )
        or not isinstance(data["confirmation_result"], str)
        or not 1 <= len(data["confirmation_result"].strip()) <= 1000
        or not isinstance(data["idempotency_key"], str)
        or not 1 <= len(data["idempotency_key"]) <= 128
    ):
        raise HttpError(422, "关联参数无效")
    # Shared registry/structure mutation precedes source/config and identity rows.
    record = line.import_batch.attachment.record
    lock_structure_mutation()
    integration.part_time_source_snapshot(record.pk, generation=record.approved_generation)
    actor = part_time_settlement_actor(actor, capability="link_part_time_settlement_person")
    _require_attachment_field_access(actor)
    get_object_or_404(part_time_settlement_records(actor, write=True), pk=record.pk)
    line = PartTimeSettlementLine.objects.select_for_update().get(pk=line.pk)
    value = reveal_identity(line.identity_ciphertext, line.identity_key_version)
    validate_identity_integrity(value, persisted_digest=line.identity_digest)
    request_hash = hashlib.sha256(
        json.dumps({"line_id": line.pk, **data}, sort_keys=True).encode()
    ).hexdigest()
    previous = PartTimeIdentityLink.objects.filter(
        actor=actor, idempotency_key=data["idempotency_key"]
    ).first()
    if previous:
        if previous.request_hash != request_hash:
            raise HttpError(409, "幂等键已使用")
        _audit(actor, line, "linked", "REPLAYED")
        return {"id": line.pk, "subject_id": previous.subject_id}
    if type(data["version"]) is not int or data["version"] != line.version:
        raise HttpError(409, "记录已更新")
    occupied = (
        PartTimeIdentity.objects.select_related("subject")
        .filter(identity_digest=line.identity_digest)
        .first()
    )
    if data["subject_id"] is None:
        if occupied:
            raise HttpError(409, "证件已关联")
        from ..services import create_external_subject

        target = create_external_subject(line.name, source_system="PART_TIME_SETTLEMENT")
    else:
        target = canonical_subject(get_object_or_404(ExternalWorkSubject, pk=data["subject_id"]))
    if occupied and canonical_subject(occupied.subject).pk != target.pk:
        raise HttpError(409, "证件已关联")
    bind_identity(target, value)
    line.subject, line.match_status = target, "MATCHED"
    line.version += 1
    line.save(update_fields=["subject", "match_status", "version"])
    confirmation = protect_identity(data["confirmation_result"].strip())
    PartTimeIdentityLink.objects.create(
        actor=actor,
        line=line,
        subject=target,
        idempotency_key=data["idempotency_key"],
        request_hash=request_hash,
        confirmation_ciphertext=confirmation[0],
        confirmation_key_version=confirmation[1],
    )
    _audit(actor, line, "linked", "SUCCEEDED")
    return {"id": line.pk, "subject_id": target.pk}


@sensitive_variables()
def reveal_part_time_confirmation(actor, link_id):
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    link = get_object_or_404(
        PartTimeIdentityLink.objects.filter(line__in=part_time_settlement_rows(actor)), pk=link_id
    )
    value = (
        reveal_identity(link.confirmation_ciphertext, link.confirmation_key_version)
        if link.confirmation_ciphertext
        else ""
    )
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    get_object_or_404(
        PartTimeIdentityLink.objects.filter(line__in=part_time_settlement_rows(actor)), pk=link_id
    )
    _audit(actor, link.line, "revealed", "SUCCEEDED")
    return {"id": link.pk, "confirmation_result": value}


@sensitive_variables()
def reveal_part_time_remark(actor, line_id):
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    line = get_object_or_404(part_time_settlement_rows(actor), pk=line_id)
    value = line.remark
    actor = part_time_settlement_actor(actor, capability="reveal_part_time_identity")
    _require_attachment_field_access(actor)
    get_object_or_404(part_time_settlement_rows(actor), pk=line_id)
    _audit(actor, line, "revealed", "SUCCEEDED")
    return {"id": line.pk, "remark": value}
