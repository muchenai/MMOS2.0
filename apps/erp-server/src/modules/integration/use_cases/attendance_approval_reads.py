"""Read current source state on every attendance event, independent of execution."""

from datetime import timedelta
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.attendance_forms import attendance_codes
from ..models import (
    AttendanceApprovalHistory,
    AttendanceApprovalRead,
    FeishuSyncConfig,
    IntegrationInboxEvent,
)
from .approval_display_access import outing_configs
from .approval_display_metadata import enrich_approval_display
from .approval_display_sync import _record
from .approval_inbox import scoped_digest

WINDOW = timedelta(hours=10)


def _enqueue_read(pk):
    from ..tasks import read_attendance_approval_task

    transaction.on_commit(
        lambda: read_attendance_approval_task.apply_async(args=[pk], retry=False), robust=True
    )


@transaction.atomic
def request_attendance_read(config, instance_code, approval_code, request_key):
    if (
        approval_code not in attendance_codes()
        or not outing_configs().filter(pk=config.pk).exists()
    ):
        return None
    # Configuration locking serializes both read requests and signed SDK receipts.
    FeishuSyncConfig.objects.select_for_update().get(pk=config.pk)
    row, created = AttendanceApprovalRead.objects.select_for_update().get_or_create(
        config=config,
        instance_code=instance_code,
        defaults={
            "config_version": config.version,
            "approval_code": approval_code,
            "request_key": request_key,
        },
    )
    if row.approval_code != approval_code:
        raise ValueError("approval_read_identity_conflict")
    if not created and row.request_key != request_key:
        row.generation += 1
        row.request_key = request_key
        row.config_version = config.version
        row.attempt_count = 0
        row.next_attempt_at = None
        row.state = "pending"
        row.lease_token = row.lease_until = None
        row.save()
    if row.state in {"pending", "failed"}:
        _enqueue_read(row.pk)
    return row.pk


def request_attendance_event_read(event_id):
    event = (
        IntegrationInboxEvent.objects.select_related("config")
        .filter(
            pk=event_id,
            config__in=outing_configs(),
            approval_code__in=attendance_codes(),
            verified_at__isnull=False,
        )
        .first()
    )
    if event:
        return request_attendance_read(
            event.config, event.instance_code, event.approval_code, f"event:{event.pk}"
        )
    return None


def _runnable(now):
    return (
        Q(state="pending", next_attempt_at__isnull=True)
        | Q(state="pending", next_attempt_at__lte=now)
        | Q(state="running", lease_until__lte=now)
    )


@transaction.atomic
def _claim(model, pk):
    row = model.objects.select_for_update().filter(pk=pk).filter(_runnable(timezone.now())).first()
    if row is None:
        return None
    if row.attempt_count >= 4:
        row.state = "failed"
        row.error_code = "approval_read_attempts_exhausted"
        row.save()
        return None
    row.attempt_count += 1
    row.state = "running"
    row.lease_token = uuid4()
    row.lease_until = timezone.now() + timedelta(minutes=3)
    row.save()
    return row


def _configured(row):
    return outing_configs().filter(pk=row.config_id, version=row.config_version).exists()


def _fail(model, claimed, error):
    code = error.code if isinstance(error, ApprovalReadError) else str(error)
    if not code.startswith("approval_") or not code.replace("_", "").isalnum():
        code = "approval_read_unavailable"
    model.objects.filter(pk=claimed.pk, lease_token=claimed.lease_token).update(
        state="pending" if claimed.attempt_count < 4 else "failed",
        error_code=code,
        lease_token=None,
        lease_until=None,
        next_attempt_at=timezone.now() + timedelta(seconds=30 * 2 ** (claimed.attempt_count - 1)),
    )


def read_attendance_approval(pk):
    row = _claim(AttendanceApprovalRead, pk)
    if row is None:
        return
    try:
        if not _configured(row):
            raise ValueError("approval_read_configuration_changed")
        payload = FeishuApprovalClient(app_id=row.config.app_id).fetch_display_metadata(
            row.instance_code, row.approval_code
        )
        if (
            payload.instance.instance_code != row.instance_code
            or payload.instance.approval_code != row.approval_code
        ):
            raise ValueError("approval_read_identity_conflict")
        with transaction.atomic():
            config = FeishuSyncConfig.objects.select_for_update().get(pk=row.config_id)
            current = AttendanceApprovalRead.objects.select_for_update().get(pk=pk)
            if (
                current.lease_token != row.lease_token
                or current.generation != row.generation
                or current.lease_until <= timezone.now()
            ):
                return
            if not _configured(row):
                raise ValueError("approval_read_configuration_changed")
            event, _ = _record(config, payload.instance)
            if enrich_approval_display(event.pk, _payload=payload) is None:
                raise ValueError("approval_display_stale")
            current.state = "succeeded"
            current.error_code = ""
            current.last_success_at = timezone.now()
            current.last_success_fields = payload.form_fields or {}
            current.processed_generation = row.generation
            current.lease_token = current.lease_until = None
            current.next_attempt_at = None
            current.save()
    except (ApprovalReadError, ValueError) as exc:
        _fail(AttendanceApprovalRead, row, exc)


def _enqueue_history(pk):
    from ..tasks import read_attendance_approval_history_task

    transaction.on_commit(
        lambda: read_attendance_approval_history_task.apply_async(args=[pk], retry=False),
        robust=True,
    )


@transaction.atomic
def request_attendance_approval_history(*, start_at, through_at, request_key):
    if (
        not start_at.tzinfo
        or not through_at.tzinfo
        or start_at >= through_at
        or not request_key
        or len(request_key) > 128
    ):
        raise ValueError("approval_history_range_invalid")
    configs = list(outing_configs())
    if not configs:
        raise ValueError("approval_read_not_configured")
    ids = []
    for config in configs:
        for code in attendance_codes():
            row, _ = AttendanceApprovalHistory.objects.get_or_create(
                config=config,
                approval_code=code,
                request_key=request_key,
                defaults={
                    "config_version": config.version,
                    "start_at": start_at,
                    "through_at": through_at,
                    "cursor_at": start_at,
                },
            )
            if (
                row.start_at != start_at
                or row.through_at != through_at
                or row.config_version != config.version
            ):
                raise ValueError("approval_history_request_conflict")
            ids.append(row.pk)
            if row.state == "pending":
                _enqueue_history(row.pk)
    return ids


def backfill_attendance_approval_history(actor, *, start_date, through_date):
    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation

    from .approval_display_access import approval_read_scopes

    approval_read_scopes(actor)
    if start_date > through_date:
        raise HttpError(422, "开始日期不能晚于结束日期")
    if (through_date - start_date).days > 366:
        raise HttpError(422, "单次补读时间范围不能超过 366 天")
    tz = ZoneInfo("Asia/Shanghai")
    start_at = datetime.combine(start_date, time.min, tzinfo=tz)
    through_at = datetime.combine(through_date + timedelta(days=1), time.min, tzinfo=tz)
    request_key = f"ui:{start_date.isoformat()}:{through_date.isoformat()}:{uuid4().hex[:8]}"
    try:
        ids = request_attendance_approval_history(
            start_at=start_at, through_at=through_at, request_key=request_key
        )
    except ValueError as exc:
        code = str(exc)
        if code == "approval_read_not_configured":
            raise HttpError(409, "当前环境未配置可用的飞书审批读取应用或同步开关已关闭") from None
        raise HttpError(422, f"历史考勤审批补读参数无效：{code}") from None
    record_business_operation(
        actor=actor,
        action="attendance_approval_history.backfill_requested",
        object_type="attendance_approval_history",
        object_id=ids[0] if ids else 0,
        after={
            "start_date": start_date.isoformat(),
            "through_date": through_date.isoformat(),
            "job_ids": ids,
            "request_key": request_key,
        },
    )
    return {
        "job_ids": ids,
        "queued_count": len(ids),
        "start_date": start_date,
        "through_date": through_date,
    }


def read_attendance_approval_history(pk):
    row = _claim(AttendanceApprovalHistory, pk)
    if row is None:
        return
    try:
        if not _configured(row):
            raise ValueError("approval_read_configuration_changed")
        end = min(row.cursor_at + WINDOW, row.through_at)
        page = FeishuApprovalClient(app_id=row.config.app_id).list_instances(
            row.approval_code,
            start_time=row.cursor_at,
            end_time=end,
            page_token=row.page_token or None,
        )
        with transaction.atomic():
            config = FeishuSyncConfig.objects.select_for_update().get(pk=row.config_id)
            current = AttendanceApprovalHistory.objects.select_for_update().get(pk=pk)
            if current.lease_token != row.lease_token or current.lease_until <= timezone.now():
                return
            if not _configured(row):
                raise ValueError("approval_read_configuration_changed")
            if page.has_more and (not page.page_token or page.page_token in current.seen_tokens):
                raise ValueError("approval_history_pagination_invalid")
            for instance in page.instance_codes:
                request_attendance_read(
                    config,
                    instance,
                    row.approval_code,
                    f"history:{pk}:{scoped_digest(row.cursor_at.isoformat(), row.page_token)}",
                )
            current.discovered_count += len(page.instance_codes)
            if page.has_more:
                current.page_token = page.page_token
                current.seen_tokens = [*current.seen_tokens, page.page_token]
            else:
                current.cursor_at = end
                current.page_token = ""
                current.seen_tokens = []
            current.state = "succeeded" if current.cursor_at >= current.through_at else "pending"
            current.completed_at = timezone.now() if current.state == "succeeded" else None
            current.attempt_count = 0
            current.error_code = ""
            current.next_attempt_at = None
            current.lease_token = current.lease_until = None
            current.save()
            if current.state == "pending":
                _enqueue_history(pk)
    except (ApprovalReadError, ValueError) as exc:
        _fail(AttendanceApprovalHistory, row, exc)


def recover_attendance_approval_reads():
    configs = outing_configs()
    for pk in (
        AttendanceApprovalRead.objects.filter(_runnable(timezone.now()), config__in=configs)
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    ):
        _enqueue_read(pk)
    for pk in (
        AttendanceApprovalHistory.objects.filter(_runnable(timezone.now()), config__in=configs)
        .order_by("pk")
        .values_list("pk", flat=True)[:20]
    ):
        _enqueue_history(pk)


def attendance_history_state(approval_code):
    configs = list(outing_configs().values_list("pk", flat=True))
    latest = list(
        AttendanceApprovalHistory.objects.filter(config_id__in=configs, approval_code=approval_code)
        .order_by("config_id", "-pk")
        .distinct("config_id")
    )
    states = {row.state for row in latest}
    if "failed" in states:
        return "FAILED"
    if states.intersection({"pending", "running"}):
        return "READING"
    return (
        "COMPLETED"
        if configs and len(latest) == len(configs) and states == {"succeeded"}
        else "NOT_READ"
    )
