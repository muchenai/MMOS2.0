"""Current official reads produce new evidence; immutable SDK receipts never execute."""

from datetime import datetime, timedelta
from time import monotonic
from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone

from modules.organization.services import lock_structure_mutation

from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_field_mapping import MAPPINGS
from ..feishu.apps import approval_app
from ..feishu.oauth_client import FeishuError
from ..models import (
    ApprovalDisplayMetadata,
    ApprovalExecutionCommand,
    ApprovalExecutionJob,
    ApprovalExecutionPolicy,
    IntegrationInboxEvent,
)
from .approval_inbox import PROVIDER, scoped_digest

MAX_ATTEMPTS = 4
LEASE_SECONDS = 120
POLL_SECONDS = 300
READ_UNAVAILABLE_BACKOFF_SECONDS = (60, 300, 900)
AUTO_EFFECTIVE_APPROVAL_TYPES = (
    "RESIGNATION",
    "PROBATION_CONVERSION",
    "POSITION_TRANSFER",
    "PERSONAL_INFO_CHANGE",
)


def _retry_delay_seconds(error: str, round_attempt_count: int) -> int:
    if error == "approval_read_unavailable":
        index = max(0, min(round_attempt_count - 1, len(READ_UNAVAILABLE_BACKOFF_SECONDS) - 1))
        return READ_UNAVAILABLE_BACKOFF_SECONDS[index]
    return 30 * round_attempt_count


def _runtime_enabled():
    return bool(
        getattr(settings, "FEISHU_APPROVAL_EXECUTION_ENABLED", False)
        and settings.FEISHU_APPROVAL_PROCESSING_ENABLED
        and settings.FEISHU_APPROVAL_APP_PROFILE == "hr"
    )


def _active(policy):
    return bool(
        _runtime_enabled()
        and policy.enabled
        and policy.started_at
        and policy.principal_id
        and policy.valid_until
        and policy.valid_until > timezone.now()
        and policy.config.app_id == approval_app().app_id
        and policy.config.read_enabled
        and policy.config.tenant.status == "ACTIVE"
    )


def _mapping(code):
    return next((m for m in MAPPINGS.values() if m.approval_code == code), None)


def _bounds(limit):
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Invalid approval execution bounds")


def _can_redispatch(job):
    return job.enqueue_attempts < MAX_ATTEMPTS and job.round_attempt_count < MAX_ATTEMPTS


def _stop_execution(job, state, error):
    """Caller holds the structure lock and the current job row, in that order."""
    from modules.hr import services as hr

    job.state, job.error_code = state, error
    job.fence = job.lease_until = job.next_attempt_at = None
    job.last_checked_at = timezone.now()
    job.save()
    if job.confirmed_event_id is None:
        return
    # A first-read or delivery failure leaves the previous successful receipt intact.
    # Only clear a pending retry on this job's current failed receipt.
    IntegrationInboxEvent.objects.filter(
        pk=job.confirmed_event_id, execution_job=job, status="FAILED", next_attempt_at__isnull=False
    ).update(next_attempt_at=None)
    hr.hold_unprocessable_approval_change(job.confirmed_event_id, execution_job_id=job.pk)


def _enqueue(job_id):
    from ..tasks import execute_approval_execution_job_task

    if not _runtime_enabled():
        return
    with transaction.atomic():
        job = (
            ApprovalExecutionJob.objects.select_for_update()
            .select_related("policy__config__tenant")
            .get(pk=job_id)
        )
        now = timezone.now()
        mapping = _mapping(job.approval_code)
        if (
            not _active(job.policy)
            or not mapping
            or mapping.approval_type not in (job.policy.enabled_types or [])
            or not _can_redispatch(job)
            or job.state not in {"PENDING", "FAILED", "WAITING", "PENDING_APPROVAL", "APPLIED"}
            or job.lease_until
            and job.lease_until > now
            or job.next_attempt_at
            and job.next_attempt_at > now
            or job.state != "PENDING"
            and job.next_attempt_at is None
        ):
            return
        job.enqueue_attempts += 1
        job.save(update_fields=["enqueue_attempts", "updated_at"])
    try:
        execute_approval_execution_job_task.delay(job_id)
    except Exception:
        # Broker errors may include connection secrets. Store only a fixed code.
        with transaction.atomic():
            if job.enqueue_attempts >= MAX_ATTEMPTS:
                lock_structure_mutation()
            current = ApprovalExecutionJob.objects.select_for_update().get(pk=job_id)
            # A publish timeout may follow actual delivery. Never overwrite a worker's result.
            if (
                current.state != job.state
                or current.attempt_count != job.attempt_count
                or current.enqueue_attempts != job.enqueue_attempts
            ):
                return
            if current.enqueue_attempts >= MAX_ATTEMPTS:
                _stop_execution(current, "FAILED", "approval_execution_queue_unavailable")
            else:
                current.error_code = "approval_execution_queue_unavailable"
                current.save(update_fields=["error_code", "updated_at"])


def enqueue_approval_execution_job(job_id):
    """Public queue boundary; retry services must first reset the persisted job."""
    return _enqueue(job_id)


def queue_approval_execution_observation(event_id):
    if not _runtime_enabled():
        return None
    with transaction.atomic():
        event = IntegrationInboxEvent.objects.select_for_update().get(pk=event_id)
        if (
            event.provider != PROVIDER
            or event.transport != "SDK_WEBSOCKET"
            or event.status != "OBSERVED"
        ):
            return None
        policy = (
            ApprovalExecutionPolicy.objects.select_for_update()
            .select_related("config__tenant")
            .filter(config_id=event.config_id)
            .first()
        )
        mapping = _mapping(event.approval_code)
        if (
            not policy
            or not _active(policy)
            or not mapping
            or mapping.approval_type not in policy.enabled_types
            or event.created_at < policy.started_at
        ):
            return None
        if (event.app_id, event.tenant_id) != (policy.config.app_id, policy.config.tenant_id):
            return None
        job, created = ApprovalExecutionJob.objects.get_or_create(
            policy=policy,
            instance_code=event.instance_code,
            defaults=dict(
                config=policy.config, approval_code=event.approval_code, observation=event
            ),
        )
        if job.approval_code != event.approval_code or job.state == "BEFORE_CUTOFF":
            return None
        if not created and job.state != "RUNNING":
            job.observation = event
            job.state, job.round_attempt_count, job.enqueue_attempts = "PENDING", 0, 0
            job.next_attempt_at = None
            job.save(
                update_fields=[
                    "observation",
                    "state",
                    "round_attempt_count",
                    "enqueue_attempts",
                    "next_attempt_at",
                    "updated_at",
                ]
            )
        transaction.on_commit(lambda: _enqueue(job.pk), robust=True)
        return job


@transaction.atomic
def _claim(job_id):
    job = (
        ApprovalExecutionJob.objects.select_for_update()
        .select_related("policy__config__tenant", "config__tenant")
        .get(pk=job_id)
    )
    now = timezone.now()
    mapping = _mapping(job.approval_code)
    if (
        not _active(job.policy)
        or not mapping
        or mapping.approval_type not in job.policy.enabled_types
        or job.config_id != job.policy.config_id
    ):
        return None
    if job.state in {"BEFORE_CUTOFF", "REVIEW_REQUIRED", "COMPENSATION_REQUIRED", "CANCELED"}:
        return None
    if job.lease_until and job.lease_until > now:
        return None
    if job.next_attempt_at and job.next_attempt_at > now or job.round_attempt_count >= MAX_ATTEMPTS:
        return None
    if job.state == "FAILED" and not job.next_attempt_at:
        return None
    previous_state = job.state
    job.state, job.fence, job.lease_until = (
        "RUNNING",
        uuid4(),
        now + timedelta(seconds=LEASE_SECONDS),
    )
    job.attempt_count += 1
    job.round_attempt_count += 1
    job.error_code, job.next_attempt_at = "", None
    job.save()
    job._previous_state = previous_state
    return job


def _current(job):
    current = (
        ApprovalExecutionJob.objects.select_for_update()
        .select_related("policy__config__tenant", "config__tenant")
        .get(pk=job.pk)
    )
    if (
        current.state != "RUNNING"
        or current.fence != job.fence
        or not current.lease_until
        or current.lease_until <= timezone.now()
    ):
        return None
    if current.policy.version != job.policy.version or not _active(current.policy):
        return None
    return current


APPLIED_RECHECK_PROTECTED_ERRORS = frozenset(
    {
        "approval_read_unavailable",
        "approval_read_rejected",
        "approval_detail_invalid",
        "approval_execution_failed",
        "approval_execution_unconfirmed",
        "approval_contact_unavailable",
    }
)


def _finish(job, state, error="", *, retry=False):
    with transaction.atomic():
        was_applied = getattr(job, "_previous_state", "") == "APPLIED"
        failed = state in {"FAILED", "REVIEW_REQUIRED", "BEFORE_CUTOFF"}
        if was_applied and failed and error in APPLIED_RECHECK_PROTECTED_ERRORS:
            current = _current(job)
            if current is None:
                return
            now = timezone.now()
            retry = retry and _can_redispatch(current)
            # 已生效审批仅做例行撤销复核；读取异常或临时失败绝不破坏 APPLIED 状态。
            current.state = "APPLIED"
            current.error_code = ""
            current.last_checked_at = now
            current.next_attempt_at = (
                now + timedelta(seconds=_retry_delay_seconds(error, current.round_attempt_count))
                if retry
                else None
            )
            current.lease_until, current.fence = None, None
            current.save()
            return
        if failed:
            lock_structure_mutation()
        current = _current(job)
        if current is None:
            return
        # The completed-round boundary also consumes explicit manual retry intent.
        # Transient attempts in the same round retain it until success or exhaustion.
        retry = retry and _can_redispatch(current)
        if failed and not retry:
            _stop_execution(current, state, error)
            return
        current.state, current.error_code = state, error
        if not retry:
            current.last_checked_at = timezone.now()
        current.next_attempt_at = (
            timezone.now()
            + timedelta(seconds=_retry_delay_seconds(error, current.round_attempt_count))
            if retry
            else None
        )
        if state in {"PENDING_APPROVAL", "WAITING", "APPLIED"}:
            current.round_attempt_count = current.enqueue_attempts = 0
            next_poll = timezone.now() + timedelta(seconds=POLL_SECONDS)
            current.next_attempt_at = (
                min(next_poll, current.effective_at)
                if state == "WAITING"
                and current.effective_at
                and current.effective_at > timezone.now()
                else next_poll
            )
        current.lease_until, current.fence = None, None
        current.save()


def _sync_display_projection_for_confirmed_event(job, event):
    """Carry forward already-read display metadata across unchanged status polls."""
    from .approval_observation import _dispatch_display_enrichment

    projection = (
        ApprovalDisplayMetadata.objects.select_for_update(of=("self",))
        .select_related("source_event")
        .filter(
            config_id=job.config_id,
            instance_code=job.instance_code,
            approval_code=job.approval_code,
        )
        .first()
    )
    if (
        projection is not None
        and projection.status == "READ"
        and projection.config_version == job.config.version
        and projection.source_event is not None
        and projection.source_event.approval_status == event.approval_status
        and (projection.lease_until is None or projection.lease_until <= timezone.now())
    ):
        projection.source_event = event
        projection.source_event_version = event.event_version
        projection.save(update_fields=["source_event", "source_event_version", "updated_at"])
        return
    transaction.on_commit(lambda pk=event.pk: _dispatch_display_enrichment(pk), robust=True)


def _confirm(job, detail):
    from .approval_execution_policy import _digest

    with transaction.atomic():
        current = _current(job)
        if current is None:
            return None
        if current.source_created_at and detail.start_time != current.source_created_at:
            return "approval_creation_time_changed"
        commands = ApprovalExecutionCommand.objects.filter(
            policy_id=current.policy_id,
            result__job_id=current.pk,
            result__state="PENDING",
            request_digest=_digest({"retry": current.instance_code}),
        )
        if current.last_checked_at:
            commands = commands.filter(created_at__gt=current.last_checked_at)
        retry_command = commands.order_by("-created_at", "-pk").first()
        current.source_created_at = detail.start_time
        current.remote_status = "REVERTED" if detail.reverted else detail.status
        if detail.start_time is None:
            current.save()
            return "approval_creation_time_required"
        personal = _mapping(current.approval_code).approval_type == "PERSONAL_INFO_CHANGE"
        cutoff = current.policy.personal_info_started_at if personal else current.policy.started_at
        if cutoff is None or detail.start_time < cutoff:
            current.save()
            return "approval_before_activation"
        if detail.start_time > timezone.now():
            current.save()
            return "approval_creation_time_invalid"
        state_fingerprint = scoped_digest(
            "confirm-state",
            current.config.version,
            current.policy.version,
            current.remote_status,
            detail.start_time.isoformat(),
            detail.end_time.isoformat() if detail.end_time else "",
            detail.initiator_open_id,
            detail.controls,
        )
        prev_state = getattr(job, "_previous_state", "")
        now = timezone.now()
        unchanged_target_state = None
        if retry_command is None and current.confirmed_event_id:
            if current.remote_status == "PENDING":
                unchanged_target_state = "PENDING_APPROVAL"
            elif current.remote_status == "APPROVED" and prev_state == "APPLIED":
                unchanged_target_state = "APPLIED"
            elif (
                current.remote_status == "APPROVED"
                and prev_state == "WAITING"
                and current.effective_at is not None
                and current.effective_at > now
            ):
                unchanged_target_state = "WAITING"
        if unchanged_target_state is not None:
            existing = (
                IntegrationInboxEvent.objects.select_for_update()
                .filter(pk=current.confirmed_event_id)
                .first()
            )
            existing_details = (
                existing.details if existing and isinstance(existing.details, dict) else {}
            )
            same_state = (
                existing is not None
                and existing.transport == "API_CONFIRMED"
                and existing.status == "PROCESSED"
                and existing.approval_status == current.remote_status
                and existing.config_version == current.config.version
                and existing.execution_policy_version == current.policy.version
                and existing.approval_created_at == detail.start_time
                and "execution_retry_command_id" not in existing_details
                and existing.payload_hash == state_fingerprint
            )
            if same_state:
                if unchanged_target_state == "WAITING":
                    from .approval_evidence import verify_active_execution_authority

                    verify_active_execution_authority(
                        current.config, current.policy, current.approval_code
                    )
                existing.verified_at = now
                existing.details = {
                    **existing_details,
                    "last_checked_at": now.isoformat(),
                    "check_count": int(existing_details.get("check_count") or 1) + 1,
                }
                existing.save(update_fields=["verified_at", "details", "updated_at"])
                current.last_checked_at = now
                current.save(
                    update_fields=[
                        "source_created_at",
                        "remote_status",
                        "last_checked_at",
                        "updated_at",
                    ]
                )
                if unchanged_target_state == "PENDING_APPROVAL":
                    return ("UNCHANGED_PENDING", existing)
                return ("UNCHANGED_STATE", existing, unchanged_target_state)
        # Different fences always receive different receipts. SDK payloads are untouched.
        correlation = scoped_digest(
            current.config.app_id, current.config.tenant.tenant_key, current.instance_code
        )
        latest = (
            IntegrationInboxEvent.objects.filter(provider=PROVIDER, correlation_key=correlation)
            .exclude(status="OBSERVED")
            .aggregate(value=Max("event_version"))["value"]
            or 0
        )
        version = max(int(timezone.now().timestamp() * 1000), latest + 1)
        key = scoped_digest("api-confirmed", current.pk, str(current.fence))
        event = IntegrationInboxEvent.objects.create(
            config=current.config,
            config_version=current.config.version,
            app_id=current.config.app_id,
            tenant=current.config.tenant,
            provider=PROVIDER,
            transport="API_CONFIRMED",
            status="RECEIVED",
            event_id=f"feishu-api-confirmed:{key}",
            event_key=key,
            external_event_id=str(current.fence),
            instance_code=current.instance_code,
            approval_code=current.approval_code,
            approval_status=current.remote_status,
            event_type="approval_instance",
            correlation_key=correlation,
            event_version=version,
            payload_hash=state_fingerprint,
            occurred_at=now,
            verified_at=now,
            execution_job=current,
            execution_policy_version=current.policy.version,
            approval_created_at=detail.start_time,
            details={
                **({"execution_retry_command_id": retry_command.pk} if retry_command else {}),
                **(
                    {
                        "personal_info_approved_at": detail.end_time.isoformat()
                        if detail.end_time
                        else None
                    }
                    if personal
                    else {}
                ),
            },
        )
        current.confirmed_event = event
        current.save()
        _sync_display_projection_for_confirmed_event(current, event)
        return event


def execute_approval_execution_job(job_id):
    from .approval_processing import process_approval_inbox_event

    if not _runtime_enabled():
        return
    job = _claim(job_id)
    if job is None:
        return
    try:
        detail = FeishuApprovalClient(app_id=job.config.app_id).fetch_instance(
            job.instance_code, job.approval_code
        )
        confirmed = _confirm(job, detail)
        if confirmed is None:
            return
        if isinstance(confirmed, tuple) and confirmed[0] == "UNCHANGED_PENDING":
            _finish(job, "PENDING_APPROVAL", "")
            return
        if isinstance(confirmed, tuple) and confirmed[0] == "UNCHANGED_STATE":
            _finish(job, confirmed[2], "")
            return
        if isinstance(confirmed, str):
            _finish(
                job,
                "BEFORE_CUTOFF" if confirmed == "approval_before_activation" else "REVIEW_REQUIRED",
                confirmed,
            )
            return
        change = process_approval_inbox_event(confirmed.pk)
        confirmed.refresh_from_db()
        if confirmed.status != "PROCESSED":
            _finish(
                job,
                "FAILED" if confirmed.status == "FAILED" else "REVIEW_REQUIRED",
                confirmed.error_code or "approval_execution_unconfirmed",
                retry=bool(confirmed.next_attempt_at),
            )
            return
        state = (
            change.status
            if change
            else ("PENDING_APPROVAL" if detail.status == "PENDING" else "CANCELED")
        )
        state = "REVIEW_REQUIRED" if state == "CONFLICT" else state
        if change:
            ApprovalExecutionJob.objects.filter(pk=job.pk, fence=job.fence, state="RUNNING").update(
                effective_at=change.effective_at
            )
        _finish(job, state, change.error_code if change else "")
    except ApprovalReadError as exc:
        _finish(
            job, "FAILED" if exc.retryable else "REVIEW_REQUIRED", exc.code, retry=exc.retryable
        )
    except (PermissionDenied, FeishuError):
        _finish(job, "REVIEW_REQUIRED", "approval_authority_denied")
    except Exception:
        # Persist failures without exception payloads. Recovery is explicitly finite.
        _finish(job, "FAILED", "approval_execution_failed", retry=True)


def recover_approval_execution_jobs(limit=100):
    _bounds(limit)
    if not _runtime_enabled():
        return 0
    now = timezone.now()
    active_policies = list(
        ApprovalExecutionPolicy.objects.filter(
            enabled=True,
            started_at__isnull=False,
            principal__isnull=False,
            valid_until__gt=now,
            config__app_id=approval_app().app_id,
            config__read_enabled=True,
            config__tenant__status="ACTIVE",
        ).values_list("pk", "enabled_types")
    )
    active_policy_ids = {pk for pk, _ in active_policies}
    active_job_q = Q(pk__in=[])
    for policy_id, enabled_types in active_policies:
        codes = [MAPPINGS[t].approval_code for t in (enabled_types or []) if t in MAPPINGS]
        if codes:
            active_job_q |= Q(policy_id=policy_id, approval_code__in=codes)
    expired = Q(state="RUNNING", lease_until__lte=now)
    due = Q(state="PENDING") | Q(
        state__in=["FAILED", "WAITING", "PENDING_APPROVAL", "APPLIED"], next_attempt_at__lte=now
    )
    # 停用或授权到期策略下已 APPLIED 的作业仅停止生效后轮询，绝不回滚为 FAILED；
    # 未生效作业转为 REVIEW_REQUIRED 并释放队首槽位，防止阻塞其他活跃主体恢复。
    stale_applied_ids = list(
        ApprovalExecutionJob.objects.filter(state="APPLIED", next_attempt_at__lte=now)
        .exclude(active_job_q)
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    if stale_applied_ids:
        ApprovalExecutionJob.objects.filter(pk__in=stale_applied_ids, state="APPLIED").update(
            next_attempt_at=None, fence=None, lease_until=None, updated_at=now
        )
    stale_inflight = (
        ApprovalExecutionJob.objects.filter(due | expired)
        .exclude(state="APPLIED")
        .exclude(active_job_q)
        .filter(
            Q(policy__valid_until__lte=now)
            | Q(policy__enabled=False)
            | Q(policy_id__in=active_policy_ids)
            | Q(policy__config__read_enabled=False)
            | ~Q(policy__config__tenant__status="ACTIVE")
        )
    )
    for pk in list(stale_inflight.order_by("pk").values_list("pk", flat=True)[:limit]):
        with transaction.atomic():
            lock_structure_mutation()
            job = (
                stale_inflight.select_for_update(of=("self",))
                .select_related("policy__config__tenant")
                .filter(pk=pk)
                .first()
            )
            if job is not None:
                err_code = (
                    "approval_type_disabled" if _active(job.policy) else "approval_policy_expired"
                )
                _stop_execution(job, "REVIEW_REQUIRED", err_code)
    query = ApprovalExecutionJob.objects.filter(active_job_q)
    budget = Q(round_attempt_count__lt=MAX_ATTEMPTS, enqueue_attempts__lt=MAX_ATTEMPTS)
    # The last publish can still be in transit. Allow a full lease for it to be
    # claimed, but never leave an expired worker or a lost delivery stuck forever.
    unclaimed = due & Q(updated_at__lte=now - timedelta(seconds=LEASE_SECONDS))
    exhausted = query.filter(~budget, expired | unclaimed)
    for pk in list(exhausted.order_by("pk").values_list("pk", flat=True)[:limit]):
        with transaction.atomic():
            lock_structure_mutation()
            # A worker or an explicit retry may have won the race since the scan.
            job = exhausted.select_for_update(of=("self",)).filter(pk=pk).first()
            if job is not None:
                if job.state == "APPLIED":
                    job.next_attempt_at = job.fence = job.lease_until = None
                    job.save(
                        update_fields=["next_attempt_at", "fence", "lease_until", "updated_at"]
                    )
                else:
                    _stop_execution(job, "FAILED", "approval_retry_exhausted")
    ids = list(
        query.filter(budget, due | expired)
        .order_by("next_attempt_at", "pk")
        .values_list("pk", flat=True)[:limit]
    )
    for pk in ids:
        # Expired leases may now be safely handed to a different fence.
        ApprovalExecutionJob.objects.filter(pk=pk, state="RUNNING", lease_until__lte=now).update(
            state="PENDING", fence=None, lease_until=None
        )
        _enqueue(pk)
    return len(ids)


@transaction.atomic
def _claim_scan(policy_id):
    policy = (
        ApprovalExecutionPolicy.objects.select_for_update()
        .select_related("config__tenant")
        .get(pk=policy_id)
    )
    if not _active(policy) or policy.scan_lease_until and policy.scan_lease_until > timezone.now():
        return None
    policy.scan_fence, policy.scan_lease_until = (
        uuid4(),
        timezone.now() + timedelta(seconds=LEASE_SECONDS),
    )
    policy.save(update_fields=["scan_fence", "scan_lease_until", "updated_at"])
    return policy


def scan_approval_execution_instances(limit=100):
    """One API page per policy per call; watermark advances only after every type."""
    _bounds(limit)
    if not _runtime_enabled():
        return 0
    scanned = 0
    deadline = monotonic() + 30
    ids = (
        ApprovalExecutionPolicy.objects.filter(enabled=True)
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    for policy_id in ids:
        if monotonic() >= deadline or scanned >= limit:
            break
        policy = _claim_scan(policy_id)
        if policy is None:
            continue
        try:
            start = max(policy.started_at, policy.scan_cursor_at or policy.started_at)
            end = min(start + timedelta(hours=10), timezone.now())
            state = policy.scan_state or {}
            if state:
                start, end = (
                    datetime.fromisoformat(state["start"]),
                    datetime.fromisoformat(state["end"]),
                )
            index = state.get("type_index", 0)
            mapping = MAPPINGS[policy.enabled_types[index]]
            page = FeishuApprovalClient(app_id=policy.config.app_id).list_instances(
                mapping.approval_code,
                start_time=start,
                end_time=end,
                page_token=state.get("page_token"),
                page_size=limit - scanned,
            )
            with transaction.atomic():
                current = (
                    ApprovalExecutionPolicy.objects.select_for_update()
                    .select_related("config__tenant")
                    .get(pk=policy.pk)
                )
                if (
                    current.scan_fence != policy.scan_fence
                    or current.version != policy.version
                    or current.scan_lease_until <= timezone.now()
                    or not _active(current)
                ):
                    continue
                for code in page.instance_codes:
                    job, created = ApprovalExecutionJob.objects.get_or_create(
                        policy=current,
                        instance_code=code,
                        defaults=dict(config=current.config, approval_code=mapping.approval_code),
                    )
                    if created:
                        transaction.on_commit(lambda pk=job.pk: _enqueue(pk), robust=True)
                if page.has_more:
                    current.scan_state = dict(
                        start=start.isoformat(),
                        end=end.isoformat(),
                        type_index=index,
                        page_token=page.page_token,
                    )
                elif index + 1 < len(current.enabled_types):
                    current.scan_state = dict(
                        start=start.isoformat(), end=end.isoformat(), type_index=index + 1
                    )
                else:
                    # Recently created instances may enter the official index late.
                    # Backlog windows progress fully; the live edge overlaps five minutes.
                    live_edge = timezone.now() - end < timedelta(minutes=5)
                    current.scan_cursor_at = (
                        max(current.started_at, end - timedelta(minutes=5)) if live_edge else end
                    )
                    current.scan_state = {}
                current.last_scan_at, current.last_scan_error = timezone.now(), ""
                current.scan_fence = current.scan_lease_until = None
                current.save()
                scanned += len(page.instance_codes)
        except Exception as exc:
            code = exc.code if isinstance(exc, ApprovalReadError) else "approval_scan_failed"
            ApprovalExecutionPolicy.objects.filter(
                pk=policy.pk, scan_fence=policy.scan_fence
            ).update(
                last_scan_error=code,
                scan_fence=None,
                scan_lease_until=None,
                updated_at=timezone.now(),
            )
    return scanned


def backfill_recent_approval_execution_instances(*, hours=24, limit=100):
    """每 2 小时兜底增量补拉近 24 小时 4 类自动生效审批，防 WebSocket 闪断漏单。"""
    _bounds(limit)
    if type(hours) is not int or not 1 <= hours <= 168:
        raise ValueError("Invalid approval backfill hours")
    if not _runtime_enabled():
        return 0
    app = approval_app()
    if not app.app_id or not app.app_secret:
        return 0
    created_total = 0
    deadline = monotonic() + 30
    ids = (
        ApprovalExecutionPolicy.objects.filter(enabled=True)
        .order_by("pk")
        .values_list("pk", flat=True)[:limit]
    )
    for policy_id in ids:
        if monotonic() >= deadline or created_total >= limit:
            break
        policy = _claim_scan(policy_id)
        if policy is None:
            continue
        try:
            now = timezone.now()
            target_types = [
                approval_type
                for approval_type in AUTO_EFFECTIVE_APPROVAL_TYPES
                if approval_type in (policy.enabled_types or []) and approval_type in MAPPINGS
            ]
            if not target_types:
                continue
            client = FeishuApprovalClient(app_id=policy.config.app_id)
            lease_lost = False
            for approval_type in target_types:
                if lease_lost or monotonic() >= deadline or created_total >= limit:
                    break
                type_started_at = (
                    policy.personal_info_started_at
                    if approval_type == "PERSONAL_INFO_CHANGE"
                    else policy.started_at
                )
                if type_started_at is None:
                    continue
                window_origin = max(type_started_at, now - timedelta(hours=hours))
                if window_origin >= now:
                    continue
                mapping = MAPPINGS[approval_type]
                cursor_start = window_origin
                while (
                    not lease_lost
                    and cursor_start < now
                    and monotonic() < deadline
                    and created_total < limit
                ):
                    cursor_end = min(cursor_start + timedelta(hours=10), now)
                    page_token = None
                    while not lease_lost and monotonic() < deadline and created_total < limit:
                        page = client.list_instances(
                            mapping.approval_code,
                            start_time=cursor_start,
                            end_time=cursor_end,
                            page_token=page_token,
                            page_size=min(100, limit - created_total),
                        )
                        if page.instance_codes:
                            with transaction.atomic():
                                current = (
                                    ApprovalExecutionPolicy.objects.select_for_update()
                                    .select_related("config__tenant")
                                    .get(pk=policy.pk)
                                )
                                if (
                                    current.scan_fence != policy.scan_fence
                                    or current.version != policy.version
                                    or current.scan_lease_until is None
                                    or current.scan_lease_until <= timezone.now()
                                    or not _active(current)
                                ):
                                    lease_lost = True
                                    break
                                for code in page.instance_codes:
                                    job, created = ApprovalExecutionJob.objects.get_or_create(
                                        policy=current,
                                        instance_code=code,
                                        defaults=dict(
                                            config=current.config,
                                            approval_code=mapping.approval_code,
                                        ),
                                    )
                                    if created:
                                        created_total += 1
                                        transaction.on_commit(
                                            lambda pk=job.pk: _enqueue(pk), robust=True
                                        )
                        if lease_lost or not page.has_more or not page.page_token:
                            break
                        page_token = page.page_token
                    cursor_start = cursor_end
        except Exception as exc:
            code = exc.code if isinstance(exc, ApprovalReadError) else "approval_backfill_failed"
            ApprovalExecutionPolicy.objects.filter(
                pk=policy.pk, scan_fence=policy.scan_fence
            ).update(last_scan_error=code, updated_at=timezone.now())
        finally:
            ApprovalExecutionPolicy.objects.filter(
                pk=policy.pk, scan_fence=policy.scan_fence
            ).update(scan_fence=None, scan_lease_until=None, updated_at=timezone.now())
    return created_total
