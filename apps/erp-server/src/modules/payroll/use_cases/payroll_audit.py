"""薪资体系专属不可变敏感审计。

安全红线：
- 金额、银行卡号、身份证号变更以及明文查看/导出明细只写入 `PayrollSensitiveAuditLog`；
- 公共 `BusinessOperation` 仅记录非敏元数据（对象 ID、版本、状态、audit_log_id、导出 SHA256），
  严禁出现薪资金额、银行卡号或身份证号明文。
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

from django.utils import timezone

from modules.audit.services import record_business_operation

from ..models import PayrollSensitiveAuditLog

SHANGHAI = ZoneInfo("Asia/Shanghai")


def beijing_now_iso() -> str:
    return timezone.localtime(timezone.now(), SHANGHAI).isoformat()


def record_payroll_sensitive_audit(
    *,
    actor,
    action: str,
    object_type: str,
    object_id: int | str,
    person_id: int | None = None,
    reason: str = "",
    export_sha256: str = "",
    detail: dict | None = None,
    public_action: str | None = None,
    public_object_type: str | None = None,
    public_after: dict | None = None,
) -> PayrollSensitiveAuditLog:
    payload = dict(detail or {})
    payload.setdefault("recorded_at_beijing", beijing_now_iso())
    log = PayrollSensitiveAuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        person_id=person_id,
        action=action,
        object_type=object_type,
        object_id=str(object_id),
        reason=(reason or "")[:500],
        export_sha256=export_sha256[:64],
        detail_json=payload,
    )
    if public_action and public_object_type:
        safe_after = dict(public_after or {})
        safe_after["audit_log_id"] = log.pk
        public_obj_id = object_id if isinstance(object_id, int) else log.pk
        record_business_operation(
            actor=actor,
            action=public_action,
            object_type=public_object_type,
            object_id=public_obj_id,
            after=safe_after,
        )
    return log
