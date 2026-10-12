"""测试夹具适配公司命令；生产代码不保留旧字典写入口。"""

from modules.organization import services
from modules.organization.models import Organization, Position
from modules.organization.types import DepartmentCommand, PositionCommand


def department(actor, data, organization_id=None):
    company = Organization.objects.get(organization_type="COMPANY")
    data = dict(data)
    if "organization_name" in data:
        data["name"] = data.pop("organization_name")
    if organization_id is not None:
        row = Organization.objects.get(pk=organization_id)
        return services.update_department(
            actor, row.pk, company_id=company.pk, expected_version=row.version, **data
        )
    return services.save_department(actor, DepartmentCommand(company_id=company.pk, **data))


def position(actor, data, position_id=None):
    company = Organization.objects.get(organization_type="COMPANY")
    data = dict(data)
    if "position_name" in data:
        data["name"] = data.pop("position_name")
    if position_id is not None:
        row = Position.objects.get(pk=position_id)
        return services.update_position(
            actor, row.pk, company_id=company.pk, expected_version=row.version, **data
        )
    return services.save_position(actor, PositionCommand(company_id=company.pk, **data))
