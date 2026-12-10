"""Atomic same-database execution with durable result references."""

import hashlib
import json
import re

from django.db import IntegrityError, OperationalError, connection, transaction

from erp_server.cli import CliError
from modules.audit.services import cli_audit_context

from .models import CommandExecution
from .registry import domain_adapter_for_spec


def validate_key(key):
    if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", key):
        raise CliError("INVALID_IDEMPOTENCY_KEY", 422)
    return key


def current_result(actor, spec, execution):
    if spec.confirmation_mode == "session":
        adapter = domain_adapter_for_spec(spec, required_method="cli_sensitive_result")
        result = adapter.cli_sensitive_result(actor, spec.command_id, execution.result_reference)
    elif spec.transport == "multipart":
        adapter = domain_adapter_for_spec(spec, required_method="cli_upload_result_from_reference")
        result = adapter.cli_upload_result_from_reference(
            actor, spec.command_id, execution.result_reference
        )
    else:
        adapter = domain_adapter_for_spec(spec, required_method="cli_write_result")
        result = adapter.cli_write_result(actor, spec.command_id, execution.result_reference)
    return spec.output_schema.model_validate(result).model_dump(mode="json")


def check_domain_idempotency_match(spec, arguments, key):
    idem_param = spec.domain_idempotency_parameter
    if (
        idem_param
        and spec.domain_idempotency_mapping == "identity"
        and idem_param in arguments
        and str(arguments[idem_param]) != key
    ):
        raise CliError("IDEMPOTENCY_KEY_MISMATCH", 422)
    if "idempotency_key" in arguments and str(arguments["idempotency_key"]) != key:
        raise CliError("IDEMPOTENCY_KEY_MISMATCH", 422)


def execute(request, spec, arguments, canonical_params, key):
    key = validate_key(key)
    check_domain_idempotency_match(spec, arguments, key)
    adapter = domain_adapter_for_spec(spec, required_method="cli_write")
    digest = hashlib.sha256(
        json.dumps(
            {
                "command": spec.command_id,
                "revision": spec.operation_revision,
                "params": canonical_params,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    identity = {"actor": request.auth.actor, "command_id": spec.command_id, "idempotency_key": key}
    try:
        with transaction.atomic():
            # Bound synchronous contention without changing database-wide policy.
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '5s'")
            try:
                with transaction.atomic():
                    execution = CommandExecution.objects.create(
                        **identity,
                        grant_id=request.auth.pk,
                        operation_revision=spec.operation_revision,
                        digest=digest,
                    )
                created = True
            except IntegrityError as error:
                if (
                    getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
                    != "command_execution_key_uq"
                ):
                    raise
                execution = CommandExecution.objects.select_for_update().get(**identity)
                created = False
            if execution.digest != digest:
                raise CliError("IDEMPOTENCY_CONFLICT", 409)
            if created:
                with cli_audit_context(
                    request_id=request.request_id,
                    command_id=spec.command_id,
                    execution_id=execution.pk,
                    grant_id=request.auth.pk,
                ):
                    execution.result_reference, result = adapter.cli_write(
                        request.auth.actor,
                        spec.command_id,
                        arguments,
                    )
                    execution.save(update_fields=["result_reference"])
                    return spec.output_schema.model_validate(result).model_dump(mode="json")
            return current_result(request.auth.actor, spec, execution)
    except OperationalError as error:
        if getattr(error.__cause__, "sqlstate", None) in {"55P03", "57014", "40P01"}:
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503) from None
        raise


def _upload_fingerprint(upload):
    if upload is None:
        return {"present": False, "size": 0, "sha256": ""}
    hasher = hashlib.sha256()
    size = 0
    if hasattr(upload, "seek"):
        upload.seek(0)
    chunks = upload.chunks() if hasattr(upload, "chunks") else [upload.read()]
    for chunk in chunks:
        if isinstance(chunk, str):
            chunk = chunk.encode()
        size += len(chunk)
        hasher.update(chunk)
    if hasattr(upload, "seek"):
        upload.seek(0)
    return {
        "present": True,
        "name": getattr(upload, "name", "") or "",
        "size": size,
        "sha256": hasher.hexdigest(),
    }


def execute_upload(request, spec, arguments, canonical_params, key, upload):
    key = validate_key(key)
    check_domain_idempotency_match(spec, arguments, key)
    adapter = domain_adapter_for_spec(spec, required_method="cli_upload_command_with_reference")
    digest = hashlib.sha256(
        json.dumps(
            {
                "command": spec.command_id,
                "revision": spec.operation_revision,
                "params": canonical_params,
                "upload": _upload_fingerprint(upload),
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
    ).hexdigest()
    identity = {"actor": request.auth.actor, "command_id": spec.command_id, "idempotency_key": key}
    try:
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SET LOCAL lock_timeout = '5s'")
            try:
                with transaction.atomic():
                    execution = CommandExecution.objects.create(
                        **identity,
                        grant_id=request.auth.pk,
                        operation_revision=spec.operation_revision,
                        digest=digest,
                    )
                created = True
            except IntegrityError as error:
                if (
                    getattr(getattr(error.__cause__, "diag", None), "constraint_name", None)
                    != "command_execution_key_uq"
                ):
                    raise
                execution = CommandExecution.objects.select_for_update().get(**identity)
                created = False
            if execution.digest != digest:
                raise CliError("IDEMPOTENCY_CONFLICT", 409)
            if created:
                with cli_audit_context(
                    request_id=request.request_id,
                    command_id=spec.command_id,
                    execution_id=execution.pk,
                    grant_id=request.auth.pk,
                ):
                    execution.result_reference, result = adapter.cli_upload_command_with_reference(
                        request.auth.actor,
                        spec.command_id,
                        arguments,
                        idempotency_key=key,
                        operation_revision=spec.operation_revision,
                        upload=upload,
                        grant_id=request.auth.pk,
                        request_id=request.request_id,
                    )
                    execution.save(update_fields=["result_reference"])
                    return spec.output_schema.model_validate(result).model_dump(mode="json")
            return current_result(request.auth.actor, spec, execution)
    except OperationalError as error:
        if getattr(error.__cause__, "sqlstate", None) in {"55P03", "57014", "40P01"}:
            raise CliError("EXECUTION_OUTCOME_UNKNOWN", 503) from None
        raise


def lookup(request, spec, key):
    validate_key(key)
    execution = CommandExecution.objects.filter(
        actor=request.auth.actor,
        command_id=spec.command_id,
        idempotency_key=key,
    ).first()
    if execution is None:
        return {"status": "NOT_OBSERVED"}
    return {
        "status": "SUCCEEDED",
        "execution_id": str(execution.pk),
        "result": current_result(request.auth.actor, spec, execution),
    }
