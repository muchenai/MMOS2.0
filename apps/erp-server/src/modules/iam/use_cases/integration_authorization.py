"""逐次查库的授权边界；结果不是可缓存凭证，也不是已核验审批证据。"""

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.utils import timezone

from modules.organization.models import Organization

from ..models import FeishuIdentity, IntegrationAuthorityGrant, LoginGrant, User, UserPersonLink
from ..permission_catalog import BUSINESS_CATALOG, SYNC_OPERATIONS
from .business_authorization import business_permissions_enabled, require_business_permission


def interactive_login_forbidden(user_id: int) -> bool:
    # 授权停用/过期不将系统主体变成人员账号；即使标志被误改也不允许登录。
    return (
        User.objects.filter(pk=user_id)
        .filter(Q(is_integration_principal=True) | Q(integration_authorities__isnull=False))
        .exists()
    )


def require_sync_operation(actor, operation: str) -> None:
    """后续同步入口统一使用；pending 动作对管理员同样不放行。"""
    if (
        operation not in SYNC_OPERATIONS
        or BUSINESS_CATALOG[operation].integration_status != "integrated"
        or not business_permissions_enabled()
        or interactive_login_forbidden(getattr(actor, "pk", None))
    ):
        raise PermissionDenied
    require_business_permission(actor, operation)


def require_integration_operation(
    *,
    principal_user_id: int,
    app_id: str,
    tenant_key: str,
    company_id: int,
    operation: str,
    expected_version: int,
) -> User:
    """只核验配置主体；HR 必须另核验可信 Inbox、实际人员公司及版本。"""
    if (
        any(
            type(value) is not int or value < 1
            for value in (principal_user_id, company_id, expected_version)
        )
        or not isinstance(app_id, str)
        or not app_id
        or app_id
        != (
            settings.FEISHU_HR_APP_ID
            if settings.FEISHU_APPROVAL_APP_PROFILE == "hr"
            else settings.FEISHU_CLIENT_ID
        )
        or not isinstance(tenant_key, str)
        or not tenant_key
        or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or operation not in IntegrationAuthorityGrant.Operation.values
        or not business_permissions_enabled()
    ):
        raise PermissionDenied
    grant = (
        IntegrationAuthorityGrant.objects.select_related("principal", "company")
        .filter(
            principal_id=principal_user_id,
            app_id=app_id,
            tenant_key=tenant_key,
            company_id=company_id,
            operation=operation,
            version=expected_version,
            is_active=True,
            valid_until__gt=timezone.now(),
        )
        .first()
    )
    if not grant:
        raise PermissionDenied
    user, company = grant.principal, grant.company
    if (
        not user.is_active
        or not user.is_integration_principal
        or user.is_superuser
        or user.is_staff
        or user.has_usable_password()
        or company.organization_type != "COMPANY"
        or company.status != "ACTIVE"
        or company.parent_id is not None
        or company.company_id is not None
        or Organization.objects.filter(organization_type="COMPANY").count() != 1
        or LoginGrant.objects.filter(user=user).exists()
        or FeishuIdentity.objects.filter(user=user).exists()
        or UserPersonLink.objects.filter(user=user).exists()
        or user.groups.exists()
        or user.user_permissions.exists()
    ):
        raise PermissionDenied
    return user
