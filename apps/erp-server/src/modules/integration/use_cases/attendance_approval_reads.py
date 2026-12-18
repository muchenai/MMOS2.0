"""Read current source state on HR approval events and run resumable read-only history backfills."""

from datetime import datetime, time, timedelta
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Count, F, Q
from django.utils import timezone

from ..dto.approval_display import validate_backfill_range
from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.attendance_forms import attendance_codes
from ..feishu.outing import OUTING_CODE
from ..models import (
    AttendanceApprovalHistory,
    AttendanceApprovalHistoryItem,
    AttendanceApprovalRead,
    IntegrationInboxEvent,
)
from .approval_display_access import approval_read_scopes, full_scope, outing_configs
from .approval_display_metadata import enrich_approval_display
from .approval_display_sync import _record
from .approval_inbox import scoped_digest

WINDOW = timedelta(days=7)
MAX_HISTORY_PAGES_PER_TURN = 5
HISTORY_TURN_BUDGET_SECONDS = 15.0
READ_ENQUEUE_BURST = 8
READ_ENQUEUE_STEP_SECONDS = 1
BEIJING = ZoneInfo("Asia/Shanghai")

WRITABLE_APPROVAL_TYPES = frozenset(
    {
        "RESIGNATION",
        "PROBATION_CONVERSION",
        "POSITION_TRANSFER",
        "SALARY_ADJUSTMENT",
        "PERSONAL_INFO_CHANGE",
    }
)


def backfill_code_map() -> dict[str, str]:
    mapping = {kind: item.approval_code for kind, item in DISPLAY_MAPPINGS.items()}
    mapping["OUTING_REQUEST"] = OUTING_CODE
    return mapping


def supported_backfill_codes() -> tuple[str, ...]:
    return tuple(dict.fromkeys(backfill_code_map().values()))


def _enqueue_read(pk, *, countdown=0):
    from ..tasks import read_attendance_approval_task

    transaction.on_commit(
        lambda: read_attendance_approval_task.apply_async(
            args=[pk], countdown=countdown, retry=False
        ),
        robust=True,
    )


def _read_countdown(index: int) -> int:
    return (index // READ_ENQUEUE_BURST) * READ_ENQUEUE_STEP_SECONDS


def _lock_instance_read(config_id: int, instance_code: str) -> None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
            [f"approval-read:{config_id}:{instance_code}"],
        )


def _prepare_read(row, config_version, approval_code, request_key):
    if row.approval_code != approval_code:
        raise ValueError("approval_read_identity_conflict")
    if row.request_key == request_key and row.config_version == config_version:
        return False
    row.generation += 1
    row.request_key = request_key
    row.config_version = config_version
    row.attempt_count = 0
    row.error_code = ""
    row.next_attempt_at = None
    row.state = "pending"
    row.lease_token = row.lease_until = None
    return True


@transaction.atomic
def request_attendance_read(config, instance_code, approval_code, request_key, *, countdown=0):
    if (
        approval_code not in supported_backfill_codes()
        or not outing_configs().filter(pk=config.pk).exists()
    ):
        return None
    # Per-instance lock avoids serializing unrelated approval reads behind FeishuSyncConfig.
    _lock_instance_read(config.pk, instance_code)
    row, _ = AttendanceApprovalRead.objects.select_for_update().get_or_create(
        config=config,
        instance_code=instance_code,
        defaults={
            "config_version": config.version,
            "approval_code": approval_code,
            "request_key": request_key,
        },
    )
    if _prepare_read(row, config.version, approval_code, request_key):
        row.save()
    if row.state == "pending":
        if countdown:
            _enqueue_read(row.pk, countdown=countdown)
        else:
            _enqueue_read(row.pk)
    return row.pk


def _bulk_request_attendance_reads(history, instance_codes, request_key):
    """The locked history, its new memberships and its page cursor commit together."""
    seen = history.items.filter(read__instance_code__in=instance_codes).values_list(
        "read__instance_code", flat=True
    )
    codes = sorted(set(instance_codes).difference(seen))
    if not codes:
        return 0
    # A live event can create the same instance concurrently. Lock the winning row
    # before choosing the generation required by this batch.
    AttendanceApprovalRead.objects.bulk_create(
        [
            AttendanceApprovalRead(
                config_id=history.config_id,
                config_version=history.config_version,
                instance_code=code,
                approval_code=history.approval_code,
                request_key=request_key,
            )
            for code in codes
        ],
        ignore_conflicts=True,
    )
    rows = (
        AttendanceApprovalRead.objects.select_for_update()
        .filter(config_id=history.config_id, instance_code__in=codes)
        .order_by("instance_code")
    )
    items = []
    to_update = []
    enqueue_ids = []
    for row in rows:
        if _prepare_read(row, history.config_version, history.approval_code, request_key):
            to_update.append(row)
        items.append(
            AttendanceApprovalHistoryItem(history=history, read=row, generation=row.generation)
        )
        if row.state == "pending":
            enqueue_ids.append(row.pk)
    if to_update:
        AttendanceApprovalRead.objects.bulk_update(
            to_update,
            [
                "generation",
                "request_key",
                "config_version",
                "attempt_count",
                "error_code",
                "next_attempt_at",
                "state",
                "lease_token",
                "lease_until",
            ],
        )
    AttendanceApprovalHistoryItem.objects.bulk_create(items)
    for index, pk in enumerate(enqueue_ids):
        delay = _read_countdown(index)
        if delay:
            _enqueue_read(pk, countdown=delay)
        else:
            _enqueue_read(pk)
    return len(items)


def request_attendance_event_read(event_id):
    event = (
        IntegrationInboxEvent.objects.select_related("config")
        .filter(
            pk=event_id,
            config__in=outing_configs(),
            approval_code__in=supported_backfill_codes(),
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
    """Fetch one approval detail for read-only display without triggering HR execution writes."""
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
            current = (
                AttendanceApprovalRead.objects.select_for_update()
                .select_related("config__tenant")
                .get(pk=pk)
            )
            if (
                current.lease_token != row.lease_token
                or current.generation != row.generation
                or current.lease_until <= timezone.now()
            ):
                return
            if not _configured(row):
                raise ValueError("approval_read_configuration_changed")
            # Historical backfill records ONLY read-only API_POLL/OBSERVED events and display
            # metadata; it never queues approval execution jobs or mutates Person records.
            event, _ = _record(current.config, payload.instance)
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
def request_attendance_approval_history(*, start_at, through_at, request_key, approval_codes=None):
    if (
        not start_at.tzinfo
        or not through_at.tzinfo
        or start_at >= through_at
        or not request_key
        or len(request_key) > 128
    ):
        raise ValueError("approval_history_range_invalid")
    supported = set(supported_backfill_codes())
    target_codes = (
        tuple(dict.fromkeys(approval_codes)) if approval_codes is not None else attendance_codes()
    )
    if not target_codes or any(code not in supported for code in target_codes):
        raise ValueError("approval_history_type_invalid")
    configs = list(outing_configs())
    if not configs:
        raise ValueError("approval_read_not_configured")
    ids = []
    for config in configs:
        for code in target_codes:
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


def _require_backfill_permission(actor, approval_types):
    from modules.iam.services import require_sync_operation

    approvals, people = approval_read_scopes(actor)
    if not (full_scope(approvals) and full_scope(people)):
        raise PermissionDenied
    if any(kind in WRITABLE_APPROVAL_TYPES for kind in approval_types):
        require_sync_operation(actor, "integration.configure_hr_approvals")


def can_backfill_approval_type(actor, approval_type: str | None) -> bool:
    if not approval_type:
        return False
    try:
        _require_backfill_permission(actor, [approval_type])
        return True
    except PermissionDenied:
        return False


def backfill_attendance_approval_history(actor, *, start_date, through_date, approval_types=None):
    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation

    code_map = backfill_code_map()
    resolved_types = (
        list(dict.fromkeys(approval_types)) if approval_types else ["LEAVE", "OVERTIME"]
    )
    if any(kind not in code_map for kind in resolved_types):
        raise HttpError(422, "包含不支持的历史补读审批类型")
    _require_backfill_permission(actor, resolved_types)
    try:
        validate_backfill_range(start_date, through_date)
    except ValueError as exc:
        raise HttpError(422, str(exc)) from None
    start_at = datetime.combine(start_date, time.min, tzinfo=BEIJING)
    through_at = datetime.combine(through_date + timedelta(days=1), time.min, tzinfo=BEIJING)
    target_codes = [code_map[kind] for kind in resolved_types]
    type_tag = "+".join(resolved_types)[:32]
    request_key = (
        f"ui:{type_tag}:{start_date.isoformat()}:{through_date.isoformat()}:{uuid4().hex[:8]}"
    )
    try:
        ids = request_attendance_approval_history(
            start_at=start_at,
            through_at=through_at,
            request_key=request_key,
            approval_codes=target_codes,
        )
    except ValueError as exc:
        code = str(exc)
        if code == "approval_read_not_configured":
            raise HttpError(409, "当前环境未配置可用的飞书审批读取应用或同步开关已关闭") from None
        raise HttpError(422, f"历史审批补读参数无效：{code}") from None
    record_business_operation(
        actor=actor,
        action="attendance_approval_history.backfill_requested",
        object_type="attendance_approval_history",
        object_id=ids[0] if ids else 0,
        after={
            "approval_types": resolved_types,
            "approval_codes": target_codes,
            "start_date": start_date.isoformat(),
            "through_date": through_date.isoformat(),
            "job_ids": ids,
            "request_key": request_key,
            "read_only_historical": True,
        },
    )
    return {
        "job_ids": ids,
        "queued_count": len(ids),
        "start_date": start_date,
        "through_date": through_date,
        "approval_types": resolved_types,
    }


def read_attendance_approval_history(pk):
    row = _claim(AttendanceApprovalHistory, pk)
    if row is None:
        return
    try:
        if not _configured(row):
            raise ValueError("approval_read_configuration_changed")
        client = FeishuApprovalClient(app_id=row.config.app_id)
        deadline = monotonic() + HISTORY_TURN_BUDGET_SECONDS
        pages_processed = 0
        cursor_at = row.cursor_at
        page_token = row.page_token
        seen_tokens = list(row.seen_tokens)
        while cursor_at < row.through_at:
            end = cursor_at + min(WINDOW, row.through_at - cursor_at)
            page = client.list_instances(
                row.approval_code,
                start_time=cursor_at,
                end_time=end,
                page_token=page_token or None,
            )
            if page.has_more and (not page.page_token or page.page_token in seen_tokens):
                raise ValueError("approval_history_pagination_invalid")
            with transaction.atomic():
                current = AttendanceApprovalHistory.objects.select_for_update().get(pk=pk)
                if current.lease_token != row.lease_token or current.lease_until <= timezone.now():
                    return
                if not _configured(row):
                    raise ValueError("approval_read_configuration_changed")
                current.discovered_count += _bulk_request_attendance_reads(
                    current,
                    page.instance_codes,
                    f"history:{pk}:{scoped_digest(cursor_at.isoformat(), page_token)}",
                )
                if page.has_more:
                    page_token = page.page_token
                    seen_tokens = [*seen_tokens, page.page_token]
                else:
                    cursor_at = end
                    page_token = ""
                    seen_tokens = []
                current.cursor_at = cursor_at
                current.page_token = page_token
                current.seen_tokens = seen_tokens
                current.error_code = ""
                current.next_attempt_at = None
                finished = cursor_at >= current.through_at
                pages_processed += 1
                more_this_turn = (
                    not finished
                    and pages_processed < MAX_HISTORY_PAGES_PER_TURN
                    and monotonic() < deadline
                )
                # 同一租约直接开始下一页时，这次读取就是该页的第一次尝试。
                current.attempt_count = 1 if more_this_turn else 0
                if not more_this_turn:
                    current.state = "succeeded" if finished else "pending"
                    current.completed_at = timezone.now() if finished else None
                    current.lease_token = current.lease_until = None
                current.save()
                if not more_this_turn and current.state == "pending":
                    _enqueue_history(pk)
            if not more_this_turn:
                return
            row = current
    except (ApprovalReadError, ValueError) as exc:
        _fail(AttendanceApprovalHistory, row, exc)


def recover_attendance_approval_reads():
    configs = outing_configs()
    read_ids = list(
        AttendanceApprovalRead.objects.filter(_runnable(timezone.now()), config__in=configs)
        .order_by("pk")
        .values_list("pk", flat=True)[:100]
    )
    for index, pk in enumerate(read_ids):
        _enqueue_read(pk, countdown=_read_countdown(index))
    for pk in (
        AttendanceApprovalHistory.objects.filter(_runnable(timezone.now()), config__in=configs)
        .order_by("pk")
        .values_list("pk", flat=True)[:20]
    ):
        _enqueue_history(pk)


def _select_progress_rows(configs, approval_code):
    """Prefer a backfill with unfinished details over a newer 24h refresh."""
    if not configs:
        return []
    history = AttendanceApprovalHistory.objects.filter(
        config_id__in=configs, approval_code=approval_code
    ).order_by("config_id", "-pk")
    latest = history.distinct("config_id")
    backfills = latest.exclude(request_key__startswith="sync:")
    # A later successful generation also fulfils an outstanding request. Once
    # fulfilled, a subsequent event cannot reopen a completed batch.
    outstanding = Q(items__read__processed_generation__lt=F("items__generation"))
    candidates = history.filter(
        Q(state__in=["pending", "running"])
        | Q(pk__in=latest.values("pk"))
        | Q(pk__in=backfills.values("pk"))
    ).annotate(
        item_count=Count("items"),
        completed_count=Count(
            "items", filter=Q(items__read__processed_generation__gte=F("items__generation"))
        ),
        failed_count=Count("items", filter=outstanding & Q(items__read__state="failed")),
    )
    selected = {}
    for row in candidates:
        # Pre-migration events may already have overwritten a history key. An
        # unaccounted detail needs a new scan, never a synthetic success.
        missing = max(0, row.discovered_count - row.item_count)
        row.discovered_count = row.item_count + missing
        scanning = row.state in {"pending", "running"}
        if not scanning:
            row.failed_count += missing
        row.pending_count = row.discovered_count - row.completed_count - row.failed_count
        active = scanning or row.pending_count > 0
        failed = row.state == "failed" or row.failed_count > 0
        backfill = not row.request_key.startswith("sync:")
        priority = (backfill and active, active, backfill and failed, row.pk)
        if row.config_id not in selected or priority > selected[row.config_id][0]:
            selected[row.config_id] = (priority, row)
    return [row for _, row in selected.values()]


def approval_history_progress(approval_code):
    configs = list(outing_configs().values_list("pk", flat=True))
    latest = _select_progress_rows(configs, approval_code)
    if not configs or not latest:
        return {
            "state": "NOT_READ",
            "discovered_count": 0,
            "completed_count": 0,
            "failed_count": 0,
            "pending_count": 0,
            "start_date": None,
            "through_date": None,
        }
    completed_count = sum(row.completed_count for row in latest)
    failed_count = sum(row.failed_count for row in latest)
    pending_count = sum(row.pending_count for row in latest)
    discovered_count = sum(row.discovered_count for row in latest)
    states = {row.state for row in latest}
    if states.intersection({"pending", "running"}) or pending_count > 0:
        state = "READING"
    elif "failed" in states or failed_count > 0:
        state = "FAILED"
    elif len(latest) == len(configs) and states == {"succeeded"}:
        state = "COMPLETED"
    else:
        state = "NOT_READ"
    start_date = min(row.start_at.astimezone(BEIJING).date() for row in latest)
    through_date = max(
        (row.through_at - timedelta(seconds=1)).astimezone(BEIJING).date() for row in latest
    )
    return {
        "state": state,
        "discovered_count": discovered_count,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "pending_count": pending_count,
        "start_date": start_date,
        "through_date": through_date,
    }


def attendance_history_state(approval_code):
    return approval_history_progress(approval_code)["state"]
