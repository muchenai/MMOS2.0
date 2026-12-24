"""Candidate sync orchestration. Provider calls run outside database write transactions."""

import threading
import time
from datetime import date, timedelta
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.db.models import Count, Q
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr import services as hr
from modules.iam import services as iam

from ..feishu.candidate_reader import (
    PAGE_SIZE,
    CandidateReader,
    candidate_snapshot,
    field_metadata,
    source_conditions,
)
from ..feishu.contract_client import ContractClientError
from ..models import CandidateSyncItem, CandidateSyncJob, CandidateSyncRetryRequest
from .candidate_sync_config import candidate_sync_enabled, current_candidate_sync_config
from .onboarding_candidate_preflight import BUSINESS_TZ, _valid_id

ATTEMPTS = 4
LEASE = timedelta(minutes=3)
PERMISSION = {
    "regular": "sync_candidates",
    "refresh": "sync_candidates",
    "supplement": "supplement_candidates",
    "arrival": "sync_candidates",
}


class CandidateLeaseLost(Exception):
    pass


def _allowed(actor, action):
    if (
        not actor
        or not actor.is_active
        or iam.interactive_login_forbidden(actor.pk)
        or iam.person_access_ended(actor.pk)
    ):
        return False
    code = "integration." + action
    if iam.business_permissions_enabled():
        return iam.business_permission_scope(actor, code) == "all"
    return actor.has_perm(code)


def _require(actor, action):
    if not _allowed(actor, action):
        raise PermissionDenied


def candidate_sync_capabilities(actor):
    return {
        f"integration.{action}": _allowed(actor, action)
        and (action == "view_candidate_sync" or candidate_sync_enabled())
        for action in (
            "view_candidate_sync",
            "sync_candidates",
            "supplement_candidates",
            "retry_candidate_sync",
        )
    }


_SCHEMA_CACHE_TTL_SECONDS = 120
_SCHEMA_CACHE_LOCK = threading.Lock()
_CANDIDATE_SCHEMA_CACHE: dict[tuple, tuple[tuple[dict, set], float]] = {}
_OFFER_FIELD_CACHE: dict[tuple, tuple[str, float]] = {}


def _candidate_schema(reader, config):
    if getattr(reader, "transport", "mocked") is not None:
        return reader.verify_candidate_schema(config.fields)
    key = (
        config.digest,
        config.table.get("app_id"),
        config.table.get("tenant_key"),
        config.table.get("base_id"),
        config.table.get("table_id"),
    )
    now = time.monotonic()
    with _SCHEMA_CACHE_LOCK:
        cached = _CANDIDATE_SCHEMA_CACHE.get(key)
        if cached and cached[1] > now:
            names, roles = cached[0]
            return dict(names), set(roles)
    verified = reader.verify_candidate_schema(config.fields)
    with _SCHEMA_CACHE_LOCK:
        _CANDIDATE_SCHEMA_CACHE[key] = (
            (dict(verified[0]), set(verified[1])),
            time.monotonic() + _SCHEMA_CACHE_TTL_SECONDS,
        )
    return verified


def _evict_candidate_schema(config):
    key = (
        config.digest,
        config.table.get("app_id"),
        config.table.get("tenant_key"),
        config.table.get("base_id"),
        config.table.get("table_id"),
    )
    with _SCHEMA_CACHE_LOCK:
        _CANDIDATE_SCHEMA_CACHE.pop(key, None)


def preview_candidate_sync(actor, *, name=None, arrival_from=None, arrival_through=None):
    normalized = (name or "").strip()
    if normalized:
        _require(actor, "supplement_candidates")
        kind = CandidateSyncJob.Kind.SUPPLEMENT
    else:
        if not (_allowed(actor, "sync_candidates") or _allowed(actor, "supplement_candidates")):
            raise PermissionDenied
        kind = (
            CandidateSyncJob.Kind.ARRIVAL
            if _allowed(actor, "sync_candidates")
            else CandidateSyncJob.Kind.SUPPLEMENT
        )
    conditions = _conditions(kind, normalized, arrival_from, arrival_through)
    config = _active_config()
    today = timezone.now().astimezone(BUSINESS_TZ).date()
    reader = CandidateReader(config.table)
    try:
        names, roles = _candidate_schema(reader, config)
        feishu_conditions = source_conditions(names, kind, today, conditions)
        try:
            page, cursor, total = reader.search_page(
                list(names.values()), feishu_conditions, page_size=20
            )
        except ContractClientError:
            _evict_candidate_schema(config)
            names, roles = _candidate_schema(reader, config)
            feishu_conditions = source_conditions(names, kind, today, conditions)
            page, cursor, total = reader.search_page(
                list(names.values()), feishu_conditions, page_size=20
            )
    except ContractClientError:
        raise HttpError(502, "暂时无法读取飞书候选人表，请稍后重试") from None

    record_ids = [
        raw.get("record_id")
        for raw in page
        if isinstance(raw, dict) and _valid_id(raw.get("record_id"))
    ]
    existing_ids = set()
    if record_ids:
        from modules.hr.models import CandidateSourceRecord

        existing_ids = set(
            CandidateSourceRecord.objects.filter(
                source=config.source, record_id__in=record_ids
            ).values_list("record_id", flat=True)
        )

    items = []
    for raw in page:
        record_id = raw.get("record_id") if isinstance(raw, dict) else None
        if not _valid_id(record_id):
            continue
        try:
            snap = candidate_snapshot(raw, names)
        except ContractClientError:
            continue
        part_time = _part_time(snap, config, roles)
        if record_id in existing_ids:
            sync_status = "existing"
        elif part_time is False:
            sync_status = "new_internal"
        elif part_time is True:
            sync_status = "new_external"
        else:
            sync_status = "review"
        items.append(
            {
                "record_id": record_id,
                "name": snap.get("name") or None,
                "recruitment_number": snap.get("recruitment_number") or None,
                "role": snap.get("role") or None,
                "project": snap.get("project") or None,
                "personnel_type": snap.get("personnel_type") or None,
                "arrival_date": snap.get("arrival_date") or None,
                "first_day_status": snap.get("first_day_status") or None,
                "sync_status": sync_status,
            }
        )
    return {"items": items, "total": total, "has_more": bool(cursor)}


def _active_config():
    if not candidate_sync_enabled():
        raise HttpError(503, "正式候选同步当前未启用")
    try:
        return current_candidate_sync_config()
    except ValueError:
        raise HttpError(503, "正式候选来源配置待核对") from None


def _enqueue(pk):
    from ..tasks import run_candidate_sync_task

    transaction.on_commit(
        lambda: run_candidate_sync_task.apply_async(args=[pk], retry=False), robust=True
    )


def _conditions(kind, name, arrival_from, arrival_through):
    name = (name or "").strip()
    if kind == "arrival":
        if (
            name
            or not arrival_from
            or not arrival_through
            or arrival_from > arrival_through
            or arrival_through == date.max
        ):
            raise HttpError(422, "请选择完整有效的人员到岗日期区间")
        return {
            "arrival_from": arrival_from.isoformat(),
            "arrival_through": arrival_through.isoformat(),
        }
    if kind != "supplement":
        if name or arrival_from or arrival_through:
            raise HttpError(422, "普通同步使用系统预设条件")
        return {}
    if (
        (not name and arrival_from is None)
        or (arrival_from is None) != (arrival_through is None)
        or (arrival_from and (arrival_from > arrival_through or arrival_through == date.max))
    ):
        raise HttpError(422, "请填写姓名或完整有效的报到日期区间")
    return {
        **({"name": name} if name else {}),
        **(
            {
                "arrival_from": arrival_from.isoformat(),
                "arrival_through": arrival_through.isoformat(),
            }
            if arrival_from
            else {}
        ),
    }


def _receipt(job):
    return {"id": job.public_id, "state": job.state}


def _needs_known_refresh(kind, conditions):
    return kind == CandidateSyncJob.Kind.REFRESH or (
        kind in {CandidateSyncJob.Kind.ARRIVAL, CandidateSyncJob.Kind.SUPPLEMENT}
        and bool(conditions.get("arrival_from"))
    )


def _should_begin_known_refresh(job):
    return (
        job.kind in {CandidateSyncJob.Kind.ARRIVAL, CandidateSyncJob.Kind.SUPPLEMENT}
        and bool(job.conditions.get("arrival_from"))
        and job.phase == "source"
        and job.read_complete
    )


@transaction.atomic
def _create_job(*, actor, kind, request_key, request_scope, config, conditions, now):
    job, created = CandidateSyncJob.objects.get_or_create(
        request_scope=request_scope,
        request_key=request_key,
        defaults={
            "requester": actor,
            "kind": kind,
            "source": config.source,
            "business_date": now.astimezone(BUSINESS_TZ).date(),
            "conditions": conditions,
            "configuration_digest": config.digest,
            "mapping_version": config.mapping_version,
            "refresh_through": hr.formal_candidate_refresh_limit(config.source)
            if _needs_known_refresh(kind, conditions)
            else 0,
        },
    )
    if (job.kind, job.conditions, job.configuration_digest) != (kind, conditions, config.digest):
        raise HttpError(409, "请求编号已用于不同的同步请求")
    if created:
        _enqueue(job.pk)
    return _receipt(job)


def request_candidate_sync(
    actor, *, kind, request_key, name=None, arrival_from=None, arrival_through=None
):
    _require(actor, PERMISSION[kind])
    conditions = _conditions(kind, name, arrival_from, arrival_through)
    return _create_job(
        actor=actor,
        kind=kind,
        request_key=request_key,
        request_scope=f"user:{actor.pk}",
        config=_active_config(),
        conditions=conditions,
        now=timezone.now(),
    )


def schedule_candidate_syncs(*, now=None):
    if not candidate_sync_enabled():
        return []
    try:
        config = current_candidate_sync_config()
    except ValueError:
        return []
    now = now or timezone.now()
    day = now.astimezone(BUSINESS_TZ).date()
    conditions = {
        "arrival_from": (day - timedelta(days=7)).isoformat(),
        "arrival_through": (day + timedelta(days=7)).isoformat(),
    }
    return [
        _create_job(
            actor=None,
            kind=kind,
            request_key=f"214:{day.isoformat()}:{config.digest}:{kind}",
            request_scope=f"system:{config.source}",
            config=config,
            conditions=conditions,
            now=now,
        )
        for kind in ("arrival",)
    ]


def _get_job(job_id, *, lock=False):
    jobs = CandidateSyncJob.objects
    if lock:
        jobs = jobs.select_for_update()
    job = jobs.filter(public_id=job_id).first()
    if not job:
        raise HttpError(404, "未找到同步任务")
    return job


def _job_requester_names(jobs):
    requester_ids = {job.requester_id for job in jobs if job.requester_id}
    linked = {}
    if requester_ids:
        from modules.iam.models import UserPersonLink

        for user_id, person_name in (
            UserPersonLink.objects.filter(user_id__in=requester_ids)
            .select_related("person")
            .values_list("user_id", "person__name")
        ):
            if person_name and user_id not in linked:
                linked[user_id] = person_name
    names = {}
    for job in jobs:
        if not job.requester_id:
            names[job.pk] = "系统定时"
        elif job.requester_id in linked:
            names[job.pk] = linked[job.requester_id]
        else:
            names[job.pk] = (
                job.requester.get_full_name() or job.requester.username if job.requester else None
            )
    return names


def _job_item_previews(jobs, *, limit=3):
    job_ids = [job.pk for job in jobs]
    previews = {job_id: {"names": [], "total": 0} for job_id in job_ids}
    if not job_ids:
        return previews
    for job_id, snapshot in (
        CandidateSyncItem.objects.filter(job_id__in=job_ids)
        .order_by("job_id", "pk")
        .values_list("job_id", "snapshot")
    ):
        entry = previews[job_id]
        entry["total"] += 1
        name = snapshot.get("name") if isinstance(snapshot, dict) else None
        if name and name not in entry["names"] and len(entry["names"]) < limit:
            entry["names"].append(name)
    return previews


def _job_summary(job, *, requester_names=None, item_previews=None):
    raw_conditions = job.conditions if isinstance(job.conditions, dict) else {}
    if requester_names is None:
        requester_names = _job_requester_names([job])
    if item_previews is None:
        item_previews = _job_item_previews([job])
    preview = item_previews.get(job.pk, {"names": [], "total": 0})
    return {
        **_receipt(job),
        "kind": job.kind,
        "business_date": job.business_date,
        "conditions": {
            key: raw_conditions[key]
            for key in ("name", "arrival_from", "arrival_through")
            if raw_conditions.get(key)
        },
        "requester_name": requester_names.get(job.pk),
        "candidate_names": preview["names"],
        "total_items": preview["total"],
        "mapping_version": job.mapping_version,
        "read_complete": job.read_complete,
        "cursor": job.cursor,
        "page_count": job.page_count,
        "expected_total": job.expected_total,
        "attempt_count": job.attempt_count,
        "next_attempt_at": job.next_attempt_at,
        "error_code": job.error_code,
        "created_at": job.created_at,
        "completed_at": job.completed_at,
    }


def candidate_sync_jobs(actor, *, page, page_size):
    _require(actor, "view_candidate_sync")
    jobs = CandidateSyncJob.objects.select_related("requester").order_by("-pk")
    try:
        source = current_candidate_sync_config().source
    except ValueError:
        last_read = None
    else:
        last_read = (
            jobs.filter(source=source, read_complete=True, completed_at__isnull=False)
            .order_by("-completed_at")
            .values_list("completed_at", flat=True)
            .first()
        )
    page_jobs = list(jobs[(page - 1) * page_size : page * page_size])
    requester_names = _job_requester_names(page_jobs)
    item_previews = _job_item_previews(page_jobs)
    return {
        "items": [
            _job_summary(job, requester_names=requester_names, item_previews=item_previews)
            for job in page_jobs
        ],
        "total": jobs.count(),
        "last_complete_read_at": last_read,
        "sync_enabled": candidate_sync_enabled(),
    }


def candidate_sync_job(actor, job_id, *, page, page_size):
    _require(actor, "view_candidate_sync")
    job = _get_job(job_id)
    items = job.items.order_by("pk")
    page_items = list(items[(page - 1) * page_size : page * page_size])
    missing_ids = [
        item.record_id
        for item in page_items
        if not (item.snapshot or {}).get("name") and _valid_id(item.record_id)
    ]
    known_snapshots = {}
    if missing_ids:
        from modules.hr.models import CandidateSourceRecord

        known_snapshots = {
            record_id: snapshot or {}
            for record_id, snapshot in CandidateSourceRecord.objects.filter(
                source=job.source, record_id__in=missing_ids
            ).values_list("record_id", "snapshot")
        }
    results = []
    for item in page_items:
        snapshot = item.snapshot or known_snapshots.get(item.record_id) or {}
        results.append(
            {
                "record_id": item.record_id,
                "name": snapshot.get("name") or None,
                "recruitment_number": snapshot.get("recruitment_number") or None,
                "arrival_date": snapshot.get("arrival_date") or None,
                "outcome": item.outcome,
                "issue": item.issue,
                "state": item.state,
            }
        )
    return {
        **_job_summary(job),
        "results": results,
        "total": items.count(),
        "counts": {
            row["outcome"] or "pending": row["count"]
            for row in items.order_by().values("outcome").annotate(count=Count("pk"))
        },
        "can_retry": candidate_sync_enabled()
        and job.state in (CandidateSyncJob.State.PARTIAL, CandidateSyncJob.State.FAILED)
        and _allowed(actor, "retry_candidate_sync")
        and _allowed(actor, PERMISSION[job.kind]),
    }


@transaction.atomic
def retry_candidate_sync(actor, job_id, request_key):
    _require(actor, "retry_candidate_sync")
    job = _get_job(job_id, lock=True)
    _require(actor, PERMISSION[job.kind])
    config = _active_config()
    if (config.source, config.digest) != (job.source, job.configuration_digest):
        raise HttpError(409, "同步来源或映射已变化，请按新配置提交任务")
    if not job.request_scope.startswith("system:"):
        _require(job.requester, PERMISSION[job.kind])
    receipt, created = CandidateSyncRetryRequest.objects.get_or_create(
        requester=actor, request_key=request_key, defaults={"job": job}
    )
    if not created:
        if receipt.job_id != job.pk:
            raise HttpError(409, "请求编号已用于其他任务")
        return _receipt(job)
    if job.state not in (CandidateSyncJob.State.PARTIAL, CandidateSyncJob.State.FAILED):
        raise HttpError(409, "仅失败或部分完成的任务可重试")
    _restart_read(job)
    job.state = CandidateSyncJob.State.PENDING
    job.attempt_count = 0
    job.next_attempt_at = None
    job.completed_at = None
    job.error_code = ""
    job.save()
    _enqueue(job.pk)
    return _receipt(job)


def _restart_read(job):
    job.read_complete = False
    job.phase = "source"
    job.cursor = ""
    job.seen_cursors = []
    job.page_count = 0
    job.expected_total = None
    job.read_revision += 1


def _runnable(now):
    return (
        Q(state=CandidateSyncJob.State.PENDING, next_attempt_at__isnull=True)
        | Q(state=CandidateSyncJob.State.PENDING, next_attempt_at__lte=now)
        | Q(state=CandidateSyncJob.State.RUNNING, lease_until__lte=now)
    )


def recover_candidate_syncs():
    if not candidate_sync_enabled():
        return 0
    jobs = list(
        CandidateSyncJob.objects.filter(_runnable(timezone.now()))
        .order_by("pk")
        .values_list("pk", flat=True)[:50]
    )
    for pk in jobs:
        _enqueue(pk)
    return len(jobs)


@transaction.atomic
def _claim(pk):
    job = (
        CandidateSyncJob.objects.select_for_update()
        .filter(pk=pk)
        .filter(_runnable(timezone.now()))
        .first()
    )
    if not job:
        return None
    if job.attempt_count == ATTEMPTS:
        job.state = (
            CandidateSyncJob.State.PARTIAL if job.items.exists() else CandidateSyncJob.State.FAILED
        )
        job.completed_at = timezone.now()
        job.error_code = "candidate_attempts_exhausted"
        job.lease_token = job.lease_until = None
        job.save()
        return None
    job.state = CandidateSyncJob.State.RUNNING
    job.lease_token = uuid4()
    job.lease_until = timezone.now() + LEASE
    job.attempt_count += 1
    job.save()
    return job


def _leased(pk, token):
    job = (
        CandidateSyncJob.objects.select_for_update()
        .filter(pk=pk, lease_token=token, lease_until__gt=timezone.now())
        .first()
    )
    if not job:
        raise CandidateLeaseLost
    job.lease_until = timezone.now() + LEASE
    job.save(update_fields=["lease_until"])
    return job


def _observations(page, names, *, page_index, observed_at):
    observations = []
    for offset, raw in enumerate(page):
        record_id = raw.get("record_id") if isinstance(raw, dict) else None
        values = {"record_id": record_id, "observed_at": observed_at}
        if not _valid_id(record_id):
            values.update(
                record_id=f"invalid:{page_index}:{offset}", issue="source_record_id_missing"
            )
        else:
            try:
                values["snapshot"] = candidate_snapshot(raw, names)
                modified = raw.get("last_modified_time")
                if type(modified) is int and 0 < modified < 2**63:
                    values["source_modified_ms"] = modified
            except ContractClientError:
                values["issue"] = "source_record_invalid"
        observations.append(values)
    return observations


@transaction.atomic
def _store_page(pk, token, observations, cursor, total):
    job = _leased(pk, token)
    if cursor and cursor in job.seen_cursors:
        raise ContractClientError("candidate_pagination_invalid")
    if total is not None and job.expected_total not in (None, total):
        raise ContractClientError("candidate_pagination_changed")
    for values in observations:
        record_id = values["record_id"]
        item = job.items.filter(record_id=record_id).first()
        if item and item.read_revision == job.read_revision and job.phase != "known":
            raise ContractClientError("candidate_pagination_duplicate")
        job.items.update_or_create(
            record_id=record_id,
            defaults={
                "snapshot": values.get("snapshot", {}),
                "issue": values.get("issue", ""),
                "state": CandidateSyncItem.State.PENDING,
                "outcome": "",
                "observed_at": values["observed_at"],
                "source_modified_ms": values.get("source_modified_ms"),
                "read_revision": job.read_revision,
                "from_known_refresh": job.phase == "known",
            },
        )
    if (
        not cursor
        and total is not None
        and job.items.filter(read_revision=job.read_revision).count() != total
    ):
        raise ContractClientError("candidate_pagination_incomplete")
    job.page_count += 1
    job.expected_total = total
    job.cursor = cursor
    if cursor:
        job.seen_cursors = [*job.seen_cursors, cursor]
    job.read_complete = not cursor
    job.save()
    return job


def _read_page(job, reader, config, names):
    now = timezone.now()
    if job.kind != CandidateSyncJob.Kind.REFRESH and job.phase != "known":
        conditions = source_conditions(names, job.kind, job.business_date, job.conditions)
        page, cursor, total = reader.search_page(
            list(names.values()), conditions, cursor=job.cursor
        )
        return _observations(page, names, page_index=job.page_count, observed_at=now), cursor, total

    known = hr.formal_candidate_refresh_page(
        config.source,
        after=int(job.cursor or 0),
        through=job.refresh_through,
        limit=PAGE_SIZE,
        arrival_from=job.conditions.get("arrival_from"),
        arrival_through=job.conditions.get("arrival_through"),
        name=job.conditions.get("name"),
    )
    if not known:
        return [], "", None
    ids = [record_id for _, record_id in known]
    items = _observations(
        reader.known_records(ids), names, page_index=job.page_count, observed_at=now
    )
    found = {item["record_id"] for item in items}
    items.extend(
        {"record_id": key, "observed_at": now, "issue": "source_record_unavailable"}
        for key in ids
        if key not in found
    )
    last = known[-1][0]
    cursor = str(last) if len(known) == PAGE_SIZE and last < job.refresh_through else ""
    return items, cursor, None


def _part_time(snapshot, config, roles):
    personnel_type = snapshot.get("personnel_type")
    if personnel_type:
        if personnel_type in {"兼职", "兼职劳务"}:
            return True
        if personnel_type in {"全职", "在校实习生", "往届实习生"}:
            return False
        # A populated but unrecognised personnel type must be reviewed. It is
        # unsafe to silently treat a new source option as an internal employee.
        return None

    role = snapshot.get("role")
    if role == "兼职":
        return True
    return False if role in roles and role in config.internal_roles else None


@transaction.atomic
def _publish(item_id, job_pk, token, config, roles, *, number_status=None, complete=False):
    job = _leased(job_pk, token)
    item = job.items.get(pk=item_id)
    if item.state not in (CandidateSyncItem.State.PENDING, CandidateSyncItem.State.APPLIED):
        return
    read_issue = (
        item.issue
        if item.issue
        in {
            "source_record_id_missing",
            "source_record_invalid",
            "source_record_unavailable",
        }
        else ""
    )
    if read_issue or item.source_modified_ms is None:
        item.issue = read_issue or "source_version_unavailable"
        if _valid_id(item.record_id):
            hr.note_formal_candidate_read_issue(
                source=config.source,
                record_id=item.record_id,
                observed_at=item.observed_at,
                issue=item.issue,
            )
        item.state = CandidateSyncItem.State.FAILED
        item.outcome = "review"
    else:
        number = item.snapshot.get("recruitment_number")
        result = hr.apply_formal_candidate_observation(
            source=config.source,
            record_id=item.record_id,
            batch_id=job.pk,
            mapping_version=job.mapping_version,
            observed_at=item.observed_at,
            source_modified_ms=item.source_modified_ms,
            snapshot=item.snapshot,
            is_part_time=_part_time(item.snapshot, config, roles),
            kind="refresh" if item.from_known_refresh else job.kind,
            training_flow=(
                "project_v1" if job.kind in {"arrival", "regular", "supplement"} else None
            ),
            business_date=job.business_date,
            conditions=job.conditions,
            scope_map=config.scope_map,
            number_status=number_status or ("incomplete" if number else "missing"),
            number_scope_digest=config.number_scope_digest,
            actor=job.requester,
        )
        item.issue = result["issue"]
        if item.outcome != "created" or result["outcome"] == "unchanged":
            item.outcome = result["outcome"]
        item.state = (
            CandidateSyncItem.State.COMPLETE if complete else CandidateSyncItem.State.APPLIED
        )
    item.save(update_fields=["issue", "state", "outcome"])


@transaction.atomic
def _item_processing_failed(job_pk, token, item_id, error):
    job = _leased(job_pk, token)
    job.items.filter(pk=item_id).update(issue=error)


def _publish_pending(job, token, config, roles, failed):
    pending = job.items.filter(
        read_revision=job.read_revision, state=CandidateSyncItem.State.PENDING
    ).exclude(pk__in=failed)
    for item_id in pending.order_by("pk").values_list("pk", flat=True).iterator():
        try:
            _publish(item_id, job.pk, token, config, roles)
        except (DatabaseError, ValueError):
            failed.add(item_id)
            _item_processing_failed(job.pk, token, item_id, "candidate_processing_failed")


def _number_readers(config):
    readers = []
    now = time.monotonic()
    for source in config.offer_number_sources:
        reader = CandidateReader(
            {**config.table, "base_id": source["base_id"], "table_id": source["table_id"]}
        )
        key = (
            config.table.get("app_id"),
            config.table.get("tenant_key"),
            source["base_id"],
            source["table_id"],
            source["field_id"],
        )
        field_name = None
        if getattr(reader, "transport", "mocked") is None:
            with _SCHEMA_CACHE_LOCK:
                cached = _OFFER_FIELD_CACHE.get(key)
                if cached and cached[1] > now:
                    field_name = cached[0]
        if field_name is None:
            columns = field_metadata(reader.fields(), {"number": source["field_id"]}, {"number": 1})
            field_name = columns["number"]["field_name"]
            if getattr(reader, "transport", "mocked") is None:
                with _SCHEMA_CACHE_LOCK:
                    _OFFER_FIELD_CACHE[key] = (
                        field_name,
                        time.monotonic() + _SCHEMA_CACHE_TTL_SECONDS,
                    )
        readers.append((reader, field_name))
    return readers


def _number_status(item, candidate_reader, names, offer_readers, *, scope_configured=None):
    number = item.snapshot.get("recruitment_number")
    if not number:
        return "missing"
    has_scope = bool(offer_readers) if scope_configured is None else bool(scope_configured)
    if (
        not has_scope
        or item.source_modified_ms is None
        or item.outcome in ("review", "external")
        or item.issue == "stale_observation"
    ):
        return "incomplete"
    candidates = candidate_reader.number_hits(names["recruitment_number"], number)
    if len(candidates) > 1:
        return "duplicate"
    if candidates != {item.record_id}:
        return "incomplete"
    offer_count = 0
    for reader, field_name in offer_readers:
        offer_count += len(reader.number_hits(field_name, number))
        if offer_count > 1:
            return "duplicate"
    return "ready"


@transaction.atomic
def _finish(pk, token, *, error="", retryable=False):
    job = _leased(pk, token)
    job.lease_until = job.lease_token = None
    job.error_code = error
    if retryable and job.attempt_count < ATTEMPTS:
        job.state = CandidateSyncJob.State.PENDING
        job.next_attempt_at = timezone.now() + timedelta(seconds=30 * 2 ** (job.attempt_count - 1))
    else:
        current = job.items.filter(read_revision=job.read_revision)
        has_issues = (
            current.exclude(issue="").exists()
            or current.filter(state=CandidateSyncItem.State.FAILED).exists()
        )
        if not error and has_issues:
            job.error_code = "candidate_items_need_review"
        if error or has_issues:
            job.state = (
                CandidateSyncJob.State.PARTIAL
                if job.items.exists()
                else CandidateSyncJob.State.FAILED
            )
        else:
            job.state = CandidateSyncJob.State.SUCCEEDED
        job.completed_at = timezone.now()
        job.next_attempt_at = None
    job.save()
    return job.state


def run_candidate_sync(pk):
    if not candidate_sync_enabled():
        return
    job = _claim(pk)
    if not job:
        return
    token = job.lease_token
    try:
        config = current_candidate_sync_config()
        if (config.source, config.digest) != (job.source, job.configuration_digest):
            return _finish(pk, token, error="candidate_configuration_changed")
        if not job.request_scope.startswith("system:") and not _allowed(
            job.requester, PERMISSION[job.kind]
        ):
            return _finish(pk, token, error="candidate_permission_changed")
        reader = CandidateReader(config.table)
        names, roles = _candidate_schema(reader, config)
        failed = set()
        _publish_pending(job, token, config, roles, failed)
        if _should_begin_known_refresh(job):
            job = _begin_known_refresh(pk, token)
        while not job.read_complete:
            observations, cursor, total = _read_page(job, reader, config, names)
            job = _store_page(pk, token, observations, cursor, total)
            _publish_pending(job, token, config, roles, failed)
            if _should_begin_known_refresh(job):
                job = _begin_known_refresh(pk, token)
        items = job.items.filter(
            state=CandidateSyncItem.State.APPLIED, read_revision=job.read_revision
        )
        if items.exists():
            offer_readers = _number_readers(config)
            for item in items.order_by("pk").iterator():
                try:
                    status = _number_status(
                        item,
                        reader,
                        names,
                        offer_readers,
                        scope_configured=bool(config.number_scope_digest),
                    )
                    _publish(item.pk, pk, token, config, roles, number_status=status, complete=True)
                except ContractClientError as exc:
                    failed.add(item.pk)
                    _item_processing_failed(job.pk, token, item.pk, str(exc))
                except (DatabaseError, ValueError):
                    failed.add(item.pk)
                    _item_processing_failed(job.pk, token, item.pk, "candidate_processing_failed")
        if failed:
            return _finish(pk, token, error="candidate_processing_failed", retryable=True)
        return _finish(pk, token)
    except CandidateLeaseLost:
        return
    except (ContractClientError, ValueError) as exc:
        error = str(exc)
        if not (error.startswith(("candidate_", "contract_")) and error.replace("_", "").isalnum()):
            error = "candidate_source_unavailable"
        permanent = error in {"candidate_mapping_changed", "candidate_sync_source_unconfigured"}
        return _finish_if_leased(pk, token, error=error, retryable=not permanent)
    except DatabaseError:
        return _finish_if_leased(pk, token, error="candidate_processing_failed", retryable=True)


def _finish_if_leased(pk, token, **kwargs):
    try:
        return _finish(pk, token, **kwargs)
    except CandidateLeaseLost:
        return None


@transaction.atomic
def _begin_known_refresh(pk, token):
    job = _leased(pk, token)
    job.phase = "known"
    job.cursor = ""
    job.seen_cursors = []
    job.expected_total = None
    job.read_complete = False
    job.save()
    return job
