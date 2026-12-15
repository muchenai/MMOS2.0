"""Explicit multi-domain command registry and controlled dispatch.

Domain services retain live object authorization and business invariants.
"""

import json

from pydantic import ValidationError

from erp_server.cli import CliError, bound_stream_response, format_validation_errors
from erp_server.middleware import NUL_ERROR_DETAIL, contains_nul
from modules.audit.services import cli_audit_context, record_security_event
from modules.integration import services as integration

from .registry import (
    GLOBAL_EXCLUDED_ENDPOINTS,
    all_command_specs,
    describe_scopes,
    domain_adapter_for_spec,
    domains_summary,
    find_uncovered_business_endpoints,
    registered_scopes,
    scope_catalog,
    scope_presets,
    validate_registry_integrity,
)

__all__ = [
    "GLOBAL_EXCLUDED_ENDPOINTS",
    "command_specs",
    "command_manifest",
    "command_schema",
    "describe_scopes",
    "domains_summary",
    "find_uncovered_business_endpoints",
    "registered_scopes",
    "scope_catalog",
    "scope_presets",
    "validate_registry_integrity",
    "invoke",
    "download",
    "download_command",
    "upload_file",
    "upload_command",
    "lookup_execution",
    "lookup_upload",
    "scope_effective_actions",
    "create_plan",
    "get_plan",
    "get_plan_confirmation",
    "confirm_plan",
    "execute_plan",
    "plan_command",
]


def command_specs():
    return all_command_specs()


def command_manifest(*, domain: str | None = None):
    specs = list(command_specs().values())
    if domain:
        specs = [spec for spec in specs if spec.domain == domain or spec.resolved_group == domain]
    return {
        "contract_version": "1",
        "domains": domains_summary(),
        "scopes": scope_catalog(),
        "scope_presets": scope_presets(),
        "commands": [spec.manifest() for spec in specs],
    }


def command_schema(command_id):
    spec = command_specs().get(command_id)
    if not spec:
        raise CliError("UNKNOWN_COMMAND", 404)
    return spec.manifest()


def invoke(request, command_id, params, operation_revision, idempotency_key=None):
    spec = command_specs().get(command_id)
    if not spec:
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if spec.availability != "available":
        raise CliError("COMMAND_NOT_ENABLED", 409, hint=spec.unavailable_hint)
    if spec.confirmation_mode == "session":
        raise CliError("CONFIRMATION_REQUIRED", 409)
    if operation_revision is None and spec.risk == "read":
        operation_revision = spec.operation_revision
    if operation_revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    if contains_nul(params):
        raise CliError("INVALID_PARAMS", 422, hint=NUL_ERROR_DETAIL)
    try:
        validated = spec.input_schema.model_validate(params)
        arguments = validated.model_dump(exclude_unset=True)
    except ValidationError as exc:
        raise CliError(
            "INVALID_PARAMS",
            422,
            hint=format_validation_errors(exc.errors(include_url=False, include_input=False)),
        ) from None
    if spec.transport == "multipart":
        raise CliError("MULTIPART_REQUIRED", 422)
    if spec.transport in {"download", "export"}:
        raise CliError("STREAM_REQUIRED", 422)
    if spec.risk == "write":
        from .executions import execute

        result = execute(
            request,
            spec,
            arguments,
            validated.model_dump(mode="json", exclude_unset=True),
            idempotency_key,
        )
        return scope_effective_actions(result, request.auth.scopes)
    arguments = validated.model_dump()
    adapter = domain_adapter_for_spec(spec, required_method="cli_read")
    with cli_audit_context(
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        execution_id=None,
    ):
        output = adapter.cli_read(request.auth.actor, command_id, arguments)
    record_security_event(
        "cli_command",
        command_id,
        actor=request.auth.actor,
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        client_source="cli",
    )
    # Existing explicit domain DTOs project permitted fields and preserve nulls/decimals.
    return scope_effective_actions(
        spec.output_schema.model_validate(output).model_dump(mode="json"), request.auth.scopes
    )


def download(request, file_id):
    return download_command(request, "file.download", {"id": file_id})


def download_command(request, command_id, params, operation_revision=None):
    spec = command_specs().get(command_id)
    if not spec:
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if spec.availability != "available":
        raise CliError("COMMAND_NOT_ENABLED", 409, hint=spec.unavailable_hint)
    if spec.confirmation_mode == "session":
        raise CliError("CONFIRMATION_REQUIRED", 409)
    if spec.transport not in {"download", "export"}:
        raise CliError("INVALID_PARAMS", 422)
    if operation_revision is None:
        operation_revision = spec.operation_revision
    if operation_revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    if contains_nul(params):
        raise CliError("INVALID_PARAMS", 422, hint=NUL_ERROR_DETAIL)
    try:
        validated = spec.input_schema.model_validate(params)
    except ValidationError as exc:
        raise CliError(
            "INVALID_PARAMS",
            422,
            hint=format_validation_errors(exc.errors(include_url=False, include_input=False)),
        ) from None
    arguments = validated.model_dump()
    adapter = domain_adapter_for_spec(spec, required_method="cli_download_command")
    with cli_audit_context(
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        execution_id=None,
    ):
        response = adapter.cli_download_command(request.auth.actor, command_id, arguments)
    try:
        record_security_event(
            "cli_command",
            command_id,
            actor=request.auth.actor,
            request_id=request.request_id,
            command_id=command_id,
            grant_id=request.auth.pk,
            client_source="cli",
        )
    except Exception:
        response.close()
        raise
    max_bytes = int((spec.binary_spec or {}).get("max_bytes", 100_000_000))
    return bound_stream_response(response, max_bytes=max_bytes)


def lookup_execution(request, command_id, idempotency_key):
    from .executions import lookup, validate_key

    spec = command_specs().get(command_id)
    if not spec or spec.risk != "write":
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if spec.idempotency_mode == "upload_receipt":
        adapter = domain_adapter_for_spec(spec, required_method="cli_upload_result")
        return adapter.cli_upload_result(request.auth.actor, idempotency_key)
    if spec.transport == "multipart":
        adapter = domain_adapter_for_spec(spec)
        if callable(getattr(adapter, "cli_upload_result_from_reference", None)):
            return scope_effective_actions(
                lookup(request, spec, idempotency_key), request.auth.scopes
            )
        key = validate_key(idempotency_key)
        adapter = domain_adapter_for_spec(spec, required_method="cli_upload_command_result")
        output = adapter.cli_upload_command_result(request.auth.actor, command_id, key)
        if output.get("status") == "SUCCEEDED" and "result" in output:
            output = {
                **output,
                "result": spec.output_schema.model_validate(output["result"]).model_dump(
                    mode="json"
                ),
            }
        return scope_effective_actions(output, request.auth.scopes)
    return scope_effective_actions(lookup(request, spec, idempotency_key), request.auth.scopes)


def scope_effective_actions(output, scopes):
    specs = command_specs()

    def trim(value):
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if key == "effective_actions":
                    result[key] = [
                        command
                        for command in item
                        if command in specs
                        and specs[command].risk == "write"
                        and specs[command].availability == "available"
                        and specs[command].scope in scopes
                    ]
                else:
                    result[key] = trim(item)
            return result
        if isinstance(value, list):
            return [trim(item) for item in value]
        return value

    return trim(output)


def _upload_spec(request, revision=None):
    spec = command_specs().get("file.upload")
    if not spec:
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if revision is not None and revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    return spec


def upload_file(request, **data):
    _upload_spec(request, data["operation_revision"])
    for key in ("purpose", "idempotency_key", "operation_revision"):
        if contains_nul(data.get(key)):
            raise CliError("INVALID_PARAMS", 422, hint=NUL_ERROR_DETAIL)
    with cli_audit_context(
        request_id=request.request_id,
        command_id="file.upload",
        grant_id=request.auth.pk,
        execution_id=None,
    ):
        return integration.cli_upload_file(
            request.auth.actor, grant_id=request.auth.pk, request_id=request.request_id, **data
        )


def upload_command(
    request, command_id, *, params_json, operation_revision, idempotency_key, upload
):
    from .executions import check_domain_idempotency_match, execute_upload, validate_key

    spec = command_specs().get(command_id)
    if not spec:
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if spec.availability != "available":
        raise CliError("COMMAND_NOT_ENABLED", 409, hint=spec.unavailable_hint)
    if spec.transport != "multipart":
        raise CliError("INVALID_PARAMS", 422)
    if spec.confirmation_mode == "session":
        raise CliError("CONFIRMATION_REQUIRED", 409)
    if operation_revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    key = validate_key(idempotency_key)
    binary_spec = spec.binary_spec or {}
    file_optional = bool(binary_spec.get("file_optional", False))
    if upload is None and not file_optional:
        raise CliError("INVALID_PARAMS", 422, hint="缺少上传文件")
    max_bytes = int(binary_spec.get("max_bytes", 20_000_000))
    upload_size = getattr(upload, "size", None) if upload is not None else None
    if upload_size is not None and int(upload_size) > max_bytes:
        raise CliError("FILE_TOO_LARGE", 422)
    try:
        parsed = json.loads(params_json) if params_json else {}
    except ValueError:
        raise CliError("INVALID_PARAMS", 422, hint="params_json 必须为合法 JSON 对象") from None
    if not isinstance(parsed, dict):
        raise CliError("INVALID_PARAMS", 422, hint="params_json 必须为 JSON 对象")
    if contains_nul(parsed):
        raise CliError("INVALID_PARAMS", 422, hint=NUL_ERROR_DETAIL)
    file_field = binary_spec.get("file_field", "file")
    if (
        upload is not None
        and file_field in spec.input_schema.model_fields
        and file_field not in parsed
    ):
        parsed[file_field] = getattr(upload, "name", "") or "upload"
    try:
        validated = spec.input_schema.model_validate(parsed)
    except ValidationError as exc:
        raise CliError(
            "INVALID_PARAMS",
            422,
            hint=format_validation_errors(exc.errors(include_url=False, include_input=False)),
        ) from None
    arguments = validated.model_dump(exclude_unset=True)
    check_domain_idempotency_match(spec, arguments, key)
    adapter = domain_adapter_for_spec(spec)
    if callable(getattr(adapter, "cli_upload_command_with_reference", None)):
        result = execute_upload(
            request,
            spec,
            arguments,
            validated.model_dump(mode="json", exclude_unset=True),
            key,
            upload,
        )
        record_security_event(
            "cli_command",
            command_id,
            actor=request.auth.actor,
            request_id=request.request_id,
            command_id=command_id,
            grant_id=request.auth.pk,
            client_source="cli",
        )
        return scope_effective_actions(result, request.auth.scopes)
    adapter = domain_adapter_for_spec(spec, required_method="cli_upload_command")
    with cli_audit_context(
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        execution_id=None,
    ):
        output = adapter.cli_upload_command(
            request.auth.actor,
            command_id,
            arguments,
            idempotency_key=key,
            operation_revision=operation_revision,
            upload=upload,
            grant_id=request.auth.pk,
            request_id=request.request_id,
        )
    record_security_event(
        "cli_command",
        command_id,
        actor=request.auth.actor,
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        client_source="cli",
    )
    return scope_effective_actions(
        spec.output_schema.model_validate(output).model_dump(mode="json"), request.auth.scopes
    )


def lookup_upload(request, key):
    _upload_spec(request)
    return integration.cli_upload_result(request.auth.actor, key)


from .plans import confirm_plan as confirm_plan  # noqa: E402, F401
from .plans import create_plan as create_plan  # noqa: E402, F401
from .plans import execute_plan as execute_plan  # noqa: E402, F401
from .plans import get_plan as get_plan  # noqa: E402, F401
from .plans import get_plan_confirmation as get_plan_confirmation  # noqa: E402, F401


def plan_command(request, plan_id):
    from .plans import load

    return load(plan_id, request.auth.actor).command_id
