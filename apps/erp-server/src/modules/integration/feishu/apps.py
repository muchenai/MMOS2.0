"""Explicit application boundaries; login identity is independent of business bots."""

from dataclasses import dataclass, field

from django.conf import settings

from .oauth_client import FeishuError

DOMAINS = ("project", "finance", "hr")


@dataclass(frozen=True)
class FeishuApp:
    app_id: str
    app_secret: str = field(repr=False)

    def require_credentials(self):
        if not self.app_id or not self.app_secret:
            raise FeishuError("feishu_app_not_configured")
        return self


def login_app():
    return FeishuApp(settings.FEISHU_CLIENT_ID, settings.FEISHU_CLIENT_SECRET)


def business_app(domain):
    if domain not in DOMAINS:
        raise FeishuError("feishu_app_unknown")
    prefix = f"FEISHU_{domain.upper()}_APP"
    return FeishuApp(
        getattr(settings, prefix + "_ID", ""), getattr(settings, prefix + "_SECRET", "")
    )


def approval_app():
    profile = settings.FEISHU_APPROVAL_APP_PROFILE
    if profile == "legacy":
        return login_app()
    if profile == "hr":
        return business_app("hr")
    raise FeishuError("feishu_approval_profile_invalid")


def approval_app_ids():
    # Only the original login app and the active HR app can own approval history.
    return list(dict.fromkeys(app.app_id for app in (login_app(), approval_app()) if app.app_id))


def approval_app_for_id(app_id):
    for app in (approval_app(), login_app()):
        if app_id and app.app_id == app_id:
            return app
    raise FeishuError("feishu_app_unknown")
