"""Finance setup uses verified login evidence; no business reads or implicit grants."""

import io
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import close_old_connections, connection
from django.test.utils import CaptureQueriesContext
from ninja.errors import HttpError

from modules.audit.models import BusinessOperation
from modules.hr.models import Person
from modules.iam.models import (
    BusinessPermissionCutover,
    FeishuIdentity,
    LoginGrant,
    User,
    UserPersonLink,
)
from modules.integration import services
from modules.integration.feishu.event_verifier import VerificationError
from modules.integration.models import FeishuSyncConfig, FeishuTenant, FinanceApprovalRecord
from modules.organization.models import Organization

pytestmark = pytest.mark.django_db


@pytest.fixture
def setup(settings, monkeypatch):
    BusinessPermissionCutover.objects.update_or_create(pk=1, defaults={"mode": "LEGACY"})
    settings.FEISHU_CLIENT_ID = "cli_login_setup"
    settings.FEISHU_ALLOWED_TENANT_KEYS = ["setup-tenant"]
    settings.FEISHU_FINANCE_APP_ID = "cli_finance_setup"
    settings.FEISHU_FINANCE_APP_SECRET = "private-setup-secret"
    settings.FEISHU_FINANCE_APPROVAL_TENANT_KEY = "setup-tenant"
    settings.FEISHU_FINANCE_APPROVAL_WEBSOCKET_ENABLED = False
    settings.FEISHU_FINANCE_APPROVAL_DEFINITIONS = {"EXPENSE_CLAIM": "expense-setup"}
    settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {
        "EXPENSE_CLAIM": {
            "approval_code": "expense-setup",
            "amount_widget_id": "amount",
            "constant_currency": "CNY",
            "attachment_widget_ids": [],
        },
    }
    admin = User.objects.create(username="setup-admin", is_superuser=True)
    user = User.objects.create(username="setup-employee")
    grant = LoginGrant.objects.create(
        user=user, tenant_key="setup-tenant", employee_no="EMP-SETUP", display_name="Setup"
    )
    identity = FeishuIdentity.objects.create(
        user=user,
        app_id="cli_login_setup",
        tenant_key="setup-tenant",
        open_id="ou_setup",
        employee_no="EMP-SETUP",
    )
    company = Organization.objects.create(
        organization_code="SETUP", organization_name="Setup company", organization_type="COMPANY"
    )
    person = Person.objects.create(employee_no="EMP-SETUP", name="Setup", company=company)
    UserPersonLink.objects.create(user=user, person=person, created_by=admin)
    network = Mock(side_effect=AssertionError("setup must not contact Feishu"))
    monkeypatch.setattr(
        "modules.integration.feishu.finance_approval_client.FeishuFinanceApprovalClient.fetch_instance",
        network,
    )
    return admin, user, company, person, identity, grant


def initialize(setup, **kwargs):
    admin, user, company, *_ = setup
    return services.initialize_finance_approval_config(
        admin, login_user_id=user.pk, company_id=company.pk, **kwargs
    )


def test_default_preview_has_no_persistence_audit_queue_or_network(setup):
    with CaptureQueriesContext(connection) as captured:
        result = initialize(setup)
    assert not any(
        query["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
        for query in captured.captured_queries
    )
    assert result["state"] == "PREVIEW"
    assert result["company_id"] == setup[2].pk
    assert (
        FeishuTenant.objects.count()
        == FeishuSyncConfig.objects.count()
        == BusinessOperation.objects.count()
        == 0
    )
    assert FinanceApprovalRecord.objects.count() == 0
    assert "setup-tenant" not in str(result) and "private-setup-secret" not in str(result)


def test_apply_uses_login_tenant_finance_app_and_replay_is_zero_write(setup):
    result = initialize(setup, apply=True)
    row = FeishuSyncConfig.objects.get(pk=result["config_id"])
    assert row.app_id == "cli_finance_setup" and row.tenant.tenant_key == "setup-tenant"
    assert row.company_id == setup[2].pk
    assert row.read_enabled and row.approval_enabled and not row.writeback_enabled
    assert row.authority_mode == "INITIALIZING"
    before = row.updated_at, row.version, BusinessOperation.objects.count()
    assert initialize(setup, apply=True)["state"] == "UNCHANGED"
    row.refresh_from_db()
    assert (row.updated_at, row.version, BusinessOperation.objects.count()) == before
    assert FeishuTenant.objects.count() == FeishuSyncConfig.objects.count() == 1
    assert not setup[1].has_perm("integration.manage_mapping")
    assert not FinanceApprovalRecord.objects.exists()


@pytest.mark.parametrize(
    "field", ["read_enabled", "approval_enabled", "writeback_enabled", "company"]
)
def test_existing_configuration_is_never_overwritten_or_resumed(setup, field):
    initialize(setup, apply=True)
    row = FeishuSyncConfig.objects.get()
    setattr(
        row,
        field,
        Organization.objects.create(
            organization_code="OTHER", organization_name="Other", organization_type="COMPANY"
        )
        if field == "company"
        else field == "writeback_enabled",
    )
    row.save(update_fields=[field])
    with pytest.raises(HttpError, match="configuration_conflict"):
        initialize(setup, apply=True)
    assert FeishuSyncConfig.objects.count() == BusinessOperation.objects.count() == 1


@pytest.mark.parametrize(
    "problem",
    [
        "identity_inactive",
        "identity_app",
        "identity_employee",
        "grant_inactive",
        "grant_tenant",
        "grant_employee",
        "user_inactive",
        "not_allowed",
        "no_login_app",
    ],
)
def test_unverified_or_revoked_login_never_creates_configuration(setup, settings, problem):
    _, user, _, _, identity, grant = setup
    if problem.startswith("identity_"):
        field, value = {
            "identity_inactive": ("is_active", False),
            "identity_app": ("app_id", "foreign"),
            "identity_employee": ("employee_no", "other"),
        }[problem]
        setattr(identity, field, value)
        identity.save(update_fields=[field])
    elif problem.startswith("grant_"):
        field, value = {
            "grant_inactive": ("is_active", False),
            "grant_tenant": ("tenant_key", "foreign"),
            "grant_employee": ("employee_no", "other"),
        }[problem]
        setattr(grant, field, value)
        grant.save(update_fields=[field])
    elif problem == "user_inactive":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif problem == "not_allowed":
        settings.FEISHU_ALLOWED_TENANT_KEYS = ["other"]
    else:
        settings.FEISHU_CLIENT_ID = ""
    with pytest.raises((HttpError, VerificationError)):
        initialize(setup, apply=True)
    assert FeishuSyncConfig.objects.count() == FeishuTenant.objects.count() == 0


def test_finance_reader_is_not_a_configuration_operator(setup):
    _, user, company, *_ = setup
    with pytest.raises(PermissionDenied):
        services.initialize_finance_approval_config(
            user, login_user_id=user.pk, company_id=company.pk, apply=True
        )
    assert not FeishuSyncConfig.objects.exists()


def test_granular_reader_cannot_initialize_configuration(setup):
    from granular_helpers import activate_granular_permissions

    activate_granular_permissions()
    with pytest.raises(PermissionDenied):
        services.initialize_finance_approval_config(
            setup[1], login_user_id=setup[1].pk, company_id=setup[2].pk, apply=True
        )
    assert not FeishuSyncConfig.objects.exists()


def test_granular_superuser_can_initialize_but_missing_person_company_is_rejected(setup):
    from granular_helpers import activate_granular_permissions

    activate_granular_permissions()
    initialize(setup, apply=True)
    FeishuSyncConfig.objects.all().delete()
    person = setup[3]
    person.company = None
    person.save(update_fields=["company"])
    with pytest.raises(HttpError, match="company_unconfirmed"):
        initialize(setup, apply=True)


def test_legacy_explicit_unique_company_does_not_write_hr(setup):
    person = setup[3]
    person.company = None
    person.save(update_fields=["company"])
    with pytest.raises(HttpError, match="company_unconfirmed"):
        services.initialize_finance_approval_config(setup[0], login_user_id=setup[1].pk)
    initialize(setup, apply=True)
    person.refresh_from_db()
    assert person.company_id is None


def test_unknown_company_does_not_fall_back_to_matching_name(setup):
    other = Organization.objects.create(
        organization_code="OTHER",
        organization_name=setup[2].organization_name,
        organization_type="COMPANY",
    )
    with pytest.raises(HttpError, match="company_conflict"):
        services.initialize_finance_approval_config(
            setup[0], login_user_id=setup[1].pk, company_id=other.pk, apply=True
        )


@pytest.mark.parametrize(
    "field,value", [("status", "INACTIVE"), ("organization_type", "DEPARTMENT")]
)
def test_invalid_company_and_inactive_tenant_are_preserved(setup, field, value):
    company = setup[2]
    setattr(company, field, value)
    company.save(update_fields=[field])
    with pytest.raises(HttpError, match="company_conflict"):
        initialize(setup, apply=True)
    assert not FeishuTenant.objects.exists()


def test_inactive_tenant_is_not_reactivated(setup):
    tenant = FeishuTenant.objects.create(tenant_key="setup-tenant", status="INACTIVE")
    with pytest.raises(HttpError, match="tenant_inactive"):
        initialize(setup, apply=True)
    tenant.refresh_from_db()
    assert tenant.status == "INACTIVE" and not FeishuSyncConfig.objects.exists()


def test_audit_failure_rolls_back_entire_initialization(setup, monkeypatch):
    monkeypatch.setattr(
        "modules.audit.services.record_business_operation",
        Mock(side_effect=RuntimeError("audit unavailable")),
    )
    with pytest.raises(RuntimeError, match="audit unavailable"):
        initialize(setup, apply=True)
    assert FeishuSyncConfig.objects.count() == FeishuTenant.objects.count() == 0


def test_preflight_distinguishes_company_mapping_from_disabled_listener(setup):
    with pytest.raises(VerificationError, match="company_not_configured"):
        services.check_finance_approval_readiness()
    initialize(setup, apply=True)
    status = services.check_finance_approval_readiness()
    assert status["listener_enabled"] is False and status["external_subscription_verified"] is False
    assert status["definitions"] == 1


def test_initialization_changes_page_to_unverified_without_inventing_read_success(setup):
    page = services.finance_approval_records(setup[0])
    assert page["connection"]["state"] == "NOT_CONFIGURED"
    initialize(setup, apply=True)
    page = services.finance_approval_records(setup[0])
    assert page["connection"]["state"] == "UNVERIFIED"
    assert page["count"] == 0 and page["items"] == []


@pytest.mark.parametrize(
    "problem", ["missing", "code", "amount", "attachments", "labels", "unknown", "detail"]
)
def test_preflight_rejects_invalid_field_mapping_before_source_reads(setup, settings, problem):
    mapping = settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS["EXPENSE_CLAIM"]
    if problem == "missing":
        settings.FEISHU_FINANCE_APPROVAL_FIELD_MAPPINGS = {}
    elif problem == "code":
        mapping["approval_code"] = "wrong"
    elif problem == "amount":
        mapping["amount_widget_id"] = ""
    elif problem == "attachments":
        mapping["attachment_widget_ids"] = ["same", "same"]
    elif problem == "labels":
        mapping["field_labels"] = {"amount": 4}
    elif problem == "unknown":
        mapping["amount_wiget_id"] = "typo"
    else:
        mapping["payment_details_widget_id"] = "details"
    with pytest.raises(VerificationError, match="fields_unconfirmed"):
        services.check_finance_approval_readiness()
    assert not FeishuSyncConfig.objects.exists()


def test_command_defaults_to_preview_and_requires_explicit_apply(setup):
    output = io.StringIO()
    call_command(
        "initialize_feishu_finance_approvals",
        confirmed_by=setup[0].pk,
        login_user_id=setup[1].pk,
        company_id=setup[2].pk,
        stdout=output,
    )
    assert '"state": "PREVIEW"' in output.getvalue()
    assert not FeishuSyncConfig.objects.exists()
    output = io.StringIO()
    call_command(
        "initialize_feishu_finance_approvals",
        confirmed_by=setup[0].pk,
        login_user_id=setup[1].pk,
        company_id=setup[2].pk,
        apply=True,
        stdout=output,
    )
    assert '"state": "CREATED"' in output.getvalue()
    assert (
        "setup-tenant" not in output.getvalue() and "private-setup-secret" not in output.getvalue()
    )


def test_initialization_command_reports_safe_permission_error(setup):
    with pytest.raises(CommandError, match="finance_approval_configuration_forbidden"):
        call_command(
            "initialize_feishu_finance_approvals",
            confirmed_by=setup[1].pk,
            login_user_id=setup[1].pk,
            company_id=setup[2].pk,
            apply=True,
        )
    assert not FeishuSyncConfig.objects.exists()


def test_apply_command_refuses_pending_migrations_without_writes(setup, monkeypatch):
    from modules.integration.management.commands import (
        initialize_feishu_finance_approvals as command,
    )

    executor = Mock()
    executor.migration_plan.return_value = [(Mock(), False)]
    monkeypatch.setattr(command, "MigrationExecutor", lambda _: executor)
    with pytest.raises(CommandError, match="migrations_required"):
        call_command(
            "initialize_feishu_finance_approvals",
            confirmed_by=setup[0].pk,
            login_user_id=setup[1].pk,
            company_id=setup[2].pk,
            apply=True,
        )
    assert not FeishuTenant.objects.exists()


def test_disabled_listener_can_be_checked_without_connection_or_business_reads(setup, monkeypatch):
    initialize(setup, apply=True)
    listener = Mock(side_effect=AssertionError("preflight must not connect"))
    monkeypatch.setattr(
        "modules.integration.feishu.finance_approval_websocket.run_finance_approval_listener",
        listener,
    )
    output = io.StringIO()
    call_command("listen_feishu_finance_approvals", check=True, stdout=output)
    assert "listener_enabled=false" in output.getvalue()
    assert "external_subscription_verified=false" in output.getvalue()
    assert "setup-tenant" not in output.getvalue()
    listener.assert_not_called()
    assert not FinanceApprovalRecord.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_concurrent_initialization_creates_one_configuration_and_one_audit(setup):
    def apply_once(_):
        close_old_connections()
        try:
            return initialize(setup, apply=True)["state"]
        finally:
            connection.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        states = list(pool.map(apply_once, range(2)))
    assert sorted(states) == ["CREATED", "UNCHANGED"]
    assert FeishuTenant.objects.count() == FeishuSyncConfig.objects.count() == 1
    assert BusinessOperation.objects.count() == 1
