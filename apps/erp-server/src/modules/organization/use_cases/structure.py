"""单公司维护；公司归属回填仍由显式 ID 清单工具完成。"""

from dataclasses import asdict
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja.errors import HttpError

from erp_server.business import validated
from modules.audit import services as audit
from modules.hr.models import EmploymentAssignment, Person
from modules.iam.models import AuthorizationBinding, PermissionScope, ProjectAuthorizationPolicy

from ..models import Organization, Position
from ..schemas import CompanyCommandInput
from ..types import CompanyCommand


def list_companies(actor):
    from modules.iam.services import require_business_permission

    # 新功能只使用粒度权限，不映射历史 manage_structure，不改变全局权限模式。
    require_business_permission(actor, "organization.view_companies")
    rows = list(Organization.objects.filter(organization_type="COMPANY").order_by("pk"))
    if len(rows) > 1:
        raise HttpError(409, "发现多个公司节点，请先核实数据，系统不支持多公司")
    return rows


def _check_deactivation(company):
    # 未回填记录不能被忽略；这里是拒绝停用，不推断其归属或修改它们。
    ownership = Q(company=company) | Q(company__isnull=True)
    if (
        Organization.objects.filter(organization_type="DEPARTMENT", status="ACTIVE")
        .filter(ownership | Q(parent=company))
        .exists()
    ):
        raise HttpError(409, "存在启用或尚未确认归属的部门")
    if Position.objects.filter(status="ACTIVE").filter(ownership).exists():
        raise HttpError(409, "存在启用或尚未确认归属的职位")
    if Person.objects.filter(status="ACTIVE").filter(ownership).exists():
        raise HttpError(409, "公司仍有有效人员或人员归属未确认")
    if (
        EmploymentAssignment.objects.filter(status="ACTIVE", effective_to__isnull=True)
        .filter(ownership)
        .exists()
    ):
        raise HttpError(409, "公司仍有有效任职或任职归属未确认")
    # 只读 IAM 依赖，不能跨模块修改授权；即使资源已停用也不能留下有效绑定。
    departments = Organization.objects.filter(organization_type="DEPARTMENT").filter(ownership)
    positions = Position.objects.filter(ownership)
    if (
        AuthorizationBinding.objects.filter(is_active=True)
        .filter(Q(department=company) | Q(department__in=departments) | Q(position__in=positions))
        .exists()
        or PermissionScope.objects.filter(is_active=True)
        .filter(Q(departments=company) | Q(departments__in=departments))
        .exists()
        or ProjectAuthorizationPolicy.objects.filter(
            Q(department=company) | Q(department__in=departments)
        ).exists()
    ):
        raise HttpError(409, "公司资源仍有关联授权，请先处理权限配置")


@transaction.atomic
def save_company(actor, command: CompanyCommand, company_id=None):
    from modules.iam.services import advance_authorization_revision, require_business_permission

    from ..services import lock_structure_mutation

    lock_structure_mutation()
    require_business_permission(
        actor,
        "organization.view_companies" if company_id is not None else "organization.create_company",
    )
    if not isinstance(command, CompanyCommand):
        raise HttpError(422, "公司维护必须使用明确的命令")
    data = validated(CompanyCommandInput, asdict(command))
    companies = Organization.objects.select_for_update().filter(organization_type="COMPANY")
    if company_id is None:
        if companies.exists():
            raise HttpError(409, "系统已有公司节点，不允许新增第二家公司")
        if data["expected_version"] is not None:
            raise HttpError(422, "新建公司不接受版本号")
        if data["status"] != "ACTIVE":
            require_business_permission(actor, "organization.set_company_status")
        company = Organization.objects.create(
            organization_code=f"ORG-{uuid4().hex[:16].upper()}",
            organization_name=data["name"],
            organization_type="COMPANY",
            status=data["status"],
        )
        before = {}
        action = "company.created"
    else:
        company = get_object_or_404(companies, pk=company_id)
        if (
            company.parent_id is not None
            or company.company_id is not None
            or companies.count() != 1
        ):
            raise HttpError(409, "公司节点结构异常，请先核实数据")
        if data["name"] != company.organization_name:
            require_business_permission(actor, "organization.edit_company")
        if data["status"] != company.status:
            require_business_permission(actor, "organization.set_company_status")
        if data["expected_version"] is None:
            raise HttpError(422, "修改公司必须提供版本号")
        if company.version != data["expected_version"]:
            raise HttpError(409, "公司资料已更新，请重新加载后编辑")
        if data["name"] == company.organization_name and data["status"] == company.status:
            return company
        if data["status"] == "INACTIVE" and company.status == "ACTIVE":
            _check_deactivation(company)
        before = dict(
            name=company.organization_name, status=company.status, version=company.version
        )
        company.organization_name = data["name"]
        company.status = data["status"]
        company.version += 1
        company.save(update_fields=["organization_name", "status", "version", "updated_at"])
        action = "company.updated"
    advance_authorization_revision()
    audit.record_business_operation(
        actor=actor,
        action=action,
        object_type="company",
        object_id=company.pk,
        before=before,
        after=dict(name=company.organization_name, status=company.status, version=company.version),
    )
    return company


@transaction.atomic
def update_company(actor, company_id, *, name=None, status=None, expected_version):
    """PATCH 合并在同一结构锁内，不用陈旧的 API 读取填充省略字段。"""
    from modules.iam.services import require_business_permission

    from ..services import lock_structure_mutation

    lock_structure_mutation()
    require_business_permission(actor, "organization.view_companies")
    company = get_object_or_404(
        Organization.objects.select_for_update().filter(organization_type="COMPANY"), pk=company_id
    )
    return save_company(
        actor,
        CompanyCommand(
            name=company.organization_name if name is None else name,
            status=company.status if status is None else status,
            expected_version=expected_version,
        ),
        company_id,
    )
