"""MMOS 2.18.0 签约主体电子签配置维护与法大大连通性校验用例。"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration import services as integration_services
from modules.organization.models import Organization

from ..models import ContractSigningEntityConfig
from .onboarding_access import permits_contract_template_action

logger = logging.getLogger("modules.hr.contract_signing_entities")


def _require_view(actor) -> None:
    if not permits_contract_template_action(actor, "hr.view_contract_templates"):
        raise PermissionDenied


def _require_manage(actor) -> None:
    if not permits_contract_template_action(actor, "hr.manage_contract_templates"):
        raise PermissionDenied


def _serialize_entity(
    cfg: ContractSigningEntityConfig,
    names: dict[int, str],
) -> dict[str, Any]:
    return {
        "id": cfg.pk,
        "company_id": cfg.company_id,
        "company_name": cfg.company.organization_name,
        "company_code": cfg.company.organization_code or "",
        "fadada_corp_open_id": cfg.fadada_corp_open_id,
        "default_seal_id": cfg.default_seal_id,
        "cross_page_seal_id": cfg.cross_page_seal_id or "",
        "silent_sign_enabled": bool(cfg.silent_sign_enabled),
        "legal_representative": cfg.legal_representative or "",
        "registered_address": cfg.registered_address or "",
        "contact_phone": cfg.contact_phone or "",
        "last_verified_at": cfg.last_verified_at,
        "last_verify_result": dict(cfg.last_verify_result or {}),
        "is_enabled": bool(cfg.is_enabled),
        "dispatch_ready": bool(
            cfg.is_enabled
            and cfg.silent_sign_enabled
            and cfg.fadada_corp_open_id.strip()
            and cfg.default_seal_id.strip()
        ),
        "updated_by_name": (
            names.get(cfg.updated_by_id or cfg.created_by_id, "—")
            if (cfg.updated_by_id or cfg.created_by_id)
            else "—"
        ),
        "created_at": cfg.created_at,
        "updated_at": cfg.updated_at,
    }


def list_contract_signing_entities(actor) -> dict[str, Any]:
    _require_view(actor)
    rows = list(
        ContractSigningEntityConfig.objects.select_related("company").order_by("company_id", "id")
    )
    user_ids = {
        uid for row in rows for uid in (row.updated_by_id, row.created_by_id) if uid is not None
    }
    names = iam.user_display_names(user_ids)
    configured_company_ids = {row.company_id for row in rows}
    companies = list(
        Organization.objects.filter(organization_type="COMPANY")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    )
    return {
        "total": len(rows),
        "items": [_serialize_entity(row, names) for row in rows],
        "company_options": [
            {
                "id": c["organization_id"],
                "name": c["organization_name"],
                "code": c["organization_code"] or "",
                "extra": (
                    "configured" if c["organization_id"] in configured_company_ids else "available"
                ),
            }
            for c in companies
        ],
    }


def create_contract_signing_entity(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_manage(actor)
    company = Organization.objects.filter(
        pk=payload["company_id"], organization_type="COMPANY"
    ).first()
    if company is None:
        raise HttpError(404, "签约公司主体不存在")
    if ContractSigningEntityConfig.objects.filter(company_id=company.pk).exists():
        raise HttpError(409, f"公司主体「{company.organization_name}」已存在电子签配置")

    try:
        with transaction.atomic():
            cfg = ContractSigningEntityConfig.objects.create(
                company=company,
                fadada_corp_open_id=payload["fadada_corp_open_id"].strip(),
                default_seal_id=payload["default_seal_id"].strip(),
                cross_page_seal_id=(payload.get("cross_page_seal_id") or "").strip(),
                silent_sign_enabled=bool(payload.get("silent_sign_enabled", False)),
                legal_representative=(payload.get("legal_representative") or "").strip(),
                registered_address=(payload.get("registered_address") or "").strip(),
                contact_phone=(payload.get("contact_phone") or "").strip(),
                is_enabled=bool(payload.get("is_enabled", False)),
                created_by=actor,
                updated_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="contract_signing_entity.created",
                object_type="contract_signing_entity_config",
                object_id=str(cfg.pk),
                after={
                    "company_id": cfg.company_id,
                    "silent_sign_enabled": cfg.silent_sign_enabled,
                    "is_enabled": cfg.is_enabled,
                },
            )
    except IntegrityError:
        raise HttpError(409, f"公司主体「{company.organization_name}」已存在电子签配置") from None

    names = iam.user_display_names([actor.pk] if getattr(actor, "pk", None) else [])
    return _serialize_entity(cfg, names)


def update_contract_signing_entity(
    actor, config_id: int, payload: dict[str, Any]
) -> dict[str, Any]:
    _require_manage(actor)
    with transaction.atomic():
        cfg = (
            ContractSigningEntityConfig.objects.select_for_update(of=("self",))
            .select_related("company")
            .filter(pk=config_id)
            .first()
        )
        if cfg is None:
            raise HttpError(404, "签约主体电子签配置不存在")
        before = {
            "silent_sign_enabled": cfg.silent_sign_enabled,
            "is_enabled": cfg.is_enabled,
            "default_seal_id_set": bool(cfg.default_seal_id),
        }
        for field_name in (
            "fadada_corp_open_id",
            "default_seal_id",
            "cross_page_seal_id",
            "legal_representative",
            "registered_address",
            "contact_phone",
        ):
            if payload.get(field_name) is not None:
                setattr(cfg, field_name, str(payload[field_name]).strip())
        if payload.get("silent_sign_enabled") is not None:
            cfg.silent_sign_enabled = bool(payload["silent_sign_enabled"])
        if payload.get("is_enabled") is not None:
            cfg.is_enabled = bool(payload["is_enabled"])
        cfg.updated_by = actor
        cfg.save()
        audit_services.record_business_operation(
            actor=actor,
            action="contract_signing_entity.updated",
            object_type="contract_signing_entity_config",
            object_id=str(cfg.pk),
            before=before,
            after={
                "silent_sign_enabled": cfg.silent_sign_enabled,
                "is_enabled": cfg.is_enabled,
                "default_seal_id_set": bool(cfg.default_seal_id),
            },
        )
    names = iam.user_display_names([actor.pk] if getattr(actor, "pk", None) else [])
    return _serialize_entity(cfg, names)


def verify_contract_signing_entity(
    actor,
    config_id: int,
    *,
    client=None,
) -> dict[str, Any]:
    _require_manage(actor)
    cfg = ContractSigningEntityConfig.objects.select_related("company").filter(pk=config_id).first()
    if cfg is None:
        raise HttpError(404, "签约主体电子签配置不存在")

    # 外部网络请求在事务外执行，严禁持数据库行锁发 HTTP
    verify_result = integration_services.verify_fadada_signing_entity(
        corp_open_id=cfg.fadada_corp_open_id,
        default_seal_id=cfg.default_seal_id,
        cross_page_seal_id=cfg.cross_page_seal_id,
        client=client,
    )
    now = timezone.now()
    with transaction.atomic():
        locked = (
            ContractSigningEntityConfig.objects.select_for_update(of=("self",))
            .select_related("company")
            .get(pk=config_id)
        )
        locked.last_verified_at = now
        locked.last_verify_result = verify_result
        locked.updated_by = actor
        locked.save(
            update_fields=["last_verified_at", "last_verify_result", "updated_by", "updated_at"]
        )
        audit_services.record_business_operation(
            actor=actor,
            action="contract_signing_entity.verified",
            object_type="contract_signing_entity_config",
            object_id=str(locked.pk),
            after={
                "company_id": locked.company_id,
                "ok": bool(verify_result.get("ok")),
                "code": verify_result.get("code", ""),
            },
        )
    logger.info(
        "contract_signing_entity_verified config_id=%s ok=%s code=%s",
        config_id,
        bool(verify_result.get("ok")),
        verify_result.get("code", ""),
    )
    names = iam.user_display_names([actor.pk] if getattr(actor, "pk", None) else [])
    return {
        "entity": _serialize_entity(locked, names),
        "ok": bool(verify_result.get("ok")),
        "code": str(verify_result.get("code") or ""),
        "message": str(verify_result.get("message") or ""),
        "steps": list(verify_result.get("steps") or []),
    }
