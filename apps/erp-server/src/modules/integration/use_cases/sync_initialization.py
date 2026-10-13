"""显式配置初始化；不写 HR、不自动切换权威或开启外部写。"""

from django.conf import settings
from django.db import transaction
from ninja.errors import HttpError

from modules.audit import services as audit
from modules.organization.models import Organization
from modules.organization.services import lock_structure_mutation

from ..models import FeishuSyncConfig, FeishuTenant
from .sync_access import full_scope, object_scope, sync_context


@transaction.atomic
def initialize_directory_config(actor, *, company_id, enable_read=False):
    if type(company_id) is not int or company_id < 1 or type(enable_read) is not bool:
        raise HttpError(422, "公司和读取开关必须明确")
    lock_structure_mutation()
    context = sync_context(actor, "integration.manage_mapping")
    if not full_scope(object_scope(context, "integration.manage_mapping")):
        from django.core.exceptions import PermissionDenied

        raise PermissionDenied
    tenants = settings.FEISHU_ALLOWED_TENANT_KEYS
    if len(tenants) != 1 or not tenants[0] or not settings.FEISHU_CLIENT_ID:
        raise HttpError(409, "必须先确认唯一飞书租户和应用")
    companies = Organization.objects.filter(organization_type="COMPANY")
    company = companies.filter(pk=company_id).first()
    if (
        company is None
        or companies.count() != 1
        or company.status != "ACTIVE"
        or company.parent_id
        or company.company_id
    ):
        raise HttpError(409, "必须指定有效的唯一公司根节点")
    tenant = FeishuTenant.objects.filter(tenant_key=tenants[0]).first()
    if tenant and tenant.status != "ACTIVE":
        raise HttpError(409, "飞书租户已停用")
    existing = FeishuSyncConfig.objects.filter(
        app_id=settings.FEISHU_CLIENT_ID, tenant__tenant_key=tenants[0]
    ).first()
    if existing:
        if existing.company_id != company_id or existing.read_enabled != enable_read:
            raise HttpError(409, "现有配置与初始化请求不一致，禁止覆盖")
        existing.full_clean()
        return existing
    if tenant is None:
        tenant = FeishuTenant(tenant_key=tenants[0], status="ACTIVE")
        tenant.full_clean()
        tenant.save()
    config = FeishuSyncConfig(
        app_id=settings.FEISHU_CLIENT_ID,
        tenant=tenant,
        company=company,
        read_enabled=enable_read,
        approval_enabled=False,
        writeback_enabled=False,
    )
    config.full_clean()
    config.save()
    audit.record_business_operation(
        actor=actor,
        action="feishu_sync.config_initialized",
        object_type="feishu_sync_config",
        object_id=config.pk,
        after={
            "kind": "configuration",
            "target_id": config.pk,
            "version": config.version,
            "config_version": config.version,
        },
    )
    return config
