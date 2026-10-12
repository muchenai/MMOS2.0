"""同步操作与领域权限的交集；不接受调用方缓存的授权上下文。"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import F
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from modules.iam import services as iam
from modules.iam.types import OrganizationObjectScope
from modules.organization.models import Organization

from ..models import FeishuSyncConfig


def full_scope(scope):
    return bool(
        scope.has_grant and scope.allow_all and not scope.deny_departments and not scope.deny_people
    )


def sync_context(actor, operation="integration.view_sync"):
    iam.require_sync_operation(actor, operation)
    return iam.business_authorization_summary(actor, granular=True)


def object_scope(context, code):
    return context["object_scopes"].get(code, OrganizationObjectScope())


def current_configs():
    companies = Organization.objects.filter(organization_type="COMPANY")
    if companies.count() != 1:
        return FeishuSyncConfig.objects.none()
    return FeishuSyncConfig.objects.filter(
        app_id=settings.FEISHU_CLIENT_ID,
        tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
        tenant__status="ACTIVE",
        company__in=companies,
        company__status="ACTIVE",
        company__parent__isnull=True,
        company__company__isnull=True,
    )


def locked_config(config_id, expected_version):
    config = get_object_or_404(
        current_configs().select_for_update(of=("self",)).select_related("tenant", "company"),
        pk=config_id,
    )
    if (
        type(expected_version) is not int
        or expected_version < 1
        or config.version != expected_version
    ):
        raise HttpError(409, "同步配置或映射已变化，请重新读取")
    try:
        config.full_clean()
    except ValidationError:
        raise HttpError(409, "同步配置不合法，请人工核实") from None
    return config


def structured_batches():
    from ..models import IntegrationSyncBatch

    return IntegrationSyncBatch.objects.filter(
        schema_version=2,
        config__in=current_configs(),
        app_id=F("config__app_id"),
        tenant_id=F("config__tenant_id"),
        tenant_key=F("config__tenant__tenant_key"),
    )
