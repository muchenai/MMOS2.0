"""Immutable operation metadata, without domain state."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OperationSpec:
    command_id: str
    cli_path: tuple[str, ...]
    scope: str
    input_schema: Any
    output_schema: Any
    http_reference: str
    operation_revision: str = "1"
    pagination_mode: str = "none"
    risk: str = "read"
    idempotency_mode: str = "none"
    idempotency_key_schema: dict[str, Any] | None = None
    domain_idempotency_parameter: str | None = None
    transport: str = "json"
    availability: str = "available"
    reason_code: str | None = None
    reason: str | None = None
    confirmation_mode: str = "none"
    domain_idempotency_mapping: str = "identity"

    def manifest(self):
        return {
            "command_id": self.command_id,
            **({"transport": self.transport} if self.transport != "json" else {}),
            "cli_path": list(self.cli_path),
            "scope": self.scope,
            "risk": self.risk,
            "availability": self.availability,
            "reason_code": self.reason_code,
            "reason": self.reason,
            "operation_revision": self.operation_revision,
            "minimum_protocol_version": "1",
            "input_schema": self.input_schema.model_json_schema(),
            "output_schema": self.output_schema.model_json_schema(),
            "http_reference": self.http_reference,
            "idempotency_mode": self.idempotency_mode,
            "idempotency_key_schema": self.idempotency_key_schema,
            "domain_idempotency_key": {
                "parameter": self.domain_idempotency_parameter,
                "mapping": self.domain_idempotency_mapping,
                "must_match": True,
            }
            if self.domain_idempotency_parameter
            else None,
            "confirmation_mode": self.confirmation_mode,
            "audit_action": "cli_command",
            "pagination_mode": self.pagination_mode,
        }


@dataclass(frozen=True)
class SensitivePreview:
    canonical_params: dict
    bindings: dict
    impact: dict
