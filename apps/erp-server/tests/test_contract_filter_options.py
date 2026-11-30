"""Contract ledger filter options stay inside the list's scope and field boundary."""

import pytest
from django.core.exceptions import PermissionDenied

from finance_test_helpers import grant_finance
from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.annotation import services
from modules.integration.use_cases.contract_fields import KNOWN_SOURCE_MAPPING, field_status
from test_contract_api import login
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db

URL = "/api/v1/annotation-projects/contracts/filter-options"
TYPE, STATUS = "合同类型", "合同状态"


def write(source, record_id, values):
    return services.apply_contract_source_row(
        source.pk, record_id, 1, values, field_status(source.field_mapping)
    )


def scoped_actor(settings, company):
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = company
    person.save(update_fields=["company"])
    grant_finance(person, "contract")
    grant_operation(person, "annotation.view_contracts")
    return actor, person


def values(page):
    return sorted(item["value"] for item in page["items"])


@pytest.fixture
def foreign_source():
    from modules.integration.models import ContractSource
    from modules.organization.models import Organization

    company = Organization.objects.create(
        organization_code="contract-foreign", organization_name="F", organization_type="COMPANY"
    )
    return ContractSource.objects.create(
        company=company,
        tenant_key="tenant",
        app_id="finance-app",
        base_id="base-f",
        table_id="table-f",
        view_id="view-f",
        field_mapping=dict(KNOWN_SOURCE_MAPPING),
        schema_digest="b" * 64,
        generation=1,
    )


def test_options_are_company_scoped_distinct_and_match_the_list_filter(
    settings, source, foreign_source
):
    long_type = "长" * 600
    write(source, "a", {TYPE: "租赁合同", STATUS: "履行中"})
    write(source, "b", {TYPE: "租赁合同", STATUS: "已到期"})
    write(source, "c", {TYPE: long_type, STATUS: None})
    write(source, "d", {TYPE: "", STATUS: "   "})
    write(foreign_source, "x", {TYPE: "外部合同", STATUS: "外部状态"})
    actor, _ = scoped_actor(settings, source.company)

    types = services.contract_filter_options(actor, "contract_type")
    statuses = services.contract_filter_options(actor, "status")

    assert types["count"] == 2
    assert values(types) == sorted(["租赁合同", long_type])
    assert all(item["label"] == item["value"] for item in types["items"])
    assert statuses["count"] == 2
    assert values(statuses) == sorted(["履行中", "已到期"])
    # Every option is an exact filter value for the list, including the untruncated one.
    assert services.list_contracts(actor, type="租赁合同")["count"] == 2
    assert services.list_contracts(actor, type=long_type)["count"] == 1
    for item in statuses["items"]:
        assert services.list_contracts(actor, status=item["value"])["count"] == 1


def test_options_search_and_page_without_widening_scope(settings, source):
    for index, name in enumerate(["采购合同", "服务合同", "租赁合同"]):
        write(source, f"row{index}", {TYPE: name})
    actor, _ = scoped_actor(settings, source.company)

    first = services.contract_filter_options(actor, "contract_type", offset=0, limit=2)
    rest = services.contract_filter_options(actor, "contract_type", offset=2, limit=2)
    assert first["count"] == rest["count"] == 3
    assert len(first["items"]) == 2 and len(rest["items"]) == 1
    assert sorted(values(first) + values(rest)) == sorted(["采购合同", "服务合同", "租赁合同"])
    found = services.contract_filter_options(actor, "contract_type", search=" 租赁 ")
    assert found == {"count": 1, "items": [{"value": "租赁合同", "label": "租赁合同"}]}
    with pytest.raises(ValueError):
        services.contract_filter_options(actor, "party_a")
    with pytest.raises(ValueError):
        services.contract_filter_options(actor, "status", limit=101)


def test_options_require_list_permission_and_a_fully_readable_field(settings, source):
    write(source, "row", {TYPE: "租赁合同", STATUS: "履行中"})
    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_finance(person, "contract")
    with pytest.raises(PermissionDenied):
        services.contract_filter_options(actor, "contract_type")

    grant = grant_operation(person, "annotation.view_contracts")
    grant_operation(person, "iam.fin_contract_status_view", effect="deny")
    with pytest.raises(PermissionDenied):
        services.contract_filter_options(actor, "status")
    assert services.contract_filter_options(actor, "contract_type")["count"] == 1

    grant.is_active = False
    grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        services.contract_filter_options(actor, "contract_type")


def test_http_route_validates_kind_and_query(client, settings, source):
    write(source, "row", {TYPE: "租赁合同"})
    actor, _ = create_ready_actor(settings)
    login(client, actor)
    assert client.get(f"{URL}/contract_type").status_code == 403
    actor.is_superuser = True
    actor.save()
    response = client.get(f"{URL}/contract_type", {"search": "租赁", "limit": 5})
    assert response.status_code == 200
    assert response.json() == {"count": 1, "items": [{"value": "租赁合同", "label": "租赁合同"}]}
    assert client.get(f"{URL}/party_a").status_code == 422
    assert client.get(f"{URL}/status?unexpected=1").status_code == 422
    assert client.get(f"{URL}/status?limit=0").status_code == 422
