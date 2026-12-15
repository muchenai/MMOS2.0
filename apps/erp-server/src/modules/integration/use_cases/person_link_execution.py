"""Durable confirmation and atomic per-person mapping execution, never account writes."""

import uuid
from copy import deepcopy
from datetime import datetime, timedelta
from time import monotonic

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import User
from modules.organization import services as org

from ..feishu.apps import business_app, login_app
from ..feishu.oauth_client import FeishuError
from ..feishu.person_link_client import FeishuPersonLinkClient, PersonLinkBudgetExhausted
from ..models import (
    FeishuPersonMapping,
    FeishuSyncConfig,
    PersonIdentityLinkBatch,
)
from .avatars import queue_person_avatars
from .directory_mappings import _persist_person_mapping, _validate_person_mapping_identity
from .person_link_access import _read_context, _scope
from .person_link_preview import (
    MAX_ATTEMPTS,
    _batch_data,
    _config_versions,
    _configs,
    _digest,
    _revision,
    _source,
)


def _audit(batch, item, action, result, code=""):
    audit.record_business_operation(
        actor=batch.actor,
        action="person_identity_link." + action,
        object_type="person_identity_link",
        object_id=item.person_id,
        after=dict(
            batch=batch.pk,
            item=item.pk,
            person=item.person_id,
            profile=batch.profiles,
            config=[c["id"] for c in batch.config_versions.values() if c],
            version=batch.version,
            result=result,
            error_code=code,
        ),
    )


def _write_people(batch, ids):
    if batch.actor_id is None:
        if not getattr(settings, "FEISHU_PERSON_AUTO_LINK_ENABLED", False):
            raise PermissionDenied
        return Person.objects.filter(pk__in=ids)
    actor = User.objects.get(pk=batch.actor_id)
    context, people = _read_context(actor)
    for code in ("integration.preview_sync", "integration.manage_mapping"):
        iam.require_sync_operation(actor, code)
    iam.require_business_permission(actor, "hr.edit_person")
    for code in ("integration.preview_sync", "integration.manage_mapping", "hr.edit_person"):
        people = people.filter(_scope(context, code).people_filter())
    people = people.filter(pk__in=ids)
    if people.count() != len(ids):
        raise PermissionDenied
    if actor.auth_version != batch.actor_auth_version:
        raise PermissionDenied
    return people


def _guard(batch):
    expected = batch.execution_context
    if batch.actor_id is not None and _revision() != expected.get(
        "authorization_revision", batch.authorization_revision
    ):
        raise PermissionDenied
    configs = _configs(batch.profiles)
    if (
        any(c is None or c.company_id != batch.company_id for c in configs.values())
        or len({c.tenant_id for c in configs.values() if c}) != 1
        or _config_versions(configs) != expected.get("config_versions", batch.config_versions)
    ):
        raise HttpError(409, "CONFIG_CHANGED")
    if batch.expires_at <= timezone.now():
        raise HttpError(409, "PREVIEW_EXPIRED")
    return configs


def _queue(batch_id, countdown=0):
    from ..tasks import execute_person_link_batch_task

    try:
        execute_person_link_batch_task.apply_async(args=[batch_id], countdown=countdown)
    except Exception:
        with transaction.atomic():
            batch = PersonIdentityLinkBatch.objects.select_for_update().get(pk=batch_id)
            if batch.status in {"CONFIRMED", "RUNNING"}:
                for item in (
                    batch.items.select_for_update()
                    .filter(pk__in=batch.execution_context["item_ids"], execution_status="PENDING")
                    .order_by("pk")
                ):
                    _terminal_item(batch, item, "ENQUEUE_FAILED")
                _finish_batch(batch)
                batch.error_code = "ENQUEUE_FAILED"
                batch.save(update_fields=["error_code", "updated_at"])


def _terminal_item(batch, item, code):
    """Caller holds locks and either owns the lease or has verified its expiry."""
    item.execution_status, item.error_code = "FAILED", code
    item.lease_token = item.lease_until = None
    item.save()
    _audit(batch, item, "failed", "FAILED", code)


def _recover_exhausted(batch):
    rows = (
        batch.items.select_for_update()
        .filter(
            pk__in=batch.execution_context["item_ids"],
            execution_status__in=["PENDING", "RUNNING"],
            attempt__gte=MAX_ATTEMPTS,
        )
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=timezone.now()))
        .order_by("pk")
    )
    for item in rows:
        _terminal_item(batch, item, "READ_RETRIES_EXHAUSTED")


def _finish_batch(batch):
    states = list(
        batch.items.filter(pk__in=batch.execution_context["item_ids"]).values_list(
            "execution_status", flat=True
        )
    )
    if any(s in {"PENDING", "RUNNING"} for s in states):
        return
    successes = sum(s in {"APPLIED", "UNCHANGED"} for s in states)
    batch.status = "SUCCEEDED" if successes == len(states) else "PARTIAL" if successes else "FAILED"
    batch.error_code = ""
    batch.save(update_fields=["status", "error_code", "updated_at"])


def _continue_budget(batch):
    """Bound durable continuations independently of per-person HTTP attempts."""
    pending = list(
        batch.items.select_for_update()
        .filter(
            pk__in=batch.execution_context["item_ids"],
            execution_status="PENDING",
            attempt__lt=MAX_ATTEMPTS,
        )
        .filter(Q(lease_until__isnull=True) | Q(lease_until__lte=timezone.now()))
        .order_by("pk")
    )
    if not pending:
        return
    count = batch.execution_context.get("continuation_count", 0)
    # At most four continuations per selected Person, even if no claim makes progress.
    if count >= len(batch.execution_context["item_ids"]) * MAX_ATTEMPTS:
        for item in pending:
            _terminal_item(batch, item, "EXECUTION_BUDGET_EXHAUSTED")
        return
    batch.execution_context["continuation_count"] = count + 1
    batch.save(update_fields=["execution_context", "updated_at"])
    transaction.on_commit(lambda: _queue(batch.pk, countdown=1))


def _confirm_batch_items(batch, items, digest, *, queue=True):
    item_ids = [item.pk for item in items]
    configs = _guard(batch)
    people = {p.pk: p for p in _write_people(batch, [i.person_id for i in items])}
    for item in items:
        if item.classification not in {"READY", "UNCHANGED"} or item.error_code:
            raise HttpError(422, "异常项不能确认")
        if _digest(_source(people[item.person_id], configs)) != item.old_value_digest:
            raise HttpError(409, "STALE_PREVIEW")
        _evidence(item, batch)
    batch.execution_context = dict(
        confirmation_digest=digest,
        item_ids=sorted(item_ids),
        authorization_revision=batch.authorization_revision,
        config_versions=deepcopy(batch.config_versions),
    )
    batch.status = "CONFIRMED"
    batch.version += 1
    batch.save()
    for item in items:
        item.attempt = 0
        item.save(update_fields=["attempt"])
        _audit(batch, item, "confirmed", "CONFIRMED")
    if queue:
        transaction.on_commit(lambda: _queue(batch.pk))
    return batch


@transaction.atomic
def confirm_person_link_preview(actor, batch_id, *, version, item_ids, idempotency_key):
    if (
        type(version) is not int
        or version < 1
        or not isinstance(item_ids, list)
        or not 1 <= len(item_ids) <= 100
        or any(type(i) is not int or i < 1 for i in item_ids)
        or len(set(item_ids)) != len(item_ids)
        or not isinstance(idempotency_key, str)
        or not 1 <= len(idempotency_key) <= 128
        or any(c.isspace() for c in idempotency_key)
    ):
        raise HttpError(422, "确认参数不合法")
    org.lock_structure_mutation()
    batch = get_object_or_404(
        PersonIdentityLinkBatch.objects.select_for_update(of=("self",)).select_related("actor"),
        pk=batch_id,
        actor=actor,
    )
    items = list(batch.items.filter(pk__in=item_ids).order_by("pk"))
    if len(items) != len(item_ids):
        raise HttpError(422, "确认项不属于此预检")
    _write_people(batch, [i.person_id for i in items])
    digest = _digest(dict(version=version, items=sorted(item_ids), key=idempotency_key))
    if batch.execution_context:
        if batch.execution_context.get("confirmation_digest") != digest:
            raise HttpError(409, "确认内容已变化")
        # An interrupted fourth attempt needs terminalization, not a fifth HTTP attempt.
        _recover_exhausted(batch)
        _finish_batch(batch)
        # Recover only expired/unclaimed work; active leases and durable receipts fence duplicates.
        recoverable = batch.items.filter(
            pk__in=batch.execution_context["item_ids"],
            execution_status__in=["PENDING", "RUNNING"],
            attempt__lt=MAX_ATTEMPTS,
        ).filter(Q(lease_until__isnull=True) | Q(lease_until__lte=timezone.now()))
        if batch.status in {"CONFIRMED", "RUNNING"} and recoverable.exists():
            transaction.on_commit(lambda: _queue(batch.pk))
        return _batch_data(batch)
    if batch.status != "READY" or batch.version != version:
        raise HttpError(409, "预检已变化")
    _confirm_batch_items(batch, items, digest, queue=True)
    return _batch_data(batch)


def _evidence(item, batch):
    for profile in batch.profiles:
        row = item.profiles.get(profile, {})
        try:
            checked = datetime.fromisoformat(row["checked_at"])
            proof = row["read_provenance"]
            config = batch.config_versions[profile]
            if (
                row.get("classification") not in {"READY", "UNCHANGED"}
                or not row.get("candidate")
                or not proof
                or checked > timezone.now()
                or checked + timedelta(minutes=10) <= timezone.now()
                or not proof["pagination_complete"]
                or proof["app_id"] != config["app_id"]
                or proof["tenant_key"] != config["tenant_key"]
            ):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise HttpError(409, "PREVIEW_EXPIRED") from None


def _read(item, configs, clients, deadline, *, transport=None):
    reads = {}
    for profile, config in configs.items():
        key = (config.app_id, config.tenant_id)
        candidate = item.profiles[profile]["candidate"]
        if key not in clients:
            clients[key] = FeishuPersonLinkClient(
                app=login_app() if profile == "login" else business_app("hr"),
                tenant_key=config.tenant.tenant_key,
                deadline=deadline,
                transport=transport,
            )
        if key not in reads:
            reads[key] = clients[key].person(candidate["user_id"])
        fresh = reads[key]["candidate"]
        if any(
            fresh[field] != candidate[field]
            for field in (
                "name",
                "employee_no",
                "user_id",
                "open_id",
                "union_id",
                "tenant_key",
                "app_id",
            )
        ):
            raise HttpError(409, "IDENTITY_CHANGED")
    return {p: reads[(c.app_id, c.tenant_id)] for p, c in configs.items()}


def _owned(item, token):
    return (
        item.execution_status == "RUNNING"
        and item.lease_token == token
        and item.lease_until
        and item.lease_until > timezone.now()
    )


@transaction.atomic
def _commit(batch_id, item_id, token, reads):
    org.lock_structure_mutation()
    batch = (
        PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
        .select_related("actor")
        .get(pk=batch_id)
    )
    item = batch.items.select_for_update().get(pk=item_id)
    if not _owned(item, token):
        return
    # Every path shares structure -> batch -> ascending config -> person/mapping order.
    list(
        FeishuSyncConfig.objects.select_for_update()
        .filter(pk__in={c["id"] for c in batch.execution_context["config_versions"].values()})
        .order_by("pk")
    )
    configs = _guard(batch)
    people = _write_people(batch, [item.person_id])
    person = people.select_for_update().get()
    list(FeishuPersonMapping.objects.select_for_update().filter(person=person).order_by("pk"))
    _evidence(item, batch)
    if _digest(_source(person, configs, lock_identity=True)) != item.old_value_digest:
        raise HttpError(409, "STALE_PREVIEW")
    receipt, persisted = {}, {}
    changed = False
    for profile, config in configs.items():
        candidate = reads[profile]["candidate"]
        if (
            person.company_id != config.company_id
            or person.employee_no != candidate["employee_no"]
            or person.person_type != "INTERNAL"
        ):
            raise HttpError(409, "STALE_PREVIEW")
        key = (config.app_id, config.tenant_id)
        if key not in persisted:
            conflict = Q(open_id=candidate["open_id"]) | Q(user_id=candidate["user_id"])
            if candidate["union_id"]:
                conflict |= Q(union_id=candidate["union_id"])
            if (
                FeishuPersonMapping.objects.filter(
                    conflict, app_id=config.app_id, tenant=config.tenant
                )
                .exclude(person=person)
                .exists()
            ):
                raise HttpError(409, "IDENTITY_OCCUPIED")
            data = {k: candidate[k] for k in ("open_id", "user_id", "union_id")}
            _validate_person_mapping_identity(config, person, data)
            mapping = FeishuPersonMapping.objects.filter(
                person=person, app_id=config.app_id, tenant=config.tenant
            ).first()
            if mapping:
                if (
                    any(getattr(mapping, k) != v for k, v in data.items())
                    or mapping.employee_no_snapshot != person.employee_no
                ):
                    raise HttpError(409, "IDENTITY_CONFLICT")
            else:
                mapping = _persist_person_mapping(
                    batch.actor, config, person, dict(data, expected_version=None)
                )
                config.version += 1
                config.save(update_fields=["version", "updated_at"])
                expected = batch.execution_context["config_versions"]
                for value in expected.values():
                    if value["id"] == config.pk:
                        value["version"] = config.version
                batch.execution_context["authorization_revision"] = (
                    iam.advance_authorization_revision()
                )
                changed = True
            persisted[key] = mapping
        mapping = persisted[key]
        receipt[profile] = dict(
            mapping_id=mapping.pk,
            mapping_version=mapping.version,
            config_id=config.pk,
            app_id=config.app_id,
            tenant_id=config.tenant_id,
            open_id=mapping.open_id,
            user_id=mapping.user_id,
            union_id=mapping.union_id,
            employee_no=person.employee_no,
            name=person.name,
            company_id=person.company_id,
            person_type=person.person_type,
            read_provenance=reads[profile]["read_provenance"],
        )
    item.execution_status = "APPLIED" if changed else "UNCHANGED"
    item.execution_receipt = receipt
    item.executed_at = timezone.now()
    item.error_code = ""
    item.lease_token = item.lease_until = None
    item.display_refresh_status = "PENDING" if "hr" in receipt else "NOT_REQUESTED"
    item.display_refresh_context = {}
    item.save()
    if changed:
        queue_person_avatars([person.pk])
    if "hr" in receipt:
        from .person_link_refresh import enqueue_person_link_refresh

        transaction.on_commit(lambda: enqueue_person_link_refresh(item.pk))
    batch.save(update_fields=["execution_context", "updated_at"])
    _audit(batch, item, "applied", item.execution_status)


@transaction.atomic
def _failure(batch_id, item_id, token, code, retryable=False):
    batch = (
        PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
        .select_related("actor")
        .get(pk=batch_id)
    )
    item = batch.items.select_for_update().get(pk=item_id)
    if not _owned(item, token):
        return
    retry = retryable and batch.actor_id is not None and item.attempt < MAX_ATTEMPTS
    item.execution_status = "PENDING" if retry else "FAILED"
    item.error_code = (
        ("READ_FAILED" if batch.actor_id is None else "READ_RETRIES_EXHAUSTED")
        if retryable and not retry
        else code
    )
    item.lease_token = item.lease_until = None
    item.save()
    if retry:
        transaction.on_commit(lambda: _queue(batch_id, countdown=2**item.attempt))
    else:
        _audit(batch, item, "failed", "FAILED", item.error_code)


@transaction.atomic
def _defer_budget(batch_id, item_id, token):
    batch = (
        PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
        .select_related("actor")
        .get(pk=batch_id)
    )
    item = batch.items.select_for_update().get(pk=item_id)
    if not _owned(item, token):
        return
    if item.attempt >= MAX_ATTEMPTS:
        _terminal_item(batch, item, "READ_RETRIES_EXHAUSTED")
        return
    item.execution_status, item.error_code = "PENDING", "WORKER_BUDGET_EXHAUSTED"
    item.lease_token = item.lease_until = None
    item.save()


def execute_person_link_batch(batch_id: int, *, transport=None) -> None:
    from .person_link_recovery import request_recovery

    batch = PersonIdentityLinkBatch.objects.get(pk=batch_id)
    if batch.status not in {"CONFIRMED", "RUNNING"}:
        return
    clients, deadline = {}, monotonic() + 90
    budget_exhausted = False
    for item_id in batch.execution_context.get("item_ids", []):
        if monotonic() >= deadline:
            budget_exhausted = True
            break
        token = uuid.uuid4()
        claim_error = None
        with transaction.atomic():
            current = (
                PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
                .select_related("actor")
                .get(pk=batch_id)
            )
            item = current.items.select_for_update().get(pk=item_id)
            if item.execution_status in {"APPLIED", "UNCHANGED", "FAILED"}:
                continue
            if item.lease_until and item.lease_until > timezone.now():
                request_recovery(current, item)
                continue
            if item.attempt >= MAX_ATTEMPTS:
                _terminal_item(current, item, "READ_RETRIES_EXHAUSTED")
                continue
            item.attempt += 1
            item.execution_status = "RUNNING"
            item.lease_token, item.lease_until = token, timezone.now() + timedelta(minutes=2)
            item.save()
            current.status = "RUNNING"
            current.save(update_fields=["status", "updated_at"])
            # Serialize the expected revision read with this batch's own commits.
            try:
                _write_people(current, [item.person_id])
                configs = _guard(current)
                _evidence(item, current)
            except PermissionDenied:
                claim_error = "PERMISSION_CHANGED"
            except HttpError as exc:
                claim_error = str(exc)
            request_recovery(current, item)
        if not current.items.filter(
            pk=item_id, lease_token=token, execution_status="RUNNING"
        ).exists():
            continue
        if claim_error:
            _failure(batch_id, item_id, token, claim_error)
            continue
        try:
            person = Person.objects.get(pk=item.person_id)
            if _digest(_source(person, configs)) != item.old_value_digest:
                raise HttpError(409, "STALE_PREVIEW")
            reads = _read(item, configs, clients, deadline, transport=transport)
            _commit(batch_id, item_id, token, reads)
        except PermissionDenied:
            _failure(batch_id, item_id, token, "PERMISSION_CHANGED")
        except HttpError as exc:
            _failure(batch_id, item_id, token, str(exc))
        except PersonLinkBudgetExhausted:
            _defer_budget(batch_id, item_id, token)
            budget_exhausted = True
            break
        except FeishuError as exc:
            _failure(batch_id, item_id, token, "READ_FAILED", str(exc) == "feishu_unavailable")
    with transaction.atomic():
        current = PersonIdentityLinkBatch.objects.select_for_update().get(pk=batch_id)
        _recover_exhausted(current)
        if budget_exhausted:
            _continue_budget(current)
        _finish_batch(current)


def person_link_history(actor, person_id: int, *, offset=0, limit=20) -> dict:
    _, people = _read_context(actor)
    get_object_or_404(people, pk=person_id)
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    rows = audit.business_operations_for_object(
        actor=actor, object_type="person_identity_link", object_id=person_id
    ).order_by("-pk")
    return dict(
        count=rows.count(),
        items=[
            dict(id=r.pk, action=r.action, summary=r.after, created_at=r.created_at.isoformat())
            for r in rows[offset : offset + limit]
        ],
    )
