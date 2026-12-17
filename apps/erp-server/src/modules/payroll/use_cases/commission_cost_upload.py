"""财务暂存经过核对的来源文件；不接受利润合计，不覆盖经营原单，不直接生成工资事实。"""

import base64
import binascii
from decimal import localcontext

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, transaction
from ninja.errors import HttpError

from ..models import PayrollSensitiveAuditLog
from ..models.commissions import ProfitCommissionBatch
from ..schemas_commissions import CommissionCostUpload
from .commission_calculation import prepare_lines
from .commission_evidence import load_cost_evidence, parse_cost_evidence
from .commission_workflow import MANAGE, _validate, authorize, period
from .payroll_audit import record_payroll_sensitive_audit

ACTION = "COMMISSION_COST_EVIDENCE"


def _out(log):
    return {
        "audit_id": log.pk,
        "month": log.detail_json["month"],
        "sha256": log.export_sha256,
        "row_count": log.detail_json["row_count"],
    }


def cost_receipt(actor, audit_id):
    user = authorize(actor, MANAGE)
    log = PayrollSensitiveAuditLog.objects.filter(pk=audit_id, actor=user, action=ACTION).first()
    if not log:
        raise HttpError(404, "未找到已授权核定成本文件回执")
    return _out(log)


@transaction.atomic
def stage_cost_evidence(actor, month, **kwargs):
    from modules.annotation import services as annotation

    user = authorize(actor, MANAGE)
    first, start, end = period(month)
    data = _validate(CommissionCostUpload, kwargs)
    try:
        raw = base64.b64decode(data["content_base64"], validate=True)
    except (binascii.Error, ValueError):
        raise HttpError(422, "成本依据不是有效的文件编码") from None
    if len(raw) > 1024 * 1024:
        raise HttpError(422, "成本核定文件不得超过 1 MiB")
    sha = data["sha256"]
    rows = parse_cost_evidence(raw, month, sha)
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s, %s)", [217, 3002])
    replay = PayrollSensitiveAuditLog.objects.filter(
        action=ACTION, actor=user, object_id=data["idempotency_key"]
    ).first()
    if replay:
        if replay.export_sha256 != sha or replay.detail_json["month"] != month:
            raise HttpError(409, "暂存请求键已用于不同的成本文件")
        return _out(replay)
    batch, _ = ProfitCommissionBatch.objects.select_for_update().get_or_create(month=first)
    if batch.confirmed_at:
        raise HttpError(409, "已确认月份不再接受补充成本")
    with localcontext() as ctx:
        ctx.prec = 38
        prepare_lines(annotation.profit_commission_sources(start=start, end_exclusive=end), rows)
    path = f"payroll/commission-costs/{month}/{sha}.json"
    try:
        if not default_storage.exists(path):
            stored = default_storage.save(path, ContentFile(raw))
            if stored != path:
                # 并发的外部受控发布者已写入同一内容键；仅清理由本次 save 新建的别名。
                default_storage.delete(stored)
    except Exception:
        raise HttpError(409, "暂存失败，未发布提成或工资事实") from None
    load_cost_evidence(month, sha)
    log = record_payroll_sensitive_audit(
        actor=user,
        action=ACTION,
        object_type="ProfitCommissionCostEvidence",
        object_id=data["idempotency_key"],
        export_sha256=sha,
        detail={"month": month, "row_count": len(rows)},
    )
    return _out(log)
