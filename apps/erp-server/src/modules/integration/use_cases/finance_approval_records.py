"""Authorized finance records; GET only reads persisted facts and connection evidence."""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404

from ..models import FinanceApprovalReadJob, FinanceApprovalRecord
from .finance_approval_access import actor_for_finance, finance_configs, finance_record_rows
from .finance_approval_projection import application_out, original_allowed, record_out
from .finance_payment_targets import (
    PAYMENT_TARGET_FIELDS,
    REFUNDABLE_PAYMENT_TYPES,
    ZERO,
    finance_payment_net_totals,
    finance_payment_offset_totals,
    finance_payment_projection,
    finance_payment_target_error,
    finance_payment_totals,
    finance_settlement_projection,
)

_FIELDS = (
    "id",
    "version",
    "approval_type",
    "source_approval_code",
    "source_instance_code",
    "conclusion",
    "currency",
    "project_code",
    "project_name",
    "project_match",
    "match_reason",
    "invoice_number",
    "invoice_confirmed",
    "read_status",
    "read_at",
    "last_attempt_at",
    "last_success_at",
    "failure_reason",
    "created_at",
    "updated_at",
)
_JOB_FIELDS = (
    "id",
    "record_id",
    "generation",
    "state",
    "trigger",
    "attempt_count",
    "error_code",
    "event_status",
    "created_at",
    "last_attempt_at",
    "next_attempt_at",
    "completed_at",
)


def finance_job_out(job, *, actor=None, access=None):
    from modules.iam.services import finance_field_access

    access = access if access is not None else finance_field_access(actor, "finance_approval")
    result = {field: getattr(job, field) for field in _JOB_FIELDS}
    if access["source_status"]["read"] != "full":
        result["event_status"] = None
    return {**result, "field_access": access}


def _can_retry(actor):
    from django.core.exceptions import PermissionDenied

    try:
        actor_for_finance(actor, write=True)
        return True
    except PermissionDenied:
        return False


def finance_record_out(
    record, *, can_retry=False, paid=None, net_paid=None, offset=None, actor=None, cost=None
):
    if cost is None and record.approval_type == "PROJECT_PAYMENT":
        from modules.annotation.services import part_time_cost_projection

        cost = part_time_cost_projection([record.pk]).get(record.pk)
    if paid is None:
        from decimal import Decimal

        paid = finance_payment_totals([record.pk]).get(record.pk, Decimal("0.00"))
    bound = bool(
        record.config_id and record.app_id and record.tenant_key and record.source_instance_code
    )
    return {field: getattr(record, field) for field in _FIELDS} | {
        **{
            key: record.application.get(key)
            if isinstance(record.application.get(key), str)
            else None
            for key in ("serial_number", "reason", "requested_amount")
        },
        "source_bound": bound,
        "can_retry": bound
        and can_retry
        and getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {}).get(record.approval_type)
        == record.source_approval_code,
        "approved_amount": str(record.approved_amount)
        if record.approved_amount is not None
        else None,
        **finance_payment_projection(record, paid, net_paid=net_paid, offset=offset),
        **finance_settlement_projection(record, paid, actor=actor),
        "cost_status": cost["status"] if cost else None,
    }


def finance_approval_connection(actor):
    configs = finance_configs(actor_for_finance(actor))
    if not getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {}) or not configs.exists():
        return {
            "state": "NOT_CONFIGURED",
            "reason": "财务审批应用、飞书审批流程或公司读取配置尚未完成",
        }
    latest = (
        FinanceApprovalReadJob.objects.filter(
            record__config__in=configs,
            config_version=F("record__config__version"),
            generation=F("record__read_generation"),
            state__in=["SUCCEEDED", "FAILED"],
        )
        .order_by("-updated_at", "-pk")
        .first()
    )
    if latest is None:
        return {"state": "UNVERIFIED", "reason": "配置已建立，尚无本配置成功读取审批的证据"}
    return {
        "state": "READ_SUCCEEDED" if latest.state == "SUCCEEDED" else "READ_FAILED",
        "reason": "最近一次审批读取成功" if latest.state == "SUCCEEDED" else latest.error_code,
    }


def finance_approval_records(
    actor, *, approval_type=None, q="", read_status=None, offset=0, limit=20
):
    from modules.iam.services import finance_field_access, require_finance_workspace

    actor = actor_for_finance(actor)
    rows = finance_record_rows(actor)
    context = require_finance_workspace(actor)
    access = finance_field_access(actor, "finance_approval", context=context)
    if approval_type and access["approval_type"]["read"] != "full":
        raise PermissionDenied
    if q.strip():
        query = Q(pk__in=[])
        for key in (
            "project_code",
            "project_name",
            "source_instance_code",
            "source_approval_code",
            "serial_number",
            "reason",
        ):
            if access[key]["read"] == "full":
                path = "application__" + key if key in {"serial_number", "reason"} else key
                query |= Q(**{path + "__icontains": q.strip()})
        rows = rows.filter(query)
    if read_status:
        rows = rows.filter(read_status=read_status)
    summary = dict.fromkeys(FinanceApprovalRecord.ApprovalType.values, 0)
    summary.update(
        {
            row["approval_type"]: row["count"]
            for row in rows.values("approval_type").annotate(count=Count("pk"))
        }
    )
    if approval_type:
        rows = rows.filter(approval_type=approval_type)
    can_retry = _can_retry(actor)
    readable_configs = (
        set(finance_configs(actor).values_list("pk", flat=True)) if can_retry else set()
    )
    definitions = settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS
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
    from modules.annotation.services import part_time_cost_projection

    costs = part_time_cost_projection(
        [row.pk for row in selected if row.approval_type == "PROJECT_PAYMENT"]
    )
    return {
        "count": rows.count(),
        "summary": summary if access["approval_type"]["read"] == "full" else {},
        "field_access": access,
        "items": [
            record_out(
                finance_record_out(
                    row,
                    actor=actor,
                    paid=totals.get(row.pk, 0),
                    net_paid=net_totals.get(row.pk, ZERO)
                    if row.approval_type in REFUNDABLE_PAYMENT_TYPES
                    else None,
                    offset=offset_totals.get(row.pk, ZERO)
                    if row.approval_type == FinanceApprovalRecord.ApprovalType.EXPENSE_CLAIM
                    else None,
                    cost=costs.get(row.pk),
                    can_retry=can_retry
                    and row.config_id in readable_configs
                    and row.source_approval_code == definitions.get(row.approval_type),
                ),
                access,
            )
            for row in selected
        ],
        "connection": finance_approval_connection(actor),
    }


def _attachment_out(attachment, *, record_id=None, index=None):
    if not isinstance(attachment, dict):
        return {
            "name": "",
            "source_reference": "",
            "source_field_id": "",
            "status": "UNAVAILABLE",
            "reason": "飞书附件格式待核实",
        }
    reference = str(attachment.get("source_reference", ""))
    # A source token is traceability, never an arbitrary or expiring browser URL.
    if "://" in reference or reference.startswith("//"):
        reference = ""
    controlled = attachment.get("status") == "CONTROLLED" and reference.startswith("urlsha256-")
    return {
        "download_path": f"/api/v1/integrations/finance-approvals/{record_id}/attachments/{index}"
        if controlled and record_id is not None
        else None,
        "name": str(attachment.get("name", ""))[:255],
        "source_reference": reference[:2000],
        "source_field_id": str(attachment.get("source_field_id", ""))[:128],
        "status": "CONTROLLED" if controlled else "UNAVAILABLE",
        "reason": str(attachment.get("reason") or "保留飞书附件引用，当前未取得可访问文件")[:500],
    }


def finance_approval_detail(actor, record_id):
    from modules.iam.services import finance_field_access

    actor = actor_for_finance(actor)
    row = get_object_or_404(finance_record_rows(actor), pk=record_id)
    can_retry = (
        _can_retry(actor)
        and finance_configs(actor).filter(pk=row.config_id).exists()
        and row.source_approval_code
        == settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.get(row.approval_type)
    )
    access = finance_field_access(actor, "finance_approval")
    originals_allowed = original_allowed(row, access)
    return record_out(finance_record_out(row, can_retry=can_retry, actor=actor), access) | {
        "application": application_out(row.application, access),
        "attachments": [
            {**_attachment_out(item, record_id=row.pk, index=index), "field_access": access}
            for index, item in enumerate(row.attachments)
            if originals_allowed
        ],
        "jobs": [finance_job_out(job, access=access) for job in row.read_jobs.order_by("-pk")[:20]],
    }


def part_time_source_projection(actor, records, *, include_jobs=False):
    """Batch source projection. Dedicated module read does not grant workspace access."""
    from modules.annotation.services import part_time_cost_projection
    from modules.iam.services import (
        finance_field_access,
        part_time_settlement_all_allowed,
    )

    from .finance_approval_access import part_time_settlement_is_finance

    finance = part_time_settlement_is_finance(actor)
    finance_access = finance_field_access(actor, "finance_approval")
    access = finance_access
    if part_time_settlement_all_allowed(actor):
        access = {
            key: {"read": "full", "editable": False, "exportable": key == "attachments"}
            for key in access
        }
    totals = finance_payment_totals([row.pk for row in records])
    net_totals = finance_payment_net_totals(
        [row.pk for row in records if row.approval_type in REFUNDABLE_PAYMENT_TYPES]
    )
    costs = part_time_cost_projection([row.pk for row in records])
    retry = finance and _can_retry(actor)
    readable_configs = set(finance_configs(actor).values_list("pk", flat=True)) if retry else set()
    writable_ids = (
        set(
            finance_record_rows(actor)
            .filter(pk__in=[row.pk for row in records])
            .values_list("pk", flat=True)
        )
        if finance
        else set()
    )
    config_validity = {}
    return [
        record_out(
            finance_record_out(
                row,
                actor=actor,
                paid=totals.get(row.pk, 0),
                net_paid=net_totals.get(row.pk, ZERO)
                if row.approval_type in REFUNDABLE_PAYMENT_TYPES
                else None,
                cost=costs.get(row.pk),
                can_retry=retry and row.config_id in readable_configs,
            ),
            access,
        )
        | {
            "can_link_payment": row.pk in writable_ids
            and all(finance_access[key]["read"] == "full" for key in PAYMENT_TARGET_FIELDS)
            and finance_payment_target_error(row, config_validity=config_validity) is None,
            "application": application_out(row.application, access),
            "attachments": _part_time_attachment_projection(row, access),
            "jobs": [
                finance_job_out(job, access=access) for job in row.read_jobs.order_by("-pk")[:20]
            ]
            if include_jobs
            else [],
        }
        for row in records
    ]


def _part_time_attachment_projection(record, access):
    if not original_allowed(record, access):
        return []
    frozen = record.approved_snapshot
    manifest = (
        frozen.get("attachments", [])
        if frozen.get("completeness", {}).get("attachments")
        else record.attachments
    )
    return [
        {
            **_attachment_out(item, record_id=record.pk, index=index),
            "occurrence_key": item.get("occurrence_key") or f"{record.pk}:attachment:{index + 1}",
            "ordinal": index + 1,
            "attachment_index": index,
            "download_path": (
                f"/api/v1/annotation-projects/part-time-settlements/{record.pk}/attachments/{index}"
            ),
            "field_access": access,
        }
        for index, item in enumerate(manifest)
    ]
