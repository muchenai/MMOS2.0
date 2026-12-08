"""Controlled server-side auto verification and linking without relaxing identity checks."""

import logging
from contextlib import contextmanager
from datetime import timedelta
from time import monotonic
from uuid import uuid4

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from modules.hr.models import Person
from modules.organization import services as org

from ..feishu.apps import business_app, login_app
from ..models import PersonIdentityLinkBatch, PersonIdentityLinkItem
from .person_link_access import _annotate_states, person_link_configs
from .person_link_execution import _confirm_batch_items, execute_person_link_batch
from .person_link_preview import (
    _create_preview_batch,
    _digest,
    _source,
    read_person_link_preview,
)

logger = logging.getLogger("modules.integration.person_link_auto")
AUTO_LINK_LOCK = 245745863
PERMANENT_BLOCK_SECONDS = 86400
PERMANENT_BLOCK_ERRORS = frozenset(
    {
        "NAME_MISMATCH",
        "EMPLOYEE_NO_MISMATCH",
        "IDENTITY_OCCUPIED",
        "IDENTITY_CONFLICT",
        "DUPLICATE_EMPLOYEE_NO",
        "TENANT_MISMATCH",
        "IDENTITY_INCOMPLETE",
        "PERSON_TYPE_UNSUPPORTED",
        "MISSING_EMPLOYEE_NO",
    }
)


@contextmanager
def _auto_link_lock(key=AUTO_LINK_LOCK):
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [key])
        acquired = cursor.fetchone()[0]
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [key])


def _active_configs():
    selected = person_link_configs()
    active = {}
    for profile, config in selected.items():
        if config is None:
            continue
        app = login_app() if profile == "login" else business_app("hr")
        if app.app_id == config.app_id and app.app_secret:
            active[profile] = config
    return active


def _latest_auto_items(person_ids):
    latest = {}
    if not person_ids:
        return latest
    rows = (
        PersonIdentityLinkItem.objects.filter(batch__actor__isnull=True, person_id__in=person_ids)
        .select_related("batch")
        .order_by("person_id", "-pk")
    )
    for item in rows:
        if item.person_id not in latest:
            latest[item.person_id] = item
    return latest


def _should_skip(person, profiles, subset_configs, latest_item, *, now):
    if latest_item is None:
        return False
    if latest_item.batch.profiles != list(profiles):
        return False
    if latest_item.old_value_digest != _digest(_source(person, subset_configs)):
        return False
    if latest_item.execution_status == "RUNNING":
        return (now - latest_item.updated_at) < timedelta(minutes=5)
    failed = latest_item.classification == "BLOCKED" or latest_item.execution_status == "FAILED"
    if not failed:
        return False
    last_time = latest_item.checked_at or latest_item.updated_at
    cooldown_seconds = (
        PERMANENT_BLOCK_SECONDS
        if latest_item.error_code in PERMANENT_BLOCK_ERRORS
        else int(getattr(settings, "FEISHU_PERSON_AUTO_LINK_RETRY_SECONDS", 3600))
    )
    return (now - last_time) < timedelta(seconds=cooldown_seconds)


def _group_pending_people(active_configs, *, person_ids=None, limit=None):
    company = next(iter(active_configs.values())).company
    people = (
        Person.objects.filter(company=company, person_type="INTERNAL", status="ACTIVE")
        .exclude(Q(employee_no__isnull=True) | Q(employee_no=""))
        .order_by("pk")
    )
    if person_ids is not None:
        people = people.filter(pk__in=person_ids)
    annotated = list(_annotate_states(people, active_configs))
    if not annotated:
        return {}
    latest_items = _latest_auto_items([p.pk for p in annotated]) if person_ids is None else {}
    now = timezone.now()
    groups = {}
    selected_count = 0
    for person in annotated:
        missing = tuple(
            sorted(
                profile
                for profile in active_configs
                if getattr(person, f"{profile}_link_state") in {"UNLINKED", "REVIEW_REQUIRED"}
            )
        )
        if not missing:
            continue
        subset = {profile: active_configs[profile] for profile in missing}
        if person_ids is None and _should_skip(
            person, missing, subset, latest_items.get(person.pk), now=now
        ):
            continue
        groups.setdefault(missing, []).append(person)
        selected_count += 1
        if limit is not None and selected_count >= limit:
            break
    return groups


def _run_auto_batch(profiles, people, configs, *, transport=None):
    company_id = configs[profiles[0]].company_id
    subset = {profile: configs[profile] for profile in profiles}
    key = f"auto:{uuid4()}"
    request_digest = _digest(
        dict(
            actor=None,
            company=company_id,
            person_ids=[p.pk for p in people],
            profiles=list(profiles),
            key=key,
        )
    )
    batch = _create_preview_batch(
        actor=None,
        company_id=company_id,
        people=people,
        profiles=list(profiles),
        idempotency_key=key,
        request_digest=request_digest,
        configs=subset,
        queue=False,
        expires_minutes=120,
    )
    read_person_link_preview(batch.pk, transport=transport)
    batch.refresh_from_db()
    if batch.status != "READY":
        return {"applied": 0, "unchanged": 0, "blocked": 0, "failed": batch.items.count()}
    items = list(batch.items.order_by("pk"))
    eligible = [
        item
        for item in items
        if item.classification in {"READY", "UNCHANGED"} and not item.error_code
    ]
    blocked_count = sum(1 for item in items if item.classification == "BLOCKED")
    if not eligible:
        PersonIdentityLinkBatch.objects.filter(pk=batch.pk, status="READY").update(
            status="FAILED", error_code="ALL_BLOCKED"
        )
        return {"applied": 0, "unchanged": 0, "blocked": blocked_count, "failed": 0}
    confirm_digest = _digest(
        dict(version=batch.version, items=[item.pk for item in eligible], key=key)
    )
    with transaction.atomic():
        org.lock_structure_mutation()
        locked = (
            PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
            .select_related("actor")
            .get(pk=batch.pk)
        )
        if locked.status == "READY":
            _confirm_batch_items(locked, eligible, confirm_digest, queue=False)
    execute_person_link_batch(batch.pk, transport=transport)
    statuses = list(
        PersonIdentityLinkItem.objects.filter(pk__in=[item.pk for item in eligible]).values_list(
            "execution_status", flat=True
        )
    )
    return {
        "applied": statuses.count("APPLIED"),
        "unchanged": statuses.count("UNCHANGED"),
        "blocked": blocked_count,
        "failed": statuses.count("FAILED"),
    }


def _execute_groups(groups, configs, *, transport=None, deadline=None):
    totals = {"batches": 0, "applied": 0, "unchanged": 0, "blocked": 0, "failed": 0}
    batch_size = max(1, min(100, int(getattr(settings, "FEISHU_PERSON_AUTO_LINK_BATCH_SIZE", 50))))
    for profiles, people in groups.items():
        for idx in range(0, len(people), batch_size):
            if deadline is not None and monotonic() >= deadline:
                return totals
            chunk = people[idx : idx + batch_size]
            result = _run_auto_batch(profiles, chunk, configs, transport=transport)
            totals["batches"] += 1
            for key in ("applied", "unchanged", "blocked", "failed"):
                totals[key] += result[key]
    return totals


def scan_auto_person_links(*, limit=None, transport=None):
    """Periodically inspect unlinked or unreceipted employees and safely auto-link matches."""
    if not getattr(settings, "FEISHU_PERSON_AUTO_LINK_ENABLED", False):
        return {"state": "disabled"}
    configs = _active_configs()
    if not configs:
        return {"state": "unconfigured"}
    with _auto_link_lock() as acquired:
        if not acquired:
            return {"state": "busy"}
        batch_size = max(
            1, min(100, int(getattr(settings, "FEISHU_PERSON_AUTO_LINK_BATCH_SIZE", 50)))
        )
        effective_limit = batch_size * 4 if limit is None else max(1, limit)
        groups = _group_pending_people(configs, limit=effective_limit)
        if not groups:
            return {
                "state": "idle",
                "batches": 0,
                "applied": 0,
                "unchanged": 0,
                "blocked": 0,
                "failed": 0,
            }
        totals = _execute_groups(groups, configs, transport=transport, deadline=monotonic() + 90)
        logger.info(
            "auto_person_link_scan batches=%s applied=%s unchanged=%s blocked=%s failed=%s",
            totals["batches"],
            totals["applied"],
            totals["unchanged"],
            totals["blocked"],
            totals["failed"],
        )
        return {"state": "completed", **totals}


def auto_link_people(person_ids, *, transport=None):
    """Run controlled auto-verification and linking for explicit person IDs."""
    if not getattr(settings, "FEISHU_PERSON_AUTO_LINK_ENABLED", False):
        return {"state": "disabled"}
    ids = sorted({int(pid) for pid in person_ids if isinstance(pid, int) and pid > 0})
    if not ids:
        return {"state": "empty"}
    configs = _active_configs()
    if not configs:
        return {"state": "unconfigured"}
    groups = _group_pending_people(configs, person_ids=ids)
    if not groups:
        return {
            "state": "idle",
            "batches": 0,
            "applied": 0,
            "unchanged": 0,
            "blocked": 0,
            "failed": 0,
        }
    totals = _execute_groups(groups, configs, transport=transport)
    return {"state": "completed", **totals}


def request_auto_person_link(person_ids):
    """Enqueue an asynchronous auto-link pass when auto-linking is enabled."""
    if not getattr(settings, "FEISHU_PERSON_AUTO_LINK_ENABLED", False):
        return False
    ids = sorted({int(pid) for pid in person_ids if isinstance(pid, int) and pid > 0})
    if not ids:
        return False
    from ..tasks import auto_link_people_task

    try:
        auto_link_people_task.apply_async(args=[ids], retry=False)
        return True
    except Exception:
        logger.warning("auto_person_link_enqueue_failed count=%s", len(ids))
        return False
