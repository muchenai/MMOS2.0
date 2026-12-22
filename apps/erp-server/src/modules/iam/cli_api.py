from typing import Annotated
from uuid import UUID

from ninja import Router
from pydantic import Field

from erp_server.business import StrictSchema
from erp_server.cli import CLI_ERRORS, CliEnvelope, CliError, envelope

from . import services
from .authentication import cli_bearer, erp_session
from .cli_schemas import (
    Cancelled,
    CliSession,
    DeviceCreated,
    DeviceInfo,
    GrantPage,
    Revoked,
    TokenPair,
)
from .use_cases.cli_credentials import MAX_SCOPE_REQUEST

router = Router(tags=["iam-cli"])


class DeviceInput(StrictSchema):
    device_name: Annotated[str, Field(min_length=1, max_length=100)]
    scopes: Annotated[list[str], Field(min_length=1, max_length=MAX_SCOPE_REQUEST)]


class ConsentInput(StrictSchema):
    approved: bool
    scopes: Annotated[list[str], Field(max_length=MAX_SCOPE_REQUEST)]
    confirm_high_risk: bool = True


class DeviceSecret(StrictSchema):
    device_secret: Annotated[str, Field(min_length=1, max_length=256)]


class RefreshInput(StrictSchema):
    refresh_token: Annotated[str, Field(min_length=1, max_length=256)]


class LogoutInput(StrictSchema):
    refresh_token: Annotated[str | None, Field(max_length=256)] = None


@router.post(
    "/device-requests", auth=None, response={200: CliEnvelope[DeviceCreated], **CLI_ERRORS}
)
def create_device(request, payload: DeviceInput):
    return envelope(request, services.cli_create_device(request, **payload.model_dump()))


@router.get(
    "/device-requests/{device_id}/consent",
    auth=erp_session,
    response={200: CliEnvelope[DeviceInfo], **CLI_ERRORS},
)
def consent_info(request, device_id: UUID):
    return envelope(request, services.cli_consent_info(device_id))


@router.post(
    "/device-requests/{device_id}/consent",
    auth=erp_session,
    response={200: CliEnvelope[DeviceInfo], **CLI_ERRORS},
)
def consent(request, device_id: UUID, payload: ConsentInput):
    return envelope(request, services.cli_consent(request, device_id, **payload.model_dump()))


@router.post(
    "/device-requests/{device_id}/token",
    auth=None,
    response={200: CliEnvelope[TokenPair], **CLI_ERRORS},
)
def token(request, device_id: UUID, payload: DeviceSecret):
    result = services.cli_exchange(request, device_id, payload.device_secret)
    if isinstance(result, CliError):
        raise result
    return envelope(request, result)


@router.post(
    "/device-requests/{device_id}/cancel",
    auth=None,
    response={200: CliEnvelope[Cancelled], **CLI_ERRORS},
)
def cancel(request, device_id: UUID, payload: DeviceSecret):
    return envelope(
        request, services.cli_exchange(request, device_id, payload.device_secret, cancel=True)
    )


@router.post("/tokens/refresh", auth=None, response={200: CliEnvelope[TokenPair], **CLI_ERRORS})
def refresh(request, payload: RefreshInput):
    return envelope(request, services.cli_refresh(request, payload.refresh_token))


@router.get("/session", auth=cli_bearer, response={200: CliEnvelope[CliSession], **CLI_ERRORS})
def session(request):
    return envelope(request, services.cli_session(request.auth))


@router.post("/logout", auth=None, response={200: CliEnvelope[Revoked], **CLI_ERRORS})
def logout(request, payload: LogoutInput):
    if payload.refresh_token:
        if request.headers.get("Authorization"):
            raise CliError("MIXED_AUTH", 400)
        result = services.cli_refresh(request, payload.refresh_token, logout=True)
    else:
        grant = cli_bearer(request)
        result = services.cli_revoke(request, grant_id=grant.pk, grant=grant)
    return envelope(request, result)


@router.get("/grants", auth=erp_session, response={200: CliEnvelope[GrantPage], **CLI_ERRORS})
def grants(request):
    return envelope(request, services.cli_grants(request.auth))


@router.post(
    "/grants/revoke-all", auth=erp_session, response={200: CliEnvelope[Revoked], **CLI_ERRORS}
)
def revoke_all(request):
    return envelope(request, services.cli_revoke(request))


@router.post(
    "/grants/{grant_id}/revoke",
    auth=erp_session,
    response={200: CliEnvelope[Revoked], **CLI_ERRORS},
)
def revoke(request, grant_id: UUID):
    return envelope(request, services.cli_revoke(request, grant_id=grant_id))
