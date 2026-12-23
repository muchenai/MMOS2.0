"""受控导出作业：事务内选定范围，提交后生成密文；下载前重查锁账、授权和指纹。"""

import hashlib
from contextlib import suppress
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import PayrollCloseVersion, PayrollEntity
from ..models.payslips import PayslipDeliveryLog, PayslipEligibility, PayslipExport, PayslipVersion
from .filing_access import permitted_entities, require_entity
from .monthly_adjustments import draft_month
from .payroll_access import require_payroll_permission
from .payslip_files import FILE_BYTE_LIMIT, FileUnavailable, employee_files
from .payslip_register import (
    EXPORT,
    SETTLE,
    State,
    audit,
    lock_current,
    receipt,
    resolve_close_id,
    snapshot,
)
from .payslip_settlement import bank_file, bank_options_for_snapshot, bank_selection
from .salary_closing import (
    _archived_approval_refs,
    calculated_salary_snapshot,
    is_active_close,
    materialize_calculated_close,
)

FORMAL = {"BANK"}
EMPLOYEE = {"SINGLE", "ZIP", "EXCEL"}
MAX_ATTEMPTS = 3
JobState = PayslipExport.State


def _permit(actor, formal):
    return require_payroll_permission(actor, SETTLE if formal else EXPORT)


def _archived_versions(month):
    versions = list(
        PayrollCloseVersion.objects.filter(month=draft_month(month))
        .select_related("calculation", "draft")
        .order_by("-version")
    )
    archived = _archived_approval_refs(versions)
    current = versions[0].pk if versions and is_active_close(versions[0]) else None
    return [c for c in versions if c.pk in archived], current if current in archived else None


def bank_options(actor, month):
    user = _permit(actor, True)
    allowed = permitted_entities(user, SETTLE)
    versions, active = _archived_versions(month)
    items = []
    if not active and (trial := calculated_salary_snapshot(month)):
        from .salary_closing import _callback_enabled

        options = bank_options_for_snapshot(trial, allowed, trial=True)
        if _callback_enabled():
            for option in options.values():
                option["issues"].append("请等待飞书终审回执完成归档")
        items.extend(options.values())
    for close in versions:
        snap = {
            "month": month,
            "id": close.pk,
            "version": close.version,
            "rows": close.salary_rows.order_by("person_id").values_list("snapshot", flat=True),
        }
        items.extend(
            bank_options_for_snapshot(snap, allowed, historical=close.pk != active).values()
        )
    return {"items": items}


def _lock_archive(close_id, historical):
    if not historical:
        return lock_current(close_id)
    close = PayrollCloseVersion.objects.select_for_update().filter(pk=close_id).first()
    if not close:
        raise HttpError(404, "未找到对应的工资版本")
    month = close.month.strftime("%Y-%m")
    snap = snapshot(month, version=close.version, current_only=False)
    if not snap or snap["id"] != close.pk:
        raise HttpError(409, "未找到可重导的历史归档")
    return snap


def _details(job, result):
    return {
        "month": job.month,
        "version": job.close.version,
        "entity_id": job.entity_id,
        "close_id": job.close_id,
        "kind": job.kind,
        "historical": job.historical,
        "people": len(job.selection),
        "total": job.total,
        "result": result,
    }


def _job(actor, job_id, formal):
    user = _permit(actor, formal)
    job = PayslipExport.objects.filter(
        pk=job_id, requested_by=user, kind__in=FORMAL if formal else EMPLOYEE
    ).first()
    if not job:
        raise HttpError(404, "找不到该类别的本人导出任务")
    if formal:
        require_entity(user, SETTLE, job.entity_id)
    return job


EXPORT_ERROR_MESSAGES = {
    "BROKER_UNAVAILABLE": "导出服务暂不可用，请稍后重试",
    "ENCRYPTION_UNAVAILABLE": "文件加密服务暂不可用，请联系管理员",
    "LEASE_EXHAUSTED": "文件生成超时，已达到重试上限",
    "LEASE_LOST": "导出任务已超时，请重试",
    "EXPORT_TOO_LARGE": "导出文件超出大小限制，请缩小导出范围后重试",
    "AUTHORIZATION_REVOKED": "导出权限已变更或撤销",
    "SOURCE_UNAVAILABLE": "薪资数据服务暂不可用，请稍后重试",
    "CLOSE_OR_CONFIG_CHANGED": "工资归档版本或导出设置已变更，请刷新后重新申请",
    "FILE_GENERATION_FAILED": "文件生成失败，请重试或联系管理员",
    "FONT_UNAVAILABLE": "导出字体不可用，请联系管理员",
    "FONT_MISSING_GLYPH": "导出字体无法显示部分字符，请联系管理员",
    "INVALID_FORMAT": "导出文件格式不受支持",
    "MISSING_ALLOCATION": "缺少发薪分摊记录",
    "INCOMPLETE_ALLOCATION": "发薪分摊明细不完整",
    "UNBALANCED_ALLOCATION": "发薪分摊金额核对不一致",
    "UNKNOWN_TAX_TYPE": "报税类型未确认",
    "NEGATIVE_PAYMENT": "存在负数发薪金额，请先核对月薪试算",
    "MISSING_FROZEN_IDENTITY": "缺少已核对的员工证件信息",
    "MISSING_FROZEN_BANK": "缺少已核对的员工银行卡信息",
    "EMPTY_SCOPE": "当前范围内暂无可导出人员",
}


def status_dict(job, available, *, entity_names=None):
    entity_name = ""
    if job.entity_id:
        if entity_names is not None:
            entity_name = entity_names.get(job.entity_id, "")
        else:
            entity_name = (
                PayrollEntity.objects.filter(pk=job.entity_id)
                .values_list("name", flat=True)
                .first()
                or ""
            )
    error_message = (
        EXPORT_ERROR_MESSAGES.get(job.error_code, "导出失败，请重试或联系管理员")
        if job.error_code
        else ""
    )
    return {
        "id": job.pk,
        "close_id": job.close_id,
        "kind": job.kind,
        "state": job.state,
        "filename": job.filename,
        "sha256": job.sha256,
        "error_code": job.error_code,
        "error_message": error_message,
        "people": len(job.selection),
        "attempts": job.attempts,
        "entity_id": job.entity_id,
        "entity_name": entity_name,
        "version": job.close.version,
        "historical": job.historical,
        "total": job.total,
        "available": available,
    }


def listed(actor, *, month, formal):
    user = _permit(actor, formal)
    qs = PayslipExport.objects.filter(
        requested_by=user, month=month, kind__in=FORMAL if formal else EMPLOYEE
    )
    if formal:
        qs = qs.filter(entity_id__in=permitted_entities(user, SETTLE))
    versions, active = _archived_versions(month)
    ids = {c.pk for c in versions}
    jobs = list(qs.select_related("close").order_by("-pk")[:30])
    entity_ids = {job.entity_id for job in jobs if job.entity_id}
    entity_names = (
        dict(PayrollEntity.objects.filter(pk__in=entity_ids).values_list("pk", "name"))
        if entity_ids
        else {}
    )
    return {
        "items": [
            status_dict(
                job,
                job.close_id == active or job.historical and job.close_id in ids,
                entity_names=entity_names,
            )
            for job in jobs
        ]
    }


def status(actor, job_id, *, formal):
    job = _job(actor, job_id, formal)
    versions, active = _archived_versions(job.month)
    return status_dict(
        job, job.close_id == active or job.historical and job.close_id in {c.pk for c in versions}
    )


def _enqueue(job_id):
    from ..payslips_tasks import render_payroll_export

    try:
        render_payroll_export.delay(job_id)
    except Exception:
        # 经提交的领域意图仍在。用户可对同一任务重投，无需重建锁账或另出工资条。
        if PayslipExport.objects.filter(pk=job_id, state=JobState.QUEUED).update(
            state=JobState.FAILED, error_code="BROKER_UNAVAILABLE"
        ):
            job = PayslipExport.objects.get(pk=job_id)
            audit(
                job.requested_by,
                "payslip.export.failed",
                "PayslipExport",
                job_id,
                detail=_details(job, "BROKER_UNAVAILABLE"),
            )


def _select(close_id, kind, file_format, person_id, department):
    entries = PayslipEligibility.objects.filter(close_id=close_id)
    if (kind == "EXCEL" and file_format != "XLSX") or (
        kind != "EXCEL" and file_format not in {"PNG", "PDF"}
    ):
        raise HttpError(422, "导出类型与文件格式不匹配")
    if (kind == "SINGLE") != bool(person_id) or (kind == "SINGLE" and department):
        raise HttpError(422, "单人导出必须指定人员；批量导出仅可按整月或部门")
    if person_id:
        entries = entries.filter(person_id=person_id)
    if department:
        entries = entries.filter(department=department)
    selection = [
        [pid, sid] for pid, sid in entries.order_by("person_id").values_list("person_id", "slip_id")
    ]
    if not selection or any(sid is None for _, sid in selection):
        raise HttpError(409, "没有可导出的员工或部分工资条尚未生成，本次未导出")
    return selection


@transaction.atomic
def request_export(
    actor,
    *,
    close_id=None,
    month=None,
    reason="",
    entity_id=None,
    historical=False,
    calculation_id=None,
    approval_ref="",
    kind,
    idempotency_key,
    formal,
    file_format="",
    person_id=None,
    department="",
):
    user = _permit(actor, formal)
    if kind not in (FORMAL if formal else EMPLOYEE):
        raise HttpError(422, "导出类型不属于该入口")
    if formal:
        require_entity(user, SETTLE, entity_id)
        if file_format or person_id or department:
            raise HttpError(422, "发薪表仅可按发薪主体、月份和归档版本导出")
        if not close_id:
            if historical or not (month and calculation_id and approval_ref):
                raise HttpError(422, "确认发薪需提供工资月、当前试算批次和飞书终审单号")
            close_id = materialize_calculated_close(
                user,
                month=month,
                reason=reason,
                entity_id=entity_id,
                calculation_id=calculation_id,
                approval_ref=approval_ref,
            )
        elif historical:
            close = PayrollCloseVersion.objects.filter(pk=close_id).first()
            if close and _archived_versions(close.month.strftime("%Y-%m"))[1] == close.pk:
                raise HttpError(409, "当前归档不可作为历史版本重导")
    else:
        if historical or entity_id is not None:
            raise HttpError(422, "员工工资条只允许导出当前版本")
        close_id = resolve_close_id(close_id=close_id, month=month)
    snap = _lock_archive(close_id, historical)
    if month and month != snap["month"]:
        raise HttpError(409, "工资月份与归档版本不符")
    params = {
        "kind": kind,
        "file_format": file_format,
        "person_id": person_id,
        "department": department,
        "entity_id": entity_id,
        "historical": historical,
        "calculation_id": calculation_id,
        "approval_ref": approval_ref,
        "reason": reason,
    }

    def perform():
        if formal:
            option = bank_selection(snap, entity_id)
            selection = [[row["person_id"], None] for row in option["rows"]]
            total = option["total"]
        else:
            selection = _select(close_id, kind, file_format, person_id, department)
            total = ""
        job = PayslipExport.objects.create(
            close_id=close_id,
            requested_by=user,
            month=snap["month"],
            kind=kind,
            file_format=file_format,
            entity_id=entity_id,
            historical=historical,
            total=total,
            selection=selection,
        )
        audit(
            user,
            "payslip.export.request",
            "PayslipExport",
            job.pk,
            detail=_details(job, "QUEUED"),
        )
        transaction.on_commit(lambda: _enqueue(job.pk))
        return {"job_id": job.pk}

    ref = receipt(user, close_id, idempotency_key, "export", params, perform)
    return {"receipt_id": ref["receipt_id"], **status(actor, ref["job_id"], formal=formal)}


def _valid_state(job, *, snap=None):
    snap = snap or _lock_archive(job.close_id, job.historical)
    if job.kind in FORMAL:
        require_entity(job.requested_by, SETTLE, job.entity_id)
        option = bank_selection(snap, job.entity_id)
        if [[row["person_id"], None] for row in option["rows"]] != job.selection or option[
            "total"
        ] != job.total:
            raise HttpError(409, "发薪范围或金额与归档不符")
    elif job.kind in EMPLOYEE:
        expected = {pid: sid for pid, sid in job.selection}
        current = dict(
            PayslipEligibility.objects.filter(
                close_id=job.close_id, person_id__in=expected
            ).values_list("person_id", "slip_id")
        )
        if current != expected:
            raise HttpError(409, "工资条出具版本已变，请重新申请")
    else:
        raise HttpError(409, "旧版报税导出入口已停用")
    return snap


@transaction.atomic
def retry_export(actor, job_id, *, formal, idempotency_key):
    job = _job(actor, job_id, formal)
    snap = _lock_archive(job.close_id, job.historical)
    job = PayslipExport.objects.select_for_update().get(pk=job.pk)
    _valid_state(job, snap=snap)

    def perform():
        if job.state == JobState.READY:
            return {"job_id": job.pk}
        if job.attempts >= MAX_ATTEMPTS:
            raise HttpError(409, "该任务已到重试上限，请修复原因后重新申请")
        if job.state == JobState.RUNNING and job.lease_until and job.lease_until > timezone.now():
            raise HttpError(409, "该任务仍在生成中")
        job.state, job.error_code = JobState.QUEUED, ""
        job.save(update_fields=["state", "error_code"])
        audit(
            job.requested_by,
            "payslip.export.retry",
            "PayslipExport",
            job.pk,
            detail=_details(job, "QUEUED"),
        )
        transaction.on_commit(lambda: _enqueue(job.pk))
        return {"job_id": job.pk}

    ref = receipt(
        job.requested_by, job.close_id, idempotency_key, "retry", {"job_id": job.pk}, perform
    )
    return {"receipt_id": ref["receipt_id"], **status(actor, job_id, formal=formal)}


_EXPORT_FILE_PURPOSE = b"MMOS:payroll-export-file:v1"


@sensitive_variables()
def _derive_fernet_cipher(keys, active_version, *, purpose: bytes, version=None):
    from base64 import b64decode, urlsafe_b64encode
    from hmac import digest

    if not isinstance(keys, dict) or not keys:
        raise FileUnavailable("ENCRYPTION_UNAVAILABLE")
    if version is not None and not isinstance(version, str):
        raise FileUnavailable("ENCRYPTION_UNAVAILABLE")
    raw_active = active_version if isinstance(active_version, str) else ""
    target = (version if version is not None else raw_active).strip()
    if version is None and not target and len(keys) == 1:
        sole = next(iter(keys))
        if not isinstance(sole, str) or not sole.strip():
            raise FileUnavailable("ENCRYPTION_UNAVAILABLE")
        target = sole
    try:
        raw = keys[target]
        if isinstance(raw, (str, bytes)):
            raw = raw.strip()
        else:
            raise TypeError
        seed = b64decode(raw, altchars=b"-_", validate=True)
        if len(seed) != 32:
            raise ValueError
        # 同一密钥环内按用途派生独立文件密钥；文件密文密钥与原始身份/归档密钥严格隔离。
        return target, Fernet(urlsafe_b64encode(digest(seed, purpose, "sha256")))
    except (KeyError, TypeError, ValueError):
        raise FileUnavailable("ENCRYPTION_UNAVAILABLE") from None


@sensitive_variables()
def _cipher(version=None):
    return _derive_fernet_cipher(
        getattr(settings, "PAYROLL_CLOSE_ENCRYPTION_KEYS", {}),
        getattr(settings, "PAYROLL_CLOSE_ACTIVE_KEY", ""),
        purpose=_EXPORT_FILE_PURPOSE,
        version=version,
    )


@transaction.atomic
def _reserve(job_id, lease):
    job = PayslipExport.objects.select_for_update().get(pk=job_id)
    if job.state == JobState.READY or (
        job.state == JobState.RUNNING and job.lease_until and job.lease_until > timezone.now()
    ):
        return None
    if job.attempts >= MAX_ATTEMPTS:
        if job.state == JobState.RUNNING:
            job.state, job.error_code = JobState.FAILED, "LEASE_EXHAUSTED"
            job.save(update_fields=["state", "error_code"])
        return None
    job.state, job.lease = JobState.RUNNING, lease
    job.lease_until = timezone.now() + timedelta(minutes=20)
    job.attempts += 1
    job.save(update_fields=["state", "lease", "lease_until", "attempts"])
    return job


@sensitive_variables()
def _build(job):
    from .. import services

    with transaction.atomic():
        user = _permit(job.requested_by, job.kind in FORMAL)
        snap = _valid_state(job)
        if job.kind in FORMAL:
            ids = services.locked_export_identities(
                user,
                job.close_id,
                [pid for pid, _ in job.selection],
                entity_id=job.entity_id,
                historical=job.historical,
            )
        else:
            by_id = PayslipVersion.objects.in_bulk(sid for _, sid in job.selection)
            slips = [by_id[sid] for _, sid in job.selection]
    if job.kind in FORMAL:
        return bank_file(snap, job.entity_id, ids)
    return employee_files(job, slips)


@transaction.atomic
def _publish(job_id, lease, filename, sha, path, version):
    job = PayslipExport.objects.get(pk=job_id)
    _valid_state(job)
    job = PayslipExport.objects.select_for_update().select_related("requested_by").get(pk=job_id)
    _permit(job.requested_by, job.kind in FORMAL)
    if job.state != JobState.RUNNING or job.lease != lease:
        raise FileUnavailable("LEASE_LOST")
    job.filename, job.sha256, job.storage_key, job.key_version = filename, sha, path, version
    job.state, job.error_code, job.lease_until = JobState.READY, "", None
    job.save(
        update_fields=[
            "filename",
            "sha256",
            "storage_key",
            "key_version",
            "state",
            "error_code",
            "lease_until",
        ]
    )
    audit(
        job.requested_by,
        "payslip.export.generated",
        "PayslipExport",
        job.pk,
        sha=sha,
        detail={**_details(job, "READY"), "scope": [p for p, _ in job.selection]},
    )


@sensitive_variables()
def render_job(job_id):
    lease = uuid4()
    job = _reserve(job_id, lease)
    if job is None:
        return False
    path = ""
    try:
        version, cipher = _cipher()
        filename, content = _build(job)
        if len(content) > FILE_BYTE_LIMIT:
            raise FileUnavailable("EXPORT_TOO_LARGE")
        sha = hashlib.sha256(content).hexdigest()
        path = default_storage.save(
            f"private/payroll-files/{uuid4().hex}.enc", ContentFile(cipher.encrypt(content))
        )
        _publish(job_id, lease, filename, sha, path, version)
        return False
    except FileUnavailable as exc:
        error_code = str(exc)
    except PermissionDenied:
        error_code = "AUTHORIZATION_REVOKED"
    except HttpError as exc:
        error_code = "SOURCE_UNAVAILABLE" if exc.status_code == 503 else "CLOSE_OR_CONFIG_CHANGED"
    except Exception:
        error_code = "FILE_GENERATION_FAILED"
    if path:
        # 未发布的随机密文永不供下载；由私有对象生命周期兜底清理。
        with suppress(Exception):
            default_storage.delete(path)
    updated = PayslipExport.objects.filter(pk=job_id, lease=lease, state=JobState.RUNNING).update(
        state=JobState.FAILED, error_code=error_code, lease_until=None
    )
    if updated:
        audit(
            job.requested_by,
            "payslip.export.failed",
            "PayslipExport",
            job_id,
            detail={**_details(job, "FAILED"), "error_code": error_code, "attempt": job.attempts},
        )
    return bool(
        updated
        and job.attempts < MAX_ATTEMPTS
        and error_code in {"SOURCE_UNAVAILABLE", "FILE_GENERATION_FAILED"}
    )


@sensitive_variables()
def download(actor, job_id, *, formal):
    job = _job(actor, job_id, formal)
    try:
        return _download(actor, job, formal)
    except (HttpError, PermissionDenied):
        audit(
            job.requested_by,
            "payslip.export.download_failed",
            "PayslipExport",
            job.pk,
            sha=job.sha256,
            detail=_details(job, "FAILED"),
        )
        raise


@sensitive_variables()
def _download(actor, job, formal):
    job_id = job.pk
    with transaction.atomic():
        _valid_state(job)
    if job.state != JobState.READY:
        raise HttpError(409, "导出文件尚不可下载")
    try:
        with default_storage.open(job.storage_key, "rb") as stream:
            content = _cipher(job.key_version)[1].decrypt(stream.read())
    except Exception:
        # 远端 Storage 的异常可能携带签名地址；不把适配器错误回传到页面或普通日志。
        raise HttpError(503, "私有文件暂不可读或校验失败") from None
    if hashlib.sha256(content).hexdigest() != job.sha256:
        raise HttpError(503, "文件校验失败，请重新生成")
    with transaction.atomic():
        _valid_state(job)
        user = _permit(actor, formal)
        if not formal:
            selected = dict(job.selection)
            entries = list(
                PayslipEligibility.objects.filter(close_id=job.close_id, person_id__in=selected)
            )
            # 汇总 Excel 本身不是逐人工资条，不据此放行个人送达登记。
            if job.kind != "EXCEL":
                PayslipDeliveryLog.objects.bulk_create(
                    [
                        PayslipDeliveryLog(
                            eligibility=e,
                            slip_id=e.slip_id,
                            actor=user,
                            export=job,
                            action="EXPORTED",
                        )
                        for e in entries
                    ]
                )
                PayslipEligibility.objects.filter(
                    pk__in=[e.pk for e in entries], state=State.GENERATED
                ).update(state=State.EXPORTED)
        audit(
            user,
            "payslip.export.download",
            "PayslipExport",
            job_id,
            sha=job.sha256,
            detail={**_details(job, "DOWNLOADED"), "scope": [p for p, _ in job.selection]},
        )
    response = FileResponse(
        BytesIO(content),
        as_attachment=True,
        filename=job.filename,
        content_type="application/octet-stream",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response
