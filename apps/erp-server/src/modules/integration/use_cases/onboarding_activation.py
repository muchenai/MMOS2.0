"""Read activation for a company account already attached to an onboarding case."""

from django.conf import settings

from ..feishu.apps import business_app
from ..feishu.contact_client import FeishuContactClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuSyncConfig


def onboarding_directory_app(tenant_key):
    app = business_app("hr")
    app.require_credentials()
    if tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS:
        raise FeishuError("onboarding_tenant_not_allowed")
    tenants = list(
        FeishuSyncConfig.objects.filter(
            app_id=app.app_id,
            tenant__status="ACTIVE",
            read_enabled=True,
            company__status="ACTIVE",
            company__organization_type="COMPANY",
            company__parent__isnull=True,
            company__company__isnull=True,
        ).values_list("tenant__tenant_key", flat=True)[:2]
    )
    if tenants != [tenant_key]:
        raise FeishuError("onboarding_directory_not_configured")
    return app


def read_onboarding_account_activation(*, app_id, tenant_key, open_id, employee_no):
    try:
        app = onboarding_directory_app(tenant_key)
        if app.app_id != app_id:
            return "review"
        result = FeishuContactClient(app=app).fetch_employment_states([open_id]).get(open_id)
    except FeishuError:
        return "review"
    if result is None or result["employee_no"] != employee_no:
        return "review"
    status = result["status"]
    if any(status[key] for key in ("is_resigned", "is_exited", "is_frozen")):
        return "review"
    return "activated" if status["is_activated"] and not status["is_unjoin"] else "waiting"
