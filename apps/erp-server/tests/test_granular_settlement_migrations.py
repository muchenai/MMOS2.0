"""Upgrade both applied branches without replacing permissions or business facts."""

from datetime import date
from importlib import import_module

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor

from test_granular_settlement_catalog import DEFINITIONS, QUOTATION_AMENDMENT_SCOPES


@pytest.mark.django_db(transaction=True)
def test_pinned_main_upgrade_preserves_quote_facts_and_exact_permission_grants():
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    origin = [
        ("annotation", "0062_projectoutputconfiguration_field_mapping"),
        ("iam", "0022_register_project_group_permission"),
    ]
    try:
        executor.migrate(
            [
                ("annotation", "0049_quotation_signing_review"),
                ("iam", "0017_directory_account_confirmation"),
            ]
        )
        executor = MigrationExecutor(connection)
        executor.migrate(origin)
        executor = MigrationExecutor(connection)
        assert ("annotation", "0050_quotation_amendments") not in executor.loader.applied_migrations
        assert (
            "iam",
            "0018_register_quotation_amendment_permissions",
        ) not in executor.loader.applied_migrations
        apps = executor.loader.project_state(origin).apps
        permissions = apps.get_model("auth", "Permission").objects
        # Reversing registration keeps rows. Remove only the ungranted feature rows
        # in this synthetic database to exercise their first registration on main.
        permissions.filter(
            content_type__app_label="annotation",
            codename__in=[code.split(".")[1] for code in QUOTATION_AMENDMENT_SCOPES],
        ).delete()
        permission_ids = dict(permissions.values_list("pk", "codename"))
        user = apps.get_model("iam", "User").objects.create(username="main-upgrade-actor")
        permission = permissions.get(
            content_type__app_label="annotation", codename="change_quotation"
        )
        user.user_permissions.add(permission)
        quote = apps.get_model("annotation", "ProjectQuote").objects.create(
            details={"original_approval": "preserve", "signing": "immutable"},
            is_legacy=True,
        )
        before = dict(quote.__class__.objects.values().get(pk=quote.pk))
        MigrationExecutor(connection).migrate(latest)
        final_apps = MigrationExecutor(connection).loader.project_state(latest).apps
        assert (
            dict(
                final_apps.get_model("annotation", "ProjectQuote").objects.values().get(pk=quote.pk)
            )
            == before
        )
        assert (
            dict(
                final_apps.get_model("auth", "Permission")
                .objects.filter(pk__in=permission_ids)
                .values_list("pk", "codename")
            )
            == permission_ids
        )
        assert list(
            final_apps.get_model("iam", "User")
            .objects.get(pk=user.pk)
            .user_permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        amendment_permissions = final_apps.get_model("auth", "Permission").objects.filter(
            content_type__app_label="annotation",
            codename__in=[code.split(".")[1] for code in QUOTATION_AMENDMENT_SCOPES],
        )
        assert amendment_permissions.count() == 5
        assert not amendment_permissions.filter(user__isnull=False).exists()
        assert not amendment_permissions.filter(group__isnull=False).exists()
        assert not amendment_permissions.filter(roleprofile__isnull=False).exists()
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "annotation_start,iam_start",
    [
        ("0035_staged_acceptance_settlement", "0008_safe_pm_project_scope"),
        ("0035_granular_business_permissions", "0010_permission_conversion_state"),
    ],
)
def test_upgrade_from_each_existing_branch_keeps_project_permissions_and_source_ids(
    annotation_start,
    iam_start,
):
    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    latest = executor.loader.graph.leaf_nodes()
    # 保证历史注册在完整升级路径中；新增账号回执后它不再是叶节点。
    assert ("iam", "0016_register_sync_permissions") in {
        node for leaf in latest for node in executor.loader.graph.forwards_plan(leaf)
    }
    assert ("iam", "0011_register_settlement_permissions") in executor.loader.graph.nodes
    # 必须同步回退新增独立分支，避免旧 Person 模型向保留的新 NOT NULL 列插入 NULL。
    company_baseline = [
        ("organization", "0003_granular_business_permissions"),
        ("hr", "0012_merge_permission_runtime"),
    ]
    common = [
        ("annotation", "0034_requirement_code"),
        ("iam", "0008_safe_pm_project_scope"),
        *company_baseline,
    ]
    origin = [("annotation", annotation_start), ("iam", iam_start), *company_baseline]
    try:
        executor.migrate(common)
        executor = MigrationExecutor(connection)
        executor.migrate(origin)
        old_apps = executor.loader.project_state(origin).apps
        permissions = old_apps.get_model("auth", "Permission").objects
        # Reverse migrations keep definition rows. Remove only these new test-only
        # definitions so registration is exercised as an actual branch upgrade.
        permissions.filter(
            content_type__app_label="annotation",
            codename__in=[row[0] for row in DEFINITIONS]
            + [code.split(".")[1] for code in QUOTATION_AMENDMENT_SCOPES],
        ).delete()
        permissions.filter(
            content_type__app_label="integration", codename="configure_project_groups"
        ).delete()
        old_ids = dict(permissions.values_list("pk", "codename"))
        old_content_types = dict(
            (pk, (app, model))
            for pk, app, model in old_apps.get_model(
                "contenttypes", "ContentType"
            ).objects.values_list("pk", "app_label", "model")
        )
        customer = old_apps.get_model("annotation", "Customer").objects.create(
            customer_code="upgrade-branch", customer_name="迁移测试客户"
        )
        project = old_apps.get_model("annotation", "Project").objects.create(
            project_code="upgrade-project", project_name="迁移测试项目", customer_id=customer.pk
        )
        user = old_apps.get_model("iam", "User").objects.create(username="upgrade-actor")
        person = old_apps.get_model("hr", "Person").objects.create(
            employee_no="upgrade-person", name="迁移测试人员"
        )
        group = old_apps.get_model("auth", "Group").objects.create(name="原角色")
        role = old_apps.get_model("iam", "RoleProfile").objects.create(group_id=group.pk)
        permission = permissions.get(
            content_type__app_label="annotation", codename="change_project"
        )
        role.permissions.add(permission)
        group.permissions.add(permission)
        user.user_permissions.add(permission)
        user.groups.add(group)
        binding = old_apps.get_model("iam", "AuthorizationBinding").objects.create(
            role_id=role.pk, target_type="person", person_id=person.pk, reason="原授权"
        )
        bound = old_apps.get_model("iam", "PermissionScope").objects.create(
            binding_id=binding.pk, permission_id=permission.pk, scope="self", reason="原范围"
        )
        exception = old_apps.get_model("iam", "PermissionScope").objects.create(
            person_id=person.pk,
            permission_id=permission.pk,
            effect="deny",
            scope="self",
            reason="原禁止",
        )
        records = {}
        if annotation_start == "0035_staged_acceptance_settlement":
            batch = old_apps.get_model("annotation", "AcceptanceBatch").objects.create(
                project_id=project.pk,
                sequence=1,
                title="原批次",
                delivery_scope="原交付",
                amount="100.00",
                recorded_by_id=user.pk,
            )
            invoice = old_apps.get_model("annotation", "SettlementInvoice").objects.create(
                project_id=project.pk,
                amount="100.00",
                actor_id=user.pk,
                evidence_url="https://example.test/invoice",
                idempotency_key="old-invoice",
                request_hash="a" * 64,
                invoice_no="OLD-INV",
                issued_on=date(2026, 10, 1),
            )
            line = old_apps.get_model("annotation", "InvoiceAllocation").objects.create(
                invoice_id=invoice.pk,
                batch_id=batch.pk,
                amount="100.00",
            )
            receivable = old_apps.get_model("annotation", "SettlementReceivable").objects.create(
                project_id=project.pk,
                batch_id=batch.pk,
                invoice_allocation_id=line.pk,
                amount="100.00",
                due_date=date(2026, 10, 8),
            )
            receipt = old_apps.get_model("annotation", "SettlementReceipt").objects.create(
                project_id=project.pk,
                amount="40.00",
                actor_id=user.pk,
                evidence_url="https://example.test/receipt",
                idempotency_key="old-receipt",
                request_hash="b" * 64,
                reference="OLD-REC",
                received_on=date(2026, 10, 2),
            )
            allocation = old_apps.get_model("annotation", "ReceiptAllocation").objects.create(
                receipt_id=receipt.pk,
                receivable_id=receivable.pk,
                amount="40.00",
                actor_id=user.pk,
            )
            for model in (batch, invoice, line, receivable, receipt, allocation):
                records[model._meta.model_name] = (
                    model.pk,
                    dict(model.__class__.objects.values().get(pk=model.pk)),
                )
        MigrationExecutor(connection).migrate(latest)
        final_apps = MigrationExecutor(connection).loader.project_state(latest).apps
        kept = final_apps.get_model("annotation", "Project").objects.get(pk=project.pk)
        assert (
            dict(
                (pk, (app, model))
                for pk, app, model in final_apps.get_model("contenttypes", "ContentType")
                .objects.filter(pk__in=old_content_types)
                .values_list("pk", "app_label", "model")
            )
            == old_content_types
        )
        from modules.iam.permission_catalog import (
            BUSINESS_CATALOG,
            INTEGRATED_SYNC_OPERATIONS,
            SYNC_OPERATIONS,
        )

        source_view = final_apps.get_model("auth", "Permission").objects.get(
            codename="view_project_output_configuration", content_type__app_label="annotation"
        )
        assert (
            not final_apps.get_model("iam", "RoleProfile")
            .objects.filter(permissions=source_view)
            .exists()
        )
        assert (
            not final_apps.get_model("auth", "Group")
            .objects.filter(permissions=source_view)
            .exists()
        )
        group_config_permission = final_apps.get_model("auth", "Permission").objects.get(
            codename="configure_project_groups", content_type__app_label="integration"
        )
        assert (
            not final_apps.get_model("iam", "PermissionScope")
            .objects.filter(permission=group_config_permission)
            .exists()
        )
        assert (
            not final_apps.get_model("auth", "Group")
            .objects.filter(permissions=group_config_permission)
            .exists()
        )
        assignment_permission = final_apps.get_model("auth", "Permission").objects.get(
            codename="assign_application_pm", content_type__app_label="annotation"
        )
        assert (
            not final_apps.get_model("iam", "PermissionScope")
            .objects.filter(permission=assignment_permission)
            .exists()
        )
        assert (
            not final_apps.get_model("auth", "Group")
            .objects.filter(permissions=assignment_permission)
            .exists()
        )
        # The catalogue keeps growing with features; its exact contents are frozen in
        # test_granular_settlement_catalog. The upgrade itself must leave every entry
        # registered and grant none of the rows it registered.
        final_permissions = final_apps.get_model("auth", "Permission").objects
        registered = {
            f"{app}.{codename}"
            for app, codename in final_permissions.values_list(
                "content_type__app_label", "codename"
            )
        }
        assert set(BUSINESS_CATALOG) <= registered
        registered_by_upgrade = final_permissions.exclude(pk__in=old_ids)
        assert not registered_by_upgrade.filter(user__isnull=False).exists()
        assert not registered_by_upgrade.filter(group__isnull=False).exists()
        assert not registered_by_upgrade.filter(roleprofile__isnull=False).exists()
        assert (
            not final_apps.get_model("iam", "PermissionScope")
            .objects.filter(permission__in=registered_by_upgrade)
            .exists()
        )
        assert {
            code for code, row in BUSINESS_CATALOG.items() if row.integration_status == "pending"
        } == SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS
        assert all(
            row.integration_status == "integrated"
            for code, row in BUSINESS_CATALOG.items()
            if code not in SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS
        )
        assert (kept.project_code, kept.customer_id) == ("upgrade-project", customer.pk)
        assert (
            dict(
                final_apps.get_model("auth", "Permission")
                .objects.filter(pk__in=old_ids)
                .values_list("pk", "codename")
            )
            == old_ids
        )
        assert list(
            final_apps.get_model("iam", "RoleProfile")
            .objects.get(pk=role.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        assert list(
            final_apps.get_model("auth", "Group")
            .objects.get(pk=group.pk)
            .permissions.values_list("pk", flat=True)
        ) == [permission.pk]
        kept_user = final_apps.get_model("iam", "User").objects.get(pk=user.pk)
        assert list(kept_user.user_permissions.values_list("pk", flat=True)) == [permission.pk]
        assert list(kept_user.groups.values_list("pk", flat=True)) == [group.pk]
        kept_binding = final_apps.get_model("iam", "AuthorizationBinding").objects.get(
            pk=binding.pk
        )
        assert (kept_binding.role_id, kept_binding.person_id, kept_binding.reason) == (
            role.pk,
            person.pk,
            "原授权",
        )
        scopes = final_apps.get_model("iam", "PermissionScope").objects
        amendment_permissions = final_apps.get_model("auth", "Permission").objects.filter(
            content_type__app_label="annotation",
            codename__in=[code.split(".")[1] for code in QUOTATION_AMENDMENT_SCOPES],
        )
        assert set(amendment_permissions.values_list("codename", "content_type__model")) == {
            (code.split(".")[1], "projectquote") for code in QUOTATION_AMENDMENT_SCOPES
        }
        assert amendment_permissions.count() == 5
        assert not scopes.filter(permission__in=amendment_permissions).exists()
        assert (scopes.get(pk=bound.pk).scope, scopes.get(pk=bound.pk).permission_id) == (
            "self",
            permission.pk,
        )
        assert (scopes.get(pk=exception.pk).effect, scopes.get(pk=exception.pk).reason) == (
            "deny",
            "原禁止",
        )
        assert (
            final_apps.get_model("iam", "BusinessPermissionCutover").objects.get(pk=1).mode
            == "LEGACY"
        )
        for key, _, _, _, owner in DEFINITIONS:
            assert (
                final_apps.get_model("auth", "Permission")
                .objects.filter(
                    content_type__app_label="annotation", content_type__model=owner, codename=key
                )
                .count()
                == 1
            )
        for model_name, (pk, fields) in records.items():
            upgraded = final_apps.get_model("annotation", model_name).objects.values().get(pk=pk)
            # Additive main migrations register V2 fields; every historical
            # field and its value must still survive exactly, with the same PK.
            assert {key: upgraded[key] for key in fields} == fields
    finally:
        MigrationExecutor(connection).migrate(latest)


@pytest.mark.django_db
def test_registration_is_idempotent_invalidates_previews_and_does_not_grant():
    from django.contrib.auth.models import Permission

    from modules.iam.models import AuthorizationBinding, AuthorizationRevision, PermissionScope

    module_name = "modules.iam.migrations.0011_register_settlement_permissions"
    from importlib import util

    assert util.find_spec(module_name) is not None, "Missing append-only settlement registration"
    executor = MigrationExecutor(connection)
    apps = executor.loader.project_state(executor.loader.graph.leaf_nodes()).apps
    old_ids = dict(Permission.objects.values_list("pk", "codename"))
    before = AuthorizationRevision.objects.get_or_create(pk=1)[0].version
    with connection.schema_editor(atomic=False) as editor:
        register = import_module(module_name).register_permissions
        register(apps, editor)
        register(apps, editor)
    assert dict(Permission.objects.values_list("pk", "codename")) == old_ids
    assert AuthorizationRevision.objects.get(pk=1).version == before + 2
    assert AuthorizationBinding.objects.count() == PermissionScope.objects.count() == 0
