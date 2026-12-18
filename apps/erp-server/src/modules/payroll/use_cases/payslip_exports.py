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

from erp_server.cli_helpers import facts_digest

from ..models.payslips import PayslipDeliveryLog, PayslipEligibility, PayslipExport, PayslipVersion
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
)
from .payslip_settlement import configuration, settlement_file

FORMAL = {"BANK", "TAX"}
EMPLOYEE = {"SINGLE", "ZIP", "EXCEL"}
MAX_ATTEMPTS = 3
JobState = PayslipExport.State


def _permit(actor, formal):
    return require_payroll_permission(actor, SETTLE if formal else EXPORT)


def _job(actor, job_id, formal):
    user = _permit(actor, formal)
    job = PayslipExport.objects.filter(
        pk=job_id, requested_by=user, kind__in=FORMAL if formal else EMPLOYEE
    ).first()
    if not job:
        raise HttpError(404, "找不到该类别的本人导出任务")
    return job


def status_dict(job):
    return {
        "id": job.pk,
        "close_id": job.close_id,
        "kind": job.kind,
        "state": job.state,
        "filename": job.filename,
        "sha256": job.sha256,
        "error_code": job.error_code,
        "people": len(job.selection),
        "attempts": job.attempts,
    }


def listed(actor, *, month, formal):
    user = _permit(actor, formal)
    qs = PayslipExport.objects.filter(
        requested_by=user, month=month, kind__in=FORMAL if formal else EMPLOYEE
    )
    return {"items": [status_dict(job) for job in qs.order_by("-pk")[:30]]}


def status(actor, job_id, *, formal):
    return status_dict(_job(actor, job_id, formal))


def _enqueue(job_id):
    from ..payslips_tasks import render_payroll_export

    try:
        render_payroll_export.delay(job_id)
    except Exception:
        # 经提交的领域意图仍在。用户可对同一任务重投，无需重建锁账或另出工资条。
        PayslipExport.objects.filter(pk=job_id, state=JobState.QUEUED).update(
            state=JobState.FAILED, error_code="BROKER_UNAVAILABLE"
        )


def _select(close_id, kind, file_format, person_id, department):
    entries = PayslipEligibility.objects.filter(close_id=close_id)
    if kind in FORMAL:
        if file_format or person_id or department:
            raise HttpError(422, "发薪与报税表只能按当前有效版本导出整月数据")
    else:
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
        [pid, None if kind in FORMAL else sid]
        for pid, sid in entries.order_by("person_id").values_list("person_id", "slip_id")
    ]
    if not selection or (kind not in FORMAL and any(sid is None for _, sid in selection)):
        raise HttpError(409, "没有可导出的员工或部分工资条尚未生成，本次未导出")
    return selection


@transaction.atomic
def request_export(
    actor,
    *,
    close_id=None,
    month=None,
    reason="",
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
    close_id = resolve_close_id(
        user, close_id=close_id, month=month, reason=reason, materialize=formal
    )
    snap = lock_current(close_id)
    digest = facts_digest(configuration(kind)) if formal else ""
    params = {
        "kind": kind,
        "file_format": file_format,
        "person_id": person_id,
        "department": department,
    }

    def perform():
        selection = _select(close_id, kind, file_format, person_id, department)
        if formal and {pid for pid, _ in selection} != {row["person_id"] for row in snap["rows"]}:
            raise HttpError(409, "可导出工资条的人员名单不完整，本次未导出")
        job = PayslipExport.objects.create(
            close_id=close_id,
            requested_by=user,
            month=snap["month"],
            kind=kind,
            file_format=file_format,
            config_digest=digest,
            selection=selection,
        )
        audit(
            user,
            "payslip.export.request",
            "PayslipExport",
            job.pk,
            detail={
                "close_id": close_id,
                "kind": kind,
                "people": len(selection),
                "config_digest": digest,
            },
        )
        transaction.on_commit(lambda: _enqueue(job.pk))
        return {"job_id": job.pk}

    ref = receipt(user, close_id, idempotency_key, "export", params, perform)
    return {"receipt_id": ref["receipt_id"], **status(actor, ref["job_id"], formal=formal)}


def _valid_state(job, *, snap=None):
    snap = snap or lock_current(job.close_id)
    if job.kind in FORMAL:
        if facts_digest(configuration(job.kind)) != job.config_digest:
            raise HttpError(409, "财务核准模板已变，请按新配置重新申请")
    else:
        expected = {pid: sid for pid, sid in job.selection}
        current = dict(
            PayslipEligibility.objects.filter(
                close_id=job.close_id, person_id__in=expected
            ).values_list("person_id", "slip_id")
        )
        if current != expected:
            raise HttpError(409, "工资条出具版本已变，请重新申请")
    return snap


@transaction.atomic
def retry_export(actor, job_id, *, formal, idempotency_key):
    job = _job(actor, job_id, formal)
    snap = lock_current(job.close_id)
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
        audit(job.requested_by, "payslip.export.retry", "PayslipExport", job.pk)
        transaction.on_commit(lambda: _enqueue(job.pk))
        return {"job_id": job.pk}

    ref = receipt(
        job.requested_by, job.close_id, idempotency_key, "retry", {"job_id": job.pk}, perform
    )
    return {"receipt_id": ref["receipt_id"], **status(actor, job_id, formal=formal)}


@sensitive_variables()
def _cipher(version=None):
    from base64 import b64decode, urlsafe_b64encode
    from hmac import digest

    keys = getattr(settings, "PAYROLL_CLOSE_ENCRYPTION_KEYS", {})
    version = version or getattr(settings, "PAYROLL_CLOSE_ACTIVE_KEY", "")
    try:
        seed = b64decode(keys[version], altchars=b"-_", validate=True)
        if len(seed) != 32:
            raise ValueError
        # 同一归档密钥环内分用途派生；文件密钥不能用来解密锁账身份快照。
        return version, Fernet(
            urlsafe_b64encode(digest(seed, b"MMOS:payroll-export-file:v1", "sha256"))
        )
    except (KeyError, TypeError, ValueError):
        raise FileUnavailable("ENCRYPTION_UNAVAILABLE") from None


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
            conf = configuration(job.kind)
            ids = services.locked_export_identities(
                user, job.close_id, [pid for pid, _ in job.selection]
            )
        else:
            by_id = PayslipVersion.objects.in_bulk(sid for _, sid in job.selection)
            slips = [by_id[sid] for _, sid in job.selection]
    if job.kind in FORMAL:
        return settlement_file(snap, job.kind, conf, ids)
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
        detail={
            "kind": job.kind,
            "close_id": job.close_id,
            "scope": [p for p, _ in job.selection],
            "config_digest": job.config_digest,
        },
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
            detail={"error_code": error_code, "attempt": job.attempts},
        )
    return bool(
        updated
        and job.attempts < MAX_ATTEMPTS
        and error_code in {"SOURCE_UNAVAILABLE", "FILE_GENERATION_FAILED"}
    )


@sensitive_variables()
def download(actor, job_id, *, formal):
    job = _job(actor, job_id, formal)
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
            detail={
                "close_id": job.close_id,
                "kind": job.kind,
                "scope": [p for p, _ in job.selection],
            },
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
