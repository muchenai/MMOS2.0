"""Reusable, domain-agnostic helpers for building strict CLI command contracts."""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from functools import lru_cache
from typing import Annotated, Any
from uuid import NAMESPACE_URL, UUID, uuid5

from django.core.serializers.json import DjangoJSONEncoder
from ninja import Schema
from pydantic import BaseModel, Field, create_model, field_validator

from .business import NonEmpty, PositiveId, StrictSchema
from .command_contracts import OperationSpec, SensitivePreview

IDEMPOTENCY_KEY_SCHEMA: dict[str, Any] = {
    "type": "string",
    "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$",
    "minLength": 1,
    "maxLength": 128,
}

UUID_IDEMPOTENCY_KEY_SCHEMA: dict[str, Any] = {
    "type": "string",
    "format": "uuid",
    "pattern": r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$",
    "minLength": 36,
    "maxLength": 36,
}


def derived_key(command_id: str, actor_id: int, key: str, *, max_length: int = 64) -> str:
    """Derive a deterministic domain idempotency key bound to command, actor, and outer key."""

    digest = hashlib.sha256(f"mmos-cli:{command_id}:{actor_id}:{key}".encode()).hexdigest()
    return f"cli-{digest}"[:max_length]


def derived_uuid(command_id: str, actor_id: int, key: str) -> UUID:
    """Derive a deterministic UUIDv5 bound to command, actor, and outer idempotency key."""

    return uuid5(NAMESPACE_URL, f"mmos-cli:{command_id}:{actor_id}:{key}")


def rehydrate_params(input_schema: type[BaseModel], params: dict[str, Any]) -> dict[str, Any]:
    """Re-validate JSON canonical params into typed Python objects preserving unset fields."""

    model = input_schema.model_validate(params)
    return model.model_dump(exclude_unset=True)


class EmptyInput(StrictSchema):
    pass


class IdInput(StrictSchema):
    id: PositiveId


class ProjectIdInput(StrictSchema):
    project_id: PositiveId


class OffsetPageInput(StrictSchema):
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 50


class SearchPageInput(OffsetPageInput):
    search: Annotated[str, Field(max_length=200)] = ""


class ProjectPageInput(OffsetPageInput):
    project_id: PositiveId


class CliPaginationMeta(Schema):
    has_more: bool
    truncated: bool = False
    pages_read: int = 1
    next_offset: int | None = None


def _strict_money(value: Any) -> Any:
    if value is not None and not isinstance(value, str):
        raise ValueError("金额必须为十进制字符串")
    return value


@lru_cache(maxsize=256)
def paged_output(base_schema: type[Schema], *, name: str | None = None) -> type[Schema]:
    """Attach standard CLI offset-pagination metadata to a domain page schema."""

    model_name = name or f"CliPaged{base_schema.__name__}"
    extra: dict[str, Any] = {}
    if "count" not in base_schema.model_fields:
        extra["count"] = (int, ...)
    return create_model(model_name, __base__=(base_schema, CliPaginationMeta), **extra)


@lru_cache(maxsize=256)
def list_output(item_schema: Any, *, name: str) -> type[Schema]:
    """Wrap a bare list response into a strict Schema envelope `{items: [...]}`."""

    return create_model(name, __base__=Schema, items=(list[item_schema], ...))


def to_json_safe(value: Any) -> Any:
    """Convert domain objects/models/Decimals/dates into stable JSON primitives."""

    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return json.loads(json.dumps(value, cls=DjangoJSONEncoder))


def facts_digest(value: Any) -> str:
    """Deterministic SHA-256 digest of JSON-serializable state facts."""

    normalized = to_json_safe(value)
    return hashlib.sha256(
        json.dumps(normalized, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def build_sensitive_preview(
    params: dict[str, Any],
    *,
    summary: str,
    impact: dict[str, Any],
    bindings: dict[str, Any] | None = None,
    target_type: str = "",
    target_id: str = "",
) -> SensitivePreview:
    """Build a canonical `SensitivePreview` with deterministic facts digest."""

    safe_impact = to_json_safe({"summary": summary, **impact})
    safe_bindings = to_json_safe(
        {
            **(bindings or {}),
            **({"target_type": target_type} if target_type else {}),
            **({"target_id": target_id} if target_id else {}),
            "facts_digest": facts_digest(safe_impact),
        }
    )
    return SensitivePreview(
        canonical_params=to_json_safe(params),
        bindings=safe_bindings,
        impact=safe_impact,
    )


def with_pagination(data: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Normalize a paginated domain response with CLI `count/has_more/next_offset` metadata."""

    payload = data.model_dump() if isinstance(data, BaseModel) else dict(data)
    items = payload.get("items") or []
    count = payload.get("count")
    if count is None:
        count = payload.get("total", len(items))
    offset = int(params.get("offset", 0) or 0)
    next_offset = offset + len(items)
    has_more = next_offset < int(count)
    return {
        **payload,
        "count": int(count),
        "has_more": has_more,
        "next_offset": next_offset if has_more else None,
        "pages_read": 1,
        "truncated": False,
    }


def strict_input_from(
    name: str,
    source_schema: type[BaseModel],
    *,
    extra_fields: dict[str, tuple[Any, Any]] | None = None,
    exclude: tuple[str, ...] = (),
    optional_fields: tuple[str, ...] = (),
    strict_money_fields: tuple[str, ...] = (),
    require_idempotency_key: bool = False,
) -> type[StrictSchema]:
    """Clone a domain input schema into a `StrictSchema` with explicit path/CLI fields."""

    definitions: dict[str, tuple[Any, Any]] = {}
    if extra_fields:
        for field_name, spec in extra_fields.items():
            definitions[field_name] = spec

    validators: dict[str, Any] = {}
    for field_name, field_info in source_schema.model_fields.items():
        if field_name in exclude or field_name in definitions:
            continue
        cloned = deepcopy(field_info)
        annotation = cloned.annotation
        if field_name in optional_fields:
            cloned.default = None
            cloned.default_factory = None
        if require_idempotency_key and field_name == "idempotency_key":
            cloned.default = ...
            annotation = NonEmpty
        definitions[field_name] = (annotation, cloned)
        if field_name in strict_money_fields:
            validators[f"{field_name}_strict_money"] = field_validator(
                field_name, mode="before", json_schema_input_type=str | None
            )(_strict_money)

    return create_model(name, __base__=StrictSchema, __validators__=validators, **definitions)


def read_spec(
    command_id: str,
    scope: str,
    input_schema: type[BaseModel],
    output_schema: type[BaseModel],
    http_reference: str,
    *,
    domain: str = "annotation",
    group: str = "",
    title_zh: str = "",
    cli_path: tuple[str, ...] | None = None,
    pagination_mode: str | None = None,
) -> OperationSpec:
    resolved_pagination = (
        pagination_mode
        if pagination_mode is not None
        else ("offset" if "offset" in input_schema.model_fields else "none")
    )
    return OperationSpec(
        command_id=command_id,
        cli_path=cli_path or tuple(command_id.split(".")),
        scope=scope,
        input_schema=input_schema,
        output_schema=output_schema,
        http_reference=http_reference,
        domain=domain,
        group=group,
        title_zh=title_zh,
        pagination_mode=resolved_pagination,
        risk="read",
    )


def write_spec(
    command_id: str,
    scope: str,
    input_schema: type[BaseModel],
    output_schema: type[BaseModel],
    http_reference: str,
    *,
    domain: str = "annotation",
    group: str = "",
    title_zh: str = "",
    cli_path: tuple[str, ...] | None = None,
    confirmation_mode: str = "none",
    domain_idempotency_parameter: str | None = None,
    domain_idempotency_mapping: str = "identity",
    idempotency_key_schema: dict[str, Any] | None = None,
    async_mode: str = "sync",
) -> OperationSpec:
    idem_param = domain_idempotency_parameter
    if idem_param is None and "idempotency_key" in input_schema.model_fields:
        idem_param = "idempotency_key"
    mapping = domain_idempotency_mapping
    if (
        idem_param is not None
        and idem_param not in input_schema.model_fields
        and mapping == "identity"
    ):
        mapping = "sha256-command-actor-key-v1"
    return OperationSpec(
        command_id=command_id,
        cli_path=cli_path or tuple(command_id.split(".")),
        scope=scope,
        input_schema=input_schema,
        output_schema=output_schema,
        http_reference=http_reference,
        domain=domain,
        group=group,
        title_zh=title_zh,
        risk="write",
        idempotency_mode="required",
        idempotency_key_schema=idempotency_key_schema or IDEMPOTENCY_KEY_SCHEMA,
        domain_idempotency_parameter=idem_param,
        domain_idempotency_mapping=mapping,
        confirmation_mode=confirmation_mode,
        async_mode=async_mode,
    )


def download_spec(
    command_id: str,
    scope: str,
    input_schema: type[BaseModel],
    output_schema: type[BaseModel],
    http_reference: str,
    *,
    domain: str = "annotation",
    group: str = "",
    title_zh: str = "",
    cli_path: tuple[str, ...] | None = None,
    max_bytes: int = 100_000_000,
) -> OperationSpec:
    return OperationSpec(
        command_id=command_id,
        cli_path=cli_path or tuple(command_id.split(".")),
        scope=scope,
        input_schema=input_schema,
        output_schema=output_schema,
        http_reference=http_reference,
        domain=domain,
        group=group,
        title_zh=title_zh,
        risk="read",
        transport="download",
        binary_spec={"max_bytes": max_bytes},
    )


def upload_spec(
    command_id: str,
    scope: str,
    input_schema: type[BaseModel],
    output_schema: type[BaseModel],
    http_reference: str,
    *,
    domain: str = "annotation",
    group: str = "",
    title_zh: str = "",
    cli_path: tuple[str, ...] | None = None,
    file_field: str = "file",
    max_bytes: int = 20_000_000,
) -> OperationSpec:
    return OperationSpec(
        command_id=command_id,
        cli_path=cli_path or tuple(command_id.split(".")),
        scope=scope,
        input_schema=input_schema,
        output_schema=output_schema,
        http_reference=http_reference,
        domain=domain,
        group=group,
        title_zh=title_zh,
        risk="write",
        transport="multipart",
        idempotency_mode="required",
        idempotency_key_schema=IDEMPOTENCY_KEY_SCHEMA,
        binary_spec={"file_field": file_field, "max_bytes": max_bytes},
    )
