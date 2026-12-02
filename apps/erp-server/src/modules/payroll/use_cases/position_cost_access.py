"""Fresh IAM operation authorization intersected with explicit company ownership."""

from django.core.exceptions import PermissionDenied

from modules.hr.models import Person
from modules.iam.models import User
from modules.iam.services import (
    active_person_id,
    active_user,
    business_permission_scope,
    business_permissions_enabled,
    memoized_authorization_read,
    person_access_ended,
    require_finance_workspace,
)
from modules.organization.models import Position


@memoized_authorization_read
def cost_actor(actor, *, lock=False):
    if lock:
        user = (
            User.objects.select_for_update(of=("self",))
            .filter(
                pk=getattr(actor, "pk", None),
                is_active=True,
                is_integration_principal=False,
                integration_authorities__isnull=True,
            )
            .first()
        )
    else:
        user = active_user(actor)
    if user is None or person_access_ended(user.pk):
        raise PermissionDenied
    return user


@memoized_authorization_read
def company_scope(actor):
    if actor.is_superuser:
        return None
    person = (
        Person.objects.select_related("company")
        .filter(
            pk=active_person_id(actor),
            status="ACTIVE",
            person_type="INTERNAL",
            company__organization_type="COMPANY",
            company__status="ACTIVE",
        )
        .first()
    )
    if person is None:
        raise PermissionDenied
    return person.company_id


def authorize(actor, *codes, lock=False):
    actor = cost_actor(actor, lock=lock)
    require_finance_workspace(actor)
    company_id = company_scope(actor)
    if not actor.is_superuser and (
        not business_permissions_enabled()
        or any(business_permission_scope(actor, code) != "all" for code in codes)
    ):
        raise PermissionDenied
    return actor, company_id


def authorized_positions(actor, *, codes=("payroll.view_position_costs",), position_id=None):
    actor, company_id = authorize(actor, *codes)
    rows = Position.objects.filter(company__organization_type="COMPANY")
    if company_id is not None:
        rows = rows.filter(company_id=company_id)
    if position_id is not None:
        rows = rows.filter(pk=position_id)
        if not rows.exists():
            raise PermissionDenied
    return actor, company_id, rows


def summary_positions(actor):
    actor = cost_actor(actor)
    require_finance_workspace(actor)
    company_id = company_scope(actor)
    if not actor.is_superuser:
        full = (
            business_permissions_enabled()
            and business_permission_scope(actor, "payroll.view_position_costs") == "all"
        )
        summary = (
            business_permissions_enabled()
            and business_permission_scope(actor, "payroll.view_current_position_costs") == "all"
        )
        if not full and not summary:
            raise PermissionDenied
    rows = Position.objects.filter(company__organization_type="COMPANY")
    if company_id is not None:
        rows = rows.filter(company_id=company_id)
    return rows
