"""验收原单税额的确认、更正与历史补录。"""

from decimal import Decimal

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from erp_server.business import validated
from modules.iam.services import project_reviewer_eligible

from ..acceptance_schemas import AcceptanceTaxCorrection
from ..models.acceptance import AcceptanceBatch, AcceptanceStatus
from .access import project_for_actor
from .settlement_access import operation_allowed


def validate_tax(basis, tax, amount, *, required=False):
    if basis is None:
        if required:
            raise HttpError(422, "请确认原单是否含税，并填写含税批次的实际税额")
        if tax is not None:
            raise HttpError(422, "请先选择原单是否含税，再填写本批实际税额")
        return
    if basis == "INCLUSIVE":
        if amount == 0:
            if tax is None or tax != 0:
                raise HttpError(422, "零元含税验收的实际税额须为 0")
            return
        if tax is None or not 0 <= tax < amount:
            raise HttpError(422, "本批实际税额须大于等于零且小于原单金额")
        return
    if basis == "EXCLUSIVE":
        if tax is not None:
            if tax < 0:
                raise HttpError(422, "本批实际税额不能为负数")
            if tax > amount:
                raise HttpError(422, "本批实际税额不能超过原单验收金额")
        return
    raise HttpError(422, "原单是否含税选项不合法")


def tax_intent_hashes(data):
    """Use cents going forward, but recognize old hashes for equivalent 6, 6.0 and 6.00."""
    from .quotations import fingerprint

    tax = data.get("tax_amount")
    if tax is None:
        return (fingerprint(data),)
    return tuple(
        fingerprint({**data, "tax_amount": tax.quantize(scale)})
        for scale in (Decimal("0.01"), Decimal("0.1"), Decimal("1"))
        if tax == tax.quantize(scale)
    )


def review_tax(batch, data):
    basis, tax = data.get("tax_basis"), data.get("tax_amount")
    if basis is None and tax is None:
        basis, tax = batch.tax_basis, batch.tax_amount
    validate_tax(basis, tax, batch.amount, required=True)
    return basis, tax


def tax_snapshot(batch):
    net = None
    if batch.tax_confirmed_at and batch.tax_basis:
        net = batch.amount if batch.tax_basis == "EXCLUSIVE" else batch.amount - batch.tax_amount
    return {
        "tax_basis": batch.tax_basis,
        "tax_amount": str(batch.tax_amount) if batch.tax_amount is not None else None,
        "net_amount": str(net) if net is not None else None,
        "tax_confirmed_by_id": batch.tax_confirmed_by_id,
        "tax_confirmed_at": batch.tax_confirmed_at.isoformat() if batch.tax_confirmed_at else None,
    }


def submitter_ids(batch, events=None):
    """首次提交人和最近一次提交人，二者都不能审核或更正本批次。

    没有 SUBMIT 事件的历史批次以 submitted_by 作为首次提交人。
    """
    events = batch.events.all() if events is None else events
    original = next(
        (event.recorded_by_id for event in events if event.action == "SUBMIT"),
        batch.submitted_by_id,
    )
    return {original, batch.submitted_by_id} - {None}


def can_correct_tax(actor, batch, *, authorization=None):
    if batch.status != AcceptanceStatus.ACCEPTED:
        return False
    submitters = submitter_ids(batch)
    if not submitters or actor.pk in submitters:
        return False
    qualified = (
        authorization.reviewer_eligible if authorization else project_reviewer_eligible(actor)
    )
    return qualified and operation_allowed(
        actor, batch.project, "annotation.approve_acceptance", authorization=authorization
    )


@transaction.atomic
def correct_acceptance_tax(actor, acceptance_id, data):
    from .acceptances import _actor, _event, _snapshot, _write_result
    from .quotations import fingerprint

    actor = _actor(actor)
    data = validated(AcceptanceTaxCorrection, data)
    pointer = get_object_or_404(AcceptanceBatch.objects.only("project_id"), pk=acceptance_id)
    project = project_for_actor(actor, pointer.project_id, lock=True)
    batch = get_object_or_404(
        AcceptanceBatch.objects.select_for_update(), project=project, pk=acceptance_id
    )
    batch.project = project
    if batch.status != AcceptanceStatus.ACCEPTED:
        raise HttpError(409, "仅已通过的验收批次可以补录或更正税额")
    if not can_correct_tax(actor, batch):
        raise PermissionDenied
    key = fingerprint(data.pop("idempotency_key"))
    intents = tax_intent_hashes(data)
    previous = batch.events.filter(
        action="TAX_CORRECT", recorded_by=actor, after__request_key=key
    ).first()
    if previous:
        if previous.after.get("request_hash") not in intents:
            raise HttpError(409, "更正键已用于其他内容")
        return _write_result(actor, batch)
    if batch.version != data["version"]:
        raise HttpError(409, "验收记录已更新，请刷新后重试")
    validate_tax(data["tax_basis"], data["tax_amount"], batch.amount, required=True)
    before = _snapshot(batch)
    batch.tax_basis, batch.tax_amount = data["tax_basis"], data["tax_amount"]
    batch.tax_confirmed_at = timezone.now()
    batch.tax_confirmed_by = batch.updated_by = actor
    batch.version += 1
    batch.save(
        update_fields=[
            "tax_basis",
            "tax_amount",
            "tax_confirmed_at",
            "tax_confirmed_by",
            "updated_by",
            "updated_at",
            "version",
        ]
    )
    _event(
        actor,
        batch,
        "TAX_CORRECT",
        before,
        data["reason"],
        {"request_key": key, "request_hash": intents[0]},
    )
    return _write_result(actor, batch)
