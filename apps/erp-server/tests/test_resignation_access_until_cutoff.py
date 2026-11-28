"""离职获批暂存为离职中后，现有权限保留到访问截止；截止即失效，不等定时任务。

依据：docs/plans/2026-11-18-feishu-hr-approvals-design.md（最后工作日下一自然日 00:00
衔接访问撤销）与 docs/runbooks/organization-personnel-upgrade.md（不能提前写入离职中而
违背最后工作日仍有访问权）。新业务选择（新任职、开户、新主管）仍不接受离职中人员。
"""

from datetime import timedelta
from itertools import count

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.utils import timezone

from granular_helpers import grant_operation
from modules.hr.models import EmploymentAssignment, Person, PersonnelChange
from modules.iam import services as iam
from modules.iam.models import (
    AuthorizationBinding,
    FeishuIdentity,
    LoginGrant,
    PermissionScope,
    ProjectAuthorizationPolicy,
    RoleProfile,
    User,
    UserPersonLink,
)
from modules.organization.models import Organization
from test_approval_inbox import approval_config, ingest  # noqa: F401
from test_approval_inbox import request as signed_request
from test_approval_lifecycle_pipeline import pipeline as lifecycle_pipeline  # noqa: F401
from test_approval_lifecycle_pipeline import process
from test_resignation_authorization_boundaries import pipeline as resignation_pipeline  # noqa: F401

pytestmark = pytest.mark.django_db
CODE = "hr.view_people"
_roles = count()


@pytest.fixture
def resignation(request):
    return request.getfixturevalue("resignation_pipeline")


def department_role(department, *codes):
    """A role bound to the department, so it only applies through a qualified assignment."""
    role = RoleProfile.objects.create(
        group=Group.objects.create(name=f"离职截止角色{next(_roles)}")
    )
    binding = AuthorizationBinding.objects.create(
        role=role, target_type="department", department=department
    )
    for code in codes:
        app, codename = code.split(".")
        permission = Permission.objects.get(content_type__app_label=app, codename=codename)
        role.permissions.add(permission)
        PermissionScope.objects.create(binding=binding, permission=permission, scope="all")
    return role


def stage_resignation(state):
    event = process(ingest(*signed_request()))
    change = PersonnelChange.objects.get(source_event=event)
    state["person"].refresh_from_db()
    assert change.status == "WAITING"
    assert change.access_cutoff_at is not None
    assert state["person"].employment_status == "LEAVING"
    return change


def at(monkeypatch, moment):
    monkeypatch.setattr(timezone, "now", lambda: moment)


def test_staged_leaving_keeps_department_role_until_cutoff(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    department_role(person.organization, CODE)
    assert iam.business_permission_scope(user, CODE) == "all"
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    assert iam.business_permission_scope(user, CODE) == "all"
    assert iam.company_assignment_qualification(person.pk, allow_leaving=True) == "VALID"
    # New selections, such as a new assignment or account provisioning, still refuse it.
    assert iam.company_assignment_qualification(person.pk) == "PERSON_INELIGIBLE"
    at(monkeypatch, change.access_cutoff_at)
    # The cutoff alone ends the rights; the due worker has not run.
    assert PersonnelChange.objects.get(pk=change.pk).status == "WAITING"
    assert iam.business_permission_scope(user, CODE) == "none"
    assert (
        iam.company_assignment_qualification(person.pk, allow_leaving=True) == "PERSON_INELIGIBLE"
    )


def test_leaving_without_a_pending_resignation_keeps_no_department_rights(resignation):
    user, person = resignation["user"], resignation["person"]
    department_role(person.organization, CODE)
    Person.objects.filter(pk=person.pk).update(employment_status="LEAVING")
    # Without a verified plan there is no cutoff to honour, so LEAVING stays ineligible.
    assert iam.business_permission_scope(user, CODE) == "none"
    assert (
        iam.company_assignment_qualification(person.pk, allow_leaving=True) == "PERSON_INELIGIBLE"
    )


def test_canceled_resignation_does_not_keep_leaving_rights(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    department_role(person.organization, CODE)
    change = stage_resignation(resignation)
    # Only a WAITING plan places the boundary; a canceled one keeps nothing alive.
    PersonnelChange.objects.filter(pk=change.pk).update(status="CANCELED")
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    assert iam.business_permission_scope(user, CODE) == "none"


def test_staged_leaving_keeps_department_scoped_reads_until_cutoff(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    grant_operation(person, CODE, "department")
    assert person.organization_id in iam.business_read_scope(user, CODE).allow_departments
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    # A department scope resolves against the assignment, which stays until the cutoff.
    assert person.organization_id in iam.business_read_scope(user, CODE).allow_departments
    at(monkeypatch, change.access_cutoff_at)
    with pytest.raises(PermissionDenied):
        iam.business_read_scope(user, CODE)


def test_staged_leaving_pmo_stays_reviewer_until_cutoff(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    role = department_role(person.organization)
    ProjectAuthorizationPolicy.objects.update_or_create(
        pk=1, defaults={"department": person.organization, "role": role}
    )
    assert iam.project_reviewer_eligible(user)
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    assert iam.project_reviewer_eligible(user)
    at(monkeypatch, change.access_cutoff_at)
    assert not iam.project_reviewer_eligible(user)


def test_staged_leaving_keeps_own_quotation_responsibility_until_cutoff(resignation, monkeypatch):
    from modules.annotation.use_cases.quotation_decisions import (
        quotation_responsibility_decision,
    )

    user, person = resignation["user"], resignation["person"]
    grant_operation(person, "annotation.perform_project_quotation")
    assert quotation_responsibility_decision(user).allowed
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    assert quotation_responsibility_decision(user).allowed
    at(monkeypatch, change.access_cutoff_at)
    assert not quotation_responsibility_decision(user).allowed


def test_staged_leaving_operator_keeps_assignment_rights_until_cutoff(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    grant_operation(person, "hr.change_primary_assignment")
    target = Person.objects.create(
        employee_no="APPROVAL-TARGET",
        name="调岗对象",
        company=person.company,
        organization=person.organization,
        employment_status="EMPLOYED",
    )
    iam.require_assignment_operator(user, target.pk)
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    iam.require_assignment_operator(user, target.pk)
    at(monkeypatch, change.access_cutoff_at)
    with pytest.raises(PermissionDenied):
        iam.require_assignment_operator(user, target.pk)


def test_subordinate_of_staged_leaving_manager_keeps_qualification_until_cutoff(
    resignation, monkeypatch
):
    manager = resignation["person"]
    subordinate = Person.objects.create(
        employee_no="APPROVAL-SUB",
        name="下属",
        company=manager.company,
        organization=manager.organization,
        manager=manager,
        assignment_version=1,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=subordinate,
        company=manager.company,
        organization=manager.organization,
        manager=manager,
        effective_from=timezone.localdate() - timedelta(days=10),
    )
    assert iam.company_assignment_qualification(subordinate.pk, allow_leaving=True) == "VALID"
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    # The manager chain of existing rights accepts a manager inside a pending plan.
    assert iam.company_assignment_qualification(subordinate.pk, allow_leaving=True) == "VALID"
    # Structure decisions for new work still treat a resigning manager as invalid.
    assert iam.company_assignment_qualification(subordinate.pk) == "STRUCTURE_INVALID"
    at(monkeypatch, change.access_cutoff_at)
    # At the cutoff the chain already fails, as it will once the worker applies LEFT.
    assert (
        iam.company_assignment_qualification(subordinate.pk, allow_leaving=True)
        == "STRUCTURE_INVALID"
    )


def test_staged_leaving_keeps_company_business_permission_until_cutoff(resignation, monkeypatch):
    user, person = resignation["user"], resignation["person"]
    grant_operation(person, CODE)
    iam.require_company_business_permission(user, CODE)
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    iam.require_company_business_permission(user, CODE)
    at(monkeypatch, change.access_cutoff_at)
    with pytest.raises(PermissionDenied):
        iam.require_company_business_permission(user, CODE)


def login_ready_operator(state):
    """A second account with a full login identity and no grants, so its ceiling is empty."""
    person = Person.objects.create(
        employee_no="APPROVAL-OPERATOR",
        name="结构维护人",
        company=state["person"].company,
        organization=state["person"].organization,
        assignment_version=1,
        employment_status="EMPLOYED",
    )
    EmploymentAssignment.objects.create(
        person=person,
        company=person.company,
        organization=person.organization,
        effective_from=timezone.localdate() - timedelta(days=10),
    )
    user = User.objects.create(username="approval-operator")
    UserPersonLink.objects.create(user=user, person=person, created_by=user)
    LoginGrant.objects.create(
        user=user,
        tenant_key=state["grant"].tenant_key,
        employee_no=person.employee_no,
        display_name=person.name,
    )
    FeishuIdentity.objects.create(
        user=user,
        app_id=state["identity"].app_id,
        tenant_key=state["grant"].tenant_key,
        open_id="ou_operator",
        employee_no=person.employee_no,
    )
    return user


def test_structure_change_still_counts_staged_leaving_rights_until_cutoff(resignation, monkeypatch):
    person = resignation["person"]
    operator = login_ready_operator(resignation)
    sibling = Organization.objects.create(
        organization_code="cutoff-sibling",
        organization_name="兄弟部门",
        company=person.company,
        parent=person.company,
    )
    grant_operation(person, CODE, "department_tree")

    def move_sibling_under_leaving_department():
        # Built per call: the closure carries the authorization of that moment.
        _, validate = iam.department_write_authorization(operator)
        validate(sibling.pk, parent_id=person.organization_id, status=sibling.status)

    # The move widens the person's department tree beyond the operator's empty ceiling.
    with pytest.raises(PermissionDenied):
        move_sibling_under_leaving_department()
    change = stage_resignation(resignation)
    at(monkeypatch, change.access_cutoff_at - timedelta(seconds=1))
    with pytest.raises(PermissionDenied):
        move_sibling_under_leaving_department()
    at(monkeypatch, change.access_cutoff_at)
    # Once those rights end, the same move changes nobody's access and is allowed.
    move_sibling_under_leaving_department()
