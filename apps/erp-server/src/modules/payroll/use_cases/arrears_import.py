"""人事标准补发表：先独立授权，再整批合并为原有月薪调整历史，不改其他工资项。"""

from hashlib import sha256
from hmac import compare_digest
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person

from ..models import (
    MonthlySalaryAdjustment,
    PayrollArrearsImport,
    PayrollArrearsImportLine,
    PayrollPersonIdentity,
)
from .arrears_workbook import MIME, parse_rows, row_error, template_bytes, upload_bytes
from .monthly_adjustments import _save_adjustment, adjustment_members, draft_month, writable_draft
from .payroll_access import require_payroll_permission
from .payroll_audit import record_payroll_sensitive_audit
from .payroll_identity import id_number_digest_for_lookup

PERMISSION = "payroll.import_salary_arrears"


def template(actor):
    require_payroll_permission(actor, PERMISSION)
    response = HttpResponse(template_bytes(), content_type=MIME)
    response["Content-Disposition"] = 'attachment; filename="payroll-arrears-v1.xlsx"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _receipt(batch):
    return {
        "batch_id": batch.pk,
        "month": batch.draft.cycle.month.strftime("%Y-%m"),
        "row_count": batch.row_count,
        "source_sha256": batch.source_sha256,
    }


def receipt(actor, batch_id):
    user = require_payroll_permission(actor, PERMISSION)
    batch = (
        PayrollArrearsImport.objects.select_related("draft__cycle")
        .filter(pk=batch_id, actor=user)
        .first()
    )
    if not batch:
        raise HttpError(404, "未找到本人的补发表导入回执")
    return _receipt(batch)


def probe(actor, key):
    user = require_payroll_permission(actor, PERMISSION)
    found = PayrollArrearsImport.objects.filter(actor=user, key=key).exists()
    return {"status": "OBSERVED" if found else "NOT_OBSERVED"}


def _replay(user, key, month, digest):
    old = (
        PayrollArrearsImport.objects.select_related("draft__cycle")
        .filter(actor=user, key=key)
        .first()
    )
    if old and (old.source_sha256 != digest or old.draft.cycle.month != month):
        raise HttpError(409, "幂等键已用于其他补发表或工资月")
    return _receipt(old) if old else None


@sensitive_variables()
def _resolve(draft, rows):
    ids = {r.person_id for r in rows if r.person_id is not None}
    numbers = {r.employee_no for r in rows if r.employee_no}
    candidates = Person.objects.filter(Q(pk__in=ids) | Q(employee_no__in=numbers))
    # 先核月度名单，再锁定、比对身份。范围外与不存在使用同一诊断，不核查其证件。
    eligible = adjustment_members(draft, candidates.values_list("pk", flat=True))
    people = dict(
        candidates.select_for_update()
        .filter(pk__in=eligible)
        .order_by("pk")
        .values_list("pk", "employee_no")
    )
    by_no = {no: pk for pk, no in people.items() if no}
    resolved = []
    seen = set()
    for row in rows:
        pid = row.person_id or by_no.get(row.employee_no)
        if pid not in people or row.employee_no and by_no.get(row.employee_no) != pid:
            raise row_error(row.number, "无法在本月已核名单中按人员 ID 或准确工号核对到同一人")
        if pid in seen:
            raise row_error(row.number, "本工资月存在重复人员，不能覆盖或累加")
        seen.add(pid)
        resolved.append((row, pid))
    docs = dict(
        PayrollPersonIdentity.objects.select_for_update()
        .filter(person_id__in=[pid for r, pid in resolved if r.document])
        .order_by("person_id")
        .values_list("person_id", "id_number_digest")
    )
    for row, pid in resolved:
        if row.document:
            digest = id_number_digest_for_lookup(row.document)
            if digest is None:
                raise HttpError(503, "薪资证件核验暂不可用，整批未导入")
            if not compare_digest(digest, docs.get(pid, "")):
                raise row_error(row.number, "完整证件与该人员薪资档案不一致或未建档")
    return resolved


@sensitive_variables()
def import_file(actor, *, month, idempotency_key, upload):
    user = require_payroll_permission(actor, PERMISSION)
    period = draft_month(month)
    try:
        key = UUID(str(idempotency_key))
    except (TypeError, ValueError):
        raise HttpError(422, "请提供有效的导入请求键") from None
    raw = upload_bytes(upload)
    digest = sha256(raw).hexdigest()
    if previous := _replay(user, key, period, digest):
        return previous
    rows = parse_rows(raw, period.strftime("%Y-%m"))
    return _apply(user, period, key, digest, rows)


@sensitive_variables()
@transaction.atomic
def _apply(user, period, key, digest, rows):
    draft = writable_draft(period)  # 与手录、锁账共用同一把工资月行锁。
    if previous := _replay(user, key, period, digest):
        return previous
    try:
        with transaction.atomic():
            batch = PayrollArrearsImport.objects.create(
                draft=draft, actor=user, key=key, source_sha256=digest, row_count=len(rows)
            )
    except IntegrityError:
        if previous := _replay(user, key, period, digest):
            return previous
        raise HttpError(409, "该工资月已导入同一份补发表，不重复记账") from None

    resolved = _resolve(draft, rows)
    latest = {
        a.person_id: a
        for a in MonthlySalaryAdjustment.objects.filter(
            draft=draft, person_id__in=[pid for _, pid in resolved]
        )
        .order_by("person_id", "-version")
        .distinct("person_id")
    }
    lines = []
    for row, pid in resolved:
        old = latest.get(pid)
        # 首次调整保留 AM 未填的 null 语义；有历史时 AQ 的审批依据也必须原样继承。
        values = {
            "month": period.strftime("%Y-%m"),
            "expected_version": row.version,
            "idempotency_key": uuid4(),
            "reason": row.reason,
            "approval_ref": old.approval_ref if old else "",
            "arrears_formula": row.ar_checked,
            "taxable_arrears_formula": row.as_checked,
            "amounts": {
                "AM": str(old.standby) if old and old.standby is not None else None,
                "AQ": str(old.severance) if old else "0",
                "AT": str(old.deduction) if old else "0",
                "AR": row.ar,
                "AS": row.taxable,
            },
        }
        try:
            adjustment = _save_adjustment(user, pid, values, locked_draft=draft)
        except HttpError as exc:
            raise row_error(
                row.number, str(exc), 422 if exc.status_code == 404 else exc.status_code
            ) from None
        lines.append(
            PayrollArrearsImportLine(
                batch=batch,
                source_row=row.number,
                adjustment_id=adjustment["id"],
                ar_excel_formula=row.ar_original,
                as_excel_formula=row.as_original,
            )
        )
    PayrollArrearsImportLine.objects.bulk_create(lines)
    record_payroll_sensitive_audit(
        actor=user,
        action="payroll.arrears.imported",
        object_type="payroll_arrears_import",
        object_id=batch.pk,
        detail={"source_sha256": digest, "row_count": len(rows)},
        public_action="payroll.arrears.imported",
        public_object_type="payroll_arrears_import",
        public_after={"draft_id": draft.pk, "row_count": len(rows)},
    )
    return _receipt(batch)
