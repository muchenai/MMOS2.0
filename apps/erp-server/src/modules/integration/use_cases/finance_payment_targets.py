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
ZERO = Decimal("0.00")


def finance_payment_projection(record, paid):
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
    amount = record.approved_amount
    unpaid = max(amount - paid, ZERO) if amount is not None else None
    difference = paid - amount if amount is not None else None
    status = (
        "UNKNOWN"
        if amount is None
        else "OVERPAID"
        if paid > amount
        else "PAID"
        if paid == amount
        else "PARTIAL"
        if paid > ZERO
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


def _target_out(row, paid):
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
        **finance_payment_projection(row, paid),
    }


def finance_payment_target_for_cash_write(actor, record_id, *, lock=False):
    actor = actor_for_finance(actor)
    from modules.iam.services import require_finance_workspace

    require_finance_workspace(actor)
    rows = finance_record_rows(actor)
    if lock:
        rows = rows.select_for_update(of=("self",))
    row = get_object_or_404(rows, pk=record_id)
    if row.approval_type not in PAYMENT_TYPES:
        raise HttpError(422, "项目付款须通过兼职结算处理，不能手工重复关联支出")
    if row.last_success_at is None or row.read_at is None:
        raise HttpError(409, "审批尚无成功读取的有效事实，不能关联支出")
    if not valid_record_source(row, row.config):
        raise HttpError(409, "审批来源配置已变化，请核对后重新读取")
    if row.currency != "CNY":
        raise HttpError(422, "本期仅支持人民币收支，外币审批不能关联人民币日记账")
    from modules.iam.services import require_finance_fields

    require_finance_fields(
        actor,
        "finance_approval",
        ("approved_amount", "currency", "conclusion", "paid_amount", "approval_type"),
        action="view",
    )
    if row.approval_type == FinanceApprovalRecord.ApprovalType.PROJECT_PAYMENT and (
        row.conclusion != "APPROVED" or row.approved_amount is None or row.approved_amount <= ZERO
    ):
        raise HttpError(409, "项目付款必须已有明确人民币批准金额和通过结论")
    paid = finance_payment_totals([row.pk]).get(row.pk, ZERO)
    return _target_out(row, paid)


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
        last_success_at__isnull=False,
        read_at__isnull=False,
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
    access = finance_field_access(actor, "finance_approval", context=context)
    return {
        "items": [
            _project_target(_target_out(row, totals.get(row.pk, ZERO)), access) for row in selected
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
