"""Actual legacy settlement abilities survive protected, source-preserving conversion."""

from datetime import timedelta

import pytest
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.utils import timezone
from ninja.errors import HttpError
from tests.test_permission_conversion import apply, perm, preview, role_source

from granular_helpers import attach_company_fixture, create_ready_actor, grant_operation
from granular_settlement_helpers import create_settlement_context
from modules.annotation import services as annotation
from modules.hr.models import EmploymentAssignment
from modules.iam import services
from modules.iam.models import (
    BusinessPermissionCutover,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
)
from modules.iam.use_cases.permission_conversion import mapped_operations

pytestmark = pytest.mark.django_db

READS = {
    "annotation.view_settlement_summary",
    "annotation.view_settlement_invoice",
    "annotation.view_settlement_receipt",
    "annotation.view_settlement_receivable",
}
INVOICE = {"annotation.create_settlement_invoice", "annotation.reverse_settlement_invoice"}
RECEIPT = {
    "annotation.create_settlement_receipt",
    "annotation.allocate_settlement_receipt",
    "annotation.reverse_settlement_receipt",
    "annotation.reverse_settlement_allocation",
}
MANAGER = {
    "annotation.approve_acceptance",
    "annotation.return_acceptance",
    "annotation.pause_project_execution",
    "annotation.resume_project_execution",
}
REVIEW = {"annotation.approve_acceptance", "annotation.return_acceptance"}
OLD_MANAGER = {
    "annotation.manage_all_projects": "all",
    "annotation.view_quotation": "all",
    "annotation.change_quotation": "all",
}


@pytest.fixture
def admin():
    return User.objects.create(username="settlement-converter", is_superuser=True)


@pytest.fixture
def ctx(settings):
    result = create_settlement_context(settings)
    result.batch.workflow_version = 2
    result.batch.save(update_fields=["workflow_version"])
    BusinessPermissionCutover.objects.filter(pk=1).update(mode="LEGACY")
    PermissionScope.objects.all().delete()
    return result


def test_financial_view_mapping_preserves_scope_and_no_writes():
    assert set(mapped_operations("annotation.view_settlement", "self", "allow")) == {
        ("annotation.view_settlement_summary", "self"),
        ("annotation.view_settlement_invoice", "self"),
        ("annotation.view_settlement_receipt", "self"),
        ("annotation.view_settlement_receivable", "self"),
    }


@pytest.mark.parametrize("source", ["group", "role"])
@pytest.mark.parametrize(
    "finance,writes", [(None, set()), ("manage_settlement", INVOICE), ("record_receipt", RECEIPT)]
)
def test_narrower_legacy_project_read_blocks_widening_ledger_conversion(
    admin, ctx, source, finance, writes
):
    # 开票、回款台账不再与查看项目取交集（FIN-019）。这个旧来源在 LEGACY 下只能读本人项目的台账，
    # 按原范围转换会扩大到全部项目，所以预检必须阻止切换，而不是悄悄放大授权。
    codes = {
        "annotation.view_project": "self",
        "annotation.view_settlement": "all",
        "annotation.view_quotation": "self",
    }
    if finance:
        codes["annotation." + finance] = "all"
    if source == "role":
        role_source(ctx.person, codes)
    else:
        group = Group.objects.create(name="actual-financial-group")
        group.permissions.set([perm(code) for code in codes])
        ctx.actor.groups.add(group)
    assert (
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)["project_id"]
        == ctx.project.pk
    )
    before = list(PermissionScope.objects.values())
    report = preview(admin)
    ledger = READS - {"annotation.view_settlement_summary"}
    widened = {row["permission_code"] for row in report["blocked_reasons"]}
    assert widened == ledger | writes
    assert all(
        (row["before"], row["after"]) == ("self", "all") for row in report["blocked_reasons"]
    )
    comparison = next(row for row in report["comparisons"] if row["user_id"] == ctx.actor.pk)
    assert all(comparison["before"][code] == "self" for code in READS | writes)
    assert all(comparison["before"][code] == "none" for code in (INVOICE | RECEIPT) - writes)
    assert list(PermissionScope.objects.values()) == before
    with pytest.raises(HttpError) as error:
        apply(admin, report)
    assert error.value.status_code == 409
    assert list(PermissionScope.objects.values()) == before
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    assert (
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)["project_id"]
        == ctx.project.pk
    )


def test_pm_public_acceptance_edit_survives_without_manager_or_finance(admin, ctx):
    role_source(
        ctx.person,
        {
            "annotation.view_project": "self",
            "annotation.change_project": "self",
            "annotation.view_quotation": "self",
            "annotation.change_quotation": "self",
        },
    )
    report = preview(admin)
    assert report["blocked_reasons"] == []
    apply(admin, report)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_edit"] is True
    assert all(
        not services.business_has_permission(ctx.actor, code)
        for code in REVIEW | READS | INVOICE | RECEIPT
    )
    assert (
        services.business_permission_scope(ctx.actor, "annotation.pause_project_execution")
        == "self"
    )


def _submit(ctx):
    from modules.approval.services import open_business_task

    ctx.batch.workflow_version = 2
    ctx.batch.status = "SUBMITTED"
    ctx.batch.acceptance_no = ctx.batch.acceptance_no or f"YSC{ctx.batch.pk:06d}"
    ctx.batch.tax_basis = "EXCLUSIVE"
    ctx.batch.submitted_by = ctx.other
    ctx.batch.submission_number = 1
    ctx.batch.period_start = timezone.localdate()
    ctx.batch.period_end = timezone.localdate()
    ctx.batch.save(
        update_fields=[
            "workflow_version",
            "status",
            "acceptance_no",
            "tax_basis",
            "submitted_by",
            "submission_number",
            "period_start",
            "period_end",
        ]
    )
    open_business_task(
        approval_type="PROJECT_ACCEPTANCE",
        object_type="acceptance_batch",
        object_id=ctx.batch.pk,
        initiator_id=ctx.other.pk,
        round=1,
        snapshot={},
    )


def _review_phases(report, actor):
    comparison = next(row for row in report["comparisons"] if row["user_id"] == actor.pk)
    return {
        phase: {code: comparison[phase][code] for code in REVIEW} for phase in ("before", "after")
    }


def _approve(ctx, reason):
    return annotation.acceptance_review(
        ctx.actor,
        ctx.batch.pk,
        {"version": 1, "approve": True, "reason": reason, "tax_basis": "EXCLUSIVE"},
    )


def test_manager_without_pmo_policy_role_does_not_gain_acceptance_review(admin, ctx):
    # 自 44107a86 起旧运行时验收审核/退回另需 PMO 审核策略资格；转换不得放宽。
    role_source(ctx.person, OLD_MANAGER)
    _submit(ctx)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is False
    assert not services.project_reviewer_eligible(ctx.actor)
    report = preview(admin)
    assert report["blocked_reasons"] == []
    assert _review_phases(report, ctx.actor) == {
        phase: dict.fromkeys(REVIEW, "none") for phase in ("before", "after")
    }
    apply(admin, report)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is False
    assert not any(services.business_has_permission(ctx.actor, code) for code in REVIEW)
    assert all(services.business_has_permission(ctx.actor, code) for code in MANAGER - REVIEW)
    assert all(
        not services.business_has_permission(ctx.actor, code) for code in READS | INVOICE | RECEIPT
    )
    with pytest.raises(PermissionDenied):
        _approve(ctx, "非 PMO 管理人")


@pytest.mark.parametrize("layout", ["same_role", "separate_role"])
def test_pmo_policy_reviewer_keeps_acceptance_review(admin, ctx, layout):
    # 审核人绑定只匹配有公司的当前任职。
    attach_company_fixture(ctx.person)
    role = RoleProfile.objects.create(group=Group.objects.create(name=f"pmo-review-{layout}"))
    services.initialize_pmo_policy(
        department_id=ctx.person.organization_id, role_id=role.pk, actor=admin
    )
    if layout == "separate_role":
        # 策略角色只提供审核资格，管理组合来自另一角色。
        role.permissions.clear()
        PermissionScope.objects.filter(binding__role=role).delete()
        role_source(ctx.person, OLD_MANAGER)
    _submit(ctx)
    assert services.project_reviewer_eligible(ctx.actor)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is True
    report = preview(admin)
    assert report["blocked_reasons"] == []
    assert _review_phases(report, ctx.actor) == {
        phase: dict.fromkeys(REVIEW, "all") for phase in ("before", "after")
    }
    apply(admin, report)
    assert services.project_reviewer_eligible(ctx.actor)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is True
    assert _approve(ctx, "PMO 审核人")["status"] == "ACCEPTED"


def test_policy_role_holder_without_management_blocks_conversion(admin, ctx):
    # 复制给策略角色绑定的审核授权无法表达旧运行时的管理前提，持有人缺管理时必须阻止切换。
    role, _ = role_source(
        ctx.person, {"annotation.view_project": "self", "annotation.view_quotation": "self"}
    )
    ProjectAuthorizationPolicy.objects.create(pk=1, role=role, department=ctx.person.organization)
    _submit(ctx)
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is False
    report = preview(admin)
    assert any(
        row.get("reason") == "effective_runtime_difference"
        and row.get("user_id") == ctx.actor.pk
        and row.get("permission_code") == "annotation.approve_acceptance"
        and row.get("before") == "none"
        for row in report["blocked_reasons"]
    )
    with pytest.raises(HttpError) as refused:
        apply(admin, report)
    assert refused.value.status_code == 409
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    assert annotation.acceptance_detail(ctx.actor, ctx.batch.pk)["can_approve"] is False


@pytest.mark.parametrize(
    "denied", ["change_project", "view_settlement", "manage_settlement", "record_receipt"]
)
def test_expiring_denials_keep_independent_finance_and_manager_intersections(
    admin, ctx, denied, monkeypatch
):
    role_source(
        ctx.person,
        {
            "annotation.manage_all_projects": "all",
            "annotation.view_quotation": "all",
            "annotation.change_quotation": "all",
            "annotation.view_settlement": "all",
            "annotation.manage_settlement": "all",
            "annotation.record_receipt": "all",
        },
    )
    until = timezone.now() + timedelta(hours=1)
    grant_operation(ctx.person, "annotation." + denied, "all", effect="deny", valid_until=until)
    if denied == "change_project":
        grant_operation(
            ctx.person, "annotation.change_quotation", "all", effect="deny", valid_until=until
        )
    report = preview(admin)
    assert report["blocked_reasons"] == []
    comparison = next(row for row in report["comparisons"] if row["user_id"] == ctx.actor.pk)
    denied_codes = {
        "change_project": MANAGER,
        "view_settlement": READS | INVOICE | RECEIPT,
        "manage_settlement": INVOICE,
        "record_receipt": RECEIPT,
    }[denied]
    assert all(comparison["before"][code] == "none" for code in denied_codes)
    apply(admin, report)
    capabilities = annotation.capabilities(ctx.actor)
    assert all(capabilities["operations"][code] is False for code in denied_codes)
    monkeypatch.setattr(timezone, "now", lambda: until + timedelta(seconds=1))
    # 拒绝到期后恢复原组合；无 PMO 审核策略资格时验收审核/退回始终不可用。
    assert all(services.business_has_permission(ctx.actor, code) for code in denied_codes - REVIEW)
    assert not any(services.business_has_permission(ctx.actor, code) for code in REVIEW)


def test_temporal_department_finance_sources_revoke_on_assignment_end(admin, ctx, monkeypatch):
    until = timezone.now() + timedelta(hours=1)
    role, binding = role_source(
        ctx.person,
        {
            "annotation.view_project": "all",
            "annotation.view_quotation": "all",
            "annotation.view_settlement": "self",
            "annotation.record_receipt": "all",
        },
        target="department",
        until=until,
    )
    apply(admin, preview(admin))
    assert (
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)["project_id"]
        == ctx.project.pk
    )
    EmploymentAssignment.objects.filter(person=ctx.person).update(status="ENDED")
    assert not services.business_has_permission(ctx.actor, "annotation.create_settlement_receipt")
    assert binding.scopes.filter(is_legacy_source=True).count() == 4
    assert PermissionScope.objects.filter(person=ctx.person).count() == 0
    assert role.permissions.filter(codename="record_receipt").exists()


def test_future_finance_window_is_compared_and_preserved(admin, ctx, monkeypatch):
    start = timezone.now() + timedelta(hours=1)
    grant_operation(ctx.person, "annotation.view_project", "self")
    grant_operation(ctx.person, "annotation.view_quotation", "self")
    grant_operation(ctx.person, "annotation.view_settlement", "self", valid_from=start)
    grant_operation(ctx.person, "annotation.manage_settlement", "all")
    report = preview(admin)
    assert report["blocked_reasons"] == []
    assert any(
        row.get("evaluated_at") == start.isoformat()
        and row["before"]["annotation.create_settlement_invoice"] == "self"
        for row in report["comparisons"]
    )
    apply(admin, report)
    assert not services.business_has_permission(ctx.actor, "annotation.view_settlement_invoice")
    monkeypatch.setattr(timezone, "now", lambda: start)
    assert (
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)["project_id"]
        == ctx.project.pk
    )


def test_unlinked_financial_group_holder_blocks_real_apply(admin):
    actor = User.objects.create(username="unlinked-financial")
    actor.user_permissions.add(perm("annotation.view_settlement"))
    report = preview(admin)
    assert any(row.get("user_id") == actor.pk for row in report["blocked_reasons"])
    with pytest.raises(HttpError):
        apply(admin, report)


def test_empty_conversion_is_ready_and_replay_never_regrants_revoked_finance(admin, settings):
    actor, person = create_ready_actor(settings)
    report = preview(admin)
    assert report["converter_coverage"]["missing_operations"] == []
    assert report["blocked_reasons"] == []
    role_source(
        person,
        {
            "annotation.view_project": "all",
            "annotation.view_settlement": "all",
            "annotation.view_quotation": "all",
        },
    )
    report = preview(admin)
    result = apply(admin, report)
    PermissionScope.objects.filter(
        is_legacy_source=False, permission=perm("annotation.view_settlement_invoice")
    ).update(is_active=False)
    assert apply(admin, report) == result
    assert not services.business_has_permission(actor, "annotation.view_settlement_invoice")


def test_lawful_nullable_legacy_project_stays_outside_public_summary_in_both_modes(admin, ctx):
    grant_operation(ctx.person, "annotation.view_project", "all")
    grant_operation(ctx.person, "annotation.view_quotation", "all")
    grant_operation(ctx.person, "annotation.view_settlement", "self")
    ctx.project.is_legacy = True
    ctx.project.pm = None
    ctx.project.requirement = None
    ctx.project.save(update_fields=["is_legacy", "pm", "requirement"])
    with pytest.raises(Http404):
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)
    report = preview(admin)
    assert report["blocked_reasons"] == []
    apply(admin, report)
    with pytest.raises(Http404):
        annotation.project_settlement_summary(ctx.actor, ctx.project.pk)


@pytest.mark.parametrize("phase", ["legacy", "converted"])
def test_converted_roles_read_historical_invoices_without_reviving_old_writes_or_cash_authority(
    admin, ctx, phase, settings, tmp_path
):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from tests.test_controlled_files import PNG
    from tests.test_granular_settlement import invoice_data, receipt_data

    from modules.integration import services as file_services

    settings.STORAGES = {"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"}}
    settings.MEDIA_ROOT = tmp_path
    role_source(
        ctx.person,
        {
            "annotation.view_project": "all",
            "annotation.view_quotation": "all",
            "annotation.view_settlement": "all",
            "annotation.manage_settlement": "all",
            "annotation.record_receipt": "all",
        },
    )
    if phase == "converted":
        apply(admin, preview(admin))
        # Workspace and field grants are independent prerequisites, not role conversion outputs.
        from finance_test_helpers import grant_finance

        grant_finance(ctx.person, "invoice")
    ctx.project.status = "QUOTING"
    ctx.project.save(update_fields=["status"])
    ctx.invoice_file_id = file_services.upload_file(
        ctx.actor,
        ctx.project.pk,
        "INVOICE",
        SimpleUploadedFile("invoice.png", PNG, content_type="image/png"),
    ).pk
    ctx.batch.amount = "10.00"
    ctx.batch.save(update_fields=["amount"])
    assert ctx.batch.status == "DRAFT"
    with pytest.raises(HttpError) as error:
        annotation.settlement_create_invoice(ctx.actor, invoice_data(ctx))
    assert error.value.status_code == 409
    ctx.batch.status = "ACCEPTED"
    ctx.batch.save(update_fields=["status"])
    with pytest.raises(HttpError) as retired:
        annotation.settlement_create_invoice(ctx.actor, invoice_data(ctx))
    assert retired.value.status_code == 409
    from tests.legacy_invoice_helpers import seed_invoice

    assert seed_invoice(ctx.actor, invoice_data(ctx))["status"] == "ISSUED"
    # The converted historical receipt role does not grant the independent cash
    # journal authority; the retired invoice write remains blocked in both modes.
    with pytest.raises(PermissionDenied):
        annotation.settlement_create_receipt(ctx.actor, receipt_data(ctx))


@pytest.mark.parametrize("changed", ["actor", "revision", "expiry"])
def test_finance_preview_protection_refuses_stale_apply_without_source_changes(
    admin, ctx, changed, monkeypatch
):
    import time

    from modules.audit.models import BusinessOperation
    from modules.iam.models import AuthorizationRevision

    role_source(ctx.person, {"annotation.view_project": "all", "annotation.view_settlement": "all"})
    report = preview(admin)
    actor = admin
    if changed == "actor":
        actor = User.objects.create(username="other-converter", is_superuser=True)
    elif changed == "revision":
        revision = AuthorizationRevision.objects.get(pk=1)
        revision.version += 1
        revision.save(update_fields=["version"])
    else:
        future = time.time() + 301
        monkeypatch.setattr(time, "time", lambda: future)
    before = list(PermissionScope.objects.order_by("pk").values())
    with pytest.raises(HttpError):
        apply(actor, report)
    assert list(PermissionScope.objects.order_by("pk").values()) == before
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    assert not BusinessOperation.objects.filter(
        action="authorization.permissions_converted"
    ).exists()


@pytest.mark.django_db(transaction=True)
def test_converter_pg_locks_cover_live_financial_group_writes():
    from concurrent.futures import ThreadPoolExecutor

    from django.db import OperationalError, connection, connections, transaction

    from modules.iam.use_cases.permission_conversion import lock_configuration

    group = Group.objects.create(name="locked-financial-source")
    permission = perm("annotation.view_settlement")

    def attempt():
        try:
            with connection.cursor() as cursor:
                cursor.execute("SET lock_timeout = '250ms'")
            group.permissions.add(permission)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=1) as pool, transaction.atomic():
        lock_configuration()
        future = pool.submit(attempt)
        with pytest.raises(OperationalError, match="lock timeout"):
            future.result(timeout=5)
    assert not group.permissions.exists()
