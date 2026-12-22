"""独立于工资归档的申报文件。每次下载都重核主体、用户权限和依据版本。"""

from contextlib import suppress
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..models import PayrollAttendanceCycle, TaxFilingExport
from .filing_access import EXPORT, PREPARE, permitted_entities, require_entity
from .filing_decisions import confirm as confirm
from .filing_ledger import current_group
from .filing_ledger import ledger as ledger
from .filing_templates import render_filing
from .monthly_adjustments import draft_month
from .payroll_audit import record_payroll_sensitive_audit
from .payslip_exports import _cipher, _derive_fernet_cipher
from .payslip_files import FILE_BYTE_LIMIT, FileUnavailable

MAX_ATTEMPTS = 3
LEASE = timedelta(minutes=10)
_IDENTITY_KEY_PREFIX = "identity:"
_FILING_IDENTITY_PURPOSE = b"MMOS:payroll-tax-filing-file:identity:v1"
_KEY_VERSION_MAX_LENGTH = 64


@sensitive_variables()
def _filing_cipher(version=None):
    """申报底表文件加密密钥解析。

    优先使用归档密钥环 PAYROLL_CLOSE_ENCRYPTION_KEYS；若尚未配置归档密钥环
    （报税准备独立于工资归档），则从已就绪的薪资证件密钥环 PAYROLL_IDENTITY_ENCRYPTION_KEYS
    按独立域派生文件密钥并在 key_version 显式标记命名空间。严禁回退到 DJANGO_SECRET_KEY。
    """
    if version is not None:
        if isinstance(version, str) and version.startswith(_IDENTITY_KEY_PREFIX):
            raw_version = version.removeprefix(_IDENTITY_KEY_PREFIX)
            id_version, cipher = _derive_fernet_cipher(
                getattr(settings, "PAYROLL_IDENTITY_ENCRYPTION_KEYS", {}),
                "",
                purpose=_FILING_IDENTITY_PURPOSE,
                version=raw_version,
            )
            return f"{_IDENTITY_KEY_PREFIX}{id_version}", cipher
        return _cipher(version)

    close_keys = getattr(settings, "PAYROLL_CLOSE_ENCRYPTION_KEYS", None)
    if close_keys:
        close_version, cipher = _cipher()
        if close_version.startswith(_IDENTITY_KEY_PREFIX):
            raise FileUnavailable("ENCRYPTION_UNAVAILABLE")
        return close_version, cipher
    id_version, cipher = _derive_fernet_cipher(
        getattr(settings, "PAYROLL_IDENTITY_ENCRYPTION_KEYS", {}),
        getattr(settings, "PAYROLL_IDENTITY_ACTIVE_KEY", ""),
        purpose=_FILING_IDENTITY_PURPOSE,
    )
    stored_version = f"{_IDENTITY_KEY_PREFIX}{id_version}"
    if len(stored_version) > _KEY_VERSION_MAX_LENGTH:
        raise FileUnavailable("ENCRYPTION_UNAVAILABLE")
    return stored_version, cipher


def _audit(user, job, action):
    record_payroll_sensitive_audit(
        actor=user,
        action=action,
        object_type="TaxFilingExport",
        object_id=job.pk,
        export_sha256=job.sha256,
        detail={
            "month": job.month.strftime("%Y-%m"),
            "entity_id": job.entity_id,
            "tax_type": job.tax_type,
            "digest": job.digest,
            "people": job.people,
            "total": str(job.total),
            "state": job.state,
            "attempts": job.attempts,
            "error": job.error,
        },
    )


def _status(job):
    return {"id": job.pk, "state": job.state, "error": job.error}


def status(actor, job_id):
    job = get_object_or_404(TaxFilingExport, pk=job_id)
    if job.entity_id not in permitted_entities(actor, PREPARE) | permitted_entities(actor, EXPORT):
        raise PermissionDenied
    return _status(job)


def _fail(job, message):
    with transaction.atomic():
        if TaxFilingExport.objects.filter(pk=job.pk, state=job.state, attempts=job.attempts).update(
            state="FAILED", error=message, updated_at=timezone.now()
        ):
            job.state = "FAILED"
            job.error = message
            _audit(job.requested_by, job, "TAX_FILING_FAILED")
            return True
    return False


def _enqueue(job):
    from ..tasks import render_tax_filing

    try:
        render_tax_filing.delay(job.pk)
    except Exception:
        _fail(job, "任务投递失败，请重新生成")


@transaction.atomic
def request_export(actor, *, month, entity_id, tax_type, digest, idempotency_key):
    user = require_entity(actor, PREPARE, entity_id)
    start = draft_month(month)
    group = current_group(start, entity_id, tax_type, digest)
    try:
        _filing_cipher()
    except FileUnavailable:
        raise HttpError(503, "申报文件加密密钥未配置或不可用，请核对加密配置后重试") from None
    job, created = TaxFilingExport.objects.get_or_create(
        requested_by=user,
        idempotency_key=idempotency_key,
        defaults=dict(
            month=start,
            entity_id=entity_id,
            tax_type=tax_type,
            digest=digest,
            people=len(group.people),
            total=group.total,
        ),
    )
    if (job.month, job.entity_id, job.tax_type, job.digest) != (start, entity_id, tax_type, digest):
        raise HttpError(409, "重复请求的文件参数不一致")
    if created:
        _audit(user, job, "TAX_FILING_REQUESTED")
        transaction.on_commit(lambda: _enqueue(job))
    return _status(job)


def _check_job(job):
    require_entity(job.requested_by, PREPARE, job.entity_id)
    return current_group(job.month, job.entity_id, job.tax_type, job.digest)


def _lock_month(job):
    if (
        not PayrollAttendanceCycle.objects.select_for_update()
        .filter(month=job.month, status="SEALED")
        .first()
    ):
        raise HttpError(409, "工资月封口状态已变更")


@sensitive_variables()
def render_job(job_id):
    """同一任务只有最新领取的尝试可以发布，失败的私有临时密文不对外提供。"""
    with transaction.atomic():
        job = TaxFilingExport.objects.select_for_update().get(pk=job_id)
        if job.state == "READY" or job.attempts >= MAX_ATTEMPTS:
            return False
        if job.state == "RUNNING" and job.updated_at > timezone.now() - LEASE:
            return False
        job.state = "RUNNING"
        job.error = ""
        job.attempts += 1
        job.save(update_fields=("attempts", "error", "updated_at", "state"))
    path = ""
    retry = False
    try:
        group = _check_job(job)
        version, cipher = _filing_cipher()
        content = render_filing(job.tax_type, group.values())
        if len(content) > FILE_BYTE_LIMIT:
            raise FileUnavailable("EXPORT_TOO_LARGE")
        path = default_storage.save(
            f"private/tax-filings/{uuid4().hex}.enc", ContentFile(cipher.encrypt(content))
        )
        with transaction.atomic():
            _lock_month(job)
            _check_job(job)
            current = TaxFilingExport.objects.select_for_update().get(pk=job_id)
            if current.state != "RUNNING" or current.attempts != job.attempts:
                raise FileUnavailable("LEASE_LOST")
            current.state = "READY"
            current.key_version = version
            current.sha256 = sha256(content).hexdigest()
            current.storage_key = path
            current.save(
                update_fields=("state", "key_version", "sha256", "storage_key", "updated_at")
            )
            _audit(current.requested_by, current, "TAX_FILING_GENERATED")
        return False
    except PermissionDenied:
        message = "生成权限已变更"
    except HttpError as error:
        message = "申报依据不可用，请重新核对"
        retry = error.status_code == 503
    except FileUnavailable:
        message = "无法加密或保存申报文件"
    except Exception:
        # Storage 异常可能含私有地址，只写入受控错误类别。
        message = "申报文件生成失败"
        retry = True
    if path:
        with suppress(Exception):
            default_storage.delete(path)
    return _fail(job, message) and retry and job.attempts < MAX_ATTEMPTS


@sensitive_variables()
def download(actor, job_id):
    job = get_object_or_404(TaxFilingExport, pk=job_id)
    user = require_entity(actor, EXPORT, job.entity_id)
    try:
        if job.state != "READY":
            raise HttpError(409, "报税底表尚未生成")
        try:
            with default_storage.open(job.storage_key, "rb") as stream:
                content = _filing_cipher(job.key_version)[1].decrypt(stream.read())
        except Exception:
            raise HttpError(503, "申报文件暂不可读，请重新生成") from None
        if sha256(content).hexdigest() != job.sha256:
            raise HttpError(503, "申报文件校验失败，请重新生成")
        with transaction.atomic():
            _lock_month(job)
            require_entity(actor, EXPORT, job.entity_id)
            current_group(job.month, job.entity_id, job.tax_type, job.digest)
            job.downloaded_at = timezone.now()
            job.save(update_fields=("downloaded_at", "updated_at"))
            _audit(user, job, "TAX_FILING_DOWNLOADED")
    except (HttpError, PermissionDenied):
        _audit(user, job, "TAX_FILING_DOWNLOAD_FAILED")
        raise
    response = FileResponse(
        BytesIO(content),
        as_attachment=True,
        filename=f"{job.month:%Y-%m}-{job.entity_id}-{job.tax_type}-申报.xls",
        content_type="application/vnd.ms-excel",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def receipt(actor, key):
    from ..models import TaxFilingVersion
    from .filing_access import COMPENSATION
    from .filing_read import all_parts

    version = get_object_or_404(TaxFilingVersion, confirmed_by=actor, idempotency_key=key)
    owners = {p["entity_id"] for p in all_parts(version)}
    if not owners <= permitted_entities(actor, PREPARE) or (
        version.compensation is not None and not owners <= permitted_entities(actor, COMPENSATION)
    ):
        raise PermissionDenied
    return {"version": version.version}
