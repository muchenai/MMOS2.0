"""MMOS 2.16.0 薪资体系一期闭环一 CLI OperationSpec 与分发器（100% 覆盖新增接口）。"""

from __future__ import annotations

from datetime import date

from pydantic import Field

from erp_server.business import StrictSchema
from erp_server.cli_helpers import (
    paged_output,
    read_spec,
    strict_input_from,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .schemas_foundation import (
    CostGradeCatalogOut,
    PayrollCardOverviewOut,
    PayrollCardSwitchIn,
    PayrollCardSwitchOut,
    PayrollConflictResolveIn,
    PayrollEntityChangesOut,
    PayrollEntityCreateIn,
    PayrollEntityListOut,
    PayrollEntityOptionsOut,
    PayrollEntityOptionsQuery,
    PayrollEntityQuery,
    PayrollEntityRow,
    PayrollEntityStatusIn,
    PayrollEntityUpdateIn,
    PayrollIdentityOut,
    PayrollIdentityUpdateIn,
    PayrollLineSegmentCreateIn,
    PayrollPersonProfileSummaryOut,
    PayrollProfileCreateIn,
    PayrollProfileDetailOut,
    PayrollProfileListQuery,
    PayrollProfilePageOut,
    PayrollProfilePersonOptionsOut,
    PayrollProfilePersonOptionsQuery,
    PayrollProfileVersionCreateIn,
    PayrollRetentionSubsidyIn,
    PayrollSensitiveAuditLogPageOut,
    PayrollSensitiveAuditLogQuery,
    PayrollSensitiveExportIn,
    PayrollSensitiveExportOut,
    PayrollSensitiveRevealIn,
    PayrollSensitiveRevealOut,
    PayrollSpecialCostPlanCreateIn,
    PayrollSpecialCostPlanDeactivateIn,
    PayrollSpecialCostPlanListOut,
    PayrollSpecialCostPlanRow,
)

_PREFIX = "/api/v1/payroll/"


class EmptyInput(StrictSchema):
    pass


class EntityIdInput(StrictSchema):
    entity_id: int = Field(strict=True, gt=0, lt=2**63)


class PersonIdInput(StrictSchema):
    person_id: int = Field(strict=True, gt=0, lt=2**63)


class ProfileDetailInput(StrictSchema):
    person_id: int = Field(strict=True, gt=0, lt=2**63)
    as_of: date | None = None


EntityUpdateCliInput = strict_input_from(
    "CliPayrollEntityUpdateInput",
    PayrollEntityUpdateIn,
    extra_fields={"entity_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
EntityStatusCliInput = strict_input_from(
    "CliPayrollEntityStatusInput",
    PayrollEntityStatusIn,
    extra_fields={"entity_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
ProfileVersionCreateCliInput = strict_input_from(
    "CliPayrollProfileVersionCreateInput",
    PayrollProfileVersionCreateIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
ConflictResolveCliInput = strict_input_from(
    "CliPayrollConflictResolveInput",
    PayrollConflictResolveIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
LineSegmentCreateCliInput = strict_input_from(
    "CliPayrollLineSegmentCreateInput",
    PayrollLineSegmentCreateIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
IdentityUpdateCliInput = strict_input_from(
    "CliPayrollIdentityUpdateInput",
    PayrollIdentityUpdateIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
RetentionSubsidyCliInput = strict_input_from(
    "CliPayrollRetentionSubsidyInput",
    PayrollRetentionSubsidyIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
CardSwitchCliInput = strict_input_from(
    "CliPayrollCardSwitchInput",
    PayrollCardSwitchIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
SpecialCostPlanCreateCliInput = strict_input_from(
    "CliPayrollSpecialCostPlanCreateInput",
    PayrollSpecialCostPlanCreateIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
SpecialCostPlanDeactivateCliInput = strict_input_from(
    "CliPayrollSpecialCostPlanDeactivateInput",
    PayrollSpecialCostPlanDeactivateIn,
    extra_fields={
        "person_id": (int, Field(strict=True, gt=0, lt=2**63)),
        "plan_id": (int, Field(strict=True, gt=0, lt=2**63)),
    },
)
SensitiveRevealCliInput = strict_input_from(
    "CliPayrollSensitiveRevealInput",
    PayrollSensitiveRevealIn,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)


FOUNDATION_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.entity.list",
        "payroll:entity:read",
        PayrollEntityQuery,
        PayrollEntityListOut,
        f"GET {_PREFIX}entities",
        domain="payroll",
        group="payroll",
        title_zh="公司发薪主体列表",
    ),
    read_spec(
        "payroll.entity.options",
        "payroll:entity:read",
        PayrollEntityOptionsQuery,
        PayrollEntityOptionsOut,
        f"GET {_PREFIX}entities/options",
        domain="payroll",
        group="payroll",
        title_zh="公司发薪主体下拉选项",
    ),
    read_spec(
        "payroll.entity.changes",
        "payroll:entity:read",
        EntityIdInput,
        PayrollEntityChangesOut,
        f"GET {_PREFIX}entities/{{entity_id}}/changes",
        domain="payroll",
        group="payroll",
        title_zh="公司发薪主体变更留痕",
    ),
    read_spec(
        "payroll.profile.list",
        "payroll:profile:read",
        PayrollProfileListQuery,
        paged_output(PayrollProfilePageOut),
        f"GET {_PREFIX}profiles",
        domain="payroll",
        group="payroll",
        title_zh="个人薪资档案列表",
    ),
    read_spec(
        "payroll.profile.person-options",
        "payroll:profile:read",
        PayrollProfilePersonOptionsQuery,
        PayrollProfilePersonOptionsOut,
        f"GET {_PREFIX}profiles/person-options",
        domain="payroll",
        group="payroll",
        title_zh="未建薪资档案人员候选项",
    ),
    read_spec(
        "payroll.profile.detail",
        "payroll:profile:read",
        ProfileDetailInput,
        PayrollProfileDetailOut,
        f"GET {_PREFIX}profiles/{{person_id}}",
        domain="payroll",
        group="payroll",
        title_zh="个人薪资档案详情",
    ),
    read_spec(
        "payroll.profile.summary",
        "payroll:profile:read",
        PersonIdInput,
        PayrollPersonProfileSummaryOut,
        f"GET {_PREFIX}profiles/{{person_id}}/summary",
        domain="payroll",
        group="payroll",
        title_zh="人员详情页薪资档案摘要",
    ),
    read_spec(
        "payroll.bank-card.overview",
        "payroll:bank-card:read",
        PersonIdInput,
        PayrollCardOverviewOut,
        f"GET {_PREFIX}profiles/{{person_id}}/bank-cards",
        domain="payroll",
        group="payroll",
        title_zh="员工发薪卡与变更记录",
    ),
    read_spec(
        "payroll.cost-grade-catalog.list",
        "payroll:profile:read",
        EmptyInput,
        CostGradeCatalogOut,
        f"GET {_PREFIX}cost-grade-catalog",
        domain="payroll",
        group="payroll",
        title_zh="16项成本标签目录与参考区间",
    ),
    read_spec(
        "payroll.special-cost-plan.list",
        "payroll:profile:read",
        PersonIdInput,
        PayrollSpecialCostPlanListOut,
        f"GET {_PREFIX}profiles/{{person_id}}/special-cost-plans",
        domain="payroll",
        group="payroll",
        title_zh="员工特殊成本方案列表",
    ),
    read_spec(
        "payroll.sensitive-audit.list",
        "payroll:audit:read",
        PayrollSensitiveAuditLogQuery,
        paged_output(PayrollSensitiveAuditLogPageOut),
        f"GET {_PREFIX}sensitive-audit-logs",
        domain="payroll",
        group="payroll",
        title_zh="薪资敏感审计日志",
    ),
)

FOUNDATION_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.entity.create",
        "payroll:entity:write",
        PayrollEntityCreateIn,
        PayrollEntityRow,
        f"POST {_PREFIX}entities",
        domain="payroll",
        group="payroll",
        title_zh="新增公司发薪主体",
    ),
    write_spec(
        "payroll.entity.update",
        "payroll:entity:write",
        EntityUpdateCliInput,
        PayrollEntityRow,
        f"PUT {_PREFIX}entities/{{entity_id}}",
        domain="payroll",
        group="payroll",
        title_zh="编辑公司发薪主体",
    ),
    write_spec(
        "payroll.entity.set-status",
        "payroll:entity:write",
        EntityStatusCliInput,
        PayrollEntityRow,
        f"POST {_PREFIX}entities/{{entity_id}}/status",
        domain="payroll",
        group="payroll",
        title_zh="启停公司发薪主体",
    ),
    write_spec(
        "payroll.profile.create",
        "payroll:profile:write",
        PayrollProfileCreateIn,
        PayrollProfileDetailOut,
        f"POST {_PREFIX}profiles",
        domain="payroll",
        group="payroll",
        title_zh="新建个人薪资档案",
    ),
    write_spec(
        "payroll.profile.version.create",
        "payroll:profile:write",
        ProfileVersionCreateCliInput,
        PayrollProfileDetailOut,
        f"POST {_PREFIX}profiles/{{person_id}}/versions",
        domain="payroll",
        group="payroll",
        title_zh="新增个人薪资标准版本",
    ),
    write_spec(
        "payroll.profile.conflict.resolve",
        "payroll:profile:write",
        ConflictResolveCliInput,
        PayrollProfileDetailOut,
        f"POST {_PREFIX}profiles/{{person_id}}/conflicts/resolve",
        domain="payroll",
        group="payroll",
        title_zh="确认同日薪资变动冲突排序",
    ),
    write_spec(
        "payroll.profile.line-segment.create",
        "payroll:profile:write",
        LineSegmentCreateCliInput,
        PayrollProfileDetailOut,
        f"POST {_PREFIX}profiles/{{person_id}}/line-segments",
        domain="payroll",
        group="payroll",
        title_zh="新增薪资线路分段",
    ),
    write_spec(
        "payroll.profile.identity.update",
        "payroll:profile:write",
        IdentityUpdateCliInput,
        PayrollIdentityOut,
        f"PUT {_PREFIX}profiles/{{person_id}}/identity",
        domain="payroll",
        group="payroll",
        title_zh="维护员工加密证件号",
    ),
    write_spec(
        "payroll.profile.retention-subsidy.update",
        "payroll:profile:write",
        RetentionSubsidyCliInput,
        PayrollProfileDetailOut,
        f"PUT {_PREFIX}profiles/{{person_id}}/retention-subsidy",
        domain="payroll",
        group="payroll",
        title_zh="维护稳岗补贴生效状态",
    ),
    write_spec(
        "payroll.bank-card.switch",
        "payroll:bank-card:write",
        CardSwitchCliInput,
        PayrollCardSwitchOut,
        f"POST {_PREFIX}profiles/{{person_id}}/bank-cards/switch",
        domain="payroll",
        group="payroll",
        title_zh="原子切换员工唯一发薪卡",
    ),
    write_spec(
        "payroll.special-cost-plan.create",
        "payroll:special-cost:write",
        SpecialCostPlanCreateCliInput,
        PayrollSpecialCostPlanRow,
        f"POST {_PREFIX}profiles/{{person_id}}/special-cost-plans",
        domain="payroll",
        group="payroll",
        title_zh="新增员工特殊成本方案",
    ),
    write_spec(
        "payroll.special-cost-plan.deactivate",
        "payroll:special-cost:write",
        SpecialCostPlanDeactivateCliInput,
        PayrollSpecialCostPlanRow,
        f"POST {_PREFIX}profiles/{{person_id}}/special-cost-plans/{{plan_id}}/deactivate",
        domain="payroll",
        group="payroll",
        title_zh="停用员工特殊成本方案",
    ),
    write_spec(
        "payroll.sensitive.reveal",
        "payroll:sensitive:export",
        SensitiveRevealCliInput,
        PayrollSensitiveRevealOut,
        f"POST {_PREFIX}profiles/{{person_id}}/sensitive/reveal",
        domain="payroll",
        group="payroll",
        title_zh="受控查看员工发薪卡或身份证明文",
    ),
    write_spec(
        "payroll.sensitive.export",
        "payroll:sensitive:export",
        PayrollSensitiveExportIn,
        PayrollSensitiveExportOut,
        f"POST {_PREFIX}profiles/sensitive/export",
        domain="payroll",
        group="payroll",
        title_zh="受控导出个人薪资档案明文CSV",
    ),
)

FOUNDATION_READ_IDS = frozenset(spec.command_id for spec in FOUNDATION_READ_SPECS)
FOUNDATION_WRITE_IDS = frozenset(spec.command_id for spec in FOUNDATION_WRITE_SPECS)


def foundation_cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.entity.list":
        return services.list_payroll_entities(actor, **params)
    if command_id == "payroll.entity.options":
        return {"items": services.payroll_entity_options(actor, **params)}
    if command_id == "payroll.entity.changes":
        return {"items": services.payroll_entity_changes(actor, params["entity_id"])}
    if command_id == "payroll.profile.list":
        return with_pagination(services.list_payroll_profiles(actor, **params), params)
    if command_id == "payroll.profile.person-options":
        return {"items": services.payroll_profile_person_options(actor, **params)}
    if command_id == "payroll.profile.detail":
        return services.payroll_profile_detail(
            actor, params["person_id"], as_of=params.get("as_of")
        )
    if command_id == "payroll.profile.summary":
        return services.payroll_person_profile_summary(actor, params["person_id"])
    if command_id == "payroll.bank-card.overview":
        return services.person_payroll_card_overview(actor, params["person_id"])
    if command_id == "payroll.cost-grade-catalog.list":
        return {"items": services.cost_grade_catalog(actor)}
    if command_id == "payroll.special-cost-plan.list":
        return {"items": services.list_special_cost_plans(actor, params["person_id"])}
    if command_id == "payroll.sensitive-audit.list":
        return with_pagination(services.list_payroll_sensitive_audit_logs(actor, **params), params)
    raise ValueError(f"Unknown payroll foundation read command: {command_id}")


def foundation_cli_write(actor, command_id: str, params: dict):
    """CLI 写分发：result_reference 严禁保存任何明文证件/卡号/CSV 或薪资金额快照，只存非敏标识。"""
    from . import services

    data = dict(params)
    if command_id == "payroll.entity.create":
        out = services.create_payroll_entity(actor, **data)
        return {"entity_id": out["id"]}, out
    if command_id == "payroll.entity.update":
        entity_id = data.pop("entity_id")
        out = services.update_payroll_entity(actor, entity_id, **data)
        return {"entity_id": entity_id}, out
    if command_id == "payroll.entity.set-status":
        entity_id = data.pop("entity_id")
        out = services.set_payroll_entity_enabled(actor, entity_id, **data)
        return {"entity_id": entity_id}, out
    if command_id == "payroll.profile.create":
        out = services.create_payroll_profile(actor, **data)
        return {"person_id": out["person_id"]}, out
    if command_id == "payroll.profile.version.create":
        person_id = data.pop("person_id")
        out = services.create_payroll_profile_version(actor, person_id, **data)
        return {"person_id": person_id}, out
    if command_id == "payroll.profile.conflict.resolve":
        person_id = data.pop("person_id")
        out = services.resolve_same_day_conflict(actor, person_id, **data)
        return {"person_id": person_id}, out
    if command_id == "payroll.profile.line-segment.create":
        person_id = data.pop("person_id")
        out = services.add_payroll_line_segment(actor, person_id, **data)
        return {"person_id": person_id}, out
    if command_id == "payroll.profile.identity.update":
        person_id = data.pop("person_id")
        out = services.update_payroll_person_identity(actor, person_id, **data)
        return {"person_id": person_id}, out
    if command_id == "payroll.profile.retention-subsidy.update":
        person_id = data.pop("person_id")
        out = services.update_retention_subsidy_action(actor, person_id, **data)
        return {"person_id": person_id}, out
    if command_id == "payroll.bank-card.switch":
        person_id = data.pop("person_id")
        out = services.switch_payroll_card(actor, person_id, **data)
        return {"person_id": person_id, "change_log_id": out["change_log"]["id"]}, out
    if command_id == "payroll.special-cost-plan.create":
        person_id = data.pop("person_id")
        out = services.create_special_cost_plan(actor, person_id, **data)
        return {"person_id": person_id, "plan_id": out["id"]}, out
    if command_id == "payroll.special-cost-plan.deactivate":
        person_id = data.pop("person_id")
        plan_id = data.pop("plan_id")
        out = services.deactivate_special_cost_plan(actor, person_id, plan_id, **data)
        return {"person_id": person_id, "plan_id": plan_id}, out
    if command_id == "payroll.sensitive.reveal":
        person_id = data.pop("person_id")
        out = services.reveal_payroll_sensitive(actor, person_id, **data)
        return {"person_id": person_id, "audit_log_id": out["audit_log_id"]}, out
    if command_id == "payroll.sensitive.export":
        out = services.export_payroll_profiles_csv(actor, **data)
        return {
            "export_sha256": out["export_sha256"],
            "audit_log_id": out["audit_log_id"],
        }, out
    raise ValueError(f"Unknown payroll foundation write command: {command_id}")


def foundation_cli_write_result(actor, command_id: str, reference: dict):
    """CLI 幂等回放：重新调用受权限保护的只读/回执服务，绝不持久化或回放明文载荷。"""
    from . import services

    if command_id in {
        "payroll.entity.create",
        "payroll.entity.update",
        "payroll.entity.set-status",
    }:
        return services.get_payroll_entity(actor, reference["entity_id"])
    if command_id in {
        "payroll.profile.create",
        "payroll.profile.version.create",
        "payroll.profile.conflict.resolve",
        "payroll.profile.line-segment.create",
        "payroll.profile.retention-subsidy.update",
    }:
        return services.payroll_profile_detail(actor, reference["person_id"])
    if command_id == "payroll.profile.identity.update":
        return services.get_payroll_person_identity(actor, reference["person_id"])
    if command_id == "payroll.bank-card.switch":
        return services.get_payroll_card_switch_receipt(
            actor, reference["person_id"], reference["change_log_id"]
        )
    if command_id in {
        "payroll.special-cost-plan.create",
        "payroll.special-cost-plan.deactivate",
    }:
        return services.get_special_cost_plan(actor, reference["person_id"], reference["plan_id"])
    if command_id == "payroll.sensitive.reveal":
        return services.get_payroll_sensitive_reveal_receipt(
            actor, reference["person_id"], reference["audit_log_id"]
        )
    if command_id == "payroll.sensitive.export":
        return services.get_payroll_sensitive_export_receipt(actor, reference["audit_log_id"])
    raise ValueError(f"Unknown payroll foundation write result: {command_id}")
