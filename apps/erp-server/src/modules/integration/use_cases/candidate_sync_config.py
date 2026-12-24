"""Validate operator-owned source mappings and freeze the configuration observed by a job."""

import json
from dataclasses import dataclass
from hashlib import sha256

from django.conf import settings

from ..feishu.apps import business_app
from ..feishu.candidate_reader import (
    CANDIDATE_TYPES,
    CORE_CANDIDATE_TYPES,
    LEGACY_CANDIDATE_TYPES,
)
from .onboarding_candidate_preflight import _valid_id


def candidate_digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class CandidateSyncConfig:
    table: dict
    source: str
    fields: dict
    mapping_version: int
    internal_roles: frozenset[str]
    scope_map: dict
    offer_number_sources: tuple[dict, ...]
    number_scope_digest: str
    digest: str


def candidate_sync_enabled():
    return settings.HR_ONBOARDING_ENABLED and settings.FEISHU_CANDIDATE_SYNC_ENABLED


def current_candidate_sync_config():
    data = settings.FEISHU_CANDIDATE_SYNC_SOURCE
    required = {"tenant_key", "base_id", "table_id", "mapping_version", "fields", "internal_roles"}
    if (
        not required.issubset(data)
        or set(data) - required - {"scope_map", "number_scope"}
        or not all(_valid_id(data[key]) for key in ("tenant_key", "base_id", "table_id"))
        or data["tenant_key"] not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or type(data["mapping_version"]) is not int
        or not 1 <= data["mapping_version"] < 2**31
    ):
        raise ValueError("candidate_sync_source_unconfigured")
    app = business_app("hr")
    if not app.app_id or not app.app_secret:
        raise ValueError("candidate_sync_app_unconfigured")

    fields = data["fields"]
    accepted_fields = set(CANDIDATE_TYPES) | set(LEGACY_CANDIDATE_TYPES) | {"legacy_employee_no"}
    has_training_result = isinstance(fields, dict) and (
        "training_result" in fields or "second_day_status" in fields
    )
    if (
        not isinstance(fields, dict)
        or not CORE_CANDIDATE_TYPES.issubset(fields)
        or not has_training_result
        or {"training_result", "second_day_status"}.issubset(fields)
        or set(fields) - accepted_fields
        or not all(_valid_id(value) for value in fields.values())
        or len(set(fields.values())) != len(fields)
    ):
        raise ValueError("candidate_sync_mapping_invalid")
    roles = data["internal_roles"]
    if (
        not isinstance(roles, list)
        or not roles
        or any(
            not isinstance(role, str) or not role or role != role.strip() or role == "兼职"
            for role in roles
        )
    ):
        raise ValueError("candidate_sync_roles_unverified")

    scope = data.get("scope_map", {"projects": {}, "departments": {}})
    if (
        not isinstance(scope, dict)
        or set(scope) != {"projects", "departments"}
        or any(
            not isinstance(group, dict)
            or any(not label or type(pk) is not int or pk <= 0 for label, pk in group.items())
            for group in scope.values()
        )
    ):
        raise ValueError("candidate_sync_scope_invalid")
    table = {key: data[key] for key in ("tenant_key", "base_id", "table_id")}
    offer_number_sources, number_digest = _number_scope(
        data.get("number_scope"), table, fields, data["mapping_version"]
    )
    return CandidateSyncConfig(
        table={**table, "app_id": app.app_id},
        source=candidate_digest(table),
        fields=fields,
        mapping_version=data["mapping_version"],
        internal_roles=frozenset(roles),
        scope_map=scope,
        offer_number_sources=offer_number_sources,
        number_scope_digest=number_digest,
        digest=candidate_digest({**data, "app_id": app.app_id}),
    )


def _number_scope(scope, table, fields, mapping_version):
    if scope is None:
        return (), ""
    if (
        not isinstance(scope, dict)
        or set(scope) != {"reference", "offers"}
        or not isinstance(scope["reference"], str)
        or not 1 <= len(scope["reference"].strip()) <= 128
        or not isinstance(scope["offers"], list)
        or not 0 <= len(scope["offers"]) <= 12
    ):
        raise ValueError("candidate_number_scope_invalid")
    seen = {(table["base_id"], table["table_id"])}
    for offer in scope["offers"]:
        if (
            not isinstance(offer, dict)
            or set(offer) != {"base_id", "table_id", "field_id"}
            or not all(_valid_id(value) for value in offer.values())
            or (offer["base_id"], offer["table_id"]) in seen
        ):
            raise ValueError("candidate_number_scope_invalid")
        seen.add((offer["base_id"], offer["table_id"]))
    return tuple(scope["offers"]), candidate_digest(
        [table, fields["recruitment_number"], mapping_version, scope]
    )
