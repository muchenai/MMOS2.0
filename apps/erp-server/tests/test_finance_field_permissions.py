"""Finance grants are ordinary IAM sources, intersected independently per field."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.iam import services
from modules.iam.models import AuthorizationBinding, LoginGrant, PermissionScope, RoleProfile, User
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process

pytestmark = pytest.mark.django_db


def field_code(resource, field, action="view"):
    return f"iam.fin_{resource}_{field}_{action}"


@pytest.fixture
def actor_pair(settings):
    activate_granular_permissions()
    return create_ready_actor(settings, suffix="finance-fields")


def test_public_finance_services_exist():
    for name in (
        "finance_authorization",
        "finance_workspace_allowed",
        "require_finance_workspace",
        "finance_field_access",
        "require_finance_fields",
    ):
        assert callable(getattr(services, name, None)), name


def test_other_project_amount_is_not_inherited_from_basic_all(actor_pair, settings):
    actor, person = actor_pair
    _, other = create_ready_actor(settings, suffix="finance-other")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("invoice", "invoice_no"))
    grant_operation(person, field_code("invoice", "amount"), "self")
    context = services.finance_authorization(actor)
    access = services.finance_field_access(
        actor, "invoice", owner_person_id=other.pk, context=context
    )
    assert access["invoice_no"]["read"] == "full"
    assert access["amount"]["read"] == "hidden"
    assert (
        services.finance_field_access(actor, "invoice", owner_person_id=person.pk, context=context)[
            "amount"
        ]["read"]
        == "full"
    )
    assert (
        services.finance_field_access(actor, "invoice", context=context)["amount"]["read"]
        == "hidden"
    )


def test_workspace_gate_applies_to_invoice_fields_but_not_customer_fields(actor_pair):
    actor, person = actor_pair
    grant_operation(person, field_code("customer", "customer_name"))
    grant_operation(person, field_code("invoice", "invoice_no"))
    assert not services.finance_workspace_allowed(actor)
    with pytest.raises(PermissionDenied):
        services.require_finance_workspace(actor)
    assert services.finance_field_access(actor, "customer")["customer_name"]["read"] == "full"
    assert services.finance_field_access(actor, "invoice")["invoice_no"]["read"] == "hidden"
    grant_operation(person, "iam.access_finance")
    assert services.finance_workspace_allowed(actor)
    assert services.finance_field_access(actor, "customer")["taxpayer_id"]["read"] == "hidden"
    grant_operation(person, "iam.access_finance", effect="deny")
    assert not services.finance_workspace_allowed(actor)
    assert services.finance_field_access(actor, "customer")["customer_name"]["read"] == "full"
    assert services.finance_field_access(actor, "invoice")["invoice_no"]["read"] == "hidden"


def test_full_only_deny_retains_explicit_mask_but_ordinary_read_deny_blocks_both(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    for action in ("view", "mask", "edit"):
        grant_operation(person, field_code("customer", "taxpayer_id", action))
    assert services.finance_field_access(actor, "customer")["taxpayer_id"] == {
        "read": "full",
        "editable": True,
        "exportable": False,
    }
    grant_operation(person, field_code("customer", "taxpayer_id"), effect="deny")
    assert services.finance_field_access(actor, "customer")["taxpayer_id"] == {
        "read": "masked",
        "editable": False,
        "exportable": False,
    }
    grant_operation(person, field_code("customer", "taxpayer_id", "mask"), effect="deny")
    assert services.finance_field_access(actor, "customer")["taxpayer_id"]["read"] == "hidden"


def test_scope_denies_and_unknown_owner_fail_closed(actor_pair, settings):
    actor, person = actor_pair
    _, other = create_ready_actor(settings, suffix="finance-deny-other")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("invoice", "amount"))
    grant_operation(person, field_code("invoice", "amount"), "self", effect="deny")
    assert (
        services.finance_field_access(actor, "invoice", owner_person_id=other.pk)["amount"]["read"]
        == "full"
    )
    for owner in (None, person.pk):
        assert (
            services.finance_field_access(actor, "invoice", owner_person_id=owner)["amount"]["read"]
            == "hidden"
        )


def test_edit_requires_full_read_and_unknown_fields_are_denied(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("cash", "income", "edit"))
    with pytest.raises(PermissionDenied):
        services.require_finance_fields(actor, "cash", ["income"])
    grant_operation(person, field_code("cash", "income"))
    services.require_finance_fields(actor, "cash", ["income"])
    for resource, fields, action in (
        ("cash", ["future_field"], "edit"),
        ("future", ["income"], "view"),
        ("cash", ["income"], "future"),
    ):
        with pytest.raises(PermissionDenied):
            services.require_finance_fields(actor, resource, fields, action=action)


def test_derived_net_requires_its_own_grant_and_both_inputs(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("cash_overview", "income"))
    grant_operation(person, field_code("cash_overview", "net"))
    assert services.finance_field_access(actor, "cash_overview")["net"]["read"] == "hidden"
    grant_operation(person, field_code("cash_overview", "expense"))
    assert services.finance_field_access(actor, "cash_overview")["net"]["read"] == "full"


def test_role_membership_validity_and_role_permission_membership_are_live(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    permission = Permission.objects.get(codename="fin_invoice_amount_view")
    role = RoleProfile.objects.create(group=Group.objects.create(name="finance field role"))
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="test"
    )
    scope = PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "hidden"
    role.permissions.add(permission)
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "full"
    scope.valid_until = timezone.now() - timedelta(seconds=1)
    scope.save()
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "hidden"
    scope.valid_until = None
    scope.save()
    binding.valid_from = timezone.now() + timedelta(days=1)
    binding.save()
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "hidden"
    binding.valid_from = None
    binding.save()
    role.is_active = False
    role.save()
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "hidden"


@pytest.mark.parametrize(
    "change", ["inactive", "integration", "grant_disabled", "person_inactive", "legacy_source"]
)
def test_current_identity_and_source_validity_are_required(actor_pair, change):
    actor, person = actor_pair
    source = grant_operation(person, "iam.access_finance")
    if change == "inactive":
        User.objects.filter(pk=actor.pk).update(is_active=False)
    elif change == "integration":
        actor.set_unusable_password()
        User.objects.filter(pk=actor.pk).update(
            is_integration_principal=True, password=actor.password
        )
        actor.is_superuser = True
    elif change == "grant_disabled":
        LoginGrant.objects.filter(user=actor).update(is_active=False)
    elif change == "person_inactive":
        type(person).objects.filter(pk=person.pk).update(status="INACTIVE")
    else:
        source.is_legacy_source = True
        source.save()
    assert not services.finance_workspace_allowed(actor)


def test_tampered_actor_cannot_impersonate_superuser_or_reuse_other_context(actor_pair):
    actor, person = actor_pair
    actor.is_superuser = True
    assert not services.finance_workspace_allowed(actor)
    admin = User.objects.create(username="finance-real-admin", is_superuser=True)
    context = services.finance_authorization(admin)
    assert services.finance_workspace_allowed(admin, context=context)
    assert not services.finance_workspace_allowed(actor, context=context)
    assert not services.finance_workspace_allowed(SimpleNamespace(pk=admin.pk, is_superuser=True))


def test_context_is_call_local_and_prevents_field_or_row_query_growth(
    actor_pair, django_assert_num_queries
):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    source = grant_operation(person, field_code("invoice", "amount"))
    context = services.require_finance_workspace(actor)
    with django_assert_num_queries(0):
        for owner in range(20):
            assert (
                services.finance_field_access(
                    actor, "invoice", owner_person_id=owner, context=context
                )["amount"]["read"]
                == "full"
            )
    source.delete()
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "hidden"


def test_legacy_keeps_complete_domain_authorization_without_granular_fallback(actor_pair):
    from modules.iam.models import BusinessPermissionCutover

    actor, _ = actor_pair
    actor.user_permissions.add(Permission.objects.get(codename="view_settlement_invoice"))
    assert not services.finance_workspace_allowed(actor)
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    assert services.finance_workspace_allowed(actor)
    assert services.finance_field_access(actor, "invoice")["amount"]["read"] == "full"


@pytest.mark.parametrize("superuser", [False, True])
def test_trusted_resignation_cutoff_denies_stale_actor_even_before_worker(
    request, settings, monkeypatch, superuser
):
    from modules.hr.models import PersonnelChange

    pipeline = request.getfixturevalue("lifecycle_pipeline")
    settings.FEISHU_ALLOWED_TENANT_KEYS = [pipeline["grant"].tenant_key]
    settings.FEISHU_CLIENT_ID = pipeline["config"].app_id
    actor = pipeline["user"]
    User.objects.filter(pk=actor.pk).update(is_superuser=superuser)
    grant_operation(pipeline["person"], "iam.access_finance")
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.access_cutoff_at - timedelta(seconds=1))
    assert services.finance_workspace_allowed(actor)
    monkeypatch.setattr(timezone, "now", lambda: change.access_cutoff_at)
    assert not services.finance_workspace_allowed(actor)


def test_registry_metadata_registration_and_contract_slots_are_complete():
    from modules.iam.finance_field_catalog import (
        CONTRACT_FIELD_KEYS,
        FINANCE_FIELDS,
        FINANCE_PERMISSION_CODES,
    )
    from modules.iam.permission_catalog import BUSINESS_CATALOG, catalog_items
    from modules.iam.use_cases.permission_conversion import MANUAL_ONLY_OPERATIONS
    from modules.integration.use_cases.contract_fields import CONTRACT_FIELDS

    assert set(FINANCE_FIELDS) == {
        "customer",
        "cash",
        "bank",
        "cash_overview",
        "cash_balance",
        "invoice",
        "receipt",
        "receivable",
        "contract",
        "finance_approval",
        "position_cost",
    }
    assert set(CONTRACT_FIELD_KEYS) == set(CONTRACT_FIELDS)
    assert len(CONTRACT_FIELD_KEYS) == len(set(CONTRACT_FIELD_KEYS.values())) == 40
    assert set(CONTRACT_FIELD_KEYS.values()) <= set(FINANCE_FIELDS["contract"])
    assert BUSINESS_CATALOG.keys() >= FINANCE_PERMISSION_CODES
    assert FINANCE_PERMISSION_CODES <= MANUAL_ONLY_OPERATIONS
    permissions = Permission.objects.filter(
        content_type__app_label="iam",
        codename__in=[code.split(".")[1] for code in FINANCE_PERMISSION_CODES],
    )
    assert permissions.count() == len(FINANCE_PERMISSION_CODES)
    assert not any("edit" in f.actions for f in FINANCE_FIELDS["contract"].values())
    assert not any("edit" in f.actions for f in FINANCE_FIELDS["finance_approval"].values())
    assert all("export" not in f.actions for f in FINANCE_FIELDS["cash"].values())
    item = next(row for row in catalog_items() if row["code"] == field_code("invoice", "amount"))
    assert (item["finance_resource"], item["finance_field"], item["finance_action"]) == (
        "invoice",
        "amount",
        "view",
    )


def test_frozen_registration_is_additive_without_granting_sources(actor_pair):
    from importlib import import_module

    from django.apps import apps
    from django.db import connection
    from ninja.errors import HttpError

    from modules.iam.models import AuthorizationRevision

    actor, person = actor_pair
    source = grant_operation(person, "annotation.view_settlement_invoice", "self")
    before = list(PermissionScope.objects.values())
    admin = User.objects.create(username="finance-migration-admin", is_superuser=True)
    data = {"kind": "role", "name": "before-finance-registration", "reason": "test"}
    preview = services.authorization_preview(admin, data)
    migration = import_module("modules.iam.migrations.0034_resolution_evidence_original")
    original = import_module("modules.iam.migrations.0033_finance_resolution_fields")
    assert set(migration.PERMISSIONS) - set(original.PERMISSIONS) == {
        ("fin_receipt_resolution_evidence_url_export", "回款 · 差额处理证据链接 · 原件访问")
    }
    merged = import_module("modules.iam.migrations.0035_merge_finance_and_diagnostics")
    # The newest migration that rewrites RoleProfile permissions (bank fields, 25a03ffa).
    latest = import_module("modules.iam.migrations.0042_bank_permissions")
    assert (
        list(RoleProfile._meta.permissions) == latest.Migration.operations[0].options["permissions"]
    )
    assert set(merged.PERMISSIONS) <= set(RoleProfile._meta.permissions)
    assert set(merged.PERMISSIONS) - set(migration.PERMISSIONS) == {
        ("view_system_status", "查看系统运行状态"),
        ("diagnose_object_permissions", "诊断对象操作权限（仅超级管理员）"),
    }
    existing_ids = dict(
        Permission.objects.filter(content_type__app_label="iam").values_list("codename", "pk")
    )
    migration.register(apps, SimpleNamespace(connection=connection))
    assert list(PermissionScope.objects.values()) == before
    assert (
        dict(Permission.objects.filter(content_type__app_label="iam").values_list("codename", "pk"))
        == existing_ids
    )
    assert not RoleProfile.objects.exists()
    assert PermissionScope.objects.get(pk=source.pk).permission_id == source.permission_id
    assert AuthorizationRevision.objects.get(pk=1).version == preview["revision"] + 1
    assert not services.finance_workspace_allowed(actor)
    with pytest.raises(HttpError) as error:
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert error.value.status_code == 409


def test_field_dependency_graph_is_finite_and_metadata_preserves_existing_properties():
    from modules.iam.authorization_schemas import AuthorizationCatalogItem
    from modules.iam.finance_field_catalog import FINANCE_FIELDS
    from modules.iam.permission_catalog import catalog_items

    def visit(resource, fields, key, path=()):
        assert key in fields, (resource, key)
        assert key not in path, (resource, path, key)
        for dependency in fields[key].dependencies:
            visit(resource, fields, dependency, (*path, key))

    for resource, fields in FINANCE_FIELDS.items():
        for key, field in fields.items():
            visit(resource, fields, key)
            assert len(field.actions) == len(set(field.actions))
            assert set(field.original_dependencies) <= fields.keys()
            assert set(field.full_grant_dependencies) <= fields.keys()
    items = {row["code"]: AuthorizationCatalogItem.model_validate(row) for row in catalog_items()}
    assert items["annotation.view_project"].finance_field is None
    assert items[field_code("customer", "taxpayer_id", "mask")].finance_action == "mask"
    assert "iam.access_finance" in items[field_code("invoice", "amount", "edit")].dependencies
    assert (
        field_code("contract", "terms") in items[field_code("contract", "ai_result")].dependencies
    )
    assert (
        field_code("invoice", "amount")
        in items[field_code("invoice", "available_amount")].dependencies
    )
    assert (
        field_code("contract", "terms")
        not in items[field_code("contract", "party_a_bank", "mask")].dependencies
    )


def test_original_access_requires_complete_content_and_export_grant(actor_pair):
    from modules.iam.finance_field_catalog import FINANCE_FIELDS

    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    for field in FINANCE_FIELDS["contract"]:
        grant_operation(person, field_code("contract", field))
    grant_operation(person, field_code("contract", "scan", "export"))
    assert services.finance_field_access(actor, "contract")["scan"]["exportable"]
    grant_operation(person, field_code("contract", "party_a_bank"), effect="deny")
    assert not services.finance_field_access(actor, "contract")["scan"]["exportable"]


@pytest.mark.parametrize(
    "hidden_field", ["terms", "subject", "reason", "source_entry_url", "party_a_bank", "ai_result"]
)
def test_opaque_contract_text_cannot_copy_an_explicitly_hidden_contract_fact(
    actor_pair, hidden_field
):
    from modules.iam.finance_field_catalog import FINANCE_FIELDS

    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    for key in FINANCE_FIELDS["contract"]:
        grant_operation(person, field_code("contract", key))
    before = services.finance_field_access(actor, "contract")
    assert before["ai_result"]["read"] == before["terms"]["read"] == "full"
    grant_operation(person, field_code("contract", hidden_field), effect="deny")
    access = services.finance_field_access(actor, "contract")
    assert access["name"]["read"] == "full"
    for key in (
        "ai_result",
        "terms",
        "reason",
        "subject",
        "processing_error",
        "scan",
        "party_a_bank",
    ):
        assert access[key]["read"] == "hidden", (hidden_field, key)


def test_opaque_bank_mask_is_safe_without_other_contract_full_grants(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("contract", "party_a_bank"))
    grant_operation(person, field_code("contract", "party_a_bank", "mask"))
    access = services.finance_field_access(actor, "contract")
    assert access["party_a_bank"]["read"] == "masked"
    assert services.mask_finance_value("contract", "party_a_bank", "terms copied here") == "***"


def test_invoice_candidate_amount_requires_canonical_amount_for_the_same_owner(
    actor_pair, settings
):
    actor, person = actor_pair
    _, other = create_ready_actor(settings, suffix="candidate-amount-other")
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("invoice", "available_amount"))
    grant_operation(person, field_code("invoice", "amount"), "self")
    for owner in (None, other.pk):
        assert (
            services.finance_field_access(actor, "invoice", owner_person_id=owner)[
                "available_amount"
            ]["read"]
            == "hidden"
        )
    assert (
        services.finance_field_access(actor, "invoice", owner_person_id=person.pk)[
            "available_amount"
        ]["read"]
        == "full"
    )
    grant_operation(person, field_code("invoice", "amount"), "self", effect="deny")
    assert (
        services.finance_field_access(actor, "invoice", owner_person_id=person.pk)[
            "available_amount"
        ]["read"]
        == "hidden"
    )


def test_masking_returns_sanitized_value_without_mutating_or_retaining_raw():
    from modules.iam.finance_field_catalog import mask_finance_value

    raw = {"taxpayer_id": "91330100123456789X"}
    assert mask_finance_value("customer", "taxpayer_id", raw["taxpayer_id"]) == "**************789X"
    assert raw == {"taxpayer_id": "91330100123456789X"}
    assert mask_finance_value("customer", "taxpayer_id", {"nested": raw}) is None
    assert mask_finance_value("invoice", "amount", "1234.56") is None


def test_read_only_source_fields_do_not_advertise_edits_and_banks_have_safe_mask():
    from modules.iam.finance_field_catalog import FINANCE_FIELDS, mask_finance_value

    for key in ("category", "object_key", "is_opening"):
        assert "edit" not in FINANCE_FIELDS["cash"][key].actions
    assert "edit" in FINANCE_FIELDS["cash"]["receivable_id"].actions
    assert "mask" in FINANCE_FIELDS["contract"]["party_a_bank"].actions
    assert mask_finance_value("contract", "party_a_bank", "甲公司 622212345678 银行开户行") == "***"
    assert mask_finance_value("contract", "party_a_bank", ["622212345678"]) is None


def test_unsupported_mask_action_is_rejected_even_with_complete_read(actor_pair):
    actor, person = actor_pair
    grant_operation(person, "iam.access_finance")
    grant_operation(person, field_code("invoice", "amount"))
    with pytest.raises(PermissionDenied):
        services.require_finance_fields(actor, "invoice", ["amount"], action="mask")


def test_finance_exception_preview_is_atomic_and_save_audits_every_scope(actor_pair):
    from modules.audit.models import BusinessOperation

    _, person = actor_pair
    admin = User.objects.create(username="finance-exception-admin", is_superuser=True)
    data = {
        "kind": "exception",
        "person_id": person.pk,
        "effect": "deny",
        "reason": "禁止查看税号",
        "valid_from": timezone.now() - timedelta(hours=1),
        "valid_until": timezone.now() + timedelta(days=1),
        "scopes": [
            {"permission_code": field_code("customer", "taxpayer_id", action), "scope": "all"}
            for action in ("view", "mask")
        ],
    }
    count = PermissionScope.objects.count()
    preview = services.authorization_preview(admin, data)
    assert PermissionScope.objects.count() == count
    assert not BusinessOperation.objects.filter(action="authorization.changed").exists()
    result = services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    saved = list(PermissionScope.objects.filter(person=person))
    assert len(saved) == 2
    assert result["id"] == min(s.pk for s in saved)
    assert all(s.effect == "deny" and s.reason == data["reason"] for s in saved)
    assert all(
        s.valid_from == data["valid_from"] and s.valid_until == data["valid_until"] for s in saved
    )
    audit = BusinessOperation.objects.get(action="authorization.changed")
    assert len(audit.after["configuration"]["exceptions"]) == 2


@pytest.mark.parametrize("kind", ["unrelated", "duplicate", "edit", "too_many"])
def test_finance_batch_exception_does_not_widen_other_editor_contracts(actor_pair, kind):
    from ninja.errors import HttpError

    _, person = actor_pair
    admin = User.objects.create(username="finance-invalid-batch-admin", is_superuser=True)
    scopes = [
        {"permission_code": field_code("customer", "taxpayer_id", action), "scope": "all"}
        for action in ("view", "mask")
    ]
    data = {
        "kind": "exception",
        "person_id": person.pk,
        "effect": "deny",
        "reason": "test",
        "scopes": scopes,
    }
    if kind == "unrelated":
        scopes[1]["permission_code"] = "annotation.view_project"
    elif kind == "duplicate":
        scopes[1] = dict(scopes[0])
    elif kind == "edit":
        data["id"] = grant_operation(person, scopes[0]["permission_code"]).pk
    else:
        data["scopes"] = scopes * 251
    before = PermissionScope.objects.count()
    with pytest.raises(HttpError) as error:
        services.authorization_preview(admin, data)
    assert error.value.status_code == 422
    assert PermissionScope.objects.count() == before


def test_finance_exception_stale_preview_and_audit_failure_never_partially_save(
    actor_pair, monkeypatch
):
    from ninja.errors import HttpError

    from modules.iam.models import AuthorizationRevision
    from modules.iam.use_cases import authorization

    _, person = actor_pair
    admin = User.objects.create(username="finance-stale-batch-admin", is_superuser=True)
    data = {
        "kind": "exception",
        "person_id": person.pk,
        "reason": "test",
        "scopes": [
            {"permission_code": field_code("customer", "taxpayer_id", action), "scope": "all"}
            for action in ("view", "mask")
        ],
    }
    preview = services.authorization_preview(admin, data)
    revision = AuthorizationRevision.objects.get(pk=1)
    revision.version += 1
    revision.save()
    with pytest.raises(HttpError) as error:
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert error.value.status_code == 409
    assert not PermissionScope.objects.filter(person=person).exists()
    preview = services.authorization_preview(admin, data)

    def unavailable_audit(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(authorization, "record_business_operation", unavailable_audit)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.authorization_save(admin, {**data, "preview_token": preview["preview_token"]})
    assert not PermissionScope.objects.filter(person=person).exists()
