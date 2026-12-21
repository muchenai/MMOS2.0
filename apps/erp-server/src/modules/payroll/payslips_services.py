"""工资条公开服务入口，由 payroll.services 作为 payslips 导出。"""

from ninja.errors import HttpError

from .models.payslips import PayslipCommandReceipt
from .use_cases.payroll_access import require_payroll_permission
from .use_cases.payslip_exports import (
    bank_options,
    download,
    listed,
    render_job,
    request_export,
    retry_export,
    status,
)
from .use_cases.payslip_register import (
    EXPORT,
    MANAGE,
    SETTLE,
    ledger,
    open_generation,
    period,
    preview,
    reconcile,
    register,
    retry_generation,
    summary,
)

__all__ = [
    "bank_options",
    "download",
    "retry_generation",
    "ledger",
    "listed",
    "open_generation",
    "period",
    "preview",
    "read_receipt",
    "reconcile",
    "register",
    "render_job",
    "request_export",
    "retry_export",
    "status",
    "summary",
]


def read_receipt(actor, receipt_id, *, action, formal=False):
    perm = (SETTLE if formal else EXPORT) if action in {"export", "retry"} else MANAGE
    user = require_payroll_permission(actor, perm)
    record = PayslipCommandReceipt.objects.filter(pk=receipt_id, actor=user, action=action).first()
    if not record:
        raise HttpError(404, "找不到操作回执")
    if action in {"export", "retry"}:
        return {"receipt_id": record.pk, **status(user, record.result["job_id"], formal=formal)}
    return {"receipt_id": record.pk, **record.result}
