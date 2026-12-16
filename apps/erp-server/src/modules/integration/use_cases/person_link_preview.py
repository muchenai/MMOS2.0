"""Fresh app-scoped previews. External I/O runs outside row-lock transactions."""

import hashlib
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta
from time import monotonic

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja.errors import HttpError

from modules.hr.models import Person
from modules.iam import services as iam
from modules.iam.models import AuthorizationRevision

from ..feishu.apps import business_app, login_app
from ..feishu.oauth_client import FeishuError
from ..feishu.person_link_client import FeishuPersonLinkClient
from ..models import FeishuPersonMapping, PersonIdentityLinkBatch, PersonIdentityLinkItem
from .person_link_access import _read_context, _scope, person_link_configs

MAX_ATTEMPTS = 4  # Initial read plus at most three transient retries.


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _revision():
    return AuthorizationRevision.objects.values_list("version", flat=True).first() or 0


def _configs(profiles):
    selected = person_link_configs()
    return {profile: selected[profile] for profile in profiles}


def _config_versions(configs):
    return {
        profile: (
            dict(
                id=c.pk,
                version=c.version,
                app_id=c.app_id,
                tenant_id=c.tenant_id,
                tenant_key=c.tenant.tenant_key,
                company_id=c.company_id,
            )
            if c
            else None
        )
        for profile, c in configs.items()
    }


def _source(person, configs, *, lock_identity=False):
    mappings = list(
        FeishuPersonMapping.objects.filter(
            person=person, tenant_id__in=[c.tenant_id for c in configs.values() if c]
        )
        .order_by("pk")
        .values(
            "id",
            "version",
            "app_id",
            "tenant_id",
            "open_id",
            "user_id",
            "union_id",
            "employee_no_snapshot",
        )
    )
    local = dict(
        id=person.pk,
        name=person.name,
        employee_no=person.employee_no,
        company_id=person.company_id,
        person_type=person.person_type,
    )
    anchors = {
        str(c.tenant_id): iam.person_identity_anchor(
            person.pk,
            employee_no=person.employee_no,
            tenant_key=c.tenant.tenant_key,
            lock=lock_identity,
        )
        for c in configs.values()
        if c
    }
    return dict(local=local, mappings=mappings, anchors=anchors)


def _preview_people(actor):
    context, people = _read_context(actor)
    iam.require_sync_operation(actor, "integration.preview_sync")
    return people.filter(_scope(context, "integration.preview_sync").people_filter())


def _authorize_batch(batch):
    if batch.actor_id is None:
        if not getattr(settings, "FEISHU_PERSON_AUTO_LINK_ENABLED", False):
            raise PermissionDenied
        return list(Person.objects.filter(pk__in=batch.items.values("person_id")).order_by("pk"))
    people = list(
        _preview_people(batch.actor).filter(pk__in=batch.items.values("person_id")).order_by("pk")
    )
    if len(people) != batch.items.count():
        raise PermissionDenied
    if (
        batch.actor.auth_version != batch.actor_auth_version
        or _revision() != batch.authorization_revision
    ):
        raise PermissionDenied
    return people


def _queue(batch_id, countdown=0):
    from ..tasks import read_person_link_preview_task

    try:
        read_person_link_preview_task.apply_async(args=[batch_id], countdown=countdown)
    except Exception:
        # A broker outage never turns an already committed request into a rollback.
        PersonIdentityLinkBatch.objects.filter(pk=batch_id, status="READING").update(
            status="FAILED", error_code="ENQUEUE_FAILED"
        )


def _batch_data(batch):
    return dict(
        id=batch.pk,
        company_id=batch.company_id,
        profiles=batch.profiles,
        status=batch.status,
        version=batch.version,
        expires_at=batch.expires_at.isoformat(),
        error_code=batch.error_code,
        count=batch.items.count(),
        selected_item_ids=list(batch.execution_context.get("item_ids", [])),
    )


def _create_preview_batch(
    *,
    actor,
    company_id,
    people,
    profiles,
    idempotency_key,
    request_digest,
    configs,
    queue=True,
    expires_minutes=10,
):
    with transaction.atomic():
        # Unique constraint plus get_or_create serializes concurrent identical keys.
        batch, created = PersonIdentityLinkBatch.objects.get_or_create(
            actor=actor,
            idempotency_key=idempotency_key,
            defaults=dict(
                company_id=company_id,
                profiles=profiles,
                request_digest=request_digest,
                expires_at=timezone.now() + timedelta(minutes=expires_minutes),
                authorization_revision=_revision(),
                actor_auth_version=actor.auth_version if actor else 1,
                config_versions=_config_versions(configs),
            ),
        )
        if batch.request_digest != request_digest:
            raise HttpError(409, "幂等键已用于不同预检内容")
        if created:
            PersonIdentityLinkItem.objects.bulk_create(
                [
                    PersonIdentityLinkItem(
                        batch=batch,
                        person=person,
                        old_value_digest=_digest(_source(person, configs)),
                        source_versions={
                            profile: dict(
                                config_version=c.version,
                                config_id=c.pk,
                                mapping_versions=list(
                                    FeishuPersonMapping.objects.filter(
                                        person=person, app_id=c.app_id, tenant_id=c.tenant_id
                                    ).values("id", "version")
                                ),
                            )
                            for profile, c in configs.items()
                            if c
                        },
                    )
                    for person in people
                ]
            )
            if queue:
                transaction.on_commit(lambda: _queue(batch.pk))
    return batch


def create_person_link_preview(actor, *, person_ids, profiles, idempotency_key) -> dict:
    if (
        not isinstance(person_ids, list)
        or not 1 <= len(person_ids) <= 100
        or any(type(i) is not int or i < 1 for i in person_ids)
        or len(set(person_ids)) != len(person_ids)
        or not isinstance(profiles, list)
        or not 1 <= len(profiles) <= 2
        or any(not isinstance(p, str) or p not in {"login", "hr"} for p in profiles)
        or len(set(profiles)) != len(profiles)
        or not isinstance(idempotency_key, str)
        or not 1 <= len(idempotency_key) <= 128
        or any(c.isspace() for c in idempotency_key)
    ):
        raise HttpError(422, "预检参数不合法")
    people = list(_preview_people(actor).filter(pk__in=person_ids).order_by("pk"))
    if len(people) != len(person_ids):
        raise Http404
    companies = {p.company_id for p in people}
    if len(companies) != 1 or None in companies:
        raise HttpError(422, "必须选择同一已确认公司的人员")
    company_id = companies.pop()
    profiles = sorted(profiles)
    digest = _digest(
        dict(actor=actor.pk, company=company_id, person_ids=sorted(person_ids), profiles=profiles)
    )
    configs = _configs(profiles)
    batch = _create_preview_batch(
        actor=actor,
        company_id=company_id,
        people=people,
        profiles=profiles,
        idempotency_key=idempotency_key,
        request_digest=digest,
        configs=configs,
    )
    return _batch_data(batch)


def _expire(batch):
    if batch.expires_at <= timezone.now() and batch.status == "READY":
        batch.status = "EXPIRED"
        batch.lease_until = batch.lease_token = None
        batch.save(update_fields=["status", "lease_until", "lease_token", "updated_at"])
    return batch


def _visible_batch(actor, batch_id):
    _, visible = _read_context(actor)
    batch = get_object_or_404(PersonIdentityLinkBatch, pk=batch_id, actor=actor)
    if batch.items.exclude(person_id__in=visible.values("pk")).exists():
        raise Http404
    return _expire(batch)


def person_link_preview_detail(actor, batch_id: int) -> dict:
    return _batch_data(_visible_batch(actor, batch_id))


def person_link_preview_items(actor, batch_id: int, *, offset=0, limit=20) -> dict:
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
        raise HttpError(422, "分页参数不合法")
    batch = _visible_batch(actor, batch_id)
    rows = batch.items.order_by("pk")
    context, people = _read_context(actor)
    managers = set(
        people.filter(
            _scope(context, "integration.manage_mapping").people_filter(),
            pk__in=rows.values("person_id"),
        ).values_list("pk", flat=True)
    )
    return dict(
        count=rows.count(),
        items=[
            dict(
                id=item.pk,
                person_id=item.person_id,
                classification=item.classification,
                error_code=item.error_code,
                profiles=_public_profiles(item.profiles, item.person_id in managers),
                execution_status=item.execution_status,
                checked_at=item.checked_at.isoformat() if item.checked_at else None,
                display_refresh_status=item.display_refresh_status,
            )
            for item in rows[offset : offset + limit]
        ],
    )


def _public_profiles(profiles, manager):
    """Allowlisted projection; internal provenance/identity evidence stays persisted."""
    result = {}
    for profile, row in profiles.items():
        projected = {
            k: row[k]
            for k in ("classification", "error_code", "checked_at", "retryable")
            if k in row
        }
        candidate = row.get("candidate")
        projected["candidate"] = None
        if candidate:
            projected["candidate"] = {
                k: candidate[k] for k in ("name", "employee_no", "department_labels", "status")
            }
            if manager:
                projected["candidate"]["technical"] = {
                    k: candidate[k]
                    for k in ("user_id", "open_id", "union_id", "app_id", "tenant_key")
                }
        result[profile] = projected
    return result


def _blocked(code):
    return dict(classification="BLOCKED", error_code=code, candidate=None, retryable=False)


def _read_error(exc):
    result = _blocked(
        str(exc)
        if str(exc) in {"TENANT_MISMATCH", "IDENTITY_CONFLICT", "IDENTITY_INCOMPLETE"}
        else "READ_FAILED"
    )
    result["retryable"] = str(exc) == "feishu_unavailable"
    return result


def _attempt_result(result, previous, provenance=None):
    return dict(
        result,
        retryable=result.get("retryable", False),
        read_attempt=previous.get("read_attempt", 0) + 1,
        checked_at=timezone.now().isoformat(),
        read_provenance=provenance,
    )


def _evaluate(person, candidate, mapping, config):
    if candidate["employee_no"] != person.employee_no:
        return _blocked("EMPLOYEE_NO_MISMATCH")
    conflicts = FeishuPersonMapping.objects.filter(app_id=config.app_id, tenant_id=config.tenant_id)
    if (
        conflicts.filter(Q(open_id=candidate["open_id"]) | Q(user_id=candidate["user_id"]))
        .exclude(person=person)
        .exists()
    ):
        return _blocked("IDENTITY_OCCUPIED")
    if mapping and (
        mapping["open_id"] != candidate["open_id"]
        or mapping["user_id"] not in {None, candidate["user_id"]}
        or mapping["employee_no_snapshot"] != person.employee_no
    ):
        return _blocked("IDENTITY_CONFLICT")
    return dict(
        classification="UNCHANGED" if mapping else "READY", error_code="", candidate=candidate
    )


def _read_directory(client):
    try:
        return client.directory()
    except FeishuError as exc:
        return exc


def _read_results(batch, people, configs, *, transport=None):
    items = {item.person_id: item for item in batch.items.all()}
    sources = {p.pk: _source(p, configs) for p in people}
    previous = {p.pk: deepcopy(items[p.pk].profiles) for p in people}
    results = {
        p.pk: {
            profile: row
            for profile, row in previous[p.pk].items()
            if not row.get("retryable", False)
        }
        for p in people
    }
    # Recheck source facts before any I/O, including retained permanent/successful rows.
    for person in people:
        if _digest(sources[person.pk]) != items[person.pk].old_value_digest:
            results[person.pk] = {
                profile: _attempt_result(
                    _blocked("STALE_PREVIEW"), previous[person.pk].get(profile, {})
                )
                for profile in batch.profiles
            }
            continue
        anchor_error = next(
            (a["error_code"] for a in sources[person.pk]["anchors"].values() if a["error_code"]), ""
        )
        if anchor_error:
            results[person.pk] = {
                profile: _attempt_result(
                    _blocked(anchor_error), previous[person.pk].get(profile, {})
                )
                for profile in batch.profiles
            }
            continue
        for profile in batch.profiles:
            if profile not in results[person.pk] and (
                not person.employee_no or person.person_type != "INTERNAL"
            ):
                code = (
                    "MISSING_EMPLOYEE_NO" if not person.employee_no else "PERSON_TYPE_UNSUPPORTED"
                )
                results[person.pk][profile] = _attempt_result(
                    _blocked(code), previous[person.pk].get(profile, {})
                )
    # One complete directory per app, reused across every Person without a stable ID.
    directories = {}
    directory_clients = {}
    directory_requests = {}
    clients = {}
    deadline = monotonic() + 90
    for profile, config in configs.items():
        needed = [p for p in people if profile not in results[p.pk]]
        if not needed:
            continue
        if config is None or config.company_id != batch.company_id:
            for p in needed:
                results[p.pk][profile] = _attempt_result(
                    _blocked("CONFIG_UNAVAILABLE"), previous[p.pk].get(profile, {})
                )
            continue
        try:
            clients[profile] = FeishuPersonLinkClient(
                app=login_app() if profile == "login" else business_app("hr"),
                tenant_key=config.tenant.tenant_key,
                deadline=deadline,
                transport=transport,
            )
            directory_people = [
                p
                for p in needed
                if not any(
                    m["user_id"] and m["tenant_id"] == config.tenant_id
                    for m in sources[p.pk]["mappings"]
                )
                and not sources[p.pk]["anchors"][str(config.tenant_id)]["user_id"]
            ]
        except FeishuError as exc:
            for p in needed:
                results[p.pk][profile] = _attempt_result(
                    _read_error(exc), previous[p.pk].get(profile, {})
                )
            continue
        if directory_people:
            key = (config.app_id, config.tenant_id)
            directory_clients.setdefault(key, clients[profile])
            directory_requests[profile] = (key, directory_people)

    # The two independent app directories share a deadline. Only their HTTP reads
    # overlap; all identity checks and database work stay on the caller's thread.
    if batch.actor_id is None and len(directory_clients) > 1:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="person-link") as pool:
            reads = pool.map(_read_directory, directory_clients.values())
            directory_cache = dict(zip(directory_clients, reads, strict=True))
    else:
        directory_cache = {
            key: _read_directory(client) for key, client in directory_clients.items()
        }
    for profile, (key, directory_people) in directory_requests.items():
        directory = directory_cache[key]
        if isinstance(directory, FeishuError):
            for p in directory_people:
                results[p.pk][profile] = _attempt_result(
                    _read_error(directory), previous[p.pk].get(profile, {})
                )
        else:
            directories[profile] = directory

    for person in people:
        for profile, config in configs.items():
            if profile in results[person.pk]:
                continue
            mappings = [
                m for m in sources[person.pk]["mappings"] if m["tenant_id"] == config.tenant_id
            ]
            stable = {m["user_id"] for m in mappings if m["user_id"]}
            anchor = sources[person.pk]["anchors"][str(config.tenant_id)]["user_id"]
            if anchor:
                stable.add(anchor)
            mapping = next((m for m in mappings if m["app_id"] == config.app_id), None)
            provenance = None
            try:
                if len(stable) > 1:
                    result = _blocked("IDENTITY_CONFLICT")
                elif stable:
                    read = clients[profile].person(stable.pop())
                    provenance = read["read_provenance"]
                    result = _evaluate(person, read["candidate"], mapping, config)
                else:
                    read = directories[profile]
                    provenance = read["read_provenance"]
                    candidates = [
                        c for c in read["candidates"] if c["employee_no"] == person.employee_no
                    ]
                    if len(candidates) != 1:
                        result = _blocked(
                            "DUPLICATE_EMPLOYEE_NO" if candidates else "APP_NOT_VISIBLE"
                        )
                    else:
                        result = _evaluate(person, candidates[0], mapping, config)
            except FeishuError as exc:
                result = _read_error(exc)
            results[person.pk][profile] = _attempt_result(
                result, previous[person.pk].get(profile, {}), provenance
            )
        candidates = [r["candidate"] for r in results[person.pk].values() if r.get("candidate")]
        if len({(c["tenant_key"], c["user_id"]) for c in candidates}) > 1:
            for row in results[person.pk].values():
                row.update(_blocked("IDENTITY_CONFLICT"))
    return results


def _fail(batch, code):
    batch.status, batch.error_code = "FAILED", code
    batch.lease_token = batch.lease_until = None
    batch.save(update_fields=["status", "error_code", "lease_token", "lease_until", "updated_at"])
    batch.items.update(
        classification="BLOCKED", error_code=code, profiles={}, lease_token=None, lease_until=None
    )


def read_person_link_preview(batch_id: int, *, transport=None) -> None:
    from .person_link_recovery import request_recovery

    token = uuid.uuid4()
    with transaction.atomic():
        batch = _expire(
            PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
            .select_related("actor")
            .get(pk=batch_id)
        )
        if batch.status != "READING":
            return
        if batch.lease_until and batch.lease_until > timezone.now():
            request_recovery(batch)
            return
        if batch.attempt >= MAX_ATTEMPTS:
            _fail(batch, "READ_RETRIES_EXHAUSTED")
            return
        try:
            people = _authorize_batch(batch)
        except PermissionDenied:
            _fail(batch, "PERMISSION_CHANGED")
            return
        configs = _configs(batch.profiles)
        if _config_versions(configs) != batch.config_versions:
            _fail(batch, "CONFIG_CHANGED")
            return
        if len({c.tenant_id for c in configs.values() if c}) > 1:
            _fail(batch, "TENANT_MISMATCH")
            return
        batch.attempt += 1
        batch.lease_token, batch.lease_until = token, timezone.now() + timedelta(minutes=2)
        batch.save(update_fields=["attempt", "lease_token", "lease_until", "updated_at"])
        batch.items.update(lease_token=token, lease_until=batch.lease_until, attempt=batch.attempt)
        version = batch.version
        request_recovery(batch)
    # An on-commit publication failure invalidates the owner before any HTTP.
    if not PersonIdentityLinkBatch.objects.filter(
        pk=batch_id, lease_token=token, status="READING"
    ).exists():
        return
    # No row locks held across HTTP; token/version ownership gates every writeback.
    results = _read_results(batch, people, configs, transport=transport)
    with transaction.atomic():
        batch = (
            PersonIdentityLinkBatch.objects.select_for_update(of=("self",))
            .select_related("actor")
            .get(pk=batch_id)
        )
        if (
            batch.status != "READING"
            or batch.lease_token != token
            or batch.version != version
            or not batch.lease_until
            or batch.lease_until <= timezone.now()
        ):
            return
        if _expire(batch).status == "EXPIRED":
            return
        try:
            fresh_people = _authorize_batch(batch)
        except PermissionDenied:
            _fail(batch, "PERMISSION_CHANGED")
            return
        fresh_configs = _configs(batch.profiles)
        if _config_versions(fresh_configs) != batch.config_versions:
            _fail(batch, "CONFIG_CHANGED")
            return
        fresh = {p.pk: p for p in fresh_people}
        checked_at = timezone.now()
        retryable = False
        candidate_checks = []
        for item in batch.items.select_for_update().order_by("pk"):
            rows = results[item.person_id]
            if _digest(_source(fresh[item.person_id], fresh_configs)) != item.old_value_digest:
                rows = {p: dict(rows[p], **_blocked("STALE_PREVIEW")) for p in batch.profiles}
            blocked = next((r for r in rows.values() if r["classification"] == "BLOCKED"), None)
            item.classification = (
                "BLOCKED"
                if blocked
                else (
                    "UNCHANGED"
                    if all(r["classification"] == "UNCHANGED" for r in rows.values())
                    else "READY"
                )
            )
            item.error_code = blocked["error_code"] if blocked else ""
            item.profiles = rows
            item.checked_at = checked_at
            for profile, evidence in item.source_versions.items():
                evidence["checked_at"] = rows[profile].get("checked_at")
                evidence["read_provenance"] = rows[profile].get("read_provenance")
            retryable |= any(row.get("retryable", False) for row in rows.values())
            candidate_checks.extend(
                datetime.fromisoformat(row["checked_at"])
                for row in rows.values()
                if row.get("candidate")
            )
            item.lease_token = item.lease_until = None
            item.save()
        batch.lease_token = batch.lease_until = None
        batch.version += 1
        if retryable and batch.actor_id is not None and batch.attempt < MAX_ATTEMPTS:
            transaction.on_commit(lambda: _queue(batch.pk, countdown=2**batch.attempt))
        else:
            batch.status = "FAILED" if retryable else "READY"
            batch.error_code = (
                ("READ_FAILED" if batch.actor_id is None else "READ_RETRIES_EXHAUSTED")
                if retryable
                else ""
            )
            if batch.status == "READY":
                # Retrying a peer must not renew retained successful evidence.
                batch.expires_at = min([checked_at, *candidate_checks]) + timedelta(minutes=10)
                if batch.expires_at <= checked_at:
                    batch.status = "EXPIRED"
        batch.save()
        if batch.status != "READING":
            from .person_link_execution import _audit

            for item in batch.items.order_by("pk"):
                _audit(batch, item, "previewed", item.classification, item.error_code)
