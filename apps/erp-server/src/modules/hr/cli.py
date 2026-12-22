"""Phase 4 CLI dispatcher for the HR domain (130 real business commands)."""

from __future__ import annotations

from erp_server.command_contracts import OperationSpec

from . import (
    cli_certificates,
    cli_contract_batches,
    cli_contract_scenarios,
    cli_contract_templates,
    cli_onboarding_contracts,
    cli_people,
    cli_recruiting_training,
)

_SUBMODULES = (
    cli_recruiting_training,
    cli_onboarding_contracts,
    cli_people,
    cli_contract_templates,
    cli_contract_batches,
    cli_contract_scenarios,
    cli_certificates,
)
ALL_SPECS: tuple[OperationSpec, ...] = (
    cli_recruiting_training.SPECS
    + cli_onboarding_contracts.SPECS
    + cli_people.SPECS
    + cli_contract_templates.SPECS
    + cli_contract_batches.SPECS
    + cli_contract_scenarios.SPECS
    + cli_certificates.SPECS
)


def _owner(command_id: str):
    for mod in _SUBMODULES:
        if command_id in mod.COMMAND_IDS:
            return mod
    raise ValueError(f"Unknown hr CLI command: {command_id}")


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


def cli_read(actor, command_id: str, params: dict):
    return _owner(command_id).handle_read(actor, command_id, params)


def cli_download_command(actor, command_id: str, params: dict):
    return _owner(command_id).handle_download(actor, command_id, params)


def cli_upload_command_with_reference(
    actor,
    command_id: str,
    params: dict,
    *,
    idempotency_key: str,
    operation_revision: str,
    upload,
    grant_id,
    request_id,
):
    if command_id in cli_onboarding_contracts.COMMAND_IDS:
        return cli_onboarding_contracts.handle_upload_with_reference(
            actor, command_id, params, upload=upload
        )
    if command_id in cli_contract_templates.COMMAND_IDS:
        return cli_contract_templates.handle_upload_with_reference(
            actor, command_id, params, upload=upload
        )
    if command_id in cli_certificates.COMMAND_IDS:
        return cli_certificates.handle_upload_with_reference(
            actor, command_id, params, upload=upload
        )
    raise ValueError(f"Unknown hr upload command: {command_id}")


def cli_upload_result_from_reference(actor, command_id: str, reference: dict):
    if command_id in cli_onboarding_contracts.COMMAND_IDS:
        return cli_onboarding_contracts.handle_upload_result(actor, command_id, reference)
    if command_id in cli_contract_templates.COMMAND_IDS:
        return cli_contract_templates.handle_upload_result(actor, command_id, reference)
    if command_id in cli_certificates.COMMAND_IDS:
        return cli_certificates.handle_upload_result(actor, command_id, reference)
    raise ValueError(f"Unknown hr upload result command: {command_id}")


def cli_upload_command(
    actor,
    command_id: str,
    params: dict,
    *,
    idempotency_key: str,
    operation_revision: str,
    upload,
    grant_id,
    request_id,
):
    _, out = cli_upload_command_with_reference(
        actor,
        command_id,
        params,
        idempotency_key=idempotency_key,
        operation_revision=operation_revision,
        upload=upload,
        grant_id=grant_id,
        request_id=request_id,
    )
    return out


def cli_upload_command_result(actor, command_id: str, idempotency_key: str):
    if command_id in {
        "hr.onboarding-material.attachment-corrections.create",
        "hr.historical-contract.create",
        "hr.historical-contract.update",
        "hr.contract-templates.create",
        "hr.contract-templates.versions.upload",
        *cli_certificates.UPLOAD_COMMAND_IDS,
    }:
        return {"status": "NOT_OBSERVED"}
    raise ValueError(f"Unknown hr upload lookup: {command_id}")


def cli_write(actor, command_id: str, params: dict):
    return _owner(command_id).handle_write(actor, command_id, params)


def cli_write_result(actor, command_id: str, reference: dict):
    return _owner(command_id).handle_write_result(actor, command_id, reference)


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    return _owner(command_id).handle_sensitive_preview(actor, command_id, params, lock=lock)


def cli_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    return _owner(command_id).handle_sensitive_authorize_plan(
        actor, command_id, params, bindings, impact
    )


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    return _owner(command_id).handle_sensitive_execute(
        actor, command_id, params, key=key, prepared=prepared
    )


def cli_sensitive_result(actor, command_id: str, reference: dict):
    return _owner(command_id).handle_sensitive_result(actor, command_id, reference)
