from erp_server.business import StrictSchema


class SyncConfigurationOut(StrictSchema):
    id: int
    version: int
    company_id: int
    company_name: str
    tenant_key: str
    tenant_name: str
    authority_mode: str
    read_enabled: bool
    writeback_enabled: bool
    approval_enabled: bool
    can_request_preview: bool
    can_manage_mapping: bool
    can_confirm_import: bool
    can_provision_accounts: bool
