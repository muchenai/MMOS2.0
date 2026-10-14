"""Verify pinned migration origins using exact owned local PostgreSQL 18 databases."""

import os
import re
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[2]
GIT = os.environ.get("MMOS_GIT", "git")
ORIGINS = {
    "main": "39039272dcd55e2028b86885e47263e1b979151e",
    "source": "f8cdd1bb636161a88552ef3c51f1ff370365dc9f",
}


def baseline_targets(executor, revision):
    listing = subprocess.run(
        [GIT, "ls-tree", "-r", "--name-only", revision, "apps/erp-server/src/modules"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    nodes = set()
    for path in listing.splitlines():
        match = re.search(r"/modules/([^/]+)/migrations/(\d[^/]+)\.py$", path)
        if match:
            nodes.add((match[1], match[2]))
    # Django removes replaced nodes from the graph; preserve the pinned listing
    # while selecting its declared replacement, never rewriting either file.
    replacements = {
        replaced: key
        for key, migration in executor.loader.replacements.items()
        for replaced in migration.replaces
    }
    nodes = {replacements.get(node, node) for node in nodes}
    assert nodes and nodes <= executor.loader.graph.nodes.keys(), (
        nodes - executor.loader.graph.nodes.keys()
    )
    targets = [
        node
        for node in nodes
        if not any(
            child.key in nodes
            for child in executor.loader.graph.node_map[node].children
        )
    ]
    return sorted(targets), nodes


def child(origin):
    import django

    django.setup()
    from django.core.management import call_command
    from django.db import connection, connections
    from django.db.migrations.executor import MigrationExecutor

    database = connection.settings_dict["NAME"]
    assert re.fullmatch(r"mmos_runtime_verify_[0-9a-f]{32}", database)
    try:
        executor = MigrationExecutor(connection)
        leaves = executor.loader.graph.leaf_nodes()
        if origin != "fresh":
            targets, expected = baseline_targets(executor, ORIGINS[origin])
            executor.migrate(targets)
            executor = MigrationExecutor(connection)
            assert expected <= executor.loader.applied_migrations.keys()
            state = executor.loader.project_state(targets).apps
            # MigrationExecutor does not emit migrate's post_migrate signal.
            # Register the historical state's own model permissions, not today's.
            from django.apps import apps as installed_apps
            from django.contrib.auth.management import create_permissions

            for app_config in installed_apps.get_app_configs():
                create_permissions(
                    app_config, verbosity=0, interactive=False, apps=state
                )
            permission = state.get_model("auth", "Permission").objects.get(
                content_type__app_label="annotation",
                codename="view_project",
            )
            user = state.get_model("iam", "User").objects.create(
                username="synthetic-upgrade"
            )
            person = state.get_model("hr", "Person").objects.create(
                employee_no="SYNTH-UPGRADE",
                name="合成升级人员",
            )
            state.get_model("iam", "LoginGrant").objects.create(
                user_id=user.pk,
                tenant_key="synthetic-tenant",
                employee_no=person.employee_no,
                display_name="合成登录授权",
            )
            state.get_model("iam", "FeishuIdentity").objects.create(
                user_id=user.pk,
                app_id="synthetic-app",
                tenant_key="synthetic-tenant",
                open_id="synthetic-open",
                union_id="synthetic-union",
                feishu_user_id="synthetic-user",
                employee_no=person.employee_no,
            )
            state.get_model("iam", "LegacyFeishuIdentity").objects.create(
                status="ACTIVE",
                details={"synthetic": "preserve-old-json"},
            )
            state.get_model("iam", "UserPersonLink").objects.create(
                user_id=user.pk,
                person_id=person.pk,
                created_by_id=user.pk,
            )
            group = state.get_model("auth", "Group").objects.create(
                name="合成升级旧角色"
            )
            role = state.get_model("iam", "RoleProfile").objects.create(
                group_id=group.pk
            )
            group.permissions.add(permission)
            user.groups.add(group)
            user.user_permissions.add(permission)
            role.permissions.add(permission)
            binding = state.get_model("iam", "AuthorizationBinding").objects.create(
                role_id=role.pk,
                target_type="person",
                person_id=person.pk,
                reason="合成升级保留",
            )
            scope = state.get_model("iam", "PermissionScope").objects.create(
                binding_id=binding.pk,
                permission_id=permission.pk,
                scope="self",
            )
            customer = state.get_model("annotation", "Customer").objects.create(
                customer_code="SYNTH-UPGRADE",
                customer_name="合成升级客户",
            )
            project = state.get_model("annotation", "Project").objects.create(
                project_code="SYNTH-UPGRADE",
                project_name="合成升级项目",
                customer_id=customer.pk,
            )
            batch = state.get_model("annotation", "AcceptanceBatch").objects.create(
                project_id=project.pk,
                sequence=1,
                title="合成旧批次",
                delivery_scope="合成交付",
                amount="100.00",
                recorded_by_id=user.pk,
            )
            snapshots = {}
            for app, model in [
                ("auth", "Permission"),
                ("contenttypes", "ContentType"),
                ("iam", "User"),
                ("iam", "LoginGrant"),
                ("iam", "FeishuIdentity"),
                ("iam", "LegacyFeishuIdentity"),
                ("iam", "UserPersonLink"),
                ("hr", "Person"),
                ("auth", "Group"),
                ("iam", "RoleProfile"),
                ("iam", "AuthorizationBinding"),
                ("iam", "PermissionScope"),
                ("annotation", "Customer"),
                ("annotation", "Project"),
                ("annotation", "AcceptanceBatch"),
            ]:
                snapshots[(app, model)] = list(
                    state.get_model(app, model).objects.values()
                )
            executor.migrate(leaves)
            final = MigrationExecutor(connection).loader.project_state(leaves).apps
            for (app, model), rows in snapshots.items():
                primary_key = final.get_model(app, model)._meta.pk.attname
                for row in rows:
                    kept = (
                        final.get_model(app, model)
                        .objects.values(*row.keys())
                        .get(pk=row[primary_key])
                    )
                    assert kept == row, (origin, app, model, row[primary_key])
            kept_user = final.get_model("iam", "User").objects.get(pk=user.pk)
            assert list(kept_user.groups.values_list("pk", flat=True)) == [group.pk]
            assert list(kept_user.user_permissions.values_list("pk", flat=True)) == [
                permission.pk
            ]
            assert list(
                final.get_model("auth", "Group")
                .objects.get(pk=group.pk)
                .permissions.values_list("pk", flat=True)
            ) == [permission.pk]
            assert list(
                final.get_model("iam", "RoleProfile")
                .objects.get(pk=role.pk)
                .permissions.values_list("pk", flat=True)
            ) == [permission.pk]
            assert (
                final.get_model("iam", "PermissionScope")
                .objects.get(pk=scope.pk)
                .permission_id
                == permission.pk
            )
            assert str(
                final.get_model("annotation", "AcceptanceBatch")
                .objects.get(pk=batch.pk)
                .amount
            ) == str(batch.amount)
            print(
                f"Pinned {origin} {ORIGINS[origin]} upgraded: all old row fields, "
                "Permission/ContentType IDs and grant edges preserved",
                flush=True,
            )
        else:
            call_command("migrate", interactive=False, verbosity=0)
        from modules.iam.models import (
            AuthorizationBinding,
            BusinessPermissionCutover,
            PermissionScope,
            RoleProfile,
        )
        from modules.iam.permission_catalog import BUSINESS_CATALOG
        from modules.iam.use_cases.permission_conversion import converter_coverage

        assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
        assert len(BUSINESS_CATALOG) == 103
        coverage = converter_coverage()
        assert not coverage["missing_operations"]
        assert len(coverage["implemented_operations"]) == 86
        assert set(coverage["manual_only_operations"]) == {
            "annotation.view_project_output_configuration",
            "annotation.view_project_output",
            "annotation.sync_project_output",
            "annotation.review_project_output_backfill",
            "annotation.bypass_project_output_backfill",
            "organization.view_companies",
            "organization.create_company",
            "organization.edit_company",
            "organization.set_company_status",
            "integration.view_sync",
            "integration.manage_mapping",
            "integration.preview_sync",
            "integration.confirm_import",
            "integration.confirm_writeback",
            "integration.retry_sync",
            "integration.view_approval_events",
            "iam.provision_directory_accounts",
        }
        assert set(coverage["implemented_operations"]) | set(
            coverage["manual_only_operations"]
        ) == set(BUSINESS_CATALOG)
        if origin == "fresh":
            assert (
                AuthorizationBinding.objects.count()
                == RoleProfile.objects.count()
                == PermissionScope.objects.count()
                == 0
            )
        call_command("check")
        call_command("makemigrations", check=True, dry_run=True, verbosity=1)
        print(
            f"{origin}: applied complete graph; LEGACY default; check/drift passed",
            flush=True,
        )
    finally:
        connections.close_all()


def main():
    assert os.environ.get("POSTGRES_HOST", "127.0.0.1") in {
        "127.0.0.1",
        "localhost",
        "::1",
    }
    parameters = {
        "dbname": "postgres",
        "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "port": os.environ.get("POSTGRES_PORT", "5432"),
        "user": os.environ.get("POSTGRES_USER", "enterprise_erp"),
        "password": os.environ.get("POSTGRES_PASSWORD", "change-me"),
        "connect_timeout": 5,
    }
    origins = sys.argv[2:] if sys.argv[1:2] == ["--origins"] else ("fresh", *ORIGINS)
    assert all(origin in {"fresh", *ORIGINS} for origin in origins)
    for origin in origins:
        database = "mmos_runtime_verify_" + uuid4().hex
        owned = False
        with psycopg.connect(**parameters, autocommit=True) as admin:
            assert (
                180000
                <= int(admin.execute("SHOW server_version_num").fetchone()[0])
                < 190000
            )
            assert not admin.execute(
                "SELECT 1 FROM pg_database WHERE datname=%s", [database]
            ).fetchone()
            try:
                admin.execute(
                    sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
                )
                owned = True
                print(
                    f"Created verified-absent owned {origin} database {database}",
                    flush=True,
                )
                environment = dict(
                    os.environ,
                    POSTGRES_DB=database,
                    DJANGO_SETTINGS_MODULE="erp_server.settings.test",
                    PYTHONPATH=str(ROOT / "apps/erp-server/src"),
                    TOS_ENABLED="false",
                )
                subprocess.run(
                    [sys.executable, __file__, "--child", origin],
                    cwd=ROOT / "apps/erp-server",
                    env=environment,
                    check=True,
                )
            finally:
                if owned:
                    assert admin.execute(
                        "SELECT pg_get_userbyid(datdba)=current_user "
                        "FROM pg_database WHERE datname=%s",
                        [database],
                    ).fetchone() == (True,)
                    admin.execute(
                        sql.SQL("DROP DATABASE {}").format(sql.Identifier(database))
                    )
                    assert not admin.execute(
                        "SELECT 1 FROM pg_database WHERE datname=%s", [database]
                    ).fetchone()
                    print(
                        f"Removed exact owned database {database}; verified absent",
                        flush=True,
                    )


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(sys.argv[2])
    else:
        main()
