"""Controlled payment targets and read-only actual-payment projections.

The cash journal owns cash facts. Approval reads never overwrite those facts,
and neither this module nor the source reader writes another module's models.
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from ..models import FinanceApprovalRecord
from .finance_approval_access import (
    actor_for_finance,
    finance_configs,
    finance_record_rows,
    valid_record_source,
)

PAYMENT_TYPES = (
    FinanceApprovalRecord.ApprovalType.PROJECT_PAYMENT,
    FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM,
    FinanceApprovalRecord.ApprovalType.CORPORATE_PAYMENT,
    FinanceApprovalRecord.ApprovalType.LOAN_REQUEST,
)
REFUNDABLE_PAYMENT_TYPES = frozenset(
    {
        FinanceApprovalRecord.ApprovalType.PROJECT_PAYMENT,
        FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM,
        FinanceApprovalRecord.ApprovalType.CORPORATE_PAYMENT,
    }
)
ZERO = Decimal("0.00")


def finance_payment_projection(record, paid, *, net_paid=None, offset=None):
    """Keep unknown and foreign-currency facts distinct from a verified zero."""
    if record.approval_type not in PAYMENT_TYPES or record.last_success_at is None:
        return {
            "paid_amount": None,
            "unpaid_amount": None,
            "payment_difference": None,
            "payment_status": None,
        }
    if record.currency != "CNY":
        return {
            "paid_amount": None,
            "unpaid_amount": None,
            "payment_difference": None,
            "payment_status": None,
        }
    # A retained historical amount is evidence, not a current payable balance.
    amount = record.approved_amount if record.conclusion == "APPROVED" else None
    effective_offset = ZERO
    effective_net_paid = paid
    if record.approval_type in REFUNDABLE_PAYMENT_TYPES:
        from modules.annotation.services import (
            expense_loan_offset_totals,
            finance_approval_net_cash_totals,
        )

        effective_net_paid = (
            net_paid
            if net_paid is not None
            else finance_approval_net_cash_totals([record.pk]).get(record.pk, ZERO)
        )
        if record.approval_type == FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM:
            effective_offset = (
                offset
                if offset is not None
                else expense_loan_offset_totals([record.pk]).get(record.pk, ZERO)
            )
    settled = effective_net_paid + effective_offset
    unpaid = max(amount - settled, ZERO) if amount is not None else None
    difference = settled - amount if amount is not None else None
    status = (
        "UNKNOWN"
        if amount is None
        else "OVERPAID"
        if settled > amount
        else "PAID"
        if settled == amount
        else "PARTIAL"
        if settled > ZERO
        else "UNPAID"
    )
    return {
        "paid_amount": format(paid, ".2f"),
        "unpaid_amount": format(unpaid, ".2f") if unpaid is not None else None,
        "payment_difference": format(difference, ".2f") if difference is not None else None,
        "payment_status": status,
    }


def finance_payment_totals(record_ids):
    from modules.annotation.services import finance_approval_cash_totals

    return finance_approval_cash_totals(record_ids)


def finance_payment_net_totals(record_ids):
    if not record_ids:
        return {}
    from modules.annotation.services import finance_approval_net_cash_totals

    return finance_approval_net_cash_totals(record_ids)


def finance_payment_offset_totals(record_ids):
    if not record_ids:
        return {}
    from modules.annotation.services import expense_loan_offset_totals

    return expense_loan_offset_totals(record_ids)


def _target_out(row, paid, *, net_paid=None, offset=None):
    return {
        "id": row.pk,
        "version": row.version,
        "approval_type": row.approval_type,
        "label": f"{row.get_approval_type_display()} · {row.source_instance_code}",
        "currency": row.currency,
        "approved_amount": format(row.approved_amount, ".2f")
        if row.approved_amount is not None
        else None,
        "conclusion": row.conclusion,
        "source_instance_code": row.source_instance_code,
        **finance_payment_projection(row, paid, net_paid=net_paid, offset=offset),
    }


PAYMENT_TARGET_FIELDS = (
    "approved_amount",
    "currency",
    "conclusion",
    "paid_amount",
    "approval_type",
)


def finance_payment_target_error(row, *, config_validity=None, allow_revoked=False):
    """Read-only source eligibility shared by the affordance and cash command."""
    if row.approval_type not in PAYMENT_TYPES:
        return (422, "该审批类型不能关联支出")
    if row.last_success_at is None or row.read_at is None:
        return (409, "审批尚无成功读取的有效事实，不能关联支出")
    if not valid_record_source(row, row.config, config_validity=config_validity):
        return (409, "审批来源配置已变化，请核对后重新读取")
    if row.currency != "CNY":
        return (422, "本期仅支持人民币收支，外币审批不能关联人民币日记账")
    if allow_revoked:
        return None
    if row.approval_type == FinanceApprovalRecord.ApprovalType.PROJECT_PAYMENT and (
        row.conclusion != "APPROVED"
        or row.approved_amount is None
        or row.approved_amount <= ZERO
        or row.project_id is None
        or row.project_match != "MATCHED"
    ):
        return (409, "项目付款必须已有明确人民币批准金额、唯一项目和通过结论")
    if row.conclusion != "APPROVED" or row.approved_amount is None or row.approved_amount <= ZERO:
        return (409, "付款审批须有明确批准金额和通过结论")
    return None


def _cash_approval(actor, record_id, *, lock):
    actor = actor_for_finance(actor)
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    rows = finance_record_rows(actor)
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = get_object_or_404(rows, pk=record_id)
    from modules.iam.services import require_finance_fields

    require_finance_fields(
        actor,
        "finance_approval",
        PAYMENT_TARGET_FIELDS,
        action="view",
    )
    return actor, row


def require_cash_approval_release(actor, record_id, *, lock=True):
    # Revoked approvals cannot receive money but previous links must remain reversible.
    _cash_approval(actor, record_id, lock=lock)


def finance_payment_target_for_cash_write(actor, record_id, *, lock=False, allow_revoked=False):
    actor, row = _cash_approval(actor, record_id, lock=lock)
    error = finance_payment_target_error(row, allow_revoked=allow_revoked)
    if error:
        raise HttpError(*error)
    paid = finance_payment_totals([row.pk]).get(row.pk, ZERO)
    result = _target_out(row, paid)
    if row.approval_type == "EXPENSE_CLAIM" and not allow_revoked:
        from modules.annotation.services import (
            expense_loan_offset_totals,
            finance_approval_net_cash_totals,
        )

        offset = expense_loan_offset_totals([row.pk]).get(row.pk, ZERO)
        net = finance_approval_net_cash_totals([row.pk]).get(row.pk, ZERO)
        from modules.annotation.services import expense_loan_offset_conflict

        if offset and expense_loan_offset_conflict(actor, row.pk):
            raise HttpError(409, "审批来源与有效抵扣冲突，请先核对抵扣")
        if offset and (
            row.conclusion != "APPROVED"
            or row.approved_amount is None
            or row.approved_amount < net + offset
        ):
            raise HttpError(409, "审批金额或状态与有效抵扣冲突，请先核对抵扣")
    return result


def list_finance_payment_targets(actor, *, search="", offset=0, limit=50):
    actor = actor_for_finance(actor)
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    if offset < 0 or not 1 <= limit <= 200:
        raise HttpError(422, "付款关联候选的分页范围无效")
    valid_config_ids = []
    for config in finance_configs(actor).select_related("tenant", "company"):
        try:
            config.full_clean()
        except ValidationError:
            continue
        valid_config_ids.append(config.pk)
    definitions = getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {})
    source_filter = Q(pk__in=[])
    for kind in PAYMENT_TYPES:
        if definitions.get(kind):
            source_filter |= Q(approval_type=kind, source_approval_code=definitions[kind])
    rows = finance_record_rows(actor).filter(
        source_filter,
        config_id__in=valid_config_ids,
        approval_type__in=PAYMENT_TYPES,
        currency="CNY",
        conclusion="APPROVED",
        approved_amount__isnull=False,
        approved_amount__gt=ZERO,
        last_success_at__isnull=False,
        read_at__isnull=False,
    )
    rows = rows.exclude(
        Q(approval_type="PROJECT_PAYMENT")
        & (Q(project_id__isnull=True) | ~Q(project_match="MATCHED"))
    )
    from modules.iam.services import (
        finance_field_access,
        require_finance_fields,
        require_finance_workspace,
    )

    context = require_finance_workspace(actor)
    if search.strip():
        require_finance_fields(
            actor,
            "finance_approval",
            ("source_instance_code", "project_name", "project_code"),
            action="view",
            context=context,
        )
        rows = rows.filter(
            Q(source_instance_code__icontains=search.strip())
            | Q(project_name__icontains=search.strip())
            | Q(project_code__icontains=search.strip())
        )
    # Keep pagination in SQL; source/configuration checks must not require
    # fetching every approval and issuing validation queries for each row.
    selected = list(rows.order_by("-pk")[offset : offset + limit])
    totals = finance_payment_totals([row.pk for row in selected])
    net_totals = finance_payment_net_totals(
        [row.pk for row in selected if row.approval_type in REFUNDABLE_PAYMENT_TYPES]
    )
    offset_totals = finance_payment_offset_totals(
        [
            row.pk
            for row in selected
            if row.approval_type == FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM
        ]
    )
    access = finance_field_access(actor, "finance_approval", context=context)
    return {
        "items": [
            _project_target(
                _target_out(
                    row,
                    totals.get(row.pk, ZERO),
                    net_paid=net_totals.get(row.pk, ZERO)
                    if row.approval_type in REFUNDABLE_PAYMENT_TYPES
                    else None,
                    offset=offset_totals.get(row.pk, ZERO)
                    if row.approval_type == FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM
                    else None,
                ),
                access,
            )
            for row in selected
        ],
        "total": rows.count(),
    }


def _project_target(value, access):
    result = {"id": value["id"], "version": value["version"], "field_access": access}
    for key in (
        "approval_type",
        "currency",
        "approved_amount",
        "conclusion",
        "source_instance_code",
        "paid_amount",
        "unpaid_amount",
        "payment_difference",
        "payment_status",
    ):
        result[key] = value[key] if access[key]["read"] == "full" else None
    result["label"] = (
        value["label"]
        if all(access[key]["read"] == "full" for key in ("approval_type", "source_instance_code"))
        else None
    )
    return result


def finance_payment_target(actor, record_id, *, lock=False):
    from modules.iam.services import finance_field_access

    value = finance_payment_target_for_cash_write(actor, record_id, lock=lock)
    return _project_target(value, finance_field_access(actor, "finance_approval"))


def finance_offset_source(actor, record_id, *, write=False, lock=False):
    """Trusted scoped source facts; read permits reconciliation after source invalidation."""
    actor = actor_for_finance(actor)
    from modules.iam.services import require_finance_fields, require_finance_workspace

    require_finance_workspace(actor)
    require_finance_fields(
        actor,
        "finance_approval",
        (
            "approved_amount",
            "currency",
            "conclusion",
            "paid_amount",
            "unpaid_amount",
            "approval_type",
            "source_instance_code",
        ),
        action="view",
    )
    rows = finance_record_rows(actor)
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = get_object_or_404(rows, pk=record_id)
    reason = ""
    if row.approval_type not in {"EXPENSE_CLAIM", "LOAN_REQUEST"}:
        reason = "仅报销与借款审批支持抵扣"
    elif (
        row.last_success_at is None
        or row.read_at is None
        or not valid_record_source(row, row.config)
    ):
        reason = "审批来源无效，请重新读取"
    elif row.conclusion != "APPROVED" or row.approved_amount is None or row.approved_amount <= ZERO:
        reason = "审批须有明确批准金额和通过结论"
    elif row.currency != "CNY":
        reason = "仅人民币审批支持抵扣"
    elif (
        not row.source_applicant_open_id
        or not row.tenant_key
        or not row.app_id
        or not row.config_id
        or not row.config.company_id
    ):
        reason = "缺少可信申请人身份或公司信息，请重新读取审批"
    if write and reason:
        raise HttpError(409, reason)
    from modules.annotation.services import finance_approval_net_cash_totals

    return {
        "id": row.pk,
        "version": row.version,
        "approval_type": row.approval_type,
        "approved_amount": row.approved_amount,
        "currency": row.currency,
        "source_instance_code": row.source_instance_code,
        "paid_amount": finance_approval_net_cash_totals([row.pk]).get(row.pk, ZERO),
        "employee_key": f"{row.tenant_key}:{row.app_id}:{row.source_applicant_open_id}"
        if row.source_applicant_open_id
        else "",
        "company_key": str(row.config.company_id) if row.config_id else "",
        "blocked_reason": reason,
    }


def finance_settlement_projection(record, paid, *, actor=None):
    from modules.annotation.services import (
        expense_loan_offset_totals,
        finance_approval_loan_offset_totals,
        finance_approval_net_cash_totals,
    )

    keys = (
        "offset_amount",
        "net_paid_amount",
        "repaid_amount",
        "outstanding_amount",
        "settlement_conflict",
    )
    if (
        record.approval_type not in {"EXPENSE_CLAIM", "LOAN_REQUEST"}
        or record.currency != "CNY"
        or record.last_success_at is None
    ):
        return dict.fromkeys(keys)
    net = finance_approval_net_cash_totals([record.pk]).get(record.pk, ZERO)
    loan = record.approval_type == "LOAN_REQUEST"
    offsets = finance_approval_loan_offset_totals if loan else expense_loan_offset_totals
    offset = offsets([record.pk]).get(record.pk, ZERO)
    if loan:
        remaining = net - offset
    elif record.conclusion == "APPROVED" and record.approved_amount is not None:
        remaining = record.approved_amount - net - offset
    else:
        remaining = None
    conflict = False
    if offset and actor is not None:
        from django.core.exceptions import PermissionDenied
        from django.http import Http404

        from modules.annotation.services import expense_loan_offset_conflict

        try:
            conflict = bool(expense_loan_offset_conflict(actor, record.pk))
        except (PermissionDenied, Http404):
            conflict = True
    return dict(
        offset_amount=format(offset, ".2f"),
        net_paid_amount=format(net, ".2f"),
        repaid_amount=format(paid - net, ".2f"),
        outstanding_amount=format(max(remaining, ZERO), ".2f") if remaining is not None else None,
        settlement_conflict=bool(
            offset
            and (
                conflict or record.conclusion != "APPROVED" or remaining is None or remaining < ZERO
            )
        ),
    )


def finance_offset_source_ids(actor):
    """Scoped read-only IDs for annotation's real loan-allocation candidates."""
    actor = actor_for_finance(actor)
    return (
        finance_record_rows(actor).filter(approval_type="LOAN_REQUEST").values_list("pk", flat=True)
    )
