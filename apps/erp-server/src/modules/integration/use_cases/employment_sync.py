"""显式管理员发起的任职标记对账；预览摘要绑定快照，应用时重新读取。"""

import hashlib
import json
from collections import Counter
from itertools import chain
from time import monotonic

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.audit.services import record_business_operation
from modules.organization.services import lock_structure_mutation

from ..feishu.apps import business_app, login_app
from ..feishu.contact_client import FeishuContactClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonMapping, FeishuSyncConfig
from .employment_candidates import pending_people, people_fingerprint, supplemental_candidates


def _mappings(config):
    return list(
        FeishuPersonMapping.objects.filter(
            app_id=config.app_id,
            tenant_id=config.tenant_id,
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            tenant__status="ACTIVE",
            person__person_type="INTERNAL",
            person__company_id=config.company_id,
        )
        .select_related("person", "tenant")
        .order_by("person_id")
    )


def _fingerprint(mappings):
    return [
        (
            m.pk,
            m.version,
            m.person_id,
            m.open_id,
            m.employee_no_snapshot,
            m.person.employee_no,
            m.person.status,
            m.person.employment_status,
            m.person.updated_at.isoformat(),
            m.person.company_id,
            m.tenant_id,
        )
        for m in mappings
    ]


def _plan(mappings, states, extras):
    plan = []
    candidates = chain(
        ((m.person, m.open_id, m.employee_no_snapshot) for m in mappings),
        ((person, open_id, person.employee_no) for person, open_id in extras),
    )
    for person, open_id, expected_no in candidates:
        source = states.get(open_id)
        target, reason = "REVIEW", "account_not_visible"
        if open_id is None:
            target, reason = "UNMAPPED", "no_unique_employee_match"
        elif person.employee_no != expected_no or not person.company_id:
            reason = "mapping_identity_conflict"
        elif source is not None:
            if source["employee_no"] != person.employee_no:
                reason = "employee_no_conflict"
            else:
                flags = source["status"]
                if flags["is_resigned"] or flags["is_exited"]:
                    target, reason = "LEFT", "explicit_departure"
                elif flags["is_activated"] and not flags["is_frozen"] and not flags["is_unjoin"]:
                    if person.status != "ACTIVE" or person.employment_status in {"LEFT", "LEAVING"}:
                        reason = "local_lifecycle_conflict"
                    elif person.employment_status == "PENDING_ONBOARDING":
                        reason = "pending_onboarding"
                    else:
                        target, reason = "EMPLOYED", "account_usable"
                else:
                    reason = "account_not_usable"
        plan.append(
            {
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "person_name": person.name or "",
                "updated_at": person.updated_at.isoformat(),
                "target": target,
                "reason": reason,
            }
        )
    return plan


def _previous(actor, batch_key):
    return BusinessOperation.objects.filter(
        actor=actor,
        action="employment_sync.completed",
        object_type="employment_sync",
        object_id=actor.pk,
        after__batch_key=batch_key,
    ).last()


def sync_feishu_employment(actor, *, batch_key, expected_digest=None, app_profile="directory"):
    from modules.hr import services as hr

    actor = hr.require_employment_sync_admin(actor)
    if (
        not isinstance(batch_key, str)
        or not 1 <= len(batch_key) <= 64
        or any(c.isspace() for c in batch_key)
    ):
        raise HttpError(422, "批次键不合法")
    if app_profile not in {"directory", "hr"}:
        raise HttpError(422, "未知的通讯录应用来源")
    app = (login_app() if app_profile == "directory" else business_app("hr")).require_credentials()
    if len(settings.FEISHU_ALLOWED_TENANT_KEYS) != 1:
        raise HttpError(409, "需要明确且唯一的允许租户")
    config = FeishuSyncConfig.objects.filter(
        app_id=app.app_id,
        tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        tenant__status="ACTIVE",
        company__status="ACTIVE",
        company__organization_type="COMPANY",
        company__parent__isnull=True,
        company__company__isnull=True,
        read_enabled=True,
    ).first()
    if config is None:
        raise HttpError(409, "通讯录应用未配置或读取开关已关闭")
    config_stamp = (config.pk, config.version, config.company_id, config.tenant_id)
    if expected_digest is not None:
        previous = _previous(actor, batch_key)
        if previous:
            if (
                previous.after["digest"] != expected_digest
                or previous.after["app_id"] != app.app_id
            ):
                raise HttpError(409, "批次键已用于其他预览")
            return previous.after
    mappings = _mappings(config)
    if not mappings:
        raise HttpError(409, "通讯录应用没有已验证的人员映射")
    baseline = _fingerprint(mappings)
    pending = pending_people(config, mappings)
    pending_baseline = people_fingerprint(pending)
    read_started = monotonic()
    read_at = timezone.now().isoformat()
    try:
        client = FeishuContactClient(app=app)
        extras = supplemental_candidates(config, pending, client)
        states = client.fetch_employment_states(
            [m.open_id for m in mappings] + [oid for _, oid in extras if oid]
        )
    except FeishuError:
        record_business_operation(
            actor=actor,
            action="employment_sync.failed",
            object_type="employment_sync",
            object_id=actor.pk,
            after={"batch_key": batch_key, "app_id": app.app_id, "read_at": read_at},
            reason="飞书状态读取失败，未应用人员变更",
        )
        raise
    if monotonic() - read_started > 120:
        raise HttpError(409, "飞书状态读取超时，请重新预览")
    plan = _plan(mappings, states, extras)
    digest = hashlib.sha256(
        json.dumps(
            {
                "actor_id": actor.pk,
                "app_id": app.app_id,
                "config": config_stamp,
                "mappings": baseline,
                "pending": pending_baseline,
                "plan": plan,
                "states": states,
            },
            sort_keys=True,
        ).encode()
    ).hexdigest()
    result = {
        "batch_key": batch_key,
        "app_id": app.app_id,
        "read_at": read_at,
        "digest": digest,
        "counts": dict(Counter(r["target"] for r in plan)),
        "updated": 0,
        "issues": [
            {
                "person_id": r["person_id"],
                "employee_no": r.get("employee_no") or "",
                "person_name": r.get("person_name") or "",
                "reason": r["reason"],
            }
            for r in plan
            if r["target"] in {"REVIEW", "UNMAPPED"}
        ],
    }
    if expected_digest is None:
        return result
    if expected_digest != digest:
        raise HttpError(409, "飞书状态或人员资料已变化，请重新预览")
    with transaction.atomic():
        lock_structure_mutation()
        if monotonic() - read_started > 120:
            raise HttpError(409, "等待期间状态证据超时，请重新预览")
        actor = hr.require_employment_sync_admin(actor)
        current = (
            FeishuSyncConfig.objects.select_for_update(of=("self",))
            .select_related("tenant", "company")
            .get(pk=config.pk)
        )
        if (
            not current.read_enabled
            or current.tenant.status != "ACTIVE"
            or current.tenant.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
            or current.company.status != "ACTIVE"
            or (current.pk, current.version, current.company_id, current.tenant_id) != config_stamp
        ):
            raise HttpError(409, "通讯录配置已变化，请重新预览")
        previous = _previous(actor, batch_key)
        if previous:
            if previous.after["digest"] != expected_digest:
                raise HttpError(409, "批次键已用于其他预览")
            return previous.after
        if _fingerprint(_mappings(config)) != baseline:
            raise HttpError(409, "人员映射或资料已变化，请重新预览")
        if FeishuPersonMapping.objects.filter(
            app_id=config.app_id,
            tenant_id=config.tenant_id,
            open_id__in=[oid for _, oid in extras if oid],
        ).exists():
            raise HttpError(409, "补充账号在读取后已被占用，请重新预览")
        if people_fingerprint(pending_people(config, mappings)) != pending_baseline:
            raise HttpError(409, "待核验人员在读取后发生变化，请重新预览")
        applicable = [row for row in plan if row["target"] in {"EMPLOYED", "LEFT"}]
        result["updated"] = hr.apply_directory_employment_states(
            actor,
            applicable,
            batch_key=batch_key,
            app_id=app.app_id,
            digest=digest,
            tenant_key=current.tenant.tenant_key,
        )
        record_business_operation(
            actor=actor,
            action="employment_sync.completed",
            object_type="employment_sync",
            object_id=actor.pk,
            after=result,
            reason="按已核实的飞书账号状态同步任职标记",
        )
    return result
