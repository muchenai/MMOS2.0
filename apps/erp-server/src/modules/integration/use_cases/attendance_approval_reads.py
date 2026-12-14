"""Read current source state on HR approval events and run resumable read-only history backfills."""

from datetime import datetime, time, timedelta
from time import monotonic
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.attendance_forms import attendance_codes
from ..feishu.outing import OUTING_CODE
from ..models import (
    AttendanceApprovalHistory,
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


@transaction.atomic
def request_attendance_read(config, instance_code, approval_code, request_key, *, countdown=0):
    if (
        approval_code not in supported_backfill_codes()
        or not outing_configs().filter(pk=config.pk).exists()
    ):
        return None
    # Per-instance lock avoids serializing unrelated approval reads behind FeishuSyncConfig.
    _lock_instance_read(config.pk, instance_code)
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
        if countdown:
            _enqueue_read(row.pk, countdown=countdown)
        else:
            _enqueue_read(row.pk)
    return row.pk


def _bulk_request_attendance_reads(config, instance_codes, approval_code, request_key):
    """Batch-create/reset AttendanceApprovalRead rows without locking FeishuSyncConfig."""
    unique_codes = list(dict.fromkeys(code for code in instance_codes if code))
    if not unique_codes:
        return []
    existing_rows = {
        row.instance_code: row
        for row in AttendanceApprovalRead.objects.select_for_update().filter(
            config_id=config.pk, instance_code__in=unique_codes
        )
    }
    to_create = []
    to_update = []
    enqueue_ids = []
    for code in unique_codes:
        row = existing_rows.get(code)
        if row is None:
            to_create.append(
                AttendanceApprovalRead(
                    config_id=config.pk,
                    config_version=config.version,
                    instance_code=code,
                    approval_code=approval_code,
                    request_key=request_key,
                )
            )
            continue
        if row.approval_code != approval_code:
            raise ValueError("approval_read_identity_conflict")
        if row.request_key != request_key:
            row.generation += 1
            row.request_key = request_key
            row.config_version = config.version
            row.attempt_count = 0
            row.next_attempt_at = None
            row.state = "pending"
            row.lease_token = row.lease_until = None
            to_update.append(row)
        if row.state in {"pending", "failed"}:
            enqueue_ids.append(row.pk)
    if to_create:
        AttendanceApprovalRead.objects.bulk_create(to_create, ignore_conflicts=True)
        created_rows = list(
            AttendanceApprovalRead.objects.filter(
                config_id=config.pk,
                instance_code__in=[item.instance_code for item in to_create],
                state__in=["pending", "failed"],
            ).values_list("pk", flat=True)
        )
        enqueue_ids.extend(created_rows)
    if to_update:
        AttendanceApprovalRead.objects.bulk_update(
            to_update,
            [
                "generation",
                "request_key",
                "config_version",
                "attempt_count",
                "next_attempt_at",
                "state",
                "lease_token",
                "lease_until",
            ],
        )
    for index, pk in enumerate(dict.fromkeys(enqueue_ids)):
        delay = _read_countdown(index)
        if delay:
            _enqueue_read(pk, countdown=delay)
        else:
            _enqueue_read(pk)
    return enqueue_ids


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
    if start_date > through_date:
        raise HttpError(422, "开始日期不能晚于结束日期")
    if (through_date - start_date).days > 366:
        raise HttpError(422, "单次补读时间范围不能超过 366 天")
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
        while cursor_at < row.through_at and pages_processed < MAX_HISTORY_PAGES_PER_TURN:
            if pages_processed > 0 and monotonic() >= deadline:
                break
            end = min(cursor_at + WINDOW, row.through_at)
            page = client.list_instances(
                row.approval_code,
                start_time=cursor_at,
                end_time=end,
                page_token=page_token or None,
            )
            if page.has_more and (not page.page_token or page.page_token in seen_tokens):
                raise ValueError("approval_history_pagination_invalid")
            with transaction.atomic():
                current = (
                    AttendanceApprovalHistory.objects.select_for_update()
                    .select_related("config")
                    .get(pk=pk)
                )
                if current.lease_token != row.lease_token or current.lease_until <= timezone.now():
                    return
                if not _configured(row):
                    raise ValueError("approval_read_configuration_changed")
                _bulk_request_attendance_reads(
                    current.config,
                    page.instance_codes,
                    row.approval_code,
                    f"history:{pk}:{scoped_digest(cursor_at.isoformat(), page_token)}",
                )
                current.discovered_count += len(page.instance_codes)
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
                current.attempt_count = 0
                current.error_code = ""
                current.next_attempt_at = None
                finished = cursor_at >= current.through_at
                pages_processed += 1
                more_this_turn = (
                    not finished
                    and pages_processed < MAX_HISTORY_PAGES_PER_TURN
                    and monotonic() < deadline
                )
                if not more_this_turn:
                    current.state = "succeeded" if finished else "pending"
                    current.completed_at = timezone.now() if finished else None
                    current.lease_token = current.lease_until = None
                current.save()
                if not more_this_turn and current.state == "pending":
                    _enqueue_history(pk)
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
    """为每个配置选择用于进度展示的批次：优先展示活跃中的长区间补读，不被近24h快同步覆盖。"""
    if not configs:
        return []
    selected = {}
    # 1. 优先选出正在运行或排队中的扫描任务（长区间补读优先于 sync: 24h 快同步）。
    active_rows = list(
        AttendanceApprovalHistory.objects.filter(
            config_id__in=configs,
            approval_code=approval_code,
            state__in=["pending", "running"],
        ).order_by("config_id", "-pk")
    )
    for row in active_rows:
        is_sync = row.request_key.startswith("sync:")
        prev = selected.get(row.config_id)
        if prev is None or (prev.request_key.startswith("sync:") and not is_sync):
            selected[row.config_id] = row

    remaining = [cid for cid in configs if cid not in selected]
    if not remaining:
        return [selected[cid] for cid in configs if cid in selected]

    # 2. 对未处于扫描阶段的其余配置，取最新批次与最新长区间补读批次；
    # 若补读仍有待读详情则优先保留补读进度。
    latest_any = {
        row.config_id: row
        for row in AttendanceApprovalHistory.objects.filter(
            config_id__in=remaining, approval_code=approval_code
        )
        .order_by("config_id", "-pk")
        .distinct("config_id")
    }
    latest_backfill = {
        row.config_id: row
        for row in AttendanceApprovalHistory.objects.filter(
            config_id__in=remaining, approval_code=approval_code
        )
        .exclude(request_key__startswith="sync:")
        .order_by("config_id", "-pk")
        .distinct("config_id")
    }
    check_pending_q = Q()
    candidates_to_check = {}
    for cid in remaining:
        any_row = latest_any.get(cid)
        bf_row = latest_backfill.get(cid)
        if bf_row is not None and any_row is not None and bf_row.pk != any_row.pk:
            candidates_to_check[cid] = bf_row
            check_pending_q |= Q(config_id=cid, request_key__startswith=f"history:{bf_row.pk}:")
    backfill_with_pending = set()
    if candidates_to_check:
        pending_keys = list(
            AttendanceApprovalRead.objects.filter(
                approval_code=approval_code,
                state__in=["pending", "running"],
            )
            .filter(check_pending_q)
            .values_list("config_id", flat=True)
            .distinct()
        )
        backfill_with_pending = set(pending_keys)
    for cid in remaining:
        if cid in backfill_with_pending:
            selected[cid] = candidates_to_check[cid]
        elif cid in latest_any:
            selected[cid] = latest_any[cid]
    return [selected[cid] for cid in configs if cid in selected]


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
    prefix_q = Q()
    for row in latest:
        prefix_q |= Q(config_id=row.config_id, request_key__startswith=f"history:{row.pk}:")
    batch_reads = AttendanceApprovalRead.objects.filter(approval_code=approval_code).filter(
        prefix_q
    )
    completed_count = batch_reads.filter(state="succeeded").count()
    failed_count = batch_reads.filter(state="failed").count()
    pending_count = batch_reads.filter(state__in=["pending", "running"]).count()
    discovered_count = max(
        sum(row.discovered_count for row in latest),
        completed_count + failed_count + pending_count,
    )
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
