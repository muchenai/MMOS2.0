"""Explicit read registry. Domain services retain current object authorization."""

from pydantic import ValidationError

from erp_server.cli import CliError
from modules.annotation import services as annotation
from modules.approval import services as approval
from modules.audit.services import record_security_event
from modules.integration import services as integration


def command_specs():
    return {
        spec.command_id: spec
        for domain in (annotation, approval, integration)
        for spec in domain.cli_operations()
    }


def command_manifest():
    return {
        "contract_version": "1",
        "commands": [spec.manifest() for spec in command_specs().values()],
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
        raise CliError("COMMAND_NOT_ENABLED", 409, hint=spec.reason or "命令未开放")
    if spec.confirmation_mode == "session":
        raise CliError("CONFIRMATION_REQUIRED", 409)
    if operation_revision is None and spec.risk == "read":
        operation_revision = spec.operation_revision
    if operation_revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    try:
        validated = spec.input_schema.model_validate(params)
        arguments = validated.model_dump(exclude_unset=True)
    except ValidationError:
        raise CliError("INVALID_PARAMS", 422) from None
    if command_id == "file.upload":
        raise CliError("MULTIPART_REQUIRED", 422)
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
    record_security_event(
        "cli_command",
        command_id,
        actor=request.auth.actor,
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        client_source="cli",
    )
    domain = {"approval": approval, "file": integration}.get(command_id.split(".")[0], annotation)
    output = domain.cli_read(request.auth.actor, command_id, arguments)
    # Existing explicit domain DTOs project permitted fields and preserve nulls/decimals.
    return scope_effective_actions(
        spec.output_schema.model_validate(output).model_dump(mode="json"), request.auth.scopes
    )


def download(request, file_id):
    if "file:read" not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    record_security_event(
        "cli_command",
        "file.download",
        actor=request.auth.actor,
        request_id=request.request_id,
        command_id="file.download",
        grant_id=request.auth.pk,
        client_source="cli",
    )
    return integration.cli_download(request.auth.actor, file_id)


def lookup_execution(request, command_id, idempotency_key):
    from .executions import lookup

    spec = command_specs().get(command_id)
    if not spec or spec.risk != "write":
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    if spec.idempotency_mode == "upload_receipt":
        return integration.cli_upload_result(request.auth.actor, idempotency_key)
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
    from modules.audit.services import cli_audit_context

    with cli_audit_context(
        request_id=request.request_id,
        command_id="file.upload",
        grant_id=request.auth.pk,
        execution_id=None,
    ):
        return integration.cli_upload_file(
            request.auth.actor, grant_id=request.auth.pk, request_id=request.request_id, **data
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
