from datetime import date

import pytest
from django.core.exceptions import PermissionDenied

from modules.integration.use_cases.contract_fields import KNOWN_SOURCE_MAPPING, field_status
from test_approval_inbox import approval_config  # noqa: F401
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_resignation_authorization_boundaries import pipeline as resignation_pipeline  # noqa: F401

pytestmark = pytest.mark.django_db


@pytest.mark.django_db(False)
def test_contract_source_exists():
    from modules.integration import models

    assert hasattr(models, "ContractSource"), "contract projection source is missing"


@pytest.fixture
def source():
    from modules.integration import models
    from modules.organization.models import Organization

    assert hasattr(models, "ContractSource"), "contract projection source is missing"
    company = Organization.objects.create(
        organization_code="contract-a", organization_name="A", organization_type="COMPANY"
    )
    return models.ContractSource.objects.create(
        company=company,
        tenant_key="tenant",
        app_id="finance-app",
        base_id="base",
        table_id="table",
        view_id="view",
        field_mapping=dict(KNOWN_SOURCE_MAPPING),
        schema_digest="a" * 64,
        generation=1,
    )


def test_projection_preserves_identity_null_zero_and_local_midnight(source):
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row

    values = {"合同名称": "same", "合同总金额": "0", "签订日期": "2026-10-31T16:00:00Z"}
    apply_contract_source_row(source.pk, "row1", 1, values, field_status(source.field_mapping))
    apply_contract_source_row(
        source.pk,
        "row2",
        1,
        {"合同名称": "same", "合同总金额": None},
        field_status(source.field_mapping),
    )
    first = ContractReadRecord.objects.get(source_record_id="row1")
    assert first.signing_date == date(2026, 11, 1)
    assert first.snapshot["合同总金额"] == "0"
    assert ContractReadRecord.objects.get(source_record_id="row2").snapshot["合同总金额"] is None
    assert ContractReadRecord.objects.count() == 2
    assert first.field_status["合同月数"]["status"] == "source_unavailable"


def test_writer_rejects_unknown_and_stale_without_overwriting(source):
    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row

    status = field_status(source.field_mapping)
    apply_contract_source_row(source.pk, "row", 1, {"合同名称": "safe"}, status)
    for values, generation in [
        ({"2026-08费用": "secret"}, 1),
        ({"unknown": 1}, 1),
        ({"合同名称": "stale"}, 0),
    ]:
        with pytest.raises(ValueError):
            apply_contract_source_row(source.pk, "row", generation, values, status)
    assert ContractReadRecord.objects.get().snapshot["合同名称"] == "safe"


def test_no_grant_denied_and_disabled_source_stays_readable(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.services import apply_contract_source_row, list_contracts

    actor, _ = create_ready_actor(settings)
    apply_contract_source_row(
        source.pk, "row", 1, {"合同名称": "safe"}, field_status(source.field_mapping)
    )
    with pytest.raises(PermissionDenied):
        list_contracts(actor)
    actor.is_superuser = True
    actor.save()
    assert list_contracts(actor)["count"] == 1


def test_grant_is_company_scoped_and_revocation_is_fresh(source, settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.services import apply_contract_source_row, get_contract, list_contracts
    from modules.organization.models import Organization

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    from finance_test_helpers import grant_finance

    grant_finance(person, "contract")
    grant = grant_operation(person, "annotation.view_contracts")
    row = apply_contract_source_row(
        source.pk, "row", 1, {"合同名称": "safe"}, field_status(source.field_mapping)
    )
    assert list_contracts(actor)["count"] == 1
    assert get_contract(actor, row.pk)["values"]["合同名称"] == "safe"
    person.company = Organization.objects.create(
        organization_code="other-contract", organization_name="Other", organization_type="COMPANY"
    )
    person.save(update_fields=["company"])
    assert list_contracts(actor)["count"] == 0
    with pytest.raises(PermissionDenied):
        get_contract(actor, row.pk)
    grant.is_active = False
    grant.save(update_fields=["is_active"])
    with pytest.raises(PermissionDenied):
        list_contracts(actor)


def test_status_and_nested_payload_cannot_bypass_boundary(source):
    from modules.annotation.services import apply_contract_source_row

    status = field_status(source.field_mapping)
    status["合同月数"] = {"status": "mapped", "source_field_id": "invented"}
    with pytest.raises(ValueError):
        apply_contract_source_row(source.pk, "row", 1, {"合同名称": "safe"}, status)
    with pytest.raises(ValueError):
        apply_contract_source_row(
            source.pk,
            "row",
            1,
            {"负责人": [{"id": "x", "email": "private"}]},
            field_status(source.field_mapping),
        )


def test_same_generation_conflict_rejected(source):
    from modules.annotation.services import apply_contract_source_row

    status = field_status(source.field_mapping)
    row = apply_contract_source_row(source.pk, "row", 1, {"合同名称": "first"}, status)
    again = apply_contract_source_row(source.pk, "row", 1, {"合同名称": "first"}, status)
    assert again.pk == row.pk
    with pytest.raises(ValueError):
        apply_contract_source_row(source.pk, "row", 1, {"合同名称": "different"}, status)


def test_source_configuration_guards_version_mapping_and_schedule(source, settings):
    from granular_helpers import create_ready_actor
    from modules.integration import services

    assert hasattr(services, "configure_contract_source"), "source configuration service missing"
    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    with pytest.raises(ValueError):
        services.configure_contract_source(
            actor,
            source.pk,
            expected_version=99,
            field_mapping=dict(KNOWN_SOURCE_MAPPING),
            schema_digest="a" * 64,
            sync_enabled=False,
            weekday=None,
            scheduled_time=None,
        )
    with pytest.raises(ValueError):
        services.configure_contract_source(
            actor,
            source.pk,
            expected_version=1,
            field_mapping={"2026-08费用": "x"},
            schema_digest="a" * 64,
            sync_enabled=False,
            weekday=None,
            scheduled_time=None,
        )
    with pytest.raises(ValueError):
        services.configure_contract_source(
            actor,
            source.pk,
            expected_version=1,
            field_mapping=dict(KNOWN_SOURCE_MAPPING),
            schema_digest="a" * 64,
            sync_enabled=True,
            weekday=None,
            scheduled_time=None,
        )
    source.refresh_from_db()
    assert source.mapping_version == 1


def test_future_explicit_mapping_and_version_fence(source, settings, monkeypatch):
    from granular_helpers import create_ready_actor
    from modules.annotation.services import apply_contract_source_row
    from modules.integration.services import configure_contract_source

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    mapping = {"合同名称": "new_name_id", "合同月数": "new_formula_id"}
    from modules.integration.use_cases import contract_configuration

    class Client:
        def __init__(self, source):
            pass

        def metadata(self, mapping):
            return {
                value: {"name": key, "type": 1, "result_type": None}
                for key, value in mapping.items()
            }

    monkeypatch.setattr(contract_configuration, "ContractClient", Client)
    updated = configure_contract_source(
        actor,
        source.pk,
        expected_version=1,
        field_mapping=mapping,
        schema_digest="b" * 64,
        sync_enabled=False,
        weekday=None,
        scheduled_time=None,
    )
    assert updated.mapping_version == 2
    assert updated.generation == 2
    with pytest.raises(ValueError):
        apply_contract_source_row(source.pk, "row", 1, {"合同名称": "old"}, field_status(mapping))
    row = apply_contract_source_row(source.pk, "row", 2, {"合同月数": "12"}, field_status(mapping))
    assert row.snapshot["合同月数"] == "12"
    assert row.field_status["合同月数"]["status"] == "mapped"


def test_identity_collision_and_mismatched_company_rejected(source):
    from django.db import IntegrityError, transaction

    from modules.annotation.models import ContractReadRecord
    from modules.annotation.services import apply_contract_source_row
    from modules.integration.models import ContractSource
    from modules.organization.models import Organization

    other = Organization.objects.create(
        organization_code="other-source", organization_name="Other", organization_type="COMPANY"
    )
    with pytest.raises(IntegrityError), transaction.atomic():
        ContractSource.objects.create(
            company=other,
            tenant_key=source.tenant_key,
            app_id=source.app_id,
            base_id=source.base_id,
            table_id=source.table_id,
            view_id=source.view_id,
            field_mapping={},
            schema_digest="a" * 64,
        )
    row = apply_contract_source_row(
        source.pk, "row", 1, {"合同名称": "safe"}, field_status(source.field_mapping)
    )
    ContractReadRecord.objects.filter(pk=row.pk).update(company=other)
    with pytest.raises(ValueError):
        apply_contract_source_row(
            source.pk, "row", 1, {"合同名称": "safe"}, field_status(source.field_mapping)
        )


def test_integration_principal_is_denied(source):
    from modules.annotation.services import list_contracts
    from modules.iam.models import User

    actor = User.objects.create(
        username="contract-bot", is_integration_principal=True, password="!"
    )
    with pytest.raises(PermissionDenied):
        list_contracts(actor)


def test_resignation_cutoff_denies_superuser_contract_read(request, monkeypatch):
    from django.utils import timezone

    from modules.annotation.services import list_contracts
    from modules.hr.models import PersonnelChange
    from modules.iam.models import User
    from test_resignation_authorization_boundaries import ingest, process, signed_request

    state = request.getfixturevalue("resignation_pipeline")
    User.objects.filter(pk=state["user"].pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.effective_at)
    with pytest.raises(PermissionDenied):
        list_contracts(state["user"])


def test_long_name_search_and_list_preserve_source_value(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.services import apply_contract_source_row, list_contracts

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    name = "A" * 600 + "needle"
    apply_contract_source_row(
        source.pk, "row", 1, {"合同名称": name}, field_status(source.field_mapping)
    )
    result = list_contracts(actor, search="needle")
    assert result["count"] == 1
    assert result["items"][0]["name"] == name


def test_project_access_does_not_grant_contract_access(source, settings):
    from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
    from modules.annotation.services import list_contracts

    activate_granular_permissions()
    actor, person = create_ready_actor(settings)
    person.company = source.company
    person.save(update_fields=["company"])
    grant_operation(person, "annotation.view_project")
    with pytest.raises(PermissionDenied):
        list_contracts(actor)


def test_job_rejects_raw_error_payload(source):
    from django.db import IntegrityError, transaction

    from modules.integration.models import ContractSyncJob

    with pytest.raises(IntegrityError), transaction.atomic():
        ContractSyncJob.objects.create(
            source=source,
            generation=1,
            mapping_version=1,
            request_key="request",
            error_code="raw contract text",
        )
    job = ContractSyncJob.objects.create(
        source=source,
        generation=1,
        mapping_version=1,
        request_key="request",
        error_code="contract_read_failed",
    )
    assert job.error_code == "contract_read_failed"


@pytest.mark.parametrize("scheme", ["https", "HTTPS", "HtTpS"])
def test_detail_redacts_url_query_and_fragment_in_all_url_shapes(source, settings, scheme):
    from urllib.parse import urlsplit

    from granular_helpers import create_ready_actor
    from modules.annotation.services import apply_contract_source_row, get_contract

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    url = f"{scheme}://example.test/contract?token=SYNTHETIC#secret"
    row = apply_contract_source_row(
        source.pk,
        "row",
        1,
        {
            "申请编号": url,
            "合同附件（超链接）": {"url": url, "text": "link"},
            "双签合同附件": [url, {"url": url, "text": "lookup"}],
            "合同扫描件": [{"token": "file1", "url": url}],
        },
        field_status(source.field_mapping),
    )
    values = get_contract(actor, row.pk)["values"]
    urls = [
        values["申请编号"],
        values["合同附件（超链接）"]["url"],
        values["双签合同附件"][0],
        values["双签合同附件"][1]["url"],
    ]
    # Native attachment URLs can embed provider tokens in their path; only the
    # application's authorized archive endpoint is exposed for these files.
    assert "url" not in values["合同扫描件"][0]
    assert "token" not in values["合同扫描件"][0]
    for result in urls:
        assert urlsplit(result).path == "/contract"
        assert urlsplit(result).query == ""
        assert urlsplit(result).fragment == ""


def test_list_includes_full_parties_owner_and_exact_amount(source, settings):
    from granular_helpers import create_ready_actor
    from modules.annotation.services import apply_contract_source_row, list_contracts

    actor, _ = create_ready_actor(settings)
    actor.is_superuser = True
    actor.save()
    party = "A" * 600
    owner = [{"id": "person1", "name": "Owner"}]
    apply_contract_source_row(
        source.pk,
        "row1",
        1,
        {"甲方名称": party, "乙方名称": "B", "负责人": owner, "合同总金额": "0"},
        field_status(source.field_mapping),
    )
    apply_contract_source_row(
        source.pk,
        "row2",
        1,
        {"甲方名称": None, "乙方名称": None, "负责人": None, "合同总金额": None},
        field_status(source.field_mapping),
    )
    first, second = list_contracts(actor)["items"]
    assert (first["party_a"], first["party_b"], first["owner"], first["amount"]) == (
        party,
        "B",
        owner,
        "0",
    )
    assert (second["party_a"], second["party_b"], second["owner"], second["amount"]) == (
        None,
        None,
        None,
        None,
    )


def test_sync_writer_fences_stale_and_expired_leases(source):
    import uuid
    from datetime import timedelta

    from django.utils import timezone

    from modules.annotation import services
    from modules.integration.models import ContractSyncJob

    assert hasattr(services, "apply_contract_sync_row"), "fenced sync writer missing"
    apply_contract_sync_row = services.apply_contract_sync_row

    token = uuid.uuid4()
    job = ContractSyncJob.objects.create(
        source=source,
        generation=1,
        mapping_version=1,
        request_key="sync",
        state="RUNNING",
        lease_token=token,
        lease_until=timezone.now() + timedelta(minutes=5),
    )
    status = field_status(source.field_mapping)
    with pytest.raises(ValueError, match="contract_lease_invalid"):
        apply_contract_sync_row(job.pk, uuid.uuid4(), "row", {"合同名称": "bad"}, status)
    row = apply_contract_sync_row(job.pk, token, "row", {"合同名称": "good"}, status)
    assert row.snapshot["合同名称"] == "good"
    job.lease_until = timezone.now() - timedelta(seconds=1)
    job.save(update_fields=["lease_until"])
    with pytest.raises(ValueError, match="contract_lease_invalid"):
        apply_contract_sync_row(job.pk, token, "row2", {"合同名称": "bad"}, status)
    job.lease_until = timezone.now() + timedelta(minutes=5)
    job.save(update_fields=["lease_until"])
    source.generation = 2
    source.save(update_fields=["generation"])
    with pytest.raises(ValueError, match="contract_lease_invalid"):
        apply_contract_sync_row(job.pk, token, "row2", {"合同名称": "bad"}, status)
