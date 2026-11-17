"""停用新规则的普通账号与迁移回归，只在一次性Pytest库运行。"""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone
from ninja.errors import HttpError
from tests.granular_helpers import grant_operation

from modules.hr import services as hr
from modules.hr.models import EmploymentAssignment, Person
from modules.hr.types import AssignmentCommand
from modules.iam.models import AuthorizationBinding, PermissionScope, User
from modules.iam.services import business_has_permission, business_read_scope
from modules.iam.tests.test_company_global_qualification import actor as actor
from modules.organization import services
from modules.organization.models import Organization, Position

pytestmark = pytest.mark.django_db
CODE = "organization.create_department"


def admin():
    return User.objects.create(username="stop-policy-reviewer", is_superuser=True)


def stop(user, person, kind):
    model = Organization if kind == "department" else Position
    resource = model.objects.get(
        pk=person.organization_id if kind == "department" else person.position_id
    )
    if kind == "department":
        return services.update_department(
            user,
            resource.pk,
            company_id=person.company_id,
            expected_version=resource.version,
            status="INACTIVE",
        )
    return services.update_position(
        user,
        resource.pk,
        company_id=person.company_id,
        expected_version=resource.version,
        status="INACTIVE",
    )


def snapshots():
    return [
        list(model.objects.order_by("pk").values())
        for model in (Person, EmploymentAssignment, AuthorizationBinding, PermissionScope)
    ]


@pytest.mark.parametrize("kind", ["department", "position"])
def test_stop_preserves_existing_explicit_permission_and_records(actor, kind):
    user, person = actor
    assert not user.is_superuser
    assert business_has_permission(user, CODE)
    before = snapshots()
    stop(admin(), person, kind)
    assert business_has_permission(user, CODE)
    assert not business_has_permission(user, "hr.edit_person")
    assert snapshots() == before


@pytest.mark.parametrize("kind", ["department", "position"])
def test_new_assignment_rejects_stopped_resource(actor, kind):
    user, person = actor
    reviewer = admin()
    stop(reviewer, person, kind)
    command = AssignmentCommand(
        company_id=person.company_id,
        department_id=person.organization_id,
        position_id=person.position_id,
        manager_id=None,
        expected_version=person.assignment_version,
        idempotency_key="new-after-stop",
        reason="测试拒绝新选择",
    )
    with pytest.raises(HttpError) as exc:
        hr.preview_assignment(reviewer, person.pk, command)
    assert exc.value.status_code == 422
    options = hr.assignment_options(reviewer, person.pk)
    if kind == "department":
        assert person.organization_id not in [row["id"] for row in options["departments"]]
    else:
        assert person.position_id not in [row["id"] for row in options["positions"]]


@pytest.mark.parametrize(
    "reason",
    [
        "revoke",
        "expire",
        "deny",
        "binding",
        "account",
        "left",
        "person_disabled",
        "projection",
        "company",
        "deleted",
    ],
)
def test_normal_revocation_and_invalid_identity_still_deny(actor, reason):
    user, person = actor
    stop(admin(), person, "department")
    assert business_has_permission(user, CODE)
    if reason == "revoke":
        PermissionScope.objects.update(is_active=False)
    elif reason == "expire":
        PermissionScope.objects.update(valid_until=timezone.now() - timedelta(seconds=1))
    elif reason == "deny":
        grant_operation(person, CODE, effect="deny")
    elif reason == "binding":
        AuthorizationBinding.objects.update(is_active=False)
    elif reason == "account":
        user.is_active = False
        user.save(update_fields=["is_active"])
    elif reason == "left":
        person.employment_status = "LEFT"
        person.save(update_fields=["employment_status"])
    elif reason == "person_disabled":
        person.status = "INACTIVE"
        person.save(update_fields=["status"])
    elif reason == "projection":
        person.job_level = "冲突值"
        person.save(update_fields=["job_level"])
    elif reason == "company":
        Organization.objects.filter(pk=person.company_id).update(status="INACTIVE")
    else:
        Organization.objects.filter(pk=person.organization_id).update(deleted_at=timezone.now())
    assert not business_has_permission(user, CODE)


@pytest.mark.parametrize("kind", ["department", "position"])
def test_old_unreviewed_inactive_resource_does_not_restore_access(actor, kind):
    user, person = actor
    model = Organization if kind == "department" else Position
    pk = person.organization_id if kind == "department" else person.position_id
    model.objects.filter(pk=pk).update(status="INACTIVE", assignment_access_preserved=False)
    assert not business_has_permission(user, CODE)


def test_existing_read_scope_does_not_expand_after_stop(actor):
    user, person = actor
    grant_operation(person, "organization.view_departments", scope="department")
    other = Organization.objects.create(
        organization_code="other-visible-test",
        organization_name="其他部门",
        company_id=person.company_id,
        parent_id=person.company_id,
    )
    before = set(
        Organization.objects.filter(
            business_read_scope(user, "organization.view_departments").departments_filter()
        ).values_list("pk", flat=True)
    )
    stop(admin(), person, "department")
    after = set(
        Organization.objects.filter(
            business_read_scope(user, "organization.view_departments").departments_filter()
        ).values_list("pk", flat=True)
    )
    assert before == after == {person.organization_id}
    assert other.pk not in after


def test_own_department_can_stop_but_cannot_move(actor):
    user, person = actor
    for code in ("view_departments", "set_department_status", "reparent_department"):
        grant_operation(person, "organization." + code)
    stop(user, person, "department")
    assert business_has_permission(user, CODE)
    other = Organization.objects.create(
        organization_code="move-target",
        organization_name="移动目标",
        company_id=person.company_id,
        parent_id=person.company_id,
    )
    row = Organization.objects.get(pk=person.organization_id)
    with pytest.raises(PermissionDenied):
        services.update_department(
            user,
            row.pk,
            company_id=person.company_id,
            expected_version=row.version,
            parent_id=other.pk,
        )


@pytest.mark.parametrize("kind", ["department", "position"])
def test_reactivation_of_reviewed_legacy_resource_is_explicit_and_audited(actor, kind):
    from modules.audit.models import BusinessOperation

    user, person = actor
    model = Organization if kind == "department" else Position
    pk = person.organization_id if kind == "department" else person.position_id
    model.objects.filter(pk=pk).update(status="INACTIVE", assignment_access_preserved=False)
    row = model.objects.get(pk=pk)
    assert not business_has_permission(user, CODE)
    update = services.update_department if kind == "department" else services.update_position
    reviewer = admin()
    update(
        reviewer, pk, company_id=person.company_id, expected_version=row.version, status="ACTIVE"
    )
    assert model.objects.get(pk=pk).assignment_access_preserved is True
    assert business_has_permission(user, CODE)
    assert BusinessOperation.objects.filter(
        actor=reviewer, action=kind + ".updated", after__assignment_access_preserved=True
    ).exists()
    stop(reviewer, person, kind)
    assert business_has_permission(user, CODE)


@pytest.mark.django_db(transaction=True)
def test_migration_holds_old_inactive_and_does_not_change_roles_or_people():
    executor = MigrationExecutor(connection)
    final = executor.loader.graph.leaf_nodes()
    old = [("organization", "0015_normalized_organization_names")]
    try:
        executor.migrate(old)
        apps = MigrationExecutor(connection).loader.project_state(old).apps
        org = apps.get_model("organization", "Organization")
        pos = apps.get_model("organization", "Position")
        company = org.objects.create(
            organization_code="M-policy-company",
            organization_name="迁移公司",
            organization_type="COMPANY",
        )
        records = []
        for index, (status, deleted, expected) in enumerate(
            [
                ("ACTIVE", False, True),
                ("INACTIVE", False, False),
                ("LEGACY", False, False),
                ("ACTIVE", True, False),
            ]
        ):
            d = org.objects.create(
                organization_code=f"M-policy-d{index}",
                organization_name=f"迁移部门{index}",
                company=company,
                parent=company,
                status=status,
                deleted_at=timezone.now() if deleted else None,
            )
            p = pos.objects.create(
                position_code=f"M-policy-p{index}",
                position_name=f"迁移岗位{index}",
                company=company,
                status=status,
                deleted_at=timezone.now() if deleted else None,
            )
            records.append((d.pk, p.pk, expected, status))
        before = [
            list(apps.get_model(app, name).objects.order_by("pk").values())
            for app, name in [
                ("iam", "User"),
                ("hr", "Person"),
                ("hr", "EmploymentAssignment"),
                ("iam", "AuthorizationBinding"),
                ("iam", "PermissionScope"),
            ]
        ]
        executor = MigrationExecutor(connection)
        executor.migrate(final)
        state = executor.loader.project_state(final).apps
        for did, pid, expected, status in records:
            for name, pk in [("Organization", did), ("Position", pid)]:
                row = state.get_model("organization", name).objects.get(pk=pk)
                assert row.assignment_access_preserved is expected
                assert row.status == status
        after = [
            list(state.get_model(app, name).objects.order_by("pk").values())
            for app, name in [
                ("iam", "User"),
                ("hr", "Person"),
                ("hr", "EmploymentAssignment"),
                ("iam", "AuthorizationBinding"),
                ("iam", "PermissionScope"),
            ]
        ]
        assert after == before
    finally:
        MigrationExecutor(connection).migrate(final)


def test_stopped_parent_keeps_child_assignment_but_rejects_new_child(actor):
    from modules.organization.types import DepartmentCommand

    user, person = actor
    parent = Organization.objects.create(
        organization_code="stopped-parent",
        organization_name="上级部门",
        company_id=person.company_id,
        parent_id=person.company_id,
    )
    Organization.objects.filter(pk=person.organization_id).update(parent=parent)
    before = snapshots()
    reviewer = admin()
    services.update_department(
        reviewer,
        parent.pk,
        company_id=person.company_id,
        expected_version=parent.version,
        status="INACTIVE",
    )
    assert business_has_permission(user, CODE)
    assert snapshots() == before
    assert Organization.objects.get(pk=person.organization_id).status == "ACTIVE"
    with pytest.raises(HttpError) as exc:
        services.save_department(
            reviewer, DepartmentCommand("不能移入的新部门", person.company_id, parent.pk)
        )
    assert exc.value.status_code == 409


def test_existing_real_http_session_keeps_scope_then_revocation_applies(actor):
    from django.test import Client

    from modules.iam.models import FeishuIdentity

    user, person = actor
    view = grant_operation(person, "organization.view_departments", scope="department")
    client = Client()
    client.force_login(user)
    session = client.session
    session["iam_identity_id"] = FeishuIdentity.objects.get(user=user).pk
    session["iam_auth_version"] = user.auth_version
    session.save()
    url = "/api/v1/organization/departments"
    assert client.get(url).status_code == 200
    stop(admin(), person, "department")
    response = client.get(url)
    assert response.status_code == 200, response.content
    assert [row["organization_id"] for row in response.json()] == [person.organization_id]
    assert "assignment_access_preserved" not in response.json()[0]
    view.is_active = False
    view.save(update_fields=["is_active"])
    assert client.get(url).status_code == 403
    user.is_active = False
    user.save(update_fields=["is_active"])
    assert client.get(url).status_code == 401


@pytest.mark.django_db(transaction=True)
def test_impact_report_is_readonly_and_lists_held_assignment(actor):
    import io
    import json

    from django.core.management import call_command

    user, person = actor
    Organization.objects.filter(pk=person.organization_id).update(
        status="INACTIVE", assignment_access_preserved=False
    )
    before = snapshots()
    output = io.StringIO()
    call_command("audit_organization_stop_policy", stdout=output)
    result = json.loads(output.getvalue())
    assert result["read_only"] and not result["changes_applied"]
    assert person.organization_id in [row["pk"] for row in result["held_departments"]]
    assert person.pk in [row["person_id"] for row in result["affected_assignments"]]
    assert snapshots() == before
    assert not business_has_permission(user, CODE)
