"""Finance capabilities are independent of HR, projects and cash-ledger access."""

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError

from ..feishu.apps import business_app
from ..models import FeishuSyncConfig, FinanceApprovalRecord

VIEW = "integration.view_finance_approval"
READ = "integration.read_finance_approval"


def actor_for_finance(actor, *, write=False):
    from modules.iam.services import (
        business_permission_scope,
        business_permissions_enabled,
        require_finance_workspace,
    )

    require_finance_workspace(actor)
    actor = (
        get_user_model()
        .objects.filter(
            pk=getattr(actor, "pk", None), is_active=True, is_integration_principal=False
        )
        .first()
    )
    if actor is None:
        raise PermissionDenied
    codes = (VIEW, READ) if write else (VIEW,)
    if business_permissions_enabled():
        if any(business_permission_scope(actor, code) != "all" for code in codes):
            raise PermissionDenied
    elif not all(actor.has_perm(code) for code in codes):
        raise PermissionDenied
    return actor


def finance_tenant_key():
    allowed = getattr(settings, "FEISHU_ALLOWED_TENANT_KEYS", [])
    tenant = getattr(settings, "FEISHU_FINANCE_APPROVAL_TENANT_KEY", "")
    if tenant and tenant in allowed:
        return tenant
    return allowed[0] if not tenant and len(allowed) == 1 else ""


def finance_visible_configs(actor=None):
    from modules.iam.services import active_person_id, business_permissions_enabled

    app = business_app("finance")
    tenant = finance_tenant_key()
    query = FeishuSyncConfig.objects.filter(
        app_id=app.app_id,
        tenant__tenant_key=tenant,
        tenant__status="ACTIVE",
        company__status="ACTIVE",
        company__organization_type="COMPANY",
        company__company_id__isnull=True,
        company__parent_id__isnull=True,
    )
    if not app.app_id or not tenant:
        return query.none()
    if actor is not None and business_permissions_enabled() and not actor.is_superuser:
        from modules.hr.models import Person

        company_id = (
            Person.objects.filter(pk=active_person_id(actor))
            .values_list("company_id", flat=True)
            .first()
        )
        query = query.filter(company_id=company_id) if company_id is not None else query.none()
    return query


def finance_configs(actor=None):
    rows = finance_visible_configs(actor)
    if not business_app("finance").app_secret:
        return rows.none()
    return rows.filter(read_enabled=True, approval_enabled=True)


def valid_record_source(record, config):
    definitions = getattr(settings, "FEISHU_FINANCE_APPROVAL_DEFINITIONS", {})
    try:
        config.full_clean()
    except ValidationError:
        return False
    return bool(
        finance_configs().filter(pk=config.pk).exists()
        and record.app_id == config.app_id
        and record.tenant_key == config.tenant.tenant_key
        and record.source_instance_code
        and record.source_approval_code == definitions.get(record.approval_type)
    )


def finance_record_rows(actor):
    return (
        FinanceApprovalRecord.objects.filter(
            config__in=finance_visible_configs(actor),
            app_id=business_app("finance").app_id,
            tenant_key=finance_tenant_key(),
        )
        .exclude(source_instance_code="")
        .select_related("config__tenant", "config__company")
    )
