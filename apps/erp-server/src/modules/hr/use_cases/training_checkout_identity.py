"""A short-lived personal session for the checkout form, independent of ERP login."""

import base64
import hashlib
import secrets
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.integration import services as integration

ATTEMPT = "hr_training_checkout_oauth"
PRINCIPAL = "hr_training_checkout_identity"


def checkout_redirect_uri():
    return (
        getattr(settings, "FEISHU_TRAINING_CHECKOUT_REDIRECT_URI", "")
        or settings.FEISHU_REDIRECT_URI
    )


def checkout_oauth_configured():
    try:
        uri = urlsplit(checkout_redirect_uri())
        _ = uri.port
    except ValueError:
        return False
    valid = (
        uri.scheme == "https"
        or settings.DEBUG
        and uri.scheme == "http"
        and uri.hostname in {"localhost", "127.0.0.1"}
    )
    return bool(
        settings.HR_ONBOARDING_ENABLED
        and settings.FEISHU_CLIENT_ID
        and settings.FEISHU_CLIENT_SECRET
        and settings.FEISHU_ALLOWED_TENANT_KEYS
        and valid
        and uri.netloc
        and not uri.username
        and not uri.password
        and not uri.query
        and not uri.fragment
        and uri.path
        in {"/api/v1/hr/training-checkout/oauth/callback", "/api/v1/iam/feishu/callback"}
    )


def is_training_checkout_callback(request, state):
    attempt = request.session.get(ATTEMPT)
    return bool(
        isinstance(attempt, dict)
        and state
        and len(state) <= 256
        and secrets.compare_digest(
            attempt.get("state_hash", ""), hashlib.sha256(state.encode()).hexdigest()
        )
    )


def checkout_principal(request, *, required=True):
    principal = request.session.get(PRINCIPAL)
    if (
        not isinstance(principal, dict)
        or principal.get("expires_at", 0) <= timezone.now().timestamp()
        or principal.get("app_id") != settings.FEISHU_CLIENT_ID
        or principal.get("tenant_key") not in settings.FEISHU_ALLOWED_TENANT_KEYS
    ):
        if required:
            raise HttpError(401, "请使用本人飞书账号授权后签退")
        return None
    return principal


@sensitive_variables()
def start_checkout_oauth(request):
    if not checkout_oauth_configured():
        raise HttpError(503, "新人飞书签退授权尚未配置")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    request.session[ATTEMPT] = {
        "state_hash": hashlib.sha256(state.encode()).hexdigest(),
        "verifier": verifier,
        "expires_at": timezone.now().timestamp() + 600,
    }
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    return "https://accounts.feishu.cn/open-apis/authen/v1/authorize?" + urlencode(
        {
            "client_id": settings.FEISHU_CLIENT_ID,
            "response_type": "code",
            "redirect_uri": checkout_redirect_uri(),
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )


@sensitive_variables()
def complete_checkout_oauth(request, *, state, code, error=""):
    attempt = request.session.pop(ATTEMPT, None)
    if (
        not checkout_oauth_configured()
        or not attempt
        or attempt.get("expires_at", 0) <= timezone.now().timestamp()
        or not state
        or not secrets.compare_digest(
            attempt.get("state_hash", ""), hashlib.sha256(state.encode()).hexdigest()
        )
        or error
        or not code
        or len(code) > 4096
    ):
        request.session.pop(PRINCIPAL, None)
        raise HttpError(400, "签退授权已失效，请重新使用飞书授权")
    try:
        principal = integration.fetch_training_checkout_identity(
            code, attempt["verifier"], checkout_redirect_uri()
        )
    except ValueError:
        request.session.pop(PRINCIPAL, None)
        raise HttpError(503, "飞书授权暂时不可用，请重新授权") from None
    request.session.cycle_key()
    request.session[PRINCIPAL] = {**principal, "expires_at": timezone.now().timestamp() + 8 * 3600}
    return "/training-checkout"
