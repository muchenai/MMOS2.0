"""Private, versioned copies of personnel files. Network and storage writes run off transaction."""

import hashlib
from datetime import timedelta
from uuid import uuid4

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from ..feishu.approval_client import FeishuApprovalClient
from ..feishu.contract_client import BitableViewReader
from ..feishu.finance_approval_attachments import download_attachment_bytes
from ..models import PersonnelAttachmentArchive as Archive
from ..storage import save_owned_upload
from .personal_information import BANK_FIELD, approval_files, current_mapping, file_name
from .personnel_source_preflight import _source

MAX_BYTES = 10 * 1024 * 1024
MAX_ATTEMPTS = 4
APPROVAL_PREFIX = "approval:"


def key_digest(*parts):
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()


def _extract_account_text(value):
    from collections.abc import Mapping

    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "".join(_extract_account_text(item) for item in value)
    if isinstance(value, Mapping):
        for key in ("text", "value"):
            if key in value and value[key] is not None:
                return _extract_account_text(value[key])
    return ""


def account_fingerprint(value):
    text = _extract_account_text(value)
    if not text:
        return ""
    number = "".join(text.split()).replace("-", "")
    if not 12 <= len(number) <= 32 or not number.isascii() or not number.isdecimal():
        return ""
    return salted_hmac("personnel-attachment-account", number, algorithm="sha256").hexdigest()


def _enqueue(pk):
    from ..tasks import archive_personnel_attachment_task

    try:
        archive_personnel_attachment_task.delay(pk)
    except Exception:
        # Recovery reads the committed row even if the broker was down at commit time.
        return


def reserve_attachment(*, person_id, field_id, fingerprint, **facts):
    version = key_digest(
        facts["employee_no"],
        facts["tenant_key"],
        facts["source_digest"],
        facts["source_record_id"],
        field_id,
        fingerprint,
        facts["account_fingerprint"],
    )
    row, created = Archive.objects.get_or_create(
        person_id=person_id,
        version_key=version,
        defaults={
            **facts,
            "field_id": field_id,
            "fingerprint": fingerprint,
            "next_attempt_at": timezone.now(),
        },
    )
    if created:
        transaction.on_commit(lambda: _enqueue(row.pk))
    return row


def reserve_approval_attachments(evidence, files, bank):
    event = evidence.event
    for field, attachments in files.items():
        for reference, value in attachments.items():
            reserve_attachment(
                person_id=evidence.person_id,
                employee_no=evidence.person_mapping.employee_no_snapshot,
                field_id=current_mapping().fields[field],
                fingerprint=key_digest(reference),
                field_name=APPROVAL_PREFIX + field,
                approval_event=event,
                tenant_key=event.config.tenant.tenant_key,
                source_digest=key_digest(event.correlation_key, evidence.effective_at.isoformat()),
                source_record_id=event.instance_code,
                account_fingerprint=account_fingerprint(bank.get("bank_account"))
                if field == BANK_FIELD
                else "",
                name=file_name(value),
                observed_at=evidence.effective_at,
            )


def attachment_view(row):
    return {
        "name": row.name,
        "download_url": (
            f"/api/v1/hr/people/{row.person_id}/feishu-source/attachments/"
            f"{row.field_id}/{row.version_key}"
        ),
        "state": row.state,
        "observed_at": row.observed_at.isoformat(),
    }


def archive_rows(person_id):
    return Archive.objects.filter(
        person_id=person_id, employee_no=F("person__employee_no")
    ).order_by("-observed_at", "-pk")


def _approval_bytes(row):
    event = row.approval_event
    if event.config.tenant.status != "ACTIVE" or (
        event.config.tenant.tenant_key != row.tenant_key
        or not event.config.read_enabled
        or (event.app_id, event.tenant_id) != (event.config.app_id, event.config.tenant_id)
        or event.approval_code != current_mapping().approval_code
        or event.instance_code != row.source_record_id
    ):
        raise ValueError("archive_source_changed")
    detail = FeishuApprovalClient(app_id=event.app_id).fetch_instance(
        event.instance_code, event.approval_code
    )
    expected_time = event.details.get("personal_info_approved_at")
    if (
        not detail.actionable
        or detail.end_time is None
        or detail.end_time.isoformat() != expected_time
    ):
        raise ValueError("archive_approval_changed")
    name = row.field_name.removeprefix(APPROVAL_PREFIX)
    for reference, value in approval_files(detail, name).items():
        if key_digest(reference) == row.fingerprint:
            return download_attachment_bytes(value)
    raise ValueError("archive_original_missing")


def _source_bytes(row):
    from .personnel_source import _mapping_digest

    if row.approval_event_id:
        return _approval_bytes(row)
    if row.source_digest != _mapping_digest():
        raise ValueError("archive_source_changed")
    return BitableViewReader(
        _source(settings.FEISHU_PERSONNEL_SOURCE), app_profile="hr"
    ).download_attachment(row.file_token, row.field_id, row.source_record_id, max_bytes=MAX_BYTES)


def _claim(pk):
    now = timezone.now()
    with transaction.atomic():
        row = (
            Archive.objects.select_for_update()
            .filter(pk=pk, state=Archive.State.PENDING, next_attempt_at__lte=now)
            .first()
        )
        if row is None:
            return None
        if row.attempt_count >= MAX_ATTEMPTS:
            row.state, row.error_code = Archive.State.FAILED, "attachment_retry_exhausted"
            row.next_attempt_at = row.fence = None
            row.save(update_fields=["state", "error_code", "next_attempt_at", "fence"])
            return None
        row.attempt_count += 1
        row.fence, row.next_attempt_at = uuid4(), now + timedelta(minutes=5)
        row.save(update_fields=["attempt_count", "fence", "next_attempt_at"])
        return row


@sensitive_variables()
def archive_personnel_attachment(pk):
    row = _claim(pk)
    if row is None:
        return False
    try:
        if not archive_rows(row.person_id).filter(pk=pk).exists():
            raise ValueError("archive_person_changed")
        if not row.storage_path or not default_storage.exists(row.storage_path):
            data = _source_bytes(row)
            if not data or len(data) > MAX_BYTES:
                raise ValueError("archive_file_size_invalid")
            digest = hashlib.sha256(data).hexdigest()
            if row.content_digest and digest != row.content_digest:
                raise ValueError("archive_file_changed")
            if not row.storage_path:
                row.content_digest = digest
                row.storage_path = f"hr/personnel-archive/{row.person_id}/{row.pk}/{row.fence.hex}"
                # Reserve ownership before storage so a worker crash can recover the exact copy.
                if not Archive.objects.filter(
                    pk=pk, fence=row.fence, next_attempt_at__gt=timezone.now()
                ).update(storage_path=row.storage_path, content_digest=digest):
                    return False
            save_owned_upload(default_storage, row.storage_path, ContentFile(data))
        _verified_storage_bytes(row)
    except Exception:
        # The exception may contain a token, URL or storage credentials.
        terminal = row.attempt_count >= MAX_ATTEMPTS
        Archive.objects.filter(pk=row.pk, fence=row.fence).update(
            state=Archive.State.FAILED if terminal else Archive.State.PENDING,
            error_code="attachment_archive_unavailable",
            next_attempt_at=None
            if terminal
            else timezone.now() + timedelta(minutes=row.attempt_count),
            fence=None,
        )
        return False
    return bool(
        Archive.objects.filter(pk=pk, fence=row.fence, next_attempt_at__gt=timezone.now()).update(
            state=Archive.State.ARCHIVED,
            file_token="",
            error_code="",
            next_attempt_at=None,
            fence=None,
        )
    )


def recover_personnel_attachments(*, limit=100):
    pending = list(
        Archive.objects.filter(state=Archive.State.PENDING, next_attempt_at__lte=timezone.now())
        .order_by("next_attempt_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in pending:
        _enqueue(pk)
    return len(pending)


@sensitive_variables()
def _verified_storage_bytes(row):
    with default_storage.open(row.storage_path, "rb") as file:
        data = file.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES or hashlib.sha256(data).hexdigest() != row.content_digest:
        raise ValueError("archive_file_digest_invalid")
    return data


@sensitive_variables()
def read_archived_bytes(row):
    if row.state != Archive.State.ARCHIVED:
        raise HttpError(409, "原件尚未归档或读取失败")
    try:
        return _verified_storage_bytes(row)
    except Exception:
        raise HttpError(503, "归档原件暂不可用") from None
