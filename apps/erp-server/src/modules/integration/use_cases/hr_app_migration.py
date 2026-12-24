"""按租户内稳定 user_id 重新核验 HR 应用身份；不复制 open_id 或登录授权。"""

from django.core.exceptions import PermissionDenied
from django.db import transaction

from modules.audit import services as audit
from modules.hr.models import Person
from modules.organization.services import lock_structure_mutation

from ..feishu.apps import business_app
from ..feishu.contact_client import FeishuContactClient
from ..models import FeishuPersonMapping, FeishuSyncConfig
from .person_mapping_store import (
    IDENTITY_CONFLICT_CODES,
    PersonMappingConflict,
    upsert_person_mapping,
)
from .sync_access import current_configs, full_scope, object_scope, sync_context


def _authorize(actor):
    context = sync_context(actor, "integration.manage_mapping")
    if not all(
        full_scope(object_scope(context, code))
        for code in (
            "integration.manage_mapping",
            "integration.view_sync",
            "hr.view_people",
            "hr.edit_person",
        )
    ):
        raise PermissionDenied


def _source(config):
    return (
        FeishuPersonMapping.objects.filter(
            app_id=config.app_id,
            tenant=config.tenant,
            person__company=config.company,
        )
        .select_related("person")
        .order_by("pk")
    )


def _snapshot(rows):
    return [
        (
            m.pk,
            m.version,
            m.user_id,
            m.employee_no_snapshot,
            m.person_id,
            m.person.employee_no,
            m.person.company_id,
            m.person.person_type,
        )
        for m in rows
    ]


def prepare_hr_application(actor, *, source_config_id, apply=False, client=None):
    _authorize(actor)
    app = business_app("hr").require_credentials()
    source = current_configs().get(pk=source_config_id)
    source.full_clean()
    if source.app_id == app.app_id:
        raise ValueError("hr_app_must_be_independent")
    originals = list(_source(source))
    before = _snapshot(originals)
    client = client or FeishuContactClient(app=app)
    if client.app.app_id != app.app_id:
        raise ValueError("hr_app_client_mismatch")
    if any(not row.user_id for row in originals):
        raise ValueError("hr_app_source_incomplete")
    identities = client.fetch_contacts_by_user_ids([row.user_id for row in originals])
    verified = []
    for row in originals:
        if (
            not row.user_id
            or row.person.person_type != "INTERNAL"
            or row.employee_no_snapshot != row.person.employee_no
        ):
            raise ValueError("hr_app_source_incomplete")
        identity = identities[row.user_id]
        if (
            identity.get("user_id") != row.user_id
            or identity.get("employee_no") != row.person.employee_no
            or not str(identity.get("open_id") or "").startswith("ou_")
        ):
            raise ValueError("hr_app_identity_conflict")
        verified.append((row, identity))
    result = {"verified": len(verified), "applied": False, "config_id": None}
    if not apply:
        return result
    with transaction.atomic():
        lock_structure_mutation()
        _authorize(actor)
        locked = current_configs().select_for_update(of=("self",)).get(pk=source.pk)
        # No external network request while holding database locks.
        locked_people = {
            person.pk: person
            for person in Person.objects.select_for_update().filter(
                pk__in=[r.person_id for r in originals]
            )
        }
        current = list(_source(locked).select_for_update(of=("self",)))
        if locked.version != source.version or _snapshot(current) != before:
            raise ValueError("hr_app_source_changed")
        target = (
            FeishuSyncConfig.objects.select_for_update()
            .filter(
                app_id=app.app_id,
                tenant=source.tenant,
            )
            .first()
        )
        if target:
            if (
                target.company_id != source.company_id
                or target.authority_mode != "INITIALIZING"
                or target.approval_enabled
                or target.writeback_enabled
                or not target.read_enabled
            ):
                raise ValueError("hr_app_config_conflict")
        else:
            target = FeishuSyncConfig(
                app_id=app.app_id,
                tenant=source.tenant,
                company=source.company,
                read_enabled=True,
            )
            target.full_clean()
            target.save()
            audit.record_business_operation(
                actor=actor,
                action="feishu_sync.config_initialized",
                object_type="feishu_sync_config",
                object_id=target.pk,
                after={
                    "kind": "configuration",
                    "target_id": target.pk,
                    "version": target.version,
                    "config_version": target.version,
                },
            )
        for old, identity in verified:
            existing = (
                FeishuPersonMapping.objects.select_for_update()
                .filter(
                    app_id=app.app_id,
                    tenant=target.tenant,
                    person_id=old.person_id,
                )
                .first()
            )
            values = dict(
                open_id=identity["open_id"],
                user_id=identity["user_id"],
                union_id=identity.get("union_id") or None,
                employee_no_snapshot=identity["employee_no"],
            )
            if existing:
                if any(getattr(existing, k) != v for k, v in values.items()):
                    raise ValueError("hr_app_existing_mapping_conflict")
                continue
            try:
                upsert_person_mapping(
                    actor,
                    target,
                    locked_people[old.person_id],
                    open_id=values["open_id"],
                    user_id=values["user_id"],
                    union_id=values["union_id"],
                    expected_version=None,
                )
            except PersonMappingConflict as exc:
                # HR-app login identities must agree with the new mapping, as everywhere else.
                if exc.code in IDENTITY_CONFLICT_CODES:
                    raise ValueError("hr_app_identity_conflict") from None
                raise ValueError("hr_app_existing_mapping_conflict") from None
        return {**result, "applied": True, "config_id": target.pk}
