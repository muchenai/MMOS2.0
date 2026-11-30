"""单公司内已接入组织/HR 操作的 allow 并集减 deny；不改变项目权限。"""

from django.core.exceptions import PermissionDenied
from django.utils import timezone

from ..models import User, UserPersonLink
from ..types import OrganizationObjectScope
from .authorization import evaluation_context
from .company_qualification import qualify

READ_OPERATIONS = frozenset(
    {
        "organization.view_departments",
        "hr.view_people",
        "hr.view_people_dashboard",
        "hr.view_assignment_history",
        "hr.view_person_sensitive_profile",
        "hr.view_person_material_attachments",
        "integration.view_approval_events",
    }
)
WRITE_OPERATIONS = frozenset(
    {
        "hr.edit_person",
        "hr.maintain_monthly_cost_label",
        "hr.correct_onboarding_material_contacts",
        "hr.correct_onboarding_material_education",
        "hr.correct_onboarding_material_attachments",
        "hr.correct_onboarding_material_personal",
        "hr.correct_onboarding_material_bank",
        "hr.set_person_status",
        "hr.change_primary_assignment",
        "organization.create_department",
        "organization.edit_department",
        "organization.delete_department",
        "organization.reparent_department",
        "organization.set_department_status",
    }
)
SYNC_OBJECT_OPERATIONS = frozenset(
    {
        "integration.view_sync",
        "integration.manage_mapping",
        "integration.preview_sync",
        # 只供准备检查解释已配置范围；执行仍由 pending 门槛拒绝，不能压平局部 deny。
        "integration.confirm_import",
        "iam.provision_directory_accounts",
    }
)
# 同步目标仍为同公司部门/人员；具体用例必须与领域读取/维护范围相交。
OBJECT_OPERATIONS = READ_OPERATIONS | WRITE_OPERATIONS | SYNC_OBJECT_OPERATIONS


def _company(context):
    companies = [d for d in context["departments"].values() if d.organization_type == "COMPANY"]
    if len(companies) != 1:
        return None
    company = companies[0]
    if company.parent_id is not None or company.company_id is not None:
        return None
    return company.pk


def _department_chain(department_id, company_id, context):
    """读取可包含停用部门；结构归属必须明确、无环，不能猜旧根节点。"""
    chain = []
    while department_id != company_id:
        if department_id in chain:
            return ()
        row = context["departments"].get(department_id)
        if not row or row.organization_type != "DEPARTMENT" or row.company_id != company_id:
            return ()
        chain.append(department_id)
        department_id = row.parent_id
    return tuple(chain)


def resolve_read_scope(person, operation, context):
    """纯求值：该次即时解释器的完整来源，不把局部范围压成 self/all。"""
    company_id = _company(context)
    assignment = qualify(person, context)[1]
    partitions = []
    for effect in ("allows", "denies"):
        everything, departments, people = False, set(), set()
        for row in operation[effect]:
            kind = row["scope"]
            if kind == "all":
                everything = True
            elif kind == "self":
                people.add(person.pk)
            elif kind in {"department", "department_tree"}:
                if not assignment:
                    # 无法解释的相对禁止不能悄悄失效；相对允许不产生范围。
                    everything |= effect == "denies"
                    continue
                root = assignment.organization_id
                departments.add(root)
                if kind == "department_tree":
                    departments.update(
                        pk
                        for pk in context["departments"]
                        if root in _department_chain(pk, company_id, context)
                    )
            elif kind == "departments":
                departments.update(
                    pk
                    for pk in row["department_ids"]
                    if company_id is not None and _department_chain(pk, company_id, context)
                )
                if effect == "denies" and len(
                    departments.intersection(row["department_ids"])
                ) != len(set(row["department_ids"])):
                    everything = True
            elif kind == "people":
                # 明确人员禁止总是保留；未知归属人员不能靠局部允许越过升级门槛。
                people.update(
                    pk
                    for pk in row["person_ids"]
                    if effect == "denies"
                    or (
                        company_id is not None
                        and pk in context["people"]
                        and context["people"][pk].company_id == company_id
                    )
                )
        partitions.append((everything, frozenset(departments), frozenset(people)))
    allow, deny = partitions
    return OrganizationObjectScope(company_id, *allow, *deny)


def read_scope_label(person, operation, context):
    scope = resolve_read_scope(person, operation, context)
    if not scope.has_grant:
        return "none"
    if scope.allow_all and not scope.deny_departments and not scope.deny_people:
        return "all"
    if (
        not scope.allow_all
        and not scope.allow_departments
        and scope.allow_people == {person.pk}
        and not scope.deny_people
        and not scope.deny_departments
    ):
        return "self"
    return "restricted"


def business_read_scope(actor, permission_code):
    """只对已接范围的读操作公开；每次重新读取身份、授权、有效期和结构。"""
    if permission_code not in READ_OPERATIONS:
        raise PermissionDenied
    return business_object_scope(actor, permission_code)


def business_object_scope(actor, permission_code):
    """解释已定义对象范围，不代替执行权限；写调用方须在结构锁内即时取值。"""
    from .business_authorization import business_explanation, business_permissions_enabled
    from .lifecycle_access import access_ended_user_ids

    if permission_code not in OBJECT_OPERATIONS or not business_permissions_enabled():
        raise PermissionDenied
    user = (
        User.objects.filter(
            pk=getattr(actor, "pk", None),
            is_active=True,
            is_integration_principal=False,
            integration_authorities__isnull=True,
        )
        .exclude(pk__in=access_ended_user_ids(timezone.now()))
        .first()
    )
    if not user:
        raise PermissionDenied
    if user.is_superuser:
        return OrganizationObjectScope(allow_all=True)
    link = UserPersonLink.objects.filter(user_id=user.pk).first()
    if not link:
        raise PermissionDenied
    now = timezone.now()
    context = evaluation_context(now, person_id=link.person_id)
    person = context["people"].get(link.person_id)
    if person is None:
        raise PermissionDenied
    info = business_explanation(person, now, context)
    operation = next(
        (item for item in info["operations"] if item["permission_code"] == permission_code), None
    )
    if not info["login_ready"] or operation is None:
        raise PermissionDenied
    scope = resolve_read_scope(person, operation, context)
    if not scope.has_grant:
        raise PermissionDenied
    return scope
