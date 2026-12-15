"""Portraits are derived from verified identities. They confer no login or HR rights."""

import hashlib
import json
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from functools import partial
from itertools import batched
from uuid import uuid4

import httpx
from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.utils import timezone

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, LoginGrant

from ..feishu.apps import business_app, login_app
from ..feishu.avatar_client import FeishuAvatarClient, download_avatar
from ..feishu.oauth_client import FeishuError
from ..models import FeishuAvatar, FeishuPersonMapping

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _Source:
    app_id: str
    tenant: str
    open_id: str
    employee: str
    user_id: str | None = None
    union_id: str | None = None

    @property
    def key(self):
        parts = [self.app_id, self.tenant, self.open_id, self.employee]
        return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def _person_sources(person_ids):
    """Prefer the login app so that an SSO refresh updates the directory too."""
    apps = {settings.FEISHU_CLIENT_ID, settings.FEISHU_HR_APP_ID} - {""}
    rows = (
        FeishuPersonMapping.objects.filter(
            person_id__in=person_ids,
            app_id__in=apps,
            tenant__status="ACTIVE",
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            person__status="ACTIVE",
            person__person_type="INTERNAL",
            employee_no_snapshot=F("person__employee_no"),
        )
        .exclude(person__employment_status__in=["LEFT", "PENDING_ONBOARDING"])
        .values_list(
            "person_id",
            "app_id",
            "tenant__tenant_key",
            "open_id",
            "employee_no_snapshot",
            "user_id",
            "union_id",
        )
    )
    grouped = defaultdict(list)
    for person_id, *row in rows:
        grouped[person_id].append(_Source(*row))
    # If an account is already linked, its active SSO identity also has to agree.
    # Unprovisioned employees can still have a verified directory mapping.
    identities = FeishuIdentity.objects.filter(
        user__userpersonlink__person_id__in=list(grouped),
        app_id=settings.FEISHU_CLIENT_ID,
        is_active=True,
    ).values_list(
        "user__userpersonlink__person_id",
        "app_id",
        "tenant_key",
        "open_id",
        "employee_no",
        "feishu_user_id",
        "union_id",
    )
    for person_id, *row in identities:
        grouped[person_id].append(_Source(*row))
    sources = {}
    for person_id, choices in grouped.items():
        login_ids = {r.open_id for r in choices if r.app_id == settings.FEISHU_CLIENT_ID}
        if (
            len(login_ids) > 1
            or len({r.tenant for r in choices}) > 1
            or len({r.employee for r in choices}) > 1
            or len({r.user_id for r in choices if r.user_id}) > 1
            or len({r.union_id for r in choices if r.union_id}) > 1
        ):
            continue
        sources[person_id] = min(choices, key=lambda r: r.app_id != settings.FEISHU_CLIENT_ID)
    return sources


def _login_source(identity_id):
    row = (
        FeishuIdentity.objects.filter(
            pk=identity_id,
            is_active=True,
            app_id=settings.FEISHU_CLIENT_ID,
            tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            user__is_active=True,
            user__is_integration_principal=False,
            user__logingrant__is_active=True,
            user__logingrant__tenant_key=F("tenant_key"),
            user__logingrant__employee_no=F("employee_no"),
        )
        .values_list("app_id", "tenant_key", "open_id", "employee_no")
        .first()
    )
    return _Source(*row) if row else None


def person_avatar_urls(person_ids):
    """Call only for people already filtered to the caller's read scope."""
    sources = _person_sources(person_ids)
    images = FeishuAvatar.objects.in_bulk([source.key for source in sources.values()])
    return {
        person_id: f"/api/v1/iam/avatar/{image.content_digest}?person_id={person_id}"
        for person_id, source in sources.items()
        if (image := images.get(source.key))
    }


def avatar_backfill_scope(person_id=None):
    employed = Person.objects.filter(
        person_type="INTERNAL", status="ACTIVE", employment_status="EMPLOYED"
    )
    if person_id is not None:
        employed = employed.filter(pk=person_id)
    ids = list(employed.order_by("pk").values_list("pk", flat=True))
    sources = _person_sources(ids)
    stored = FeishuAvatar.objects.in_bulk([source.key for source in sources.values()])
    missing = [pk for pk, source in sources.items() if source.key not in stored]
    return len(ids), list(sources), missing


def login_avatar_status(identity_id, last_login):
    source = _login_source(identity_id)
    image = FeishuAvatar.objects.filter(pk=source.key).first() if source else None
    # The browser can reach the session endpoint before the post-login worker.
    pending = (
        last_login is not None
        and timezone.now() - last_login < timedelta(seconds=30)
        and (image is None or image.refreshed_at < last_login)
    )
    return {
        "avatar_url": f"/api/v1/iam/avatar/{image.content_digest}" if image else None,
        "avatar_refresh_pending": pending,
    }


def open_avatar(*, version, identity_id=None, person_id=None):
    source = (
        _person_sources([person_id]).get(person_id) if person_id else _login_source(identity_id)
    )
    if not source:
        raise Http404
    image = FeishuAvatar.objects.filter(pk=source.key, content_digest=version).first()
    if not image:
        raise Http404
    try:
        return default_storage.open(image.storage_name, "rb")
    except FileNotFoundError:
        raise Http404 from None


def _delete_thumbnail(name):
    try:
        default_storage.delete(name)
    except Exception:
        logger.warning("avatar_cleanup_failed")


def _store(source, data, started):
    digest = hashlib.sha256(data).hexdigest()
    key = source.key
    # A slow older request must not replace a newer successful refresh.
    if FeishuAvatar.objects.filter(pk=key, content_digest=digest, refreshed_at__lte=started).update(
        refreshed_at=started
    ):
        return False
    name = default_storage.save(f"avatars/{uuid4().hex}.png", ContentFile(data))
    try:
        with transaction.atomic():
            row, created = FeishuAvatar.objects.select_for_update().get_or_create(
                pk=key,
                defaults=dict(storage_name=name, content_digest=digest, refreshed_at=started),
            )
            if created:
                return True
            if row.refreshed_at > started:
                transaction.on_commit(partial(_delete_thumbnail, name))
                return False
            previous = row.storage_name
            row.storage_name, row.content_digest, row.refreshed_at = name, digest, started
            row.save()
            transaction.on_commit(partial(_delete_thumbnail, previous))
            return True
    except Exception:
        _delete_thumbnail(name)
        raise


def refresh_avatars(person_ids, *, identity_id=None, force=False):
    """Read at most 50 accounts per Feishu call. Return only internal IDs for retries."""
    started = timezone.now()
    if identity_id is not None:
        source = _login_source(identity_id)
        sources = {identity_id: source} if source else {}
    else:
        sources = _person_sources(person_ids)
    existing = {} if force else FeishuAvatar.objects.in_bulk([s.key for s in sources.values()])
    groups = defaultdict(list)
    for pk, source in sources.items():
        if source.key not in existing:
            groups[source.app_id, source.tenant].append((pk, source))
    failed, updated, unchanged = [], 0, 0
    for (app_id, tenant), records in groups.items():
        app = login_app() if app_id == settings.FEISHU_CLIENT_ID else business_app("hr")
        adapter = FeishuAvatarClient(app=app)
        with httpx.Client(timeout=8, follow_redirects=False, trust_env=False) as client:
            for batch in batched(records, 50, strict=False):
                try:
                    links = adapter.avatar_links(
                        client, tenant, {s.open_id: s.employee for _, s in batch}
                    )
                except FeishuError:
                    failed.extend(pk for pk, _ in batch)
                    continue
                for pk, source in batch:
                    link = links.get(source.open_id)
                    if not link:
                        failed.append(pk)
                        continue
                    try:
                        data = download_avatar(client, link)
                        if _store(source, data, started):
                            updated += 1
                        else:
                            unchanged += 1
                    except Exception as error:
                        # Isolate each download/storage failure; never log signed URLs or payloads.
                        logger.warning("avatar_write_failed reason=%s", type(error).__name__)
                        failed.append(pk)
    return dict(updated=updated, unchanged=unchanged, existing=len(existing), failed=failed)


def _publish(person_ids, identity_id=None):
    from ..tasks import refresh_avatars_task

    try:
        refresh_avatars_task.apply_async(args=[person_ids, identity_id], retry=False)
    except Exception:
        logger.warning("avatar_publish_failed count=%d", len(person_ids) or 1)


def queue_person_avatars(person_ids):
    for group in batched(dict.fromkeys(person_ids), 50, strict=False):
        transaction.on_commit(partial(_publish, list(group)), robust=True)


def queue_login_avatar(identity_id):
    transaction.on_commit(partial(_publish, [], identity_id), robust=True)


def queue_grant_avatar(grant_id):
    """Manual grants may have no identity yet. Never infer an account from a name."""

    def enqueue():
        grant = LoginGrant.objects.filter(pk=grant_id, is_active=True).first()
        if grant:
            ids = FeishuPersonMapping.objects.filter(
                tenant__tenant_key=grant.tenant_key,
                employee_no_snapshot=grant.employee_no,
                person__employee_no=grant.employee_no,
                app_id__in=[settings.FEISHU_CLIENT_ID, settings.FEISHU_HR_APP_ID],
            ).values_list("person_id", flat=True)
            queue_person_avatars(ids)

    transaction.on_commit(enqueue, robust=True)
