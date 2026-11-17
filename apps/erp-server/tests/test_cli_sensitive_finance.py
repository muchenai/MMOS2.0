"""Finance command contracts stay narrower than browser cash operations."""

import hashlib
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from erp_server.cli import CliError
from modules.annotation import cli_finance
from modules.assistant import plans, services
from modules.iam.services import CLI_SCOPES


def test_finance_adapter_exists():
    assert cli_finance is not None


def income_params():
    return {
        "bank_account_id": 1,
        "business_date": "2026-01-01",
        "payer": "客户",
        "summary": "项目回款",
        "income": "10.00",
        "allocations": [{"receivable_id": 1, "amount": "10.00"}],
    }


def test_finance_contracts_have_separate_scopes_and_server_keys():
    specs = cli_finance.operations()
    assert len(specs) == 7
    assert len({spec.scope for spec in specs}) == 7
    for spec in specs:
        assert spec.scope in CLI_SCOPES
        assert spec.confirmation_mode == "session"
        assert "idempotency_key" not in spec.input_schema.model_fields
        if spec.command_id in {"settlement.invoice.reverse", "settlement.group.complete-zero"}:
            assert spec.domain_idempotency_parameter is None
        else:
            assert spec.domain_idempotency_mapping == "sha256-command-actor-key-v1"


def test_income_create_accepts_confirmed_fields():
    row = cli_finance.INPUTS["settlement.income.create"].model_validate(income_params())
    assert row.model_dump(mode="json")["income"] == "10.00"
    assert row.model_dump(mode="json")["allocations"][0]["amount"] == "10.00"


@pytest.mark.parametrize(
    "field",
    [
        "expense",
        "is_opening",
        "action",
        "type",
        "kind",
        "finance_approval_id",
        "category",
        "object_key",
        "id",
        "idempotency_key",
    ],
)
def test_income_rejects_unapproved_fields(field):
    params = income_params()
    params[field] = "1"
    with pytest.raises(ValidationError):
        cli_finance.INPUTS["settlement.income.create"].model_validate(params)


@pytest.mark.parametrize("field", ["id", "category", "object_key", "finance_approval_id"])
def test_income_allocation_rejects_generic_business_links(field):
    params = income_params()
    params["allocations"][0][field] = "1"
    with pytest.raises(ValidationError):
        cli_finance.INPUTS["settlement.income.create"].model_validate(params)


@pytest.mark.parametrize("value", [10, 10.0, True, "1.001", "NaN", "Infinity", "-1"])
@pytest.mark.parametrize("nested", [False, True])
def test_income_requires_decimal_strings_with_currency_precision(value, nested):
    params = income_params()
    if nested:
        params["allocations"][0]["amount"] = value
    else:
        params["income"] = value
    with pytest.raises(ValidationError):
        cli_finance.INPUTS["settlement.income.create"].model_validate(params)


def test_income_output_is_an_explicit_safe_projection():
    assert set(cli_finance.CliIncomeOut.model_fields) == {
        "field_access",
        "cash_entry_id",
        "version",
        "status",
        "business_date",
        "income",
        "allocated",
        "unallocated",
        "allocations",
    }
    assert set(cli_finance.CliIncomeAllocationOut.model_fields) == {
        "field_access",
        "receivable_id",
        "invoice_id",
        "project_id",
        "amount",
    }


def test_domain_key_binds_command_actor_and_outer_key():
    expected = hashlib.sha256(
        json.dumps(
            ["settlement.income.create", 3, "same-key"],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    assert cli_finance.domain_key("settlement.income.create", 3, "same-key") == expected
    assert expected != cli_finance.domain_key("settlement.income.allocate", 3, "same-key")
    assert expected != cli_finance.domain_key("settlement.income.create", 4, "same-key")
    assert len(expected) <= 128


@pytest.mark.parametrize("patch", [{"income": "0"}, {"allocations": []}])
def test_income_create_requires_positive_income_and_at_least_one_link(patch):
    with pytest.raises(ValidationError):
        cli_finance.INPUTS["settlement.income.create"].model_validate({**income_params(), **patch})


@pytest.mark.parametrize(
    "command", ["settlement.invoice.create", "settlement.group-invoice.create"]
)
@pytest.mark.parametrize("field", ["amount", "quantity", "unit_price", "tax_rate"])
def test_invoice_decimal_fields_reject_json_numbers(command, field):
    params = {
        "project_id" if command == "settlement.invoice.create" else "group_id": 1,
        "invoice_no": "CLI-001",
        "issued_on": "2026-01-01",
        "amount": "10.00",
        "invoice_file_id": 1,
        "allocations": [{"batch_id": 1, "amount": "10.00"}],
    }
    params[field] = 1
    with pytest.raises(ValidationError):
        cli_finance.INPUTS[command].model_validate(params)


@pytest.mark.parametrize(
    "command,code,replacement",
    [
        ("settlement.invoice.create", "BILLING_APPLICATION_REQUIRED", "PMO"),
        ("settlement.group-invoice.create", "BILLING_APPLICATION_REQUIRED", "PMO"),
        ("settlement.group.complete-zero", "BILLING_APPLICATION_REQUIRED", "PMO"),
        ("settlement.billing-request.complete-zero", "BILLING_APPLICATION_REQUIRED", "PMO"),
        ("settlement.receipt.create", "LEGACY_RECEIPT_REPLACED", "settlement.income.create"),
        ("settlement.receipt.allocate", "LEGACY_RECEIPT_REPLACED", "settlement.income.allocate"),
        ("settlement.receipt.reverse", "BUSINESS_OPERATION_UNAVAILABLE", "尚无"),
        ("settlement.allocation.reverse", "BUSINESS_OPERATION_UNAVAILABLE", "尚无"),
    ],
)
@pytest.mark.django_db
def test_legacy_commands_are_explicitly_disabled_before_business(
    command, code, replacement, monkeypatch
):
    spec = services.command_specs()[command]
    manifest = services.command_schema(command)
    assert manifest["availability"] == "not_enabled"
    assert manifest["reason_code"] == code
    assert replacement in manifest["reason"]
    request = SimpleNamespace(auth=SimpleNamespace(scopes=[spec.scope]))
    monkeypatch.setattr(plans, "domain_adapter", lambda *_: pytest.fail("business called"))
    with pytest.raises(CliError) as invoked:
        services.invoke(request, command, {}, spec.operation_revision, "key")
    assert invoked.value.code == "COMMAND_NOT_ENABLED"
    with pytest.raises(CliError) as planned:
        plans.create_plan(request, command, {}, spec.operation_revision)
    assert planned.value.code == "COMMAND_NOT_ENABLED"
