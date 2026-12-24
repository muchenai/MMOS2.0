"""Derive same-app FeishuPersonMapping from validated SSO bindings without manual duplication."""

import logging
import re
from dataclasses import dataclass

from django.conf import settings
from django.db import transaction

from modules.hr.models import Person
from modules.iam.models import FeishuIdentity, UserPersonLink
from modules.organization import services as organization

from ..models import FeishuPersonMapping, FeishuSyncConfig
from .person_mapping_store import (
    PersonMappingConflict,
    upsert_person_mapping,
    validate_person_mapping_identity,
)

logger = logging.getLogger(__name__)
_NON_WHITESPACE = re.compile(r"^\S+$")
# Writer conflict codes mapped back to this module's existing result reasons.
_WRITE_CONFLICT_REASONS = {
    "identity_mismatch": "identity_validation_conflict",
    "stable_id_mismatch": "identity_validation_conflict",
    "identity_linked_elsewhere": "identity_validation_conflict",
    "external_id_occupied": "external_id_occupied",
}


def _write_conflict_reason(exc):
    return _WRITE_CONFLICT_REASONS.get(exc.code, "mapping_invalid")


@dataclass(frozen=True)
class SsoMappingSyncResult:
    status: str  # "created" | "updated" | "unchanged" | "skipped" | "conflict"
    reason: str = ""
    mapping_id: int | None = None


def _clean_optional_identifier(value):
    text = (value or "").strip()
    if not text:
        return None
    if not _NON_WHITESPACE.fullmatch(text):
        return False
    return text


def sync_person_mapping_from_sso(person_id, *, actor=None, lock_structure=True, apply=True):
    """Idempotently sync FeishuPersonMapping for the login app from UserPersonLink + FeishuIdentity.

    Never copies open_id across different Feishu apps and never overwrites conflicting mappings.
    """
    app_id = (getattr(settings, "FEISHU_CLIENT_ID", "") or "").strip()
    if not app_id:
        return SsoMappingSyncResult("skipped", "client_app_unconfigured")

    with transaction.atomic():
        if lock_structure and apply:
            organization.lock_structure_mutation()
        people = Person.objects.filter(pk=person_id)
        if apply:
            people = people.select_for_update()
        person = people.first()
        if (
            not person
            or person.status != "ACTIVE"
            or person.person_type != "INTERNAL"
            or person.employment_status == "LEFT"
            or not person.company_id
            or not (person.employee_no or "").strip()
        ):
            return SsoMappingSyncResult("skipped", "person_ineligible")

        link = UserPersonLink.objects.filter(person_id=person.pk).first()
        if link is None:
            return SsoMappingSyncResult("skipped", "person_link_missing")

        identities = list(
            FeishuIdentity.objects.filter(user_id=link.user_id, app_id=app_id).order_by("pk")[:2]
        )
        if not identities:
            return SsoMappingSyncResult("skipped", "sso_identity_missing")
        if len(identities) != 1:
            return SsoMappingSyncResult("conflict", "sso_identity_ambiguous")

        identity = identities[0]
        if not identity.is_active:
            return SsoMappingSyncResult("skipped", "sso_identity_inactive")

        allowed_tenants = getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", ()) or ()
        if identity.tenant_key not in allowed_tenants:
            return SsoMappingSyncResult("skipped", "tenant_not_allowed")
        if identity.employee_no != person.employee_no:
            return SsoMappingSyncResult("conflict", "employee_no_mismatch")

        open_id = (identity.open_id or "").strip()
        user_id = _clean_optional_identifier(identity.feishu_user_id)
        union_id = _clean_optional_identifier(identity.union_id)
        if (
            not open_id
            or not _NON_WHITESPACE.fullmatch(open_id)
            or user_id is False
            or union_id is False
        ):
            return SsoMappingSyncResult("conflict", "identity_format_invalid")

        if (
            user_id
            and FeishuIdentity.objects.filter(
                app_id=app_id,
                tenant_key=identity.tenant_key,
                is_active=True,
                feishu_user_id=user_id,
            )
            .exclude(user_id=link.user_id)
            .exists()
        ):
            return SsoMappingSyncResult("conflict", "sso_user_id_conflict")

        configs = list(
            FeishuSyncConfig.objects.select_related("tenant")
            .filter(
                app_id=app_id,
                tenant__tenant_key=identity.tenant_key,
                tenant__status="ACTIVE",
                company_id=person.company_id,
            )
            .order_by("pk")[:2]
        )
        if not configs:
            return SsoMappingSyncResult("skipped", "sync_config_missing")
        if len(configs) != 1:
            return SsoMappingSyncResult("conflict", "sync_config_ambiguous")
        config = configs[0]
        if not organization.group_company_valid(config.company_id):
            return SsoMappingSyncResult("skipped", "company_invalid")

        data = {"open_id": open_id, "user_id": user_id, "union_id": union_id}
        try:
            validate_person_mapping_identity(config, person, data)
        except PersonMappingConflict:
            return SsoMappingSyncResult("conflict", "identity_validation_conflict")

        mappings = FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant=config.tenant, person=person
        )
        if apply:
            mappings = mappings.select_for_update()
        existing = mappings.first()

        if existing is not None:
            if existing.open_id != open_id or existing.employee_no_snapshot != person.employee_no:
                return SsoMappingSyncResult("conflict", "mapping_identity_mismatch", existing.pk)
            if existing.user_id and user_id and existing.user_id != user_id:
                return SsoMappingSyncResult("conflict", "mapping_user_id_mismatch", existing.pk)
            if existing.union_id and union_id and existing.union_id != union_id:
                return SsoMappingSyncResult("conflict", "mapping_union_id_mismatch", existing.pk)

            next_user_id = existing.user_id or user_id
            next_union_id = existing.union_id or union_id
            if next_user_id == existing.user_id and next_union_id == existing.union_id:
                return SsoMappingSyncResult("unchanged", "", existing.pk)
            if (
                next_user_id
                and FeishuPersonMapping.objects.filter(
                    app_id=config.app_id, tenant=config.tenant, user_id=next_user_id
                )
                .exclude(pk=existing.pk)
                .exists()
            ):
                return SsoMappingSyncResult("conflict", "external_id_occupied", existing.pk)
            if not apply:
                return SsoMappingSyncResult("updated", "would_update", existing.pk)

            try:
                upsert_person_mapping(
                    actor,
                    config,
                    person,
                    open_id=open_id,
                    user_id=next_user_id,
                    union_id=next_union_id,
                    expected_version=existing.version,
                    action="feishu_mapping.synced_from_sso",
                    reason="按已核验的飞书 SSO 绑定补齐同应用人员映射标识",
                )
            except PersonMappingConflict as exc:
                return SsoMappingSyncResult("conflict", _write_conflict_reason(exc), existing.pk)
            return SsoMappingSyncResult("updated", "", existing.pk)

        if FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant=config.tenant, open_id=open_id
        ).exists():
            return SsoMappingSyncResult("conflict", "external_id_occupied")
        if (
            user_id
            and FeishuPersonMapping.objects.filter(
                app_id=config.app_id, tenant=config.tenant, user_id=user_id
            ).exists()
        ):
            return SsoMappingSyncResult("conflict", "external_id_occupied")
        if not apply:
            return SsoMappingSyncResult("created", "would_create")

        try:
            row = upsert_person_mapping(
                actor,
                config,
                person,
                open_id=open_id,
                user_id=user_id,
                union_id=union_id,
                expected_version=None,
                action="feishu_mapping.synced_from_sso",
                reason="按已核验的飞书 SSO 绑定自动同步同应用人员映射",
            )
        except PersonMappingConflict as exc:
            return SsoMappingSyncResult("conflict", _write_conflict_reason(exc))
        return SsoMappingSyncResult("created", "", row.pk)


def backfill_person_mappings_from_sso(*, actor=None, apply=False, person_ids=None):
    """Preview or backfill login-app FeishuPersonMapping rows from validated SSO bindings."""
    links = UserPersonLink.objects.order_by("person_id")
    if person_ids is not None:
        links = links.filter(person_id__in=person_ids)
    target_ids = list(links.values_list("person_id", flat=True))

    counts = {
        "created": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "conflicts": 0,
    }
    skipped_reasons: dict[str, int] = {}
    conflict_items: list[dict[str, object]] = []

    for person_id in target_ids:
        result = sync_person_mapping_from_sso(
            person_id, actor=actor, lock_structure=True, apply=apply
        )
        if result.status == "conflict":
            counts["conflicts"] += 1
            conflict_items.append({"person_id": person_id, "reason": result.reason})
            logger.warning(
                "SSO person mapping sync conflict person_id=%s reason=%s",
                person_id,
                result.reason,
            )
        elif result.status == "skipped":
            counts["skipped"] += 1
            skipped_reasons[result.reason] = skipped_reasons.get(result.reason, 0) + 1
        else:
            counts[result.status] += 1

    return {
        "applied": bool(apply),
        "scanned": len(target_ids),
        **counts,
        "skipped_reasons": skipped_reasons,
        "conflict_items": conflict_items,
    }
