"""确认载荷转领域公开命令；业务写入与映射由调用者放在同一逐项事务。"""

from modules.hr.types import DirectoryPersonCommand
from modules.organization import services as org
from modules.organization.models import FeishuDepartmentMapping, FeishuPositionMapping
from modules.organization.types import DepartmentCommand, PositionCommand

from ..models import FeishuPersonMapping
from .directory_mappings import save_directory_mapping


def apply_directory_command(actor, config, item):
    from modules.hr import services as hr

    after, before = item.after_snapshot, item.before_snapshot
    common = dict(config_version=config.version)
    if item.entity_kind == "PERSON":
        result = hr.import_directory_person(
            actor,
            DirectoryPersonCommand(
                company_id=config.company_id,
                employee_no=after["employee_no"],
                name=after["name"],
                department_id=after["department_id"],
                position_id=after["position_id"],
                person_id=item.person_id,
                expected_version=item.expected_version,
                before_name=before.get("name"),
                before_department_id=before.get("department_id"),
                before_position_id=before.get("position_id"),
                idempotency_key=f"directory-item:{item.pk}",
            ),
        )
        mapping = FeishuPersonMapping.objects.filter(
            app_id=config.app_id, tenant=config.tenant, person_id=result.person_id
        ).first()
        save_directory_mapping(
            actor,
            config.pk,
            "persons",
            result.person_id,
            dict(
                **common,
                target_version=result.result_version,
                expected_version=mapping.version if mapping else None,
                open_id=after["open_id"],
                employee_no=after["employee_no"],
                user_id=after.get("user_id") or (mapping.user_id if mapping else None),
                union_id=after.get("union_id") or (mapping.union_id if mapping else None),
            ),
        )
        return "person", result.person_id, result.changed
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
