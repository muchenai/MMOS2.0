"""固定公司的安全配置投影；没有凭证、配置写权限或隐含粒度升级。"""

from django.conf import settings

from .sync_access import current_configs, full_scope, object_scope, sync_context


def directory_configs(actor):
    context = sync_context(actor)
    full_read = (
        all(
            full_scope(object_scope(context, code))
            for code in ("integration.view_sync", "hr.view_people", "organization.view_departments")
        )
        and context["scopes"]["organization.view_positions"] == "all"
    )
    mapping = object_scope(context, "integration.manage_mapping")
    preview = object_scope(context, "integration.preview_sync")
    confirm = object_scope(context, "integration.confirm_import")
    accounts = object_scope(context, "iam.provision_directory_accounts")
    return [
        dict(
            id=row.pk,
            version=row.version,
            company_id=row.company_id,
            company_name=row.company.organization_name,
            tenant_key=row.tenant.tenant_key,
            tenant_name=row.tenant.name,
            authority_mode=row.authority_mode,
            read_enabled=row.read_enabled,
            writeback_enabled=row.writeback_enabled,
            approval_enabled=row.approval_enabled,
            can_request_preview=full_read and full_scope(preview) and row.read_enabled,
            can_manage_mapping=mapping.has_grant,
            can_confirm_import=full_read
            and full_scope(mapping)
            and full_scope(confirm)
            and settings.FEISHU_DIRECTORY_IMPORT_ENABLED
            and row.read_enabled,
            can_provision_accounts=accounts.has_grant
            and settings.FEISHU_DIRECTORY_ACCOUNTS_ENABLED,
        )
        for row in current_configs().select_related("company", "tenant").order_by("pk")
    ]
