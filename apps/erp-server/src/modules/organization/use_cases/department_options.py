"""按部门维护动作返回必要上级选项，选项不是写入授权凭据。"""

from django.db import transaction
from ninja.errors import HttpError

from ..models import Organization
from .department_authorization import (
    department_guard,
    parent_in_scope,
    subtree_ids,
    visible_department,
)
from .resource_validation import active_company


@transaction.atomic
def action_department_options(actor, operation, department_id):
    from modules.iam.services import company_department_valid

    from ..services import lock_structure_mutation

    lock_structure_mutation()
    scope, require, _ = department_guard(actor)
    action_scope, read_scope = scope(operation), scope("view_departments")
    companies = list(Organization.objects.filter(organization_type="COMPANY"))
    if len(companies) != 1:
        raise HttpError(409, "公司归属尚未确认，请先完成升级回填")
    company = active_company(companies[0].pk)
    excluded = set()
    if operation == "reparent_department":
        if department_id is None:
            raise HttpError(422, "调整层级的选项必须指定源部门")
        source = visible_department(scope, department_id)
        excluded = subtree_ids(source)
        require(operation, excluded)
        require("view_departments", excluded)
    elif department_id is not None:
        raise HttpError(422, "新建部门选项不接受源部门")
    rows = list(Organization.objects.order_by("pk"))
    context = {"departments": {row.pk: row for row in rows}}
    visible = set(
        Organization.objects.filter(read_scope.departments_filter()).values_list("pk", flat=True)
    )
    allowed = set(
        Organization.objects.filter(action_scope.departments_filter()).values_list("pk", flat=True)
    )
    result = []
    for row in rows:
        if row.pk in excluded:
            continue
        if row.pk == company.pk:
            if not (action_scope.allow_all and read_scope.allow_all):
                continue
            parent_in_scope(action_scope, row.pk, company_id=company.pk)
        elif row.pk not in visible & allowed or not company_department_valid(
            row.pk, company.pk, context
        ):
            continue
        result.append(
            dict(
                id=row.pk,
                name=row.organization_name,
                company_id=company.pk,
                kind=row.organization_type,
                version=row.version,
            )
        )
    return result
