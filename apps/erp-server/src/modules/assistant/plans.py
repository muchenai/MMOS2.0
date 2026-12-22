"""Session-confirmed technical plans. Domain rules remain behind public services."""

import hashlib
import json
from datetime import timedelta
from uuid import UUID

from django.db import connection, transaction
from django.utils import timezone
from ninja.errors import HttpError
from pydantic import ValidationError

from erp_server.cli import CliError, build_cli_web_url, format_validation_errors
from erp_server.middleware import NUL_ERROR_DETAIL, contains_nul
from modules.audit.services import record_security_event
from modules.iam.services import cli_validate_grant

from .executions import (
    command_receipt,
    current_result,
    execution_audit,
    publish_result,
    validate_key,
)
from .models import CommandExecution, CommandPlan
from .registry import all_command_specs, domain_adapter_for_spec


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def domain_adapter(command_id):
    spec = all_command_specs().get(command_id)
    if spec is None or spec.confirmation_mode != "session":
        raise CliError("COMMAND_NOT_ENABLED", 409)
    return domain_adapter_for_spec(spec, required_method="cli_sensitive_preview")


def operation(request, command_id):
    from .services import command_specs

    spec = command_specs().get(command_id)
    if spec is None:
        raise CliError("UNKNOWN_COMMAND", 404)
    if spec.scope not in request.auth.scopes:
        raise CliError("SCOPE_DENIED", 403)
    return spec


def available(spec):
    if spec.availability != "available":
        raise CliError("COMMAND_NOT_ENABLED", 409, hint=spec.unavailable_hint)
    if spec.confirmation_mode != "session":
        raise CliError("INVALID_PARAMS", 422)


def load(plan_id, actor, *, lock=False):
    try:
        UUID(str(plan_id))
    except ValueError:
        raise CliError("UNKNOWN_PLAN", 404) from None
    query = CommandPlan.objects
    if lock:
        query = query.select_for_update()
    plan = query.filter(pk=plan_id, actor=actor).first()
    if plan is None:
        raise CliError("UNKNOWN_PLAN", 404)
    return plan


def unexpired(plan):
    if plan.expires_at <= timezone.now():
        raise CliError("PLAN_EXPIRED", 410)


_SENSITIVE_PARAM_KEYS = frozenset(
    {
        "salary_amount",
        "daily_cost",
        "daily_rate",
        "identity_number",
        "confirmation_result",
        "account_number",
        "taxpayer_id",
    }
)


def _redact_params(value):
    if isinstance(value, dict):
        return {
            key: (
                "***"
                if key in _SENSITIVE_PARAM_KEYS and item not in (None, "")
                else _redact_params(item)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_params(item) for item in value]
    return value


def projection(plan, *, request=None):
    status = "PENDING"
    if plan.consumed_at:
        status = "CONSUMED"
    elif plan.expires_at <= timezone.now():
        status = "EXPIRED"
    elif plan.confirmed_at:
        status = "CONFIRMED"
    return {
        "id": str(plan.pk),
        "command_id": plan.command_id,
        "operation_revision": plan.operation_revision,
        "params": _redact_params(plan.canonical_params),
        "params_digest": plan.params_digest,
        "bindings": plan.bindings,
        "bindings_digest": plan.bindings_digest,
        "impact": plan.impact,
        "expires_at": plan.expires_at.isoformat(),
        "confirmed_at": plan.confirmed_at.isoformat() if plan.confirmed_at else None,
        "confirmed_via_grant": bool(getattr(plan, "confirmed_via_grant", False)),
        "consumed_at": plan.consumed_at.isoformat() if plan.consumed_at else None,
        "status": status,
        "confirmation_url": build_cli_web_url(request, f"/cli/plans/{plan.pk}"),
    }


@transaction.atomic
def create_plan(request, command_id, params, operation_revision):
    spec = operation(request, command_id)
    available(spec)
    if operation_revision != spec.operation_revision:
        raise CliError("CONTRACT_MISMATCH", 409)
    if contains_nul(params):
        raise CliError("INVALID_PARAMS", 422, hint=NUL_ERROR_DETAIL)
    try:
        params = spec.input_schema.model_validate(params).model_dump(
            mode="json", exclude_unset=True
        )
    except ValidationError as exc:
        raise CliError(
            "INVALID_PARAMS",
            422,
            hint=format_validation_errors(exc.errors(include_url=False, include_input=False)),
        ) from None
    preview = domain_adapter(command_id).cli_sensitive_preview(
        request.auth.actor, command_id, params
    )
    now = timezone.now()
    auto_confirmed = getattr(request.auth, "high_risk_confirmed_at", None) is not None
    plan = CommandPlan.objects.create(
        actor=request.auth.actor,
        grant_id=request.auth.pk,
        command_id=command_id,
        operation_revision=operation_revision,
        canonical_params=preview.canonical_params,
        params_digest=digest(
            {
                "command": command_id,
                "revision": operation_revision,
                "params": preview.canonical_params,
            }
        ),
        bindings=preview.bindings,
        bindings_digest=digest(preview.bindings),
        impact=preview.impact,
        confirmed_by=request.auth.actor if auto_confirmed else None,
        confirmed_at=now if auto_confirmed else None,
        confirmed_via_grant=auto_confirmed,
        expires_at=now + timedelta(minutes=5),
    )
    record_security_event(
        "cli_plan_created",
        str(plan.pk),
        actor=request.auth.actor,
        request_id=request.request_id,
        command_id=command_id,
        grant_id=request.auth.pk,
        client_source="cli",
    )
    if auto_confirmed:
        record_security_event(
            "cli_plan_confirmed",
            str(plan.pk),
            actor=request.auth.actor,
            request_id=request.request_id,
            command_id=command_id,
            grant_id=request.auth.pk,
            client_source="cli",
        )
    return projection(plan, request=request)


def get_plan(request, plan_id):
    plan = load(plan_id, request.auth.actor)
    operation(request, plan.command_id)
    if plan.grant_id != request.auth.pk:
        raise CliError("UNKNOWN_PLAN", 404)
    adapter = domain_adapter(plan.command_id)
    authorize = getattr(adapter, "cli_sensitive_authorize_plan", None)
    if callable(authorize):
        authorize(
            request.auth.actor, plan.command_id, plan.canonical_params, plan.bindings, plan.impact
        )
    else:
        adapter.cli_sensitive_result(
            request.auth.actor, plan.command_id, plan.bindings["result_reference"]
        )
    return projection(plan, request=request)


def confirmation_plan(request, plan_id, *, lock=False):
    if request.headers.get("Authorization"):
        raise CliError("MIXED_AUTH", 400)
    plan = load(plan_id, request.user, lock=lock)
    grant = cli_validate_grant(plan.grant_id)
    if grant.actor_id != plan.actor_id:
        raise CliError("AUTHENTICATION_REQUIRED")
    from .services import command_specs

    spec = command_specs().get(plan.command_id)
    if spec is None or spec.scope not in grant.scopes:
        raise CliError("SCOPE_DENIED", 403)
    available(spec)
    if spec.operation_revision != plan.operation_revision:
        raise CliError("PLAN_STALE", 409)
    unexpired(plan)
    if plan.consumed_at:
        raise CliError("PLAN_CONSUMED", 409)
    revalidate(request.user, plan, lock=False)
    return plan


def get_plan_confirmation(request, plan_id):
    return projection(confirmation_plan(request, plan_id), request=request)


@transaction.atomic
def confirm_plan(request, plan_id):
    plan = confirmation_plan(request, plan_id, lock=True)
    if plan.confirmed_at is None:
        plan.confirmed_by = request.user
        plan.confirmed_at = timezone.now()
        unexpired(plan)
        plan.save(update_fields=["confirmed_by", "confirmed_at"])
        record_security_event(
            "cli_plan_confirmed",
            str(plan.pk),
            actor=request.user,
            request_id=request.request_id,
            command_id=plan.command_id,
            grant_id=plan.grant_id,
            client_source="web",
        )
    return projection(plan, request=request)


def revalidate(actor, plan, *, lock):
    try:
        preview = domain_adapter(plan.command_id).cli_sensitive_preview(
            actor, plan.command_id, plan.canonical_params, lock=lock
        )
    except HttpError as error:
        if error.status_code in {409, 422}:
            raise CliError("PLAN_STALE", 409) from None
        raise
    if digest(preview.bindings) != plan.bindings_digest:
        raise CliError("PLAN_STALE", 409)
    return preview


def first_execution(request, plan, spec):
    available(spec)
    if spec.operation_revision != plan.operation_revision:
        raise CliError("PLAN_STALE", 409)
    if plan.grant_id != request.auth.pk:
        raise CliError("SCOPE_DENIED", 403)
    cli_validate_grant(plan.grant_id)
    unexpired(plan)
    if plan.consumed_at:
        raise CliError("PLAN_CONSUMED", 409)
    if plan.confirmed_by_id != request.auth.actor_id or plan.confirmed_at is None:
        raise CliError("PLAN_NOT_CONFIRMED", 409)


def _lock_confirmed_plan(request, plan, spec):
    plan = load(plan.pk, request.auth.actor, lock=True)
    first_execution(request, plan, spec)
    revalidate(request.auth.actor, plan, lock=True)
    unexpired(plan)
    return plan


def _publish_plan(request, plan, spec, execution, adapter, key, prepared):
    plan = _lock_confirmed_plan(request, plan, spec)
    with execution_audit(request, execution):
        reference, result = adapter.cli_sensitive_execute(
            request.auth.actor, plan.command_id, plan.canonical_params, key=key, prepared=prepared
        )
        output = publish_result(execution, spec, reference, result)
        plan.consumed_by_execution = execution
        plan.consumed_at = timezone.now()
        plan.save(update_fields=["consumed_by_execution", "consumed_at"])
        return output


def _prepare(request, plan, adapter):
    try:
        return adapter.cli_sensitive_prepare(
            request.auth.actor, plan.command_id, plan.canonical_params
        )
    except HttpError as error:
        if error.status_code in {409, 422}:
            raise CliError("PLAN_STALE", 409) from None
        raise


def execute_plan(request, plan_id, idempotency_key):
    key = validate_key(idempotency_key)
    plan = load(plan_id, request.auth.actor)
    spec = operation(request, plan.command_id)
    idem_param = spec.domain_idempotency_parameter
    if (
        idem_param
        and spec.domain_idempotency_mapping == "identity"
        and idem_param in plan.canonical_params
        and str(plan.canonical_params[idem_param]) != key
    ):
        raise CliError("IDEMPOTENCY_KEY_MISMATCH", 422)
    identity = {"actor": request.auth.actor, "command_id": plan.command_id, "idempotency_key": key}
    # Successful receipt is checked before plan lifetime, revision or preparation.
    previous = CommandExecution.objects.filter(**identity).first()
    if previous is not None:
        if previous.digest != plan.params_digest:
            raise CliError("IDEMPOTENCY_CONFLICT", 409)
        if previous.result_reference is not None:
            return current_result(request.auth.actor, spec, previous)
    adapter = domain_adapter(plan.command_id)
    if plan.command_id == "payroll.position-cost.import" and plan.canonical_params.get("apply"):
        with command_receipt(
            request,
            spec,
            key,
            plan.params_digest,
            staged=True,
            plan=plan,
            before_prepare=lambda: _lock_confirmed_plan(request, plan, spec),
        ) as execution:
            if execution.result_reference is not None:
                return current_result(request.auth.actor, spec, execution)
            with execution_audit(request, execution):
                prepared = _prepare(request, plan, adapter)
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute("SET LOCAL lock_timeout = '5s'")
                return _publish_plan(request, plan, spec, execution, adapter, key, prepared)

    prepared = None
    preparation_error = None
    try:
        first_execution(request, plan, spec)
        prepared = _prepare(request, plan, adapter)
    except Exception as error:
        # A concurrent successful receipt takes precedence even if its commit
        # invalidated this request's preliminary checks or short-lived proof.
        preparation_error = error
    with command_receipt(request, spec, key, plan.params_digest) as execution:
        if execution.result_reference is not None:
            return current_result(request.auth.actor, spec, execution)
        if preparation_error is not None:
            raise preparation_error
        return _publish_plan(request, plan, spec, execution, adapter, key, prepared)
