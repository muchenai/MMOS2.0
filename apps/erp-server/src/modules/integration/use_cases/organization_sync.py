"""ERP 组织变更的飞书预览、发布和对账。"""

import hashlib
import json
import logging
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person
from modules.organization.models import Organization

from ..feishu.oauth_client import FeishuError
from ..feishu.organization_client import FeishuOrganizationClient
from ..models import (
    OrganizationExternalMap,
    OrganizationSyncBatch,
    OrganizationSyncConfig,
    OrganizationSyncItem,
)
from .organization_import import _context

logger = logging.getLogger(__name__)


@transaction.atomic
def activate_erp_source(actor, import_batch_id: int) -> dict:
    app_id, tenant_key = _context(actor)
    batch = OrganizationSyncBatch.objects.select_for_update().get(
        pk=import_batch_id, app_id=app_id, tenant_key=tenant_key, direction="IMPORT"
    )
    if batch.status != "APPLIED":
        raise ValueError("import_not_applied")
    config, _ = OrganizationSyncConfig.objects.select_for_update().get_or_create(
        app_id=app_id, tenant_key=tenant_key
    )
    config.mode = "ERP"
    config.company_roots = batch.company_roots
    config.cutover_at = timezone.now()
    config.save(update_fields=["mode", "company_roots", "cutover_at", "updated_at"])
    record_business_operation(
        actor=actor,
        action="organization.source_activated",
        object_type="organization_sync_batch",
        object_id=batch.pk,
        after={"status": "ERP"},
    )
    return {"mode": config.mode, "cutover_at": config.cutover_at.isoformat()}


def _erp_config(actor):
    app_id, tenant_key = _context(actor)
    config = OrganizationSyncConfig.objects.filter(app_id=app_id, tenant_key=tenant_key).first()
    if config is None or config.mode != "ERP":
        raise ValueError("erp_source_not_active")
    return app_id, tenant_key, config


def _department_target(item: Organization, mappings: dict) -> dict:
    parent = item.parent
    if parent is None:
        raise ValueError("department_parent_missing")
    if parent.organization_type == "COMPANY":
        parent_external_id = "0"
    else:
        parent_mapping = mappings.get(("DEPARTMENT", parent.pk))
        if parent_mapping is None:
            return {"name": item.organization_name, "parent_internal_id": parent.pk}
        parent_external_id = parent_mapping.external_id
    return {"name": item.organization_name, "parent_department_id": parent_external_id}


def _push_state_hash() -> str:
    state = [
        list(
            Organization.objects.order_by("pk").values_list(
                "pk", "organization_name", "parent_id", "status"
            )
        ),
        list(
            Person.objects.order_by("pk").values_list(
                "pk", "organization_id", "position_id", "status"
            )
        ),
        list(
            OrganizationExternalMap.objects.order_by("pk").values_list(
                "pk", "kind", "internal_id", "external_id", "last_pushed"
            )
        ),
    ]
    return hashlib.sha256(json.dumps(state, ensure_ascii=False, default=str).encode()).hexdigest()


def preview_organization_push(actor) -> dict:
    app_id, tenant_key, config = _erp_config(actor)
    maps = list(OrganizationExternalMap.objects.filter(app_id=app_id, tenant_key=tenant_key))
    by_internal = {(item.kind, item.internal_id): item for item in maps}
    changes = []
    conflicts = []
    for mapping in maps:
        if mapping.kind == "DEPARTMENT":
            department = (
                Organization.objects.filter(pk=mapping.internal_id).select_related("parent").first()
            )
            if department is None or department.status != "ACTIVE":
                continue
            try:
                desired = _department_target(department, by_internal)
            except ValueError:
                conflicts.append(
                    {"kind": "DEPARTMENT", "internal_id": department.pk, "code": "parent_unmapped"}
                )
                continue
            before = mapping.last_pushed
            if before != desired:
                changes.append(("DEPARTMENT", department.pk, mapping.external_id, before, desired))
        elif mapping.kind == "PERSON":
            person = (
                Person.objects.filter(pk=mapping.internal_id).select_related("position").first()
            )
            if person is None or person.status != "ACTIVE" or person.organization_id is None:
                continue
            department_mapping = by_internal.get(("DEPARTMENT", person.organization_id))
            if (
                department_mapping is None
                and not Organization.objects.filter(
                    pk=person.organization_id,
                    organization_type="DEPARTMENT",
                    status="ACTIVE",
                ).exists()
            ):
                conflicts.append(
                    {"kind": "PERSON", "internal_id": person.pk, "code": "department_unmapped"}
                )
                continue
            if (
                person.position_id is not None
                and ("POSITION", person.position_id) not in by_internal
            ):
                conflicts.append(
                    {"kind": "PERSON", "internal_id": person.pk, "code": "position_unmapped"}
                )
                continue
            desired = {
                "job_title": person.position.position_name if person.position_id else "",
            }
            if department_mapping is None:
                desired["department_internal_id"] = person.organization_id
            else:
                desired["department_ids"] = [department_mapping.external_id]
            before = mapping.last_pushed
            if before != desired:
                changes.append(("PERSON", person.pk, mapping.external_id, before, desired))
    for company_id in set(config.company_roots.values()):
        mapped_ids = {item.internal_id for item in maps if item.kind == "DEPARTMENT"}
        for department in Organization.objects.filter(
            organization_type="DEPARTMENT", status="ACTIVE"
        ):
            ancestor = department
            while ancestor.organization_type != "COMPANY" and ancestor.parent_id is not None:
                ancestor = Organization.objects.get(pk=ancestor.parent_id)
            if ancestor.pk != company_id or department.pk in mapped_ids:
                continue
            try:
                desired = _department_target(department, by_internal)
            except ValueError:
                conflicts.append(
                    {"kind": "DEPARTMENT", "internal_id": department.pk, "code": "parent_unmapped"}
                )
                continue
            changes.append(("DEPARTMENT", department.pk, "", {}, desired))
    counts = {
        "departments": sum(kind == "DEPARTMENT" for kind, *_ in changes),
        "people": sum(kind == "PERSON" for kind, *_ in changes),
    }
    batch = OrganizationSyncBatch.objects.create(
        app_id=app_id,
        tenant_key=tenant_key,
        direction="PUSH",
        status="PREVIEWED" if not conflicts else "BLOCKED",
        actor_id=actor.pk,
        preview_version=uuid.uuid4().hex,
        snapshot_hash=_push_state_hash(),
        company_roots=config.company_roots,
        counts=counts,
        conflicts=conflicts,
    )
    OrganizationSyncItem.objects.bulk_create(
        [
            OrganizationSyncItem(
                batch=batch,
                kind=kind,
                internal_id=internal_id,
                external_id=external_id,
                status="PENDING",
                before=before,
                after=after,
            )
            for kind, internal_id, external_id, before, after in changes
        ]
    )
    return {
        "batch_id": batch.pk,
        "version": batch.preview_version,
        "status": batch.status,
        "counts": counts,
        "conflicts": conflicts,
    }


@transaction.atomic
def confirm_organization_push(actor, batch_id: int, version: str) -> dict:
    app_id, tenant_key, _ = _erp_config(actor)
    batch = OrganizationSyncBatch.objects.select_for_update().get(
        pk=batch_id, app_id=app_id, tenant_key=tenant_key, direction="PUSH"
    )
    if batch.preview_version != version:
        raise ValueError("stale_preview")
    if batch.status in {"PENDING", "RUNNING", "SUCCESS", "PARTIAL", "FAILED", "CONFLICT"}:
        return {"batch_id": batch.pk, "status": batch.status}
    if batch.status != "PREVIEWED":
        raise ValueError("stale_preview")
    if batch.snapshot_hash != _push_state_hash():
        raise ValueError("stale_preview")
    batch.status = "PENDING"
    batch.save(update_fields=["status", "updated_at"])
    record_business_operation(
        actor=actor,
        action="organization.push_confirmed",
        object_type="organization_sync_batch",
        object_id=batch.pk,
        after={"status": "PENDING"},
    )

    def enqueue() -> None:
        from ..tasks import push_organization_batch_task

        push_organization_batch_task.delay(batch.pk)

    transaction.on_commit(enqueue)
    return {"batch_id": batch.pk, "status": batch.status}


def organization_batch_detail(actor, batch_id: int) -> dict:
    app_id, tenant_key = _context(actor)
    batch = OrganizationSyncBatch.objects.get(pk=batch_id, app_id=app_id, tenant_key=tenant_key)
    return {
        "batch_id": batch.pk,
        "direction": batch.direction,
        "status": batch.status,
        "counts": batch.counts,
        "conflicts": batch.conflicts,
        "items": [
            {
                "id": item.pk,
                "kind": item.kind,
                "internal_id": item.internal_id,
                "status": item.status,
                "error_code": item.error_code,
                "attempt_count": item.attempt_count,
            }
            for item in batch.items.order_by("pk")
        ],
    }


@transaction.atomic
def retry_organization_push(actor, batch_id: int) -> dict:
    app_id, tenant_key, _ = _erp_config(actor)
    batch = OrganizationSyncBatch.objects.select_for_update().get(
        pk=batch_id, app_id=app_id, tenant_key=tenant_key, direction="PUSH"
    )
    if (
        batch.status not in {"FAILED", "PARTIAL"}
        or not batch.items.filter(status="FAILED").exists()
    ):
        raise ValueError("retry_not_ready")
    batch.status = "PENDING"
    batch.save(update_fields=["status", "updated_at"])
    record_business_operation(
        actor=actor,
        action="organization.push_retried",
        object_type="organization_sync_batch",
        object_id=batch.pk,
        after={"status": "PENDING"},
    )

    def enqueue() -> None:
        from ..tasks import push_organization_batch_task

        push_organization_batch_task.delay(batch.pk)

    transaction.on_commit(enqueue)
    return {"batch_id": batch.pk, "status": batch.status}


def recover_organization_pushes(*, stale_seconds: int = 600, limit: int = 100) -> int:
    if stale_seconds < 60 or not 1 <= limit <= 1000:
        raise ValueError("recovery_bounds_invalid")
    cutoff = timezone.now() - timedelta(seconds=stale_seconds)
    with transaction.atomic():
        batches = list(
            OrganizationSyncBatch.objects.select_for_update(skip_locked=True)
            .filter(direction="PUSH", status__in=["PENDING", "RUNNING"], updated_at__lt=cutoff)
            .order_by("updated_at", "pk")[:limit]
        )
        for batch in batches:
            batch.status = "PENDING"
            batch.save(update_fields=["status", "updated_at"])

            def enqueue(batch_id=batch.pk) -> None:
                from ..tasks import push_organization_batch_task

                try:
                    push_organization_batch_task.delay(batch_id)
                except Exception:
                    logger.exception("组织同步恢复入队失败 batch_id=%s", batch_id)

            transaction.on_commit(enqueue)
    return len(batches)


def _current_managed_department(current: dict) -> dict:
    return {
        "name": current.get("name"),
        "parent_department_id": current.get("parent_department_id"),
    }


def _resolved_department_after(item: OrganizationSyncItem) -> dict:
    desired = item.after.copy()
    parent_internal_id = desired.pop("parent_internal_id", None)
    if parent_internal_id is not None:
        parent = OrganizationExternalMap.objects.filter(
            app_id=item.batch.app_id,
            tenant_key=item.batch.tenant_key,
            kind="DEPARTMENT",
            internal_id=parent_internal_id,
        ).first()
        if parent is None:
            raise FeishuError("dependency_pending")
        desired["parent_department_id"] = parent.external_id
    return desired


def _run_department(item: OrganizationSyncItem, client) -> None:
    desired = _resolved_department_after(item)
    mapping = OrganizationExternalMap.objects.filter(
        app_id=item.batch.app_id,
        tenant_key=item.batch.tenant_key,
        kind="DEPARTMENT",
        internal_id=item.internal_id,
    ).first()
    if mapping is None:
        app_hash = hashlib.sha256(item.batch.app_id.encode()).hexdigest()[:8]
        custom_id = f"erp-{app_hash}-{item.internal_id}"
        existing = client.get_department_by_custom_id(custom_id)
        if existing is None:
            existing = client.create_department({**desired, "department_id": custom_id})
        if _current_managed_department(existing) != desired:
            item.status = "CONFLICT"
            item.error_code = "external_id_conflict"
            item.save(update_fields=["status", "error_code", "updated_at"])
            return
        mapping = OrganizationExternalMap.objects.create(
            app_id=item.batch.app_id,
            tenant_key=item.batch.tenant_key,
            kind="DEPARTMENT",
            external_id=existing["open_department_id"],
            internal_id=item.internal_id,
            external_name=desired["name"],
            last_pushed=desired,
        )
        item.external_id = mapping.external_id
        item.after = desired
        item.status = "SUCCESS"
        item.error_code = ""
        item.save(update_fields=["external_id", "after", "status", "error_code", "updated_at"])
        return
    current = client.get_department(mapping.external_id)
    current_managed = _current_managed_department(current)
    if current_managed == desired:
        mapping.last_pushed = desired
        mapping.external_name = desired["name"]
        mapping.save(update_fields=["last_pushed", "external_name", "updated_at"])
        item.status = "SUCCESS"
        item.error_code = ""
        item.save(update_fields=["status", "error_code", "updated_at"])
        return
    if current_managed != item.before:
        item.status = "CONFLICT"
        item.error_code = "external_drift"
        item.save(update_fields=["status", "error_code", "updated_at"])
        return
    result = client.patch_department(mapping.external_id, desired)
    if _current_managed_department(result) != desired:
        raise FeishuError("verification_failed")
    mapping.last_pushed = desired
    mapping.external_name = desired["name"]
    mapping.save(update_fields=["last_pushed", "external_name", "updated_at"])
    item.after = desired
    item.status = "SUCCESS"
    item.error_code = ""
    item.save(update_fields=["after", "status", "error_code", "updated_at"])


def _run_person(item: OrganizationSyncItem, client) -> None:
    desired = item.after.copy()
    department_internal_id = desired.pop("department_internal_id", None)
    if department_internal_id is not None:
        department_mapping = OrganizationExternalMap.objects.filter(
            app_id=item.batch.app_id,
            tenant_key=item.batch.tenant_key,
            kind="DEPARTMENT",
            internal_id=department_internal_id,
        ).first()
        if department_mapping is None:
            raise FeishuError("dependency_pending")
        desired["department_ids"] = [department_mapping.external_id]
    mapping = OrganizationExternalMap.objects.get(
        app_id=item.batch.app_id,
        tenant_key=item.batch.tenant_key,
        kind="PERSON",
        internal_id=item.internal_id,
    )
    current = client.get_user(mapping.external_id)
    existing_ids = current.get("department_ids")
    old_primary = item.before.get("department_ids", [None])[0]
    new_primary = desired["department_ids"][0]
    if (
        isinstance(existing_ids, list)
        and new_primary in existing_ids
        and old_primary not in existing_ids
        and current.get("job_title") == desired["job_title"]
    ):
        mapping.last_pushed = desired
        mapping.save(update_fields=["last_pushed", "updated_at"])
        item.after = desired
        item.status = "SUCCESS"
        item.error_code = ""
        item.save(update_fields=["after", "status", "error_code", "updated_at"])
        return
    if (
        not isinstance(existing_ids, list)
        or old_primary not in existing_ids
        or current.get("job_title") != item.before.get("job_title")
    ):
        item.status = "CONFLICT"
        item.error_code = "external_drift"
        item.save(update_fields=["status", "error_code", "updated_at"])
        return
    new_ids = []
    for external_id in existing_ids:
        value = new_primary if external_id == old_primary else external_id
        if value not in new_ids:
            new_ids.append(value)
    result = client.patch_user(
        mapping.external_id,
        {"department_ids": new_ids, "job_title": desired["job_title"]},
    )
    if result.get("department_ids") != new_ids or result.get("job_title") != desired["job_title"]:
        raise FeishuError("verification_failed")
    mapping.last_pushed = desired
    mapping.save(update_fields=["last_pushed", "updated_at"])
    item.after = desired
    item.status = "SUCCESS"
    item.error_code = ""
    item.save(update_fields=["after", "status", "error_code", "updated_at"])


def _batch_result(batch: OrganizationSyncBatch) -> dict:
    items = list(batch.items.all())
    succeeded = sum(item.status == "SUCCESS" for item in items)
    conflicted = sum(item.status == "CONFLICT" for item in items)
    failed = sum(item.status == "FAILED" for item in items)
    if succeeded == len(items):
        status = "SUCCESS"
    elif conflicted and not failed and not succeeded:
        status = "CONFLICT"
    elif failed and not succeeded and not conflicted:
        status = "FAILED"
    else:
        status = "PARTIAL"
    return {"status": status, "succeeded": succeeded, "conflicted": conflicted, "failed": failed}


def _item_order(item: OrganizationSyncItem) -> tuple[int, int, int]:
    if item.kind != "DEPARTMENT":
        return (1, 0, item.pk)
    department = Organization.objects.get(pk=item.internal_id)
    depth = 0
    while department.parent_id is not None:
        depth += 1
        department = Organization.objects.get(pk=department.parent_id)
    return (0, depth, item.pk)


def run_organization_push(batch_id: int, *, client=None) -> dict:
    with transaction.atomic():
        batch = OrganizationSyncBatch.objects.select_for_update().get(pk=batch_id, direction="PUSH")
        if batch.status == "SUCCESS":
            return _batch_result(batch)
        if batch.status not in {"PENDING", "PARTIAL", "FAILED"}:
            raise ValueError("push_not_ready")
        batch.status = "RUNNING"
        batch.save(update_fields=["status", "updated_at"])
    client = client or FeishuOrganizationClient()
    for item in sorted(batch.items.select_related("batch"), key=_item_order):
        if item.status in {"SUCCESS", "CONFLICT"}:
            continue
        try:
            item.attempt_count += 1
            item.save(update_fields=["attempt_count", "updated_at"])
            if item.kind == "DEPARTMENT":
                _run_department(item, client)
            elif item.kind == "PERSON":
                _run_person(item, client)
            else:
                raise ValueError("push_kind_invalid")
        except FeishuError as exc:
            item.status = "FAILED"
            item.error_code = str(exc)
            item.save(update_fields=["status", "error_code", "updated_at"])
        except Exception:
            logger.error("组织回写意外失败 batch_id=%s item_id=%s", batch_id, item.pk)
            item.status = "FAILED"
            item.error_code = "internal_error"
            item.save(update_fields=["status", "error_code", "updated_at"])
        OrganizationSyncBatch.objects.filter(pk=batch_id).update(updated_at=timezone.now())
    result = _batch_result(batch)
    batch.status = result["status"]
    batch.save(update_fields=["status", "updated_at"])
    return result


def reconcile_organization(*, actor=None, client=None) -> dict:
    if actor is not None:
        app_id, tenant_key, config = _erp_config(actor)
    else:
        configs = list(OrganizationSyncConfig.objects.filter(mode="ERP"))
        if len(configs) != 1:
            raise ValueError("erp_source_not_active")
        config = configs[0]
        app_id, tenant_key = config.app_id, config.tenant_key
    client = client or FeishuOrganizationClient()
    findings = []
    mappings = OrganizationExternalMap.objects.filter(app_id=app_id, tenant_key=tenant_key)
    checked = 0
    for mapping in mappings:
        if mapping.kind == "DEPARTMENT":
            current = _current_managed_department(client.get_department(mapping.external_id))
            checked += 1
            if current != mapping.last_pushed:
                findings.append((mapping, current))
        elif mapping.kind == "PERSON":
            user = client.get_user(mapping.external_id)
            checked += 1
            baseline = mapping.last_pushed
            primary = baseline.get("department_ids", [None])[0]
            if primary not in user.get("department_ids", []) or user.get(
                "job_title"
            ) != baseline.get("job_title"):
                findings.append(
                    (
                        mapping,
                        {
                            "department_ids": user.get("department_ids", []),
                            "job_title": user.get("job_title", ""),
                        },
                    )
                )
    with transaction.atomic():
        batch = OrganizationSyncBatch.objects.create(
            app_id=app_id,
            tenant_key=tenant_key,
            direction="RECONCILE",
            status="CONFLICT" if findings else "SUCCESS",
            actor_id=actor.pk if actor is not None else None,
            company_roots=config.company_roots,
            counts={"checked": checked, "conflicts": len(findings)},
        )
        OrganizationSyncItem.objects.bulk_create(
            [
                OrganizationSyncItem(
                    batch=batch,
                    kind=mapping.kind,
                    internal_id=mapping.internal_id,
                    external_id=mapping.external_id,
                    status="CONFLICT",
                    before=mapping.last_pushed,
                    after=current,
                    error_code="external_drift",
                )
                for mapping, current in findings
            ]
        )
    return {"batch_id": batch.pk, "checked": checked, "conflicts": len(findings)}
