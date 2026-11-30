from dataclasses import replace
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import attach_company_fixture

from granular_helpers import create_ready_actor, grant_operation
from modules.audit.models import BusinessOperation
from modules.iam import services
from modules.iam.models import (
    AuthorizationBinding,
    AuthorizationRevision,
    BusinessPermissionCutover,
    FeishuIdentity,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
)
from modules.iam.permission_catalog import (
    BUSINESS_CATALOG,
    INTEGRATED_SYNC_OPERATIONS,
    SYNC_OPERATIONS,
)

pytestmark = pytest.mark.django_db


def preview(actor):
    fn = getattr(services, "preview_permission_conversion", None)
    assert callable(fn), "Missing permission conversion preview"
    return fn(actor)


def apply(actor, report):
    return services.apply_permission_conversion(
        actor, preview_token=report["preview_token"], reason="Reviewed isolated conversion"
    )


def perm(code):
    app, name = code.split(".")
    return Permission.objects.get(content_type__app_label=app, codename=name)


@pytest.fixture
def admin():
    return User.objects.create(username="conversion-admin", is_superuser=True)


@pytest.fixture
def ready(settings):
    return create_ready_actor(settings)


@pytest.fixture
def integrated(monkeypatch):
    # 模拟完成接入的转换目标；生产目标 pending 必须阻断，独立新动作仍不自动授权。
    for code, definition in list(BUSINESS_CATALOG.items()):
        monkeypatch.setitem(
            BUSINESS_CATALOG, code, replace(definition, integration_status="integrated")
        )


def role_source(person, codes, *, target="person", until=None):
    if target == "department":
        attach_company_fixture(person)
    group = Group.objects.create(name=f"source-{RoleProfile.objects.count()}")
    role = RoleProfile.objects.create(group=group)
    role.permissions.set([perm(c) for c in codes])
    binding = AuthorizationBinding.objects.create(
        role=role,
        target_type=target,
        person=person if target == "person" else None,
        department=person.organization if target == "department" else None,
        valid_until=until,
        reason="Original source",
    )
    for code, scope in codes.items():
        PermissionScope.objects.create(binding=binding, permission=perm(code), scope=scope)
    return role, binding


def allowed(actor):
    return {c for c in BUSINESS_CATALOG if services.business_has_permission(actor, c)}


@pytest.mark.parametrize("with_policy", [False, True])
def test_direct_creation_compares_only_own_applications_independent_of_department_policy(
    admin, ready, with_policy
):
    actor, person = ready
    attach_company_fixture(person)
    role_source(
        person,
        {
            "annotation.view_project": "self",
            "annotation.change_project": "self",
            "annotation.view_quotation": "self",
            "annotation.change_quotation": "self",
            "annotation.direct_create_project": "all",
        },
    )
    if with_policy:
        # 只配置部门策略、不绑定持有人：策略角色绑定会获得验收审核副本，
        # 让 PM 角色兼任策略角色会引入与直接立项无关的审核差异。
        policy_role = RoleProfile.objects.create(group=Group.objects.create(name="direct-policy"))
        ProjectAuthorizationPolicy.objects.create(
            pk=1, role=policy_role, department=person.organization
        )
    before = services.project_direct_eligibility(actor)
    report = preview(admin)
    assert report["blocked_reasons"] == []
    row = next(item for item in report["comparisons"] if item["user_id"] == actor.pk)
    # The explicit permission is authoritative; legacy department policy is not a gate.
    expected = "self"
    assert row["before"]["annotation.direct_create_project"] == expected
    assert row["after"]["annotation.direct_create_project"] == expected
    apply(admin, report)
    assert services.project_direct_eligibility(actor) == before


def test_pm_mapping_preserves_exact_operations_and_self_scope(admin, ready):
    actor, person = ready
    role_source(
        person,
        {
            "annotation.view_project": "self",
            "annotation.change_project": "self",
            "annotation.view_quotation": "self",
            "annotation.change_quotation": "self",
        },
    )
    report = preview(admin)
    assert report["blocked_reasons"] == []
    # Release acceptance consumes real integrated metadata, without the task-2 simulation.
    assert set(report["pending_integrations"]) == SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS
    apply(admin, report)
    assert allowed(actor) == {
        "annotation.view_quotation",
        "annotation.change_quotation",
        "annotation.request_execution_recruitment",
        "annotation.retry_execution_recruitment",
        "annotation.withdraw_acceptance",
        "annotation.pause_project_execution",
        "annotation.resume_project_execution",
        "annotation.update_project_execution_plan",
        "annotation.manage_project_output_configuration",
        "annotation.view_project",
        "annotation.view_project_history",
        "annotation.view_application",
        "annotation.view_trial",
        "annotation.view_available_requirements",
        "annotation.claim_requirement",
        "annotation.edit_application",
        "annotation.submit_application",
        "annotation.withdraw_application",
        "annotation.update_project_progress",
        "annotation.record_trial_result",
        "annotation.complete_trial_retrospective",
        "annotation.request_trial_recommendation",
        "annotation.request_trial_secondment",
        "annotation.request_trial_recruitment",
        "annotation.view_acceptance",
        "annotation.view_acceptance_history",
        "annotation.create_acceptance",
        "annotation.edit_acceptance",
        "annotation.submit_acceptance",
        "annotation.void_acceptance",
        "annotation.start_project_execution",
        "annotation.request_final_acceptance",
        "annotation.reopen_project_execution",
    }
    assert not services.business_has_permission(
        actor, "annotation.update_project_progress", owner_person_id=person.pk + 1
    )


@pytest.mark.parametrize(
    "legacy,expected",
    [
        (
            "hr.manage_people",
            {
                "hr.view_people",
                "hr.view_people_dashboard",
                "hr.create_person",
                "hr.edit_person",
                "hr.set_person_status",
                "hr.view_onboarding_candidates",
                "hr.assess_onboarding_candidates",
                "hr.manage_onboarding_candidate_scope",
                "hr.view_onboarding_cases",
                "hr.manage_onboarding_cases",
            },
        ),
        (
            "hr.manage_assignment",
            {
                "hr.view_assignment_history",
                "hr.change_primary_assignment",
                "organization.view_departments",
                "organization.view_positions",
            },
        ),
        (
            "organization.manage_structure",
            {
                "organization.view_departments",
                "organization.create_department",
                "organization.edit_department",
                "organization.reparent_department",
                "organization.set_department_status",
                "organization.view_positions",
                "organization.create_position",
                "organization.edit_position",
                "organization.set_position_status",
            },
        ),
    ],
)
def test_actual_django_rights_are_mapped_independently(admin, ready, integrated, legacy, expected):
    actor, _ = ready
    group = Group.objects.create(name="actual-legacy")
    group.permissions.add(perm(legacy))
    actor.groups.add(group)
    apply(admin, preview(admin))
    assert allowed(actor) == expected


def test_pending_hr_and_dormant_crud_are_not_activated(admin, ready, integrated):
    actor, person = ready
    role_source(person, {"hr.manage_people": "all"})
    actor.user_permissions.add(perm("hr.change_person"))
    report = preview(admin)
    assert report["pending_configurations"]
    apply(admin, report)
    assert allowed(actor) == set()


def test_release_readiness_blocks_real_cutover(admin, monkeypatch):
    definition = BUSINESS_CATALOG["hr.view_people"]
    monkeypatch.setitem(
        BUSINESS_CATALOG, "hr.view_people", replace(definition, integration_status="pending")
    )
    report = preview(admin)
    assert set(report["pending_integrations"]) == (SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS) | {
        "hr.view_people"
    }
    with pytest.raises(HttpError):
        apply(admin, report)
    assert not services.business_permissions_enabled()


def test_unlinked_old_legal_account_blocks_beyond_ui_limits(admin, integrated):
    User.objects.bulk_create([User(username=f"padding-{i}") for i in range(205)])
    actor = User.objects.create(username="unlinked-old-admin")
    actor.user_permissions.add(perm("hr.manage_people"))
    report = preview(admin)
    assert any(r["user_id"] == actor.pk for r in report["blocked_reasons"])
    with pytest.raises(HttpError):
        apply(admin, report)


@pytest.mark.parametrize(
    "change",
    ["direct", "group", "membership", "identity", "policy", "scope", "time", "content_type"],
)
def test_stale_preview_rejects_all_authorization_inputs(
    admin, ready, integrated, change, monkeypatch
):
    actor, person = ready
    role, binding = role_source(
        person, {"annotation.view_project": "self"}, until=timezone.now() + timedelta(hours=1)
    )
    group = Group.objects.create(name="old-group")
    report = preview(admin)
    if change == "direct":
        actor.user_permissions.add(perm("hr.manage_people"))
    elif change == "group":
        group.permissions.add(perm("hr.manage_people"))
    elif change == "membership":
        actor.groups.add(group)
    elif change == "identity":
        FeishuIdentity.objects.filter(user=actor).update(is_active=False)
    elif change == "policy":
        ProjectAuthorizationPolicy.objects.create(pk=1, role=role, department=person.organization)
    elif change == "scope":
        binding.scopes.update(scope="all")
    elif change == "content_type":
        from django.contrib.contenttypes.models import ContentType

        ContentType.objects.create(app_label="extra", model="permission_source")
    else:
        future = timezone.now() + timedelta(hours=2)
        monkeypatch.setattr(timezone, "now", lambda: future)
    with pytest.raises(HttpError):
        apply(admin, report)
    assert not services.business_permissions_enabled()


def test_expiring_department_sources_remain_live_sources(admin, ready, integrated, monkeypatch):
    actor, person = ready
    until = timezone.now() + timedelta(hours=1)
    role, binding = role_source(
        person,
        {"annotation.view_project": "self", "annotation.view_quotation": "self"},
        target="department",
        until=until,
    )
    apply(admin, preview(admin))
    assert services.business_has_permission(actor, "annotation.claim_requirement")
    future = until + timedelta(seconds=1)
    monkeypatch.setattr(timezone, "now", lambda: future)
    assert not services.business_has_permission(actor, "annotation.claim_requirement")
    assert AuthorizationBinding.objects.filter(pk=binding.pk).exists()
    assert not PermissionScope.objects.filter(person=person, effect="allow").exists()


def test_view_denial_denies_derived_claim_and_application_writes(admin, ready, integrated):
    actor, person = ready
    role_source(person, {"annotation.view_project": "self"})
    grant_operation(person, "annotation.view_project", "all", effect="deny")
    report = preview(admin)
    assert report["blocked_reasons"] == []
    apply(admin, report)
    assert allowed(actor) == set()


def test_unrepresentable_manage_denial_blocks_instead_of_widening(admin, ready, integrated):
    _, person = ready
    role_source(
        person, {"annotation.manage_all_projects": "all", "annotation.view_project": "self"}
    )
    grant_operation(person, "annotation.manage_all_projects", "all", effect="deny")
    report = preview(admin)
    assert report["blocked_reasons"]
    with pytest.raises(HttpError):
        apply(admin, report)


def test_repeat_is_idempotent_and_audit_does_not_contain_preview_token(admin, ready, integrated):
    actor, _ = ready
    actor.user_permissions.add(perm("hr.manage_people"))
    report = preview(admin)
    result = apply(admin, report)
    count = PermissionScope.objects.count()
    assert apply(admin, report) == result
    assert PermissionScope.objects.count() == count
    event = BusinessOperation.objects.get(action="authorization.permissions_converted")
    assert report["preview_token"] not in str(event.after)
    assert result["mode"] == "GRANULAR"


def test_audit_failure_rolls_back_entire_conversion(admin, ready, integrated, monkeypatch):
    actor, _ = ready
    actor.user_permissions.add(perm("hr.manage_people"))
    report = preview(admin)
    from modules.iam.use_cases import permission_conversion

    def audit_failure(**kwargs):
        raise RuntimeError("audit unavailable")

    # Audit writes transactionally; injected persistence failure must roll back configuration.
    monkeypatch.setattr(permission_conversion, "record_business_operation", audit_failure)
    before = PermissionScope.objects.count()
    version = AuthorizationRevision.objects.get(pk=1).version
    with pytest.raises(RuntimeError, match="audit unavailable"):
        apply(admin, report)
    assert PermissionScope.objects.count() == before
    assert AuthorizationRevision.objects.get(pk=1).version == version
    assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"


def test_only_current_active_superuser_can_confirm_and_reason_required(admin, ready, integrated):
    actor, _ = ready
    with pytest.raises(PermissionDenied):
        preview(actor)
    report = preview(admin)
    with pytest.raises(HttpError):
        services.apply_permission_conversion(
            admin, preview_token=report["preview_token"], reason=" "
        )
    User.objects.filter(pk=admin.pk).update(is_active=False)
    with pytest.raises(PermissionDenied):
        apply(admin, report)


def test_initializers_do_not_reset_granular_roles_or_regrant_bindings(admin, ready, integrated):
    _, person = ready
    role, binding = role_source(
        person,
        {
            "annotation.manage_all_projects": "all",
            "annotation.view_quotation": "all",
            "annotation.change_quotation": "all",
        },
    )
    ProjectAuthorizationPolicy.objects.create(pk=1, role=role, department=person.organization)
    apply(admin, preview(admin))
    role.permissions.remove(perm("annotation.edit_project_basics"))
    AuthorizationBinding.objects.filter(role=role).update(is_active=False)
    before = set(role.permissions.values_list("pk", flat=True))
    services.initialize_pmo_policy(
        department_id=person.organization_id, role_id=role.pk, actor=admin
    )
    services.initialize_hr_roles()
    services.initialize_project_roles()
    assert set(role.permissions.values_list("pk", flat=True)) == before
    assert not AuthorizationBinding.objects.filter(role=role, is_active=True).exists()


def test_pmo_keeps_management_actions_but_review_still_requires_policy(admin, ready, integrated):
    actor, person = ready
    role, binding = role_source(
        person,
        {
            "annotation.manage_all_projects": "all",
            "annotation.view_quotation": "all",
            "annotation.change_quotation": "all",
        },
    )
    report = preview(admin)
    assert report["comparisons"]
    assert report["differences"] == []
    apply(admin, report)
    assert services.business_permission_scope(actor, "annotation.edit_project_basics") == "all"
    assert services.business_has_permission(actor, "annotation.force_withdraw_application")
    assert allowed(actor) == {
        "annotation.view_quotation",
        "annotation.change_quotation",
        "annotation.request_execution_recruitment",
        "annotation.retry_execution_recruitment",
        "annotation.withdraw_acceptance",
        "annotation.retry_acceptance_billing",
        "annotation.pause_project_execution",
        "annotation.resume_project_execution",
        "annotation.update_project_execution_plan",
        "annotation.manage_project_output_configuration",
        "annotation.view_project_notifications",
        "annotation.view_available_requirements",
        "annotation.view_all_requirements",
        "annotation.create_requirement",
        "annotation.edit_requirement",
        "annotation.submit_requirement",
        "annotation.claim_requirement",
        "annotation.view_application",
        "annotation.edit_application",
        "annotation.submit_application",
        "annotation.withdraw_application",
        "annotation.force_withdraw_application",
        "annotation.approve_application",
        "annotation.return_application",
        "annotation.view_project",
        "annotation.view_project_history",
        "annotation.edit_project_basics",
        "annotation.update_project_progress",
        "annotation.reassign_project",
        "annotation.view_trial",
        "annotation.record_trial_result",
        "annotation.start_trial_retrospective",
        "annotation.complete_trial_retrospective",
        "annotation.correct_trial_result",
        "annotation.request_trial_recommendation",
        "annotation.request_trial_secondment",
        "annotation.request_trial_recruitment",
        "annotation.view_acceptance",
        "annotation.view_acceptance_history",
        "annotation.create_acceptance",
        "annotation.edit_acceptance",
        "annotation.submit_acceptance",
        "annotation.void_acceptance",
        # 验收审核/退回需要 PMO 审核策略资格，不随管理来源复制。
        "annotation.confirm_acceptance",
        "annotation.return_customer_acceptance",
        "annotation.establish_project",
        "annotation.start_project_execution",
        "annotation.request_final_acceptance",
        "annotation.reopen_project_execution",
        "annotation.start_project_settlement",
        "annotation.close_project",
    }
    assert not services.project_reviewer_eligible(actor)
    assert not services.business_has_permission(actor, "annotation.direct_create_project")


def test_source_binding_and_exception_are_read_only_after_switch(admin, ready, integrated):
    _, person = ready
    _, binding = role_source(
        person, {"annotation.view_project": "self", "annotation.view_quotation": "self"}
    )
    exception = grant_operation(person, "annotation.change_project", "self")
    grant_operation(person, "annotation.change_quotation", "self")
    apply(admin, preview(admin))
    for data in [
        {
            "kind": "binding",
            "id": binding.pk,
            "role_id": binding.role_id,
            "target_type": "person",
            "person_id": person.pk,
            "scopes": [],
            "reason": "tamper",
        },
        {
            "kind": "exception",
            "id": exception.pk,
            "person_id": person.pk,
            "scopes": [{"permission_code": "annotation.update_project_progress", "scope": "self"}],
            "reason": "tamper",
        },
    ]:
        with pytest.raises(HttpError):
            services.authorization_preview(admin, data)


def test_cli_preview_writes_outside_repository_and_apply_requires_token(admin, tmp_path):
    import json

    from django.core.management import call_command
    from django.core.management.base import CommandError

    output = tmp_path / "preview.json"
    call_command("permission_cutover", actor_id=admin.pk, preview=True, output=str(output))
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["fingerprint"]
    assert set(report["pending_integrations"]) == SYNC_OPERATIONS - INTEGRATED_SYNC_OPERATIONS
    with pytest.raises(CommandError):
        call_command("permission_cutover", actor_id=admin.pk, apply=True, reason="test")


def test_preconfigured_fine_permissions_remain_disabled(admin, ready, integrated):
    actor, person = ready
    grant_operation(person, "hr.edit_person")
    apply(admin, preview(admin))
    assert not services.business_has_permission(actor, "hr.edit_person")


@pytest.mark.parametrize(
    "change", ["assignment", "scope_people", "role_permissions", "scope_window"]
)
def test_stale_preview_rejects_assignment_m2m_and_scope_window(admin, ready, integrated, change):
    from modules.hr.models import EmploymentAssignment

    _, person = ready
    role, binding = role_source(person, {"annotation.view_project": "self"})
    source = binding.scopes.get()
    report = preview(admin)
    if change == "assignment":
        EmploymentAssignment.objects.filter(person=person).update(status="ENDED")
    elif change == "scope_people":
        source.people.add(person)
    elif change == "role_permissions":
        role.permissions.clear()
    else:
        source.valid_until = timezone.now() + timedelta(days=1)
        source.save()
    with pytest.raises(HttpError):
        apply(admin, report)


def test_role_deactivation_and_job_change_revoke_converted_department_source(
    admin, ready, integrated
):
    from modules.hr.models import EmploymentAssignment

    actor, person = ready
    role, _ = role_source(
        person,
        {"annotation.view_project": "self", "annotation.view_quotation": "self"},
        target="department",
    )
    apply(admin, preview(admin))
    role.is_active = False
    role.save()
    assert not services.business_has_permission(actor, "annotation.claim_requirement")
    role.is_active = True
    role.save()
    assert services.business_has_permission(actor, "annotation.claim_requirement")
    EmploymentAssignment.objects.filter(person=person).update(status="ENDED")
    assert not services.business_has_permission(actor, "annotation.claim_requirement")


def test_applied_batch_remains_idempotent_after_preview_expiry(admin, integrated, monkeypatch):
    report = preview(admin)
    result = apply(admin, report)
    import time

    future = time.time() + 600
    monkeypatch.setattr(time, "time", lambda: future)
    assert apply(admin, report) == result


def test_expiring_scope_deny_is_not_flattened_into_permanent_denial(
    admin, ready, integrated, monkeypatch
):
    actor, person = ready
    role_source(person, {"annotation.view_project": "self", "annotation.view_quotation": "self"})
    until = timezone.now() + timedelta(hours=1)
    grant_operation(person, "annotation.view_project", "all", effect="deny", valid_until=until)
    apply(admin, preview(admin))
    assert not services.business_has_permission(actor, "annotation.claim_requirement")
    monkeypatch.setattr(timezone, "now", lambda: until + timedelta(seconds=1))
    assert services.business_has_permission(actor, "annotation.claim_requirement")


def test_preview_retains_scope_and_binding_windows_and_does_not_persist_copies(admin, ready):
    _, person = ready
    role, binding = role_source(
        person, {"annotation.view_project": "self"}, until=timezone.now() + timedelta(days=2)
    )
    source = binding.scopes.get()
    source.valid_from = timezone.now() + timedelta(hours=1)
    source.valid_until = timezone.now() + timedelta(days=1)
    source.save()
    before = PermissionScope.objects.count()
    report = preview(admin)
    candidate = next(
        c
        for c in report["candidate_sources"]
        if c["source_type"] == "scope" and c["source_id"] == source.pk
    )
    assert candidate["valid_from"] and candidate["valid_until"]
    assert candidate["binding_target"]["role_id"] == role.pk
    assert candidate["binding_target"]["valid_until"]
    assert PermissionScope.objects.count() == before
    assert not PermissionScope.objects.filter(is_legacy_source=True).exists()


def test_mixed_group_is_only_historical_after_customer_conversion(
    admin, ready, integrated, settings
):
    actor, _ = ready
    group = Group.objects.create(name="legacy-admin-source")
    group.permissions.add(perm("hr.manage_people"), perm("annotation.manage_customers"))
    actor.groups.add(group)
    report = preview(admin)
    assert report["source_snapshot"]["group_memberships"]
    apply(admin, report)
    saved = BusinessPermissionCutover.objects.get(pk=1).mapping["source_snapshot"]
    actor.groups.remove(group)
    assert services.business_has_permission(actor, "hr.edit_person")
    assert services.project_has_permission(actor, "annotation.manage_customers")
    actor.groups.add(group)
    assert services.project_has_permission(actor, "annotation.manage_customers")
    assert BusinessPermissionCutover.objects.get(pk=1).mapping["source_snapshot"] == saved
    later, _ = create_ready_actor(settings, suffix="later")
    later.groups.add(group)
    assert not services.project_has_permission(later, "annotation.manage_customers")
    assert not services.business_has_permission(later, "hr.edit_person")


def test_cli_rejects_preview_credentials_in_another_git_checkout(admin, tmp_path):
    from django.core.management import call_command
    from django.core.management.base import CommandError

    checkout = tmp_path / "other-checkout"
    checkout.mkdir()
    (checkout / ".git").mkdir()
    with pytest.raises(CommandError):
        call_command(
            "permission_cutover",
            actor_id=admin.pk,
            preview=True,
            output=str(checkout / "secret-preview.json"),
        )
    assert not (checkout / "secret-preview.json").exists()


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("start", ["empty", "existing"])
def test_conversion_migration_graph_preserves_historical_sources(start):
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    assert str(connection.settings_dict["NAME"]).startswith("test_mmos_granular_")
    executor = MigrationExecutor(connection)
    leaves = executor.loader.graph.leaf_nodes()
    try:
        if start == "empty":
            import os
            import subprocess
            import sys
            from pathlib import Path
            from uuid import uuid4

            import psycopg
            from psycopg import sql

            database = "test_mmos_granular_task2_empty_" + uuid4().hex
            config = connection.settings_dict
            assert config["HOST"] in {"localhost", "127.0.0.1"}
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", [database])
                assert cursor.fetchone() is None
                cursor.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
            try:
                environment = dict(
                    os.environ,
                    POSTGRES_DB=database,
                    DJANGO_SETTINGS_MODULE="erp_server.settings.test",
                )
                completed = subprocess.run(
                    [sys.executable, "manage.py", "migrate", "--noinput"],
                    cwd=Path(__file__).resolve().parents[1],
                    env=environment,
                    capture_output=True,
                    text=True,
                    # Hang guard only: the full graph takes ~90 s alone and up to ~15 min
                    # beside 7 other pytest-xdist workers on a 16-core machine.
                    timeout=1800,
                    check=False,
                )
                assert completed.returncode == 0, completed.stdout + completed.stderr
                assert "Applying iam.0010_permission_conversion_state... OK" in completed.stdout
                with (
                    psycopg.connect(
                        dbname=database,
                        host=config["HOST"],
                        port=config["PORT"],
                        user=config["USER"],
                        password=config["PASSWORD"],
                    ) as isolated,
                    isolated.cursor() as cursor,
                ):
                    cursor.execute(
                        "SELECT mode, batch_id FROM iam_businesspermissioncutover WHERE id=1"
                    )
                    assert cursor.fetchone() == ("LEGACY", None)
                    cursor.execute("SELECT app, name FROM django_migrations")
                    assert set(leaves).issubset(set(cursor.fetchall()))
                    cursor.execute(
                        "SELECT ct.app_label || '.' || p.codename FROM auth_permission p "
                        "JOIN django_content_type ct ON ct.id = p.content_type_id"
                    )
                    assert set(BUSINESS_CATALOG).issubset({row[0] for row in cursor.fetchall()})
                print(f"Fresh database {database}: full forward graph verified; mode LEGACY")
            finally:
                # Only this exact, randomly named database was created by this test.
                # Verify ownership and locality before dropping it; never terminate sessions.
                assert database.startswith("test_mmos_granular_task2_empty_")
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT pg_get_userbyid(datdba) = current_user "
                        "FROM pg_database WHERE datname = %s",
                        [database],
                    )
                    assert cursor.fetchone() == (True,)
                    cursor.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
        else:
            targets = [
                ("iam", "0008_safe_pm_project_scope"),
                ("organization", "0003_granular_business_permissions"),
                ("hr", "0012_merge_permission_runtime"),
            ]
            executor.migrate(targets)
            old_apps = executor.loader.project_state(targets).apps
            old_group = old_apps.get_model("auth", "Group").objects.create(name="historical-source")
            old_role = old_apps.get_model("iam", "RoleProfile").objects.create(group=old_group)
            old_person = old_apps.get_model("hr", "Person").objects.create(
                employee_no="MIGRATION", name="test"
            )
            old_binding = old_apps.get_model("iam", "AuthorizationBinding").objects.create(
                role=old_role, target_type="person", person=old_person, reason="historical"
            )
            old_permission = old_apps.get_model("auth", "Permission").objects.get(
                content_type__app_label="annotation", codename="view_project"
            )
            old_scope = old_apps.get_model("iam", "PermissionScope").objects.create(
                binding=old_binding, permission=old_permission, scope="self"
            )
            MigrationExecutor(connection).migrate(leaves)
            assert PermissionScope.objects.get(pk=old_scope.pk).permission_id == old_permission.pk
            assert not AuthorizationBinding.objects.get(pk=old_binding.pk).is_legacy_source
            assert BusinessPermissionCutover.objects.get(pk=1).mode == "LEGACY"
    finally:
        MigrationExecutor(connection).migrate(leaves)
