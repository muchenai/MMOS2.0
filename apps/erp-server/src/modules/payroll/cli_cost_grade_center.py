"""MMOS 2.0 人员成本等级动态变更与配置中心 CLI OperationSpec 与分发器（12 个接口全覆盖）。"""

from __future__ import annotations

from uuid import UUID

from pydantic import Field

from erp_server.business import NonEmpty, StrictSchema
from erp_server.cli_helpers import (
    read_spec,
    strict_input_from,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .schemas_cost_grade_center import (
    CostGradeMappingsOut,
    CostGradeMappingValidateIn,
    CostGradeMappingValidateOut,
    CostGradeRecalcRetryOut,
    CostGradeRecalculationsOut,
    CostGradeRecalculationsQuery,
    CostGradeReevaluationBatchListOut,
    CostGradeReevaluationBatchOut,
    CostGradeReevaluationBatchQuery,
    CostGradeReevaluationDetailQuery,
    CostGradeReevaluationPreviewIn,
    CostGradeReevaluationPublishIn,
    CostGradeStandardMetadataUpdateIn,
    CostGradeStandardsOut,
    CostGradeTimelineOut,
    CostGradeTimelineQuery,
    SpecialistMNonzeroQuery,
    SpecialistMNonzeroReviewOut,
)

_PREFIX = "/api/v1/payroll/cost-grade-center/"


class OptionalMonthInput(StrictSchema):
    month: str | None = Field(default=None, max_length=7)


StandardUpdateCliInput = strict_input_from(
    "CliCostGradeStandardMetadataUpdateInput",
    CostGradeStandardMetadataUpdateIn,
    extra_fields={"label": (NonEmpty, Field(max_length=32))},
)
ReevaluationDetailCliInput = strict_input_from(
    "CliCostGradeReevaluationDetailInput",
    CostGradeReevaluationDetailQuery,
    extra_fields={"batch_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
ReevaluationPublishCliInput = strict_input_from(
    "CliCostGradeReevaluationPublishInput",
    CostGradeReevaluationPublishIn,
    extra_fields={"batch_id": (int, Field(strict=True, gt=0, lt=2**63))},
)
PersonTimelineCliInput = strict_input_from(
    "CliCostGradePersonTimelineInput",
    CostGradeTimelineQuery,
    extra_fields={"person_id": (int, Field(strict=True, gt=0, lt=2**63))},
)


class RecalcRetryCliInput(StrictSchema):
    change_id: UUID


COST_GRADE_CENTER_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "payroll.cost-grade-center.standards.list",
        "payroll:cost-grade-center:read",
        OptionalMonthInput,
        CostGradeStandardsOut,
        f"GET {_PREFIX}standards",
        domain="payroll",
        group="payroll",
        title_zh="按月查询 16 项成本等级标准与人员画像",
    ),
    read_spec(
        "payroll.cost-grade-center.mappings.list",
        "payroll:cost-grade-center:read",
        OptionalMonthInput,
        CostGradeMappingsOut,
        f"GET {_PREFIX}mappings",
        domain="payroll",
        group="payroll",
        title_zh="按月查询交付部门范围与岗位成本映射",
    ),
    read_spec(
        "payroll.cost-grade-center.reevaluations.list",
        "payroll:cost-grade-center:read",
        CostGradeReevaluationBatchQuery,
        CostGradeReevaluationBatchListOut,
        f"GET {_PREFIX}reevaluations",
        domain="payroll",
        group="payroll",
        title_zh="查询成本等级改版试算与批量重评批次列表",
    ),
    read_spec(
        "payroll.cost-grade-center.reevaluations.detail",
        "payroll:cost-grade-center:sensitive:read",
        ReevaluationDetailCliInput,
        CostGradeReevaluationBatchOut,
        f"GET {_PREFIX}reevaluations/{{batch_id}}",
        domain="payroll",
        group="payroll",
        title_zh="查询成本等级试算/重评批次详情与逐人明细",
    ),
    read_spec(
        "payroll.cost-grade-center.person.timeline",
        "payroll:cost-grade-center:read",
        PersonTimelineCliInput,
        CostGradeTimelineOut,
        f"GET {_PREFIX}people/{{person_id}}/timeline",
        domain="payroll",
        group="payroll",
        title_zh="查询人员成本等级按月变更时间轴",
    ),
    read_spec(
        "payroll.cost-grade-center.reviews.specialist-m-nonzero",
        "payroll:cost-grade-center:sensitive:read",
        SpecialistMNonzeroQuery,
        SpecialistMNonzeroReviewOut,
        f"GET {_PREFIX}reviews/specialist-m-nonzero",
        domain="payroll",
        group="payroll",
        title_zh="查询交付专员岗 M≠0 复核台账",
    ),
    read_spec(
        "payroll.cost-grade-center.recalculations.list",
        "payroll:cost-grade-center:read",
        CostGradeRecalculationsQuery,
        CostGradeRecalculationsOut,
        f"GET {_PREFIX}recalculations",
        domain="payroll",
        group="payroll",
        title_zh="查询成本级别异步项目重算任务状态",
    ),
)

COST_GRADE_CENTER_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "payroll.cost-grade-center.standards.update",
        "payroll:cost-grade-center:write",
        StandardUpdateCliInput,
        CostGradeStandardsOut,
        f"PUT {_PREFIX}standards/{{label}}",
        domain="payroll",
        group="payroll",
        title_zh="维护成本等级名称、中位值、定位与人员画像",
    ),
    write_spec(
        "payroll.cost-grade-center.mappings.validate",
        "payroll:cost-grade-center:write",
        CostGradeMappingValidateIn,
        CostGradeMappingValidateOut,
        f"POST {_PREFIX}mappings/validate",
        domain="payroll",
        group="payroll",
        title_zh="校验交付部门范围与岗位成本映射草案",
    ),
    write_spec(
        "payroll.cost-grade-center.reevaluations.preview",
        "payroll:cost-grade-center:write",
        CostGradeReevaluationPreviewIn,
        CostGradeReevaluationBatchOut,
        f"POST {_PREFIX}reevaluations/preview",
        domain="payroll",
        group="payroll",
        title_zh="发起成本等级改版或上线存量校准试算预览",
    ),
    write_spec(
        "payroll.cost-grade-center.reevaluations.publish",
        "payroll:cost-grade-center:publish",
        ReevaluationPublishCliInput,
        CostGradeReevaluationBatchOut,
        f"POST {_PREFIX}reevaluations/{{batch_id}}/publish",
        domain="payroll",
        group="payroll",
        title_zh="高风险二次确认发布成本等级改版并批量重评",
        confirmation_mode="session",
    ),
    write_spec(
        "payroll.cost-grade-center.recalculations.retry",
        "payroll:cost-grade-center:retry",
        RecalcRetryCliInput,
        CostGradeRecalcRetryOut,
        f"POST {_PREFIX}recalculations/{{change_id}}/retry",
        domain="payroll",
        group="payroll",
        title_zh="重试失败的成本级别项目异步重算任务",
    ),
)

COST_GRADE_CENTER_READ_IDS = frozenset(spec.command_id for spec in COST_GRADE_CENTER_READ_SPECS)
COST_GRADE_CENTER_WRITE_IDS = frozenset(spec.command_id for spec in COST_GRADE_CENTER_WRITE_SPECS)


def cost_grade_center_cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.cost-grade-center.standards.list":
        return services.list_cost_grade_standards(actor, params.get("month"))
    if command_id == "payroll.cost-grade-center.mappings.list":
        return services.get_cost_grade_mappings(actor, params.get("month"))
    if command_id == "payroll.cost-grade-center.reevaluations.list":
        return services.list_cost_grade_reevaluation_batches(actor, **params)
    if command_id == "payroll.cost-grade-center.reevaluations.detail":
        batch_id = params.pop("batch_id")
        return services.get_cost_grade_reevaluation_batch(actor, batch_id, **params)
    if command_id == "payroll.cost-grade-center.person.timeline":
        person_id = params.pop("person_id")
        return services.person_cost_grade_timeline(actor, person_id, **params)
    if command_id == "payroll.cost-grade-center.reviews.specialist-m-nonzero":
        return services.list_specialist_m_nonzero_review(actor, **params)
    if command_id == "payroll.cost-grade-center.recalculations.list":
        return services.list_cost_grade_recalculations(actor, **params)
    raise ValueError(f"Unknown cost grade center read command: {command_id}")


def cost_grade_center_cli_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "payroll.cost-grade-center.standards.update":
        label = params.pop("label")
        out = services.update_cost_grade_standard_metadata(actor, label, **params)
        return {"month": params["month"], "snapshot": out}, out
    if command_id == "payroll.cost-grade-center.mappings.validate":
        out = services.validate_cost_grade_mapping_draft(actor, **params)
        return {"snapshot": out}, out
    if command_id == "payroll.cost-grade-center.reevaluations.preview":
        out = services.preview_cost_grade_reevaluation(actor, **params)
        return {"batch_id": out["id"], "snapshot": out}, out
    if command_id == "payroll.cost-grade-center.reevaluations.publish":
        batch_id = params.pop("batch_id")
        out = services.publish_cost_grade_reevaluation(actor, batch_id, **params)
        return {"batch_id": batch_id, "snapshot": out}, out
    if command_id == "payroll.cost-grade-center.recalculations.retry":
        out = services.retry_cost_grade_recalculation(actor, params["change_id"])
        return {"change_id": str(params["change_id"]), "snapshot": out}, out
    raise ValueError(f"Unknown cost grade center write command: {command_id}")


def cost_grade_center_cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "payroll.cost-grade-center.standards.update":
        return services.list_cost_grade_standards(actor, reference["month"])
    if command_id in {
        "payroll.cost-grade-center.reevaluations.preview",
        "payroll.cost-grade-center.reevaluations.publish",
    }:
        return services.get_cost_grade_reevaluation_batch(actor, reference["batch_id"])
    return reference["snapshot"]
