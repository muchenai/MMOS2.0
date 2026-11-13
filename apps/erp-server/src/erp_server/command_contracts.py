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

    def manifest(self):
        return {
            "command_id": self.command_id,
            "cli_path": list(self.cli_path),
            "scope": self.scope,
            "risk": self.risk,
            "availability": "available",
            "operation_revision": self.operation_revision,
            "minimum_protocol_version": "1",
            "input_schema": self.input_schema.model_json_schema(),
            "output_schema": self.output_schema.model_json_schema(),
            "http_reference": self.http_reference,
            "idempotency_mode": self.idempotency_mode,
            "confirmation_mode": "none",
            "audit_action": "cli_command",
            "pagination_mode": self.pagination_mode,
        }
