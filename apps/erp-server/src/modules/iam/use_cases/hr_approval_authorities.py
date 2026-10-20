"""Provision bounded noninteractive HR principals; never grant an interactive user."""

from uuid import uuid4

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from ninja.errors import HttpError

from modules.audit.services import record_business_operation
from modules.organization.models import Organization

from ..models import FeishuIdentity, IntegrationAuthorityGrant, LoginGrant, User, UserPersonLink
from .integration_authorization import require_sync_operation


@transaction.atomic
def configure_hr_approval_authority(
    actor,
    *,
    app_id,
    tenant_key,
    company_id,
    operations,
    valid_until,
    enabled,
    principal_id=None,
):
    require_sync_operation(actor, "integration.configure_hr_approvals")
    if (
        not app_id
        or app_id != settings.FEISHU_HR_APP_ID
        or tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
        or not set(operations) <= set(IntegrationAuthorityGrant.Operation.values)
        or Organization.objects.filter(organization_type="COMPANY").count() != 1
        or not Organization.objects.filter(
            pk=company_id,
            organization_type="COMPANY",
            status="ACTIVE",
            parent__isnull=True,
            company__isnull=True,
        ).exists()
        or enabled
        and (valid_until is None or valid_until <= timezone.now())
    ):
        raise PermissionDenied
    if principal_id is None:
        if not enabled:
            return None
        principal = User(username=f"hr-approval-{uuid4().hex}", is_integration_principal=True)
        principal.set_unusable_password()
        principal.save()
    else:
        principal = User.objects.select_for_update().get(pk=principal_id)
        if (
            not principal.is_active
            or not principal.is_integration_principal
            or principal.is_superuser
            or principal.is_staff
            or principal.has_usable_password()
            or LoginGrant.objects.filter(user=principal).exists()
            or FeishuIdentity.objects.filter(user=principal).exists()
            or UserPersonLink.objects.filter(user=principal).exists()
            or principal.groups.exists()
            or principal.user_permissions.exists()
        ):
            raise PermissionDenied
    grants = IntegrationAuthorityGrant.objects.filter(
        principal=principal,
        app_id=app_id,
        tenant_key=tenant_key,
        company_id=company_id,
    )
    if (
        enabled
        and IntegrationAuthorityGrant.objects.filter(
            app_id=app_id,
            tenant_key=tenant_key,
            company_id=company_id,
            operation__in=operations,
            is_active=True,
            valid_until__gt=timezone.now(),
        )
        .exclude(principal=principal)
        .exists()
    ):
        raise HttpError(409, "同范围已有其他执行主体，请核实授权后再开启")
    grants.filter(is_active=True).update(is_active=False, version=F("version") + 1)
    if enabled:
        for operation in sorted(set(operations)):
            grant, created = IntegrationAuthorityGrant.objects.get_or_create(
                principal=principal,
                app_id=app_id,
                tenant_key=tenant_key,
                company_id=company_id,
                operation=operation,
                defaults={"valid_until": valid_until},
            )
            if not created:
                grant.is_active, grant.valid_until = True, valid_until
                grant.version += 1
                grant.save(update_fields=["is_active", "valid_until", "version", "updated_at"])
    record_business_operation(
        actor=actor,
        action="hr_approval.authority_updated",
        object_type="hr_approval_authority",
        object_id=principal.pk,
        after={
            "company_id": company_id,
            "enabled": enabled,
            "operations": sorted(operations) if enabled else [],
            "valid_until": valid_until,
        },
    )
    return principal
