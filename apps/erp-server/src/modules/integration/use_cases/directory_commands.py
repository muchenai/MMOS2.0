"""确认载荷转领域公开命令；业务写入与映射由调用者放在同一逐项事务。"""

from modules.organization import services as org
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping
from modules.organization.types import DepartmentCommand, PositionCommand

from .directory_mappings import save_directory_mapping


def apply_directory_command(actor, config, item):
    after = item.after_snapshot
    common = dict(config_version=config.version)
    if item.entity_kind == "PERSON":
        from .. import services

        return services.apply_confirmed_directory_person(actor, item.pk)
    if item.entity_kind == "DEPARTMENT":
        result = org.save_department(
            actor,
            DepartmentCommand(
                name=after["name"],
                company_id=config.company_id,
                parent_id=after["parent_id"],
                expected_version=item.expected_version,
            ),
            department_id=item.organization_id,
        )
        mapping = FeishuDepartmentMapping.objects.filter(
            app_id=config.app_id, tenant_key=config.tenant.tenant_key, organization=result
        ).first()
        save_directory_mapping(
            actor,
            config.pk,
            "departments",
            result.pk,
            dict(
                **common,
                target_version=result.version,
                expected_version=mapping.version if mapping else None,
                external_id=item.external_id,
            ),
        )
        return (
            "organization",
            result.pk,
            item.organization_id is None or result.version != item.expected_version,
        )
    result = org.save_position(
        actor,
        PositionCommand(
            name=after["name"], company_id=config.company_id, expected_version=item.expected_version
        ),
        position_id=item.position_id,
    )
    mapping = FeishuPositionMapping.objects.filter(
        app_id=config.app_id,
        tenant_key=config.tenant.tenant_key,
        position=result,
        external_value_type="JOB_TITLE",
    ).first()
    save_directory_mapping(
        actor,
        config.pk,
        "positions",
        result.pk,
        dict(
            **common,
            target_version=result.version,
            expected_version=mapping.version if mapping else None,
            external_value=after["name"],
            external_value_type="JOB_TITLE",
        ),
    )
    return (
        "position",
        result.pk,
        item.position_id is None or result.version != item.expected_version,
    )
