"""Authorized finance records; GET only reads persisted facts and connection evidence."""

from django.conf import settings
from django.db.models import Count, F, Q
from django.shortcuts import get_object_or_404

from ..models import FinanceApprovalReadJob, FinanceApprovalRecord
from .finance_approval_access import actor_for_finance, finance_configs, finance_record_rows
from .finance_payment_targets import finance_payment_projection, finance_payment_totals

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


def finance_job_out(job):
    return {field: getattr(job, field) for field in _JOB_FIELDS}


def _can_retry(actor):
    from django.core.exceptions import PermissionDenied

    try:
        actor_for_finance(actor, write=True)
        return True
    except PermissionDenied:
        return False


def finance_record_out(record, *, can_retry=False, paid=None):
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
        **finance_payment_projection(record, paid),
        "cost_status": None,
    }


def finance_approval_connection(actor):
    configs = finance_configs(actor)
    if not getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {}) or not configs.exists():
        return {"state": "NOT_CONFIGURED", "reason": "财务审批应用、来源流程或公司读取配置尚未完成"}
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
    actor = actor_for_finance(actor)
    rows = finance_record_rows(actor)
    if q.strip():
        rows = rows.filter(
            Q(project_code__icontains=q.strip())
            | Q(project_name__icontains=q.strip())
            | Q(source_instance_code__icontains=q.strip())
            | Q(source_approval_code__icontains=q.strip())
            | Q(application__serial_number__icontains=q.strip())
            | Q(application__reason__icontains=q.strip())
        )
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
    return {
        "count": rows.count(),
        "summary": summary,
        "items": [
            finance_record_out(
                row,
                paid=totals.get(row.pk, 0),
                can_retry=can_retry
                and row.config_id in readable_configs
                and row.source_approval_code == definitions.get(row.approval_type),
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
            "reason": "来源附件结构待核实",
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
    actor = actor_for_finance(actor)
    row = get_object_or_404(finance_record_rows(actor), pk=record_id)
    can_retry = (
        _can_retry(actor)
        and finance_configs(actor).filter(pk=row.config_id).exists()
        and row.source_approval_code
        == settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS.get(row.approval_type)
    )
    return finance_record_out(row, can_retry=can_retry) | {
        "application": row.application,
        "attachments": [
            _attachment_out(item, record_id=row.pk, index=index)
            for index, item in enumerate(row.attachments)
        ],
        "jobs": [finance_job_out(job) for job in row.read_jobs.order_by("-pk")[:20]],
    }
