"""Conversion preserves authorization sources, rather than today's role members."""

import json
from datetime import timedelta
from io import StringIO
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.core.management import call_command
from django.utils import timezone
from ninja.errors import HttpError

from granular_helpers import activate_granular_permissions, create_ready_actor, grant_operation
from modules.audit.models import BusinessOperation
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    PermissionScope,
    RoleProfile,
)
from test_approval_inbox import approval_config as approval_config
from test_approval_inbox import ingest
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process
from test_contract_projection import source as source

pytestmark = pytest.mark.django_db


def permission(code):
    app, name = code.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=name)


@pytest.fixture
def setup(settings):
    activate_granular_permissions()
    admin, _ = create_ready_actor(settings, suffix="finance-converter-admin")
    admin.is_superuser = True
    admin.save(update_fields=["is_superuser"])
    actor, person = create_ready_actor(settings, suffix="finance-converter-person")
    role = RoleProfile.objects.create(group=Group.objects.create(name="unrelated-role-name"))
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="person", person=person, reason="original binding"
    )
    return SimpleNamespace(admin=admin, actor=actor, person=person, role=role, binding=binding)


def bound(ctx, code, **values):
    ctx.role.permissions.add(permission(code))
    return PermissionScope.objects.create(
        binding=ctx.binding,
        permission=permission(code),
        scope=values.pop("scope", "all"),
        reason="original source",
        **values,
    )


def preview(ctx):
    return services.preview_finance_field_permissions(ctx.admin)


def apply(ctx):
    value = preview(ctx)
    assert value["can_apply"], value["blockers"]
    return services.apply_finance_field_permissions(
        ctx.admin, value["fingerprint"], reason="reviewed"
    )


def snapshot():
    return (
        list(PermissionScope.objects.order_by("pk").values()),
        list(RoleProfile.permissions.through.objects.order_by("pk").values()),
        list(RoleProfile.objects.order_by("pk").values("id", "version")),
        list(AuthorizationRevision.objects.values()),
        list(BusinessPermissionCutover.objects.values()),
        BusinessOperation.objects.count(),
    )


def test_public_converter_preview_is_readonly_and_preserves_sources(setup):
    ctx = setup
    start = timezone.now() + timedelta(days=3)
    ctx.binding.is_active = False
    ctx.binding.valid_from = start
    ctx.binding.save()
    source = bound(ctx, "annotation.view_cash_journal", is_active=False, valid_from=start)
    source.people.add(ctx.person)
    source.departments.add(ctx.person.organization)
    historical = grant_operation(
        ctx.person,
        "annotation.view_contracts",
        is_legacy_source=True,
        valid_until=timezone.now() - timedelta(days=2),
    )
    before = snapshot()
    value = preview(ctx)
    assert snapshot() == before
    assert value["can_apply"], value["blockers"]
    receipt = apply(ctx)
    copy = PermissionScope.objects.get(
        binding=ctx.binding, permission=permission("iam.fin_cash_history_actor_view")
    )
    assert not copy.is_active and copy.valid_from == start
    assert list(copy.people.all()) == [ctx.person]
    assert list(copy.departments.all()) == [ctx.person.organization]
    assert PermissionScope.objects.filter(
        person=ctx.person,
        permission=permission("iam.fin_contract_amount_view"),
        is_legacy_source=True,
        valid_until=historical.valid_until,
    ).exists()
    source.refresh_from_db()
    ctx.binding.refresh_from_db()
    assert not source.is_active and not ctx.binding.is_active
    assert receipt["scope_ids"]
    assert not ctx.actor.groups.exists()


def test_self_fields_remain_self_while_gate_is_all(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_receivable", scope="self")
    apply(ctx)
    assert (
        PermissionScope.objects.get(
            binding=ctx.binding, permission=permission("iam.access_finance")
        ).scope
        == "all"
    )
    own = services.finance_field_access(ctx.actor, "receivable", owner_person_id=ctx.person.pk)
    other = services.finance_field_access(ctx.actor, "receivable", owner_person_id=-1)
    assert own["amount"]["read"] == "full"
    assert other["amount"]["read"] == "hidden"
    assert not services.business_has_permission(ctx.actor, "annotation.view_project")


def test_customer_operations_convert_fields_without_granting_finance_workspace(setup):
    ctx = setup
    for code in (
        "annotation.view_customers",
        "annotation.create_customer",
        "annotation.edit_customer",
        "annotation.set_customer_status",
        "annotation.delete_customer",
    ):
        bound(ctx, code)
    value = preview(ctx)
    assert all(row["permission_code"] != "iam.access_finance" for row in value["sources"])
    assert all("iam.access_finance" not in r["permission_codes"] for r in value["role_changes"])
    apply(ctx)
    assert not services.finance_workspace_allowed(ctx.actor)
    assert not ctx.role.permissions.filter(pk=permission("iam.access_finance").pk).exists()
    access = services.finance_field_access(ctx.actor, "customer")
    assert access["customer_name"]["editable"] and access["status"]["editable"]


def test_mixed_role_only_grants_finance_within_the_finance_source_window(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    start = timezone.now() + timedelta(days=1)
    contract = bound(ctx, "annotation.view_contracts", valid_from=start)
    receipt = apply(ctx)
    gates = [
        row for row in receipt["source_mappings"] if row["permission_code"] == "iam.access_finance"
    ]
    assert [row["source_ids"] for row in gates] == [[contract.pk]]
    assert PermissionScope.objects.get(pk=gates[0]["scope_id"]).valid_from == start
    assert not services.finance_workspace_allowed(ctx.actor)
    assert services.finance_field_access(ctx.actor, "customer")["customer_name"]["read"] == "full"


def test_single_page_deny_does_not_deny_workspace_or_contract(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    bound(ctx, "annotation.view_contracts")
    denied = grant_operation(ctx.person, "annotation.view_customers", effect="deny")
    apply(ctx)
    assert services.finance_workspace_allowed(ctx.actor)
    assert services.finance_field_access(ctx.actor, "contract")["amount"]["read"] == "full"
    assert services.finance_field_access(ctx.actor, "customer")["taxpayer_id"]["read"] == "hidden"
    assert not PermissionScope.objects.filter(
        permission=permission("iam.access_finance"), effect="deny"
    ).exists()
    for action in ("view", "mask"):
        assert PermissionScope.objects.filter(
            person=ctx.person,
            permission=permission(f"iam.fin_customer_taxpayer_id_{action}"),
            effect="deny",
            valid_until=denied.valid_until,
        ).exists()


def test_bound_different_windows_block_gate_union_and_do_not_write(setup):
    ctx = setup
    now = timezone.now()
    bound(ctx, "annotation.view_cash_journal", valid_until=now + timedelta(days=1))
    bound(ctx, "annotation.view_contracts", valid_from=now + timedelta(days=2))
    before = snapshot()
    value = preview(ctx)
    assert any(
        b["kind"] == "source_collision" and b["permission_code"] == "iam.access_finance"
        for b in value["blockers"]
    )
    with pytest.raises(HttpError):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    assert snapshot() == before


def test_personal_disjoint_windows_and_expired_deny_stay_distinct(setup):
    ctx = setup
    now = timezone.now()
    grant_operation(ctx.person, "annotation.view_customers", valid_until=now + timedelta(days=1))
    contract = grant_operation(
        ctx.person, "annotation.view_contracts", valid_from=now + timedelta(days=2)
    )
    denied = grant_operation(
        ctx.person, "annotation.view_customers", effect="deny", valid_until=now - timedelta(days=1)
    )
    apply(ctx)
    gate = PermissionScope.objects.get(
        person=ctx.person, permission=permission("iam.access_finance")
    )
    assert gate.valid_from == contract.valid_from
    assert not services.finance_workspace_allowed(ctx.actor)
    assert PermissionScope.objects.filter(
        person=ctx.person,
        permission=permission("iam.fin_customer_customer_name_view"),
        effect="deny",
        valid_until=denied.valid_until,
    ).exists()


def test_invoice_original_does_not_grant_later_receivable_facts(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_invoice")
    value = preview(ctx)
    # Other evidence-link purposes can remain blocked, but invoice_file has an exact proof.
    sources = value["sources"]
    assert any(x["permission_code"] == "iam.fin_invoice_invoice_file_export" for x in sources)
    assert not any(
        x["permission_code"]
        in {
            "iam.fin_invoice_received_amount_view",
            "iam.fin_invoice_outstanding_amount_view",
            "iam.fin_invoice_receipt_status_view",
        }
        for x in sources
    )


def test_summary_cost_source_never_grants_full_history_or_originals(setup):
    ctx = setup
    bound(ctx, "payroll.view_current_position_costs")
    apply(ctx)
    access = services.finance_field_access(ctx.actor, "position_cost")
    assert access["daily_cost"]["read"] == "full"
    assert access["change_reference"]["read"] == "hidden"
    assert not access["original_file"]["exportable"]


def test_resolve_source_proves_own_url_not_cash_or_ordinary_receipt_original(setup):
    ctx = setup
    bound(ctx, "annotation.resolve_quotation_adjustment")
    apply(ctx)
    access = services.finance_field_access(ctx.actor, "receipt", owner_person_id=ctx.person.pk)
    assert access["resolution_evidence_url"]["exportable"]
    assert access["unallocated_amount"]["read"] == "full"
    assert access["cash_amount"]["read"] == "hidden"
    assert not access["evidence_url"]["exportable"]


def test_independent_quote_path_and_invoice_page_deny_block_instead_of_narrowing(setup):
    ctx = setup
    bound(ctx, "annotation.resolve_quotation_adjustment")
    denied = grant_operation(ctx.person, "annotation.view_settlement_invoice", effect="deny")
    value = preview(ctx)
    assert not value["can_apply"]
    assert any(
        b["kind"] == "alternative_path_deny" and denied.pk in b["source_ids"]
        for b in value["blockers"]
    )


def test_dormant_scope_cannot_be_activated_by_another_role_source(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    hidden = PermissionScope.objects.create(
        binding=ctx.binding, permission=permission("annotation.create_customer"), scope="all"
    )
    value = preview(ctx)
    assert any(
        b["kind"] == "dormant_source" and hidden.pk in b["source_ids"] for b in value["blockers"]
    )


def test_target_conflict_and_stale_source_are_atomic(setup):
    ctx = setup
    source = bound(ctx, "annotation.view_customers")
    value = preview(ctx)
    source.valid_until = timezone.now() + timedelta(days=2)
    source.save()
    before = snapshot()
    with pytest.raises(HttpError):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    assert snapshot() == before
    grant_operation(ctx.person, "iam.fin_customer_customer_name_view", is_active=False)
    assert any(b["kind"] == "target_conflict" for b in preview(ctx)["blockers"])


def test_receipt_replay_never_restores_revoked_grants(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    receipt = apply(ctx)
    target = PermissionScope.objects.get(pk=receipt["scope_ids"][0])
    target.is_active = False
    target.save()
    ctx.role.permissions.remove(target.permission)
    before = snapshot()
    replay = services.apply_finance_field_permissions(ctx.admin, receipt["fingerprint"])
    assert replay["already_applied"]
    assert snapshot() == before
    assert (
        BusinessOperation.objects.filter(action="authorization.finance_fields_converted").count()
        == 1
    )


def test_prior_customer_conversion_receipt_preserves_existing_finance_grant(setup):
    from modules.iam.use_cases.finance_permission_conversion import RECEIPT_KEY

    ctx = setup
    bound(ctx, "annotation.view_customers")
    gate = bound(ctx, "iam.access_finance")
    receipt = {
        "converter_version": "finance-source-paths.v2",
        "actor_id": ctx.admin.pk,
        "fingerprint": "previous-customer-conversion",
        "scope_ids": [gate.pk],
    }
    BusinessPermissionCutover.objects.filter(pk=1).update(mapping={RECEIPT_KEY: receipt})
    before = snapshot()
    assert preview(ctx)["status"] == "APPLIED"
    replay = services.apply_finance_field_permissions(ctx.admin, receipt["fingerprint"])
    assert replay["already_applied"]
    assert snapshot() == before
    assert services.finance_workspace_allowed(ctx.actor)


def test_real_superuser_is_required_including_stale_and_duck_typed_actor(setup):
    ctx = setup
    with pytest.raises(PermissionDenied):
        services.preview_finance_field_permissions(
            SimpleNamespace(pk=ctx.admin.pk, is_superuser=True)
        )
    ctx.admin.__class__.objects.filter(pk=ctx.admin.pk).update(is_superuser=False)
    with pytest.raises(PermissionDenied):
        preview(ctx)


def test_audit_failure_rolls_back_all_grants_and_receipt(setup, monkeypatch):
    from modules.iam.use_cases import finance_permission_conversion as conversion

    ctx = setup
    bound(ctx, "annotation.view_customers")
    value = preview(ctx)
    before = snapshot()

    def broken(**kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr(conversion, "record_business_operation", broken)
    with pytest.raises(RuntimeError, match="audit unavailable"):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    assert snapshot() == before


def test_command_defaults_to_preview_and_requires_reviewed_fingerprint(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    before = snapshot()
    stream = StringIO()
    call_command("refine_finance_field_permissions", actor_id=ctx.admin.pk, stdout=stream)
    value = json.loads(stream.getvalue())
    assert value["status"] == "PREVIEW"
    assert snapshot() == before
    call_command(
        "refine_finance_field_permissions",
        actor_id=ctx.admin.pk,
        apply_fingerprint=value["fingerprint"],
        reason="reviewed",
        stdout=StringIO(),
    )
    assert "finance_field_permissions_v1" in BusinessPermissionCutover.objects.get(pk=1).mapping


def test_full_finance_role_preserves_old_fields_edits_and_proven_originals(setup):
    ctx = setup
    for code in (
        "annotation.view_project",
        "annotation.view_quotation",
        "annotation.view_customers",
        "annotation.create_customer",
        "annotation.edit_customer",
        "annotation.set_customer_status",
        "annotation.view_cash_journal",
        "annotation.create_cash_entry",
        "annotation.allocate_cash_entry",
        "annotation.view_settlement_invoice",
        "annotation.view_settlement_receivable",
        "annotation.view_settlement_receipt",
        "annotation.create_settlement_invoice",
        "annotation.reverse_settlement_invoice",
        "annotation.create_settlement_receipt",
        "annotation.allocate_settlement_receipt",
        "annotation.resolve_quotation_adjustment",
        "annotation.view_contracts",
        "integration.view_finance_approval",
        "payroll.view_position_costs",
        "payroll.create_position_costs",
        "payroll.change_position_costs",
        "payroll.delete_position_costs",
        "payroll.import_position_costs",
    ):
        bound(ctx, code)
    receipt = apply(ctx)
    for resource, field in (
        ("invoice", "invoice_file"),
        ("contract", "scan"),
        ("position_cost", "original_file"),
        ("receipt", "resolution_evidence_url"),
        ("finance_approval", "attachments"),
    ):
        assert services.finance_field_access(ctx.actor, resource, owner_person_id=ctx.person.pk)[
            field
        ]["exportable"]
    assert services.finance_field_access(ctx.actor, "customer")["taxpayer_id"]["editable"]
    assert receipt["source_mappings"]


def test_full_cost_history_actor_is_not_an_import_only_fact(setup):
    ctx = setup
    bound(ctx, "payroll.view_position_costs")
    apply(ctx)
    access = services.finance_field_access(ctx.actor, "position_cost")
    assert access["actor_name"]["read"] == "full"
    assert not access["original_file"]["exportable"]


def test_same_role_all_and_self_exact_union_keeps_full_amount_without_widened_windows(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_invoice", scope="self")
    bound(ctx, "annotation.resolve_quotation_adjustment")
    value = preview(ctx)
    amount = [x for x in value["sources"] if x["permission_code"] == "iam.fin_invoice_amount_view"]
    assert len(amount) == 1 and amount[0]["scope"] == "all"
    assert len(amount[0]["source_ids"]) == 2
    assert not any(b["kind"] == "source_collision" for b in value["blockers"])


def test_opaque_receipt_original_difference_is_reported_not_granted(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_receipt")
    value = preview(ctx)
    blockers = [b for b in value["blockers"] if b["kind"] == "additional_field_prerequisite"]
    assert blockers
    assert any("iam.fin_receipt_cash_amount_view" in b["permission_codes"] for b in blockers)
    assert not any(
        x["permission_code"] == "iam.fin_receipt_cash_amount_view" for x in value["sources"]
    )


def test_unknown_owner_subtraction_difference_blocks(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_receivable")
    grant_operation(
        ctx.person, "annotation.view_settlement_receivable", scope="self", effect="deny"
    )
    value = preview(ctx)
    assert any(b["kind"] == "unknown_owner_semantics" for b in value["blockers"])


def test_company_selectors_are_preserved_without_snapshotting_role_members(setup):
    ctx = setup
    ctx.binding.target_type = "department"
    ctx.binding.department = ctx.person.organization
    ctx.binding.person = None
    ctx.binding.include_descendants = True
    ctx.binding.save()
    bound(ctx, "annotation.view_contracts")
    apply(ctx)
    assert not PermissionScope.objects.filter(person__isnull=False).exists()
    ctx.binding.refresh_from_db()
    assert ctx.binding.target_type == "department" and ctx.binding.include_descendants
    assert ctx.binding.department_id == ctx.person.organization_id


def test_deny_of_original_dependency_is_reported_for_independent_invoice_url(setup):
    ctx = setup
    bound(ctx, "annotation.view_settlement_invoice")
    bound(ctx, "annotation.view_settlement_receivable")
    denied = grant_operation(ctx.person, "annotation.view_settlement_receivable", effect="deny")
    value = preview(ctx)
    assert any(
        b["kind"] == "alternative_path_deny"
        and b["alternative_source"] == "annotation.view_settlement_invoice"
        and denied.pk in b["source_ids"]
        for b in value["blockers"]
    )


def test_separate_person_and_nonoverlapping_deny_do_not_create_false_path_conflict(setup, settings):
    ctx = setup
    _, other = create_ready_actor(settings, suffix="finance-other-deny")
    bound(ctx, "annotation.resolve_quotation_adjustment")
    grant_operation(other, "annotation.view_settlement_invoice", effect="deny")
    assert preview(ctx)["can_apply"]
    PermissionScope.objects.filter(person=other).delete()
    source = PermissionScope.objects.get(binding=ctx.binding)
    now = timezone.now()
    source.valid_from = now + timedelta(days=2)
    source.save()
    grant_operation(
        ctx.person, "annotation.view_settlement_invoice", effect="deny", valid_until=now
    )
    assert preview(ctx)["can_apply"]


def test_converted_contract_source_keeps_live_company_boundary(setup, source):
    from modules.annotation.services import apply_contract_source_row, get_contract, list_contracts
    from modules.integration.use_cases.contract_fields import field_status
    from modules.organization.models import Organization

    ctx = setup
    ctx.person.company = source.company
    ctx.person.save(update_fields=["company"])
    record = apply_contract_source_row(
        source.pk,
        "conversion-contract",
        1,
        {"合同名称": "Own company"},
        field_status(source.field_mapping),
    )
    bound(ctx, "annotation.view_contracts")
    apply(ctx)
    assert list_contracts(ctx.actor)["count"] == 1
    assert get_contract(ctx.actor, record.pk)["values"]["合同名称"] == "Own company"
    ctx.person.company = Organization.objects.create(
        organization_type="COMPANY", organization_code="conversion-other", organization_name="Other"
    )
    ctx.person.save(update_fields=["company"])
    assert list_contracts(ctx.actor)["count"] == 0
    with pytest.raises(PermissionDenied):
        get_contract(ctx.actor, record.pk)


@pytest.mark.parametrize("flag", ["is_active", "is_integration_principal"])
def test_actor_is_freshly_revalidated_before_receipt_replay(setup, flag):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    receipt = apply(ctx)
    changes = {flag: flag != "is_active"}
    if flag == "is_integration_principal":
        changes.update(is_staff=False, is_superuser=False, password="!noninteractive")
    ctx.admin.__class__.objects.filter(pk=ctx.admin.pk).update(**changes)
    with pytest.raises(PermissionDenied):
        services.apply_finance_field_permissions(ctx.admin, receipt["fingerprint"])


def test_exact_existing_copy_is_deduplicated_and_role_changes_invalidate_preview(setup):
    ctx = setup
    bound(ctx, "annotation.view_customers")
    PermissionScope.objects.create(
        binding=ctx.binding,
        permission=permission("iam.fin_customer_customer_name_view"),
        scope="all",
        reason="original source",
    )
    value = preview(ctx)
    assert value["deduplicated_count"] == 1
    ctx.role.is_active = False
    ctx.role.save(update_fields=["is_active"])
    with pytest.raises(HttpError):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    apply(ctx)
    assert (
        PermissionScope.objects.filter(
            binding=ctx.binding, permission=permission("iam.fin_customer_customer_name_view")
        ).count()
        == 1
    )


def test_read_only_preview_rejects_an_unbounded_write_plan(setup, monkeypatch):
    from modules.iam.use_cases import finance_permission_conversion as conversion

    ctx = setup
    bound(ctx, "annotation.view_customers")
    monkeypatch.setattr(conversion, "MAX_NEW_SCOPES", 2)
    value = preview(ctx)
    assert any(b["kind"] == "plan_too_large" for b in value["blockers"])
    before = snapshot()
    with pytest.raises(HttpError):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    assert snapshot() == before


def test_create_only_customer_preserves_current_customer_subject_boundary(setup):
    from modules.annotation.services import customers, save_customer

    ctx = setup
    bound(ctx, "annotation.create_customer")
    apply(ctx)
    assert not services.finance_workspace_allowed(ctx.actor)
    data = {
        "customer_name": "converted create",
        "project_prefix": "CONV",
    }
    row = save_customer(ctx.actor, data)
    assert row["customer_name"] == "converted create"
    with pytest.raises(PermissionDenied):
        customers(ctx.actor)
    for status in ("ACTIVE", "INACTIVE"):
        with pytest.raises(HttpError, match="公司主体"):
            save_customer(ctx.actor, {**data, "customer_name": "not allowed", "status": status})
    with pytest.raises(HttpError, match="公司主体"):
        save_customer(ctx.actor, {**data, "customer_full_name": "Not a customer field"})


def test_trusted_resignation_cutoff_rejects_persisted_superuser_preview(
    request, settings, monkeypatch
):
    from modules.hr.models import PersonnelChange

    activate_granular_permissions()
    pipeline = request.getfixturevalue("lifecycle_pipeline")
    settings.FEISHU_ALLOWED_TENANT_KEYS = [pipeline["grant"].tenant_key]
    settings.FEISHU_CLIENT_ID = pipeline["config"].app_id
    actor = pipeline["user"]
    actor.__class__.objects.filter(pk=actor.pk).update(is_superuser=True)
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    monkeypatch.setattr(timezone, "now", lambda: change.access_cutoff_at - timedelta(seconds=1))
    assert services.preview_finance_field_permissions(actor)["status"] == "PREVIEW"
    monkeypatch.setattr(timezone, "now", lambda: change.access_cutoff_at)
    with pytest.raises(PermissionDenied):
        services.preview_finance_field_permissions(actor)


def test_personal_windows_within_one_millisecond_remain_distinct_after_conversion(setup):
    ctx = setup
    instant = (timezone.now() + timedelta(days=1)).replace(microsecond=123100)
    windows = [
        (instant, instant.replace(microsecond=123200)),
        (instant.replace(microsecond=123300), instant.replace(microsecond=123400)),
    ]
    for start, end in windows:
        grant_operation(
            ctx.person,
            "annotation.view_contracts",
            reason="same source reason",
            valid_from=start,
            valid_until=end,
        )
    before = snapshot()
    value = preview(ctx)
    assert snapshot() == before
    for code in ("iam.access_finance", "iam.fin_contract_amount_view"):
        assert [
            (row["valid_from"], row["valid_until"])
            for row in value["sources"]
            if row["permission_code"] == code
        ] == windows
    apply(ctx)
    for code in ("iam.access_finance", "iam.fin_contract_amount_view"):
        assert (
            list(
                PermissionScope.objects.filter(person=ctx.person, permission=permission(code))
                .order_by("valid_from")
                .values_list("valid_from", "valid_until")
            )
            == windows
        )


def test_submillisecond_source_change_invalidates_fingerprint_without_revision_bump(setup):
    AuthorizationRevision.objects.get_or_create(pk=1)
    ctx = setup
    instant = (timezone.now() + timedelta(days=1)).replace(microsecond=123100)
    source = grant_operation(
        ctx.person,
        "annotation.view_customers",
        valid_from=instant,
        valid_until=instant.replace(microsecond=123200),
    )
    value = preview(ctx)
    revision = AuthorizationRevision.objects.get(pk=1).version
    PermissionScope.objects.filter(pk=source.pk).update(
        valid_until=instant.replace(microsecond=123250)
    )
    assert AuthorizationRevision.objects.get(pk=1).version == revision
    before = snapshot()
    with pytest.raises(HttpError):
        services.apply_finance_field_permissions(ctx.admin, value["fingerprint"])
    assert snapshot() == before


def test_cli_preview_displays_exact_source_microseconds(setup):
    ctx = setup
    start = (timezone.now() + timedelta(days=1)).replace(microsecond=123100)
    end = start.replace(microsecond=123200)
    grant_operation(ctx.person, "annotation.view_contracts", valid_from=start, valid_until=end)
    stream = StringIO()
    call_command("refine_finance_field_permissions", actor_id=ctx.admin.pk, stdout=stream)
    value = json.loads(stream.getvalue())
    gate = next(row for row in value["sources"] if row["permission_code"] == "iam.access_finance")
    assert gate["valid_from"] == start.isoformat(timespec="microseconds").replace("+00:00", "Z")
    assert gate["valid_until"] == end.isoformat(timespec="microseconds").replace("+00:00", "Z")


def test_cash_balance_source_converts_without_granting_balance_writes(setup):
    ctx = setup
    bound(ctx, "annotation.view_cash_balance")
    apply(ctx)
    codes = set(
        PermissionScope.objects.filter(binding=ctx.binding).values_list(
            "permission__codename", flat=True
        )
    )
    assert "fin_cash_balance_current_balance_view" in codes
    assert "fin_cash_balance_opening_amount_edit" not in codes


def test_cash_actor_deny_is_preserved_without_granting_new_actions(setup):
    ctx = setup
    grant_operation(ctx.person, "annotation.view_cash_journal", effect="deny")
    apply(ctx)
    row = PermissionScope.objects.get(
        person=ctx.person, permission=permission("iam.fin_cash_recorded_actor_view")
    )
    assert row.effect == "deny"
    assert not PermissionScope.objects.filter(
        binding=ctx.binding, permission=permission("annotation.correct_cash_entry"), effect="allow"
    ).exists()


def test_banking_fields_require_explicit_grants_after_legacy_conversion(setup):
    ctx = setup
    bound(ctx, "annotation.view_cash_journal")
    apply(ctx)
    codes = set(
        PermissionScope.objects.filter(binding=ctx.binding).values_list(
            "permission__codename", flat=True
        )
    )
    assert "fin_cash_recorded_actor_view" in codes
    assert "fin_cash_bank_account_id_edit" not in codes
    assert "fin_cash_account_balance_view" not in codes
    assert not any(code.startswith("fin_bank_") for code in codes)
