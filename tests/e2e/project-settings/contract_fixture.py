"""Synthetic contract projection, only for the owned project E2E database."""


def seed(fixtures):
    from django.conf import settings
    from subproject_fixture import validate_fixture

    validate_fixture(settings.DATABASES["default"]["NAME"], fixtures)
    from modules.annotation.services import apply_contract_source_row
    from modules.integration.models import ContractSource
    from modules.integration.services import KNOWN_SOURCE_MAPPING, contract_field_status
    from modules.organization.models import Organization

    company = Organization.objects.create(
        organization_code="synthetic-contract-e2e",
        organization_name="合成合同公司",
        organization_type="COMPANY",
    )
    source = ContractSource.objects.create(
        company=company,
        tenant_key="synthetic-contract-tenant",
        app_id="synthetic-contract-app",
        base_id="synthetic-contract-base",
        table_id="synthetic-contract-table",
        view_id="synthetic-contract-view",
        field_mapping=dict(KNOWN_SOURCE_MAPPING),
        schema_digest="a" * 64,
        generation=1,
    )
    apply_contract_source_row(
        source.pk,
        "synthetic-contract-row",
        1,
        {"合同编号": "E2E-001", "合同名称": "合成只读合同", "合同总金额": "0"},
        contract_field_status(source.field_mapping),
    )
