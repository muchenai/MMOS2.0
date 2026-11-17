"""Employee delegated credentials. Secrets are only returned on issuance."""

import hashlib
import secrets
from datetime import timedelta
from ipaddress import ip_address, ip_network
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from erp_server.cli import CliError
from modules.audit.services import record_security_event

from ..models import CliCredential, CliDeviceRequest, CliGrant

SCOPES = frozenset(
    {
        "project:read",
        "project:write",
        "requirement:submit",
        "requirement:unpublish",
        "application:direct-initiate",
        "project:reassign",
        "project:void",
        "trial:result",
        "acceptance:confirm",
        "acceptance:customer-return",
        "acceptance:void",
        "settlement:billing-request:complete-zero",
        "settlement:invoice:create",
        "settlement:group-invoice:create",
        "settlement:invoice:reverse",
        "settlement:invoice:register-receipt",
        "settlement:income:create",
        "settlement:income:allocate",
        "settlement:group:complete-zero",
        "settlement:receipt:create",
        "settlement:receipt:allocate",
        "settlement:receipt:reverse",
        "settlement:allocation:reverse",
        "project:delivery:establish",
        "project:delivery:start",
        "project:delivery:final-review",
        "project:delivery:reopen",
        "project:delivery:settle",
        "project:delivery:close",
        "project:delivery:update-plan",
        "project:delivery:pause",
        "project:delivery:resume",
        "project:delivery:confirm-operating",
        "project:delivery:stage-deliver",
        "project:delivery:final-deliver",
        "application:write",
        "application:submit",
        "quotation:write",
        "quotation:submit",
        "acceptance:write",
        "acceptance:submit",
        "quotation:read",
        "requirement:read",
        "requirement:write",
        "application:read",
        "trial:read",
        "acceptance:read",
        "settlement:read",
        "approval:read",
        "approval:application:approve",
        "approval:application:return",
        "approval:quotation:approve",
        "approval:quotation:return",
        "approval:acceptance:approve",
        "approval:acceptance:return",
        "file:read",
        "file:write",
    }
)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def instance_id():
    value = settings.MMOS_CLI_INSTANCE_ID
    if not value:
        raise CliError("CLI_UNAVAILABLE", 503)
    return value


def reject_mixed(request, *, anonymous=False):
    session_present = settings.SESSION_COOKIE_NAME in request.COOKIES
    bearer_present = bool(request.headers.get("Authorization"))
    if session_present and (bearer_present or anonymous):
        raise CliError("MIXED_AUTH", 400)
    if anonymous and bearer_present:
        raise CliError("MIXED_AUTH", 400)


def rate_limit(key, maximum, seconds):
    cache_key = "cli-rate:" + digest(key)
    cache.add(cache_key, 0, seconds)
    if cache.incr(cache_key) > maximum:
        raise CliError("RATE_LIMITED", 429)


def client_address(request):
    try:
        peer = ip_address(request.META.get("REMOTE_ADDR", ""))
    except ValueError:
        return "unknown"
    try:
        trusted_proxies = [ip_network(value) for value in settings.MMOS_CLI_TRUSTED_PROXY_CIDRS]
    except ValueError:
        raise CliError("CLI_UNAVAILABLE", 503) from None
    if any(peer in network for network in trusted_proxies):
        try:
            return str(ip_address(request.META.get("HTTP_X_REAL_IP", "")))
        except ValueError:
            pass
    return str(peer)


def checked_scopes(scopes):
    if not scopes or not set(scopes) <= SCOPES:
        raise CliError("INVALID_SCOPE", 422)
    return sorted(set(scopes))


def device_info(device):
    return {
        "id": str(device.pk),
        "instance_id": device.instance_id,
        "device_name": device.device_name,
        "verification_code": device.verification_code,
        "scopes": device.scopes,
        "status": "EXPIRED" if device.expires_at <= timezone.now() else device.status,
        "expires_at": device.expires_at.isoformat(),
        "object_scope": "all_visible_objects",
    }


def create_device(request, *, device_name, scopes):
    reject_mixed(request, anonymous=True)
    deployment = instance_id()
    scopes = checked_scopes(scopes)
    rate_limit("create:" + client_address(request), 10, 300)
    secret = secrets.token_urlsafe(32)
    device = CliDeviceRequest.objects.create(
        instance_id=deployment,
        device_name=device_name,
        scopes=scopes,
        secret_hash=digest(secret),
        verification_code=secrets.token_hex(3).upper(),
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    record_security_event("cli_pairing_created", request_id=request.request_id, client_source="cli")
    return {
        **device_info(device),
        "instance_id": deployment,
        "device_secret": secret,
        "interval": 2,
        "verification_uri": f"/cli/authorize?request_id={device.pk}",
    }


def device_query(device_id):
    try:
        UUID(str(device_id))
    except ValueError:
        raise CliError("UNKNOWN_REQUEST", 404) from None
    return CliDeviceRequest.objects.filter(pk=device_id)


def consent_info(device_id):
    device = device_query(device_id).first()
    if not device:
        raise CliError("UNKNOWN_REQUEST", 404)
    return device_info(device)


@transaction.atomic
def consent(request, device_id, *, approved, scopes):
    device = device_query(device_id).select_for_update().first()
    if not device:
        raise CliError("UNKNOWN_REQUEST", 404)
    if device.expires_at <= timezone.now():
        raise CliError("EXPIRED_REQUEST", 410)
    if device.instance_id != instance_id():
        raise CliError("INSTANCE_MISMATCH")
    if device.status != "PENDING":
        raise CliError("REQUEST_ALREADY_DECIDED", 409)
    if approved:
        scopes = checked_scopes(scopes)
        if not set(scopes) <= set(device.scopes):
            raise CliError("INVALID_SCOPE", 422)
        device.grant = CliGrant.objects.create(
            instance_id=instance_id(),
            actor=request.auth,
            identity_id=request.session["iam_identity_id"],
            auth_version=request.auth.auth_version,
            device_name=device.device_name,
            scopes=scopes,
            expires_at=timezone.now() + timedelta(hours=8),
        )
    device.status = "APPROVED" if approved else "DENIED"
    device.save(update_fields=["status", "grant"])
    record_security_event(
        "cli_consent",
        "approved" if approved else "denied",
        actor=request.auth,
        request_id=request.request_id,
        grant_id=device.grant_id,
        client_source="cli",
    )
    return device_info(device)


def valid_grant(grant):
    from ..services import validate_interactive_identity

    if (
        grant.instance_id != instance_id()
        or grant.revoked_at
        or grant.expires_at <= timezone.now()
        or not validate_interactive_identity(grant.actor, grant.identity_id, grant.auth_version)
    ):
        raise CliError("AUTHENTICATION_REQUIRED")
    return grant


@sensitive_variables()
def issue(grant):
    result = {
        "grant_id": str(grant.pk),
        "grant_expires_at": grant.expires_at.isoformat(),
        "instance_id": instance_id(),
    }
    for kind, expiry in [
        ("access", min(grant.expires_at, timezone.now() + timedelta(minutes=15))),
        ("refresh", grant.expires_at),
    ]:
        token = secrets.token_urlsafe(48)
        CliCredential.objects.create(
            grant=grant, token_hash=digest(token), kind=kind, expires_at=expiry
        )
        result[kind + "_token"] = token
        result[kind + "_expires_at"] = expiry.isoformat()
    return result


@sensitive_variables()
@transaction.atomic
def exchange(request, device_id, secret, *, cancel=False):
    reject_mixed(request, anonymous=True)
    device = device_query(device_id).select_for_update().first()
    if not device or not secrets.compare_digest(device.secret_hash, digest(secret)):
        raise CliError("INVALID_DEVICE_SECRET")
    rate_limit("exchange:" + str(device.pk), 150, 60)
    if device.expires_at <= timezone.now():
        raise CliError("EXPIRED_REQUEST", 410)
    if device.instance_id != instance_id():
        raise CliError("INSTANCE_MISMATCH")
    if cancel:
        if device.grant_id:
            CliGrant.objects.filter(pk=device.grant_id).update(revoked_at=timezone.now())
        device.status = "DENIED"
        device.save(update_fields=["status"])
        record_security_event(
            "cli_cancelled",
            request_id=request.request_id,
            grant_id=device.grant_id,
            client_source="cli",
        )
        return {"cancelled": True}
    if device.status == "CLAIMED":
        raise CliError("ALREADY_CLAIMED", 409)
    if device.status == "DENIED":
        raise CliError("ACCESS_DENIED", 403)
    if device.last_polled_at and (timezone.now() - device.last_polled_at).total_seconds() < 2:
        raise CliError("SLOW_DOWN", 429)
    device.last_polled_at = timezone.now()
    device.save(update_fields=["last_polled_at"])
    if device.status == "PENDING":
        # Return error outside the transaction so the polling timestamp is durable.
        return CliError("AUTHORIZATION_PENDING", 409)
    grant = valid_grant(
        CliGrant.objects.select_for_update().select_related("actor").get(pk=device.grant_id)
    )
    device.status = "CLAIMED"
    device.save(update_fields=["status"])
    record_security_event(
        "cli_tokens_issued",
        actor=grant.actor,
        request_id=request.request_id,
        grant_id=grant.pk,
        client_source="cli",
    )
    return issue(grant)


def credential(token, kind):
    if not token or len(token) > 256:
        raise CliError("AUTHENTICATION_REQUIRED")
    row = (
        CliCredential.objects.select_related("grant__actor")
        .filter(token_hash=digest(token), kind=kind)
        .first()
    )
    if not row:
        raise CliError("AUTHENTICATION_REQUIRED")
    return row


def authenticate_access(request, token):
    reject_mixed(request)
    instance_id()
    row = credential(token, "access")
    if row.expires_at <= timezone.now():
        raise CliError("ACCESS_EXPIRED")
    grant = valid_grant(row.grant)
    request.user = grant.actor
    return grant


@sensitive_variables()
def refresh(request, token, *, logout=False):
    reject_mixed(request, anonymous=True)
    row = credential(token, "refresh")
    rate_limit("refresh:" + str(row.grant_id), 60, 60)
    with transaction.atomic():
        grant = CliGrant.objects.select_for_update().select_related("actor").get(pk=row.grant_id)
        row.refresh_from_db()
        if row.consumed_at:
            grant.revoked_at = timezone.now()
            grant.save(update_fields=["revoked_at"])
            record_security_event(
                "cli_refresh_reused",
                actor=grant.actor,
                request_id=request.request_id,
                grant_id=grant.pk,
                client_source="cli",
            )
            result = CliError("REFRESH_REUSED")
        else:
            valid_grant(grant)
            if row.expires_at <= timezone.now():
                raise CliError("REFRESH_EXPIRED")
            if logout:
                grant.revoked_at = timezone.now()
                grant.save(update_fields=["revoked_at"])
                record_security_event(
                    "cli_revoked",
                    actor=grant.actor,
                    request_id=request.request_id,
                    grant_id=grant.pk,
                    client_source="cli",
                )
                result = {"revoked": True}
            else:
                row.consumed_at = timezone.now()
                row.save(update_fields=["consumed_at"])
                record_security_event(
                    "cli_refreshed",
                    actor=grant.actor,
                    request_id=request.request_id,
                    grant_id=grant.pk,
                    client_source="cli",
                )
                result = issue(grant)
    if isinstance(result, CliError):
        raise result
    return result


def grant_info(grant):
    return {
        "id": str(grant.pk),
        "device_name": grant.device_name,
        "scopes": grant.scopes,
        "expires_at": grant.expires_at.isoformat(),
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
    }


def cli_session(grant):
    from ..services import user_display_names

    return {
        "instance_id": instance_id(),
        "actor": {
            "id": grant.actor_id,
            "display_name": user_display_names([grant.actor_id])[grant.actor_id],
        },
        "grant": grant_info(grant),
    }


def grants(actor):
    return {
        "items": [
            grant_info(row) for row in CliGrant.objects.filter(actor=actor).order_by("-created_at")
        ]
    }


@transaction.atomic
def revoke(request, *, grant_id=None, grant=None):
    query = CliGrant.objects.filter(actor=grant.actor if grant else request.auth)
    if grant_id:
        query = query.filter(pk=grant_id)
        if not query.exists():
            raise CliError("UNKNOWN_GRANT", 404)
    ids = list(query.values_list("pk", flat=True))
    query.update(revoked_at=timezone.now())
    for revoked_id in ids:
        record_security_event(
            "cli_revoked",
            actor=grant.actor if grant else request.auth,
            request_id=request.request_id,
            grant_id=revoked_id,
            client_source="cli",
        )
    return {"revoked": True}
