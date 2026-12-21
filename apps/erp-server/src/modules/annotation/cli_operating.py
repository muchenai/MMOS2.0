"""Phase 1 CLI adapter for operating dashboard, weekly reports, sources, and cost-profit."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    OffsetPageInput,
    ProjectIdInput,
    SearchPageInput,
    facts_digest,
    paged_output,
    read_spec,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec, SensitivePreview
from modules.organization.services import lock_structure_mutation

from .operating_dashboard_schemas import (
    OperatingComparisonOut,
    OperatingDashboardOut,
    OperatingExplanationsOut,
    OperatingPeriodComparisonOut,
    OperatingSummaryOut,
    OperatingTrendOut,
    OperatingWeeklyGroupsPage,
)
from .operating_sources_schemas import (
    ExternalRateInput,
    ExternalRateOut,
    MonthDaysInput,
    MonthDaysOut,
    OperatingSourceOptionsOut,
    OperatingSourcesOut,
)
from .operating_unsubmitted_schemas import OperatingUnsubmittedOut, OperatingUnsubmittedPage
from .operations_schemas import (
    OperatingCapabilities,
    OperatingCommentUpdate,
    OperatingManagerPage,
    OperatingProjectPage,
    OperatingReportCreate,
    OperatingReportOut,
    OperatingReportPage,
    OperatingReportUpdate,
    OperatingWorkItemPage,
)
from .project_cost_schemas import ProjectCostProfitOut, ProjectMemberFinancialSummaryOut

_PREFIX = "/api/v1/annotation-projects/"


# ---------------------------------------------------------------------------
# Input Schemas
# ---------------------------------------------------------------------------


class OperatingFilterBase(StrictSchema):
    kind: Annotated[str, Field(max_length=32)] = "week"
    selected_date: date | None = None
    custom_end: date | None = None
    project_ids: Annotated[str, Field(max_length=1000)] | None = None
    pm_id: PositiveId | None = None
    group_ids: Annotated[str, Field(max_length=1000)] | None = None


class OperatingTrendInput(OperatingFilterBase):
    kind: Annotated[str, Field(max_length=32)] = "month"
    granularity: Annotated[str, Field(max_length=32)] = "day"


class OperatingComparisonInput(OperatingFilterBase):
    mode: Annotated[str, Field(max_length=32)] = "default"
    selected_project_ids: Annotated[str, Field(max_length=1000)] | None = None
    metric: Literal["amount", "margin"] = "amount"


class OperatingExplanationsInput(OperatingFilterBase):
    category: Annotated[str, Field(max_length=64)] = "all"
    metric: Annotated[str, Field(max_length=64)] | None = None
    offset: Annotated[int, Field(ge=0, le=100000)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 20


class OperatingSummaryInput(OperatingFilterBase):
    include_actual: bool = False


class OperatingDashboardReadInput(OperatingSummaryInput):
    trend_project_ids: Annotated[str, Field(max_length=1000)] | None = None
    include_trend: bool = True
    granularity: Annotated[str, Field(max_length=32)] = "day"
    mode: Annotated[str, Field(max_length=32)] = "default"
    selected_project_ids: Annotated[str, Field(max_length=1000)] | None = None
    margin_mode: Annotated[str, Field(max_length=32)] = "default"
    margin_selected_project_ids: Annotated[str, Field(max_length=1000)] | None = None


class OperatingIssuesInput(OffsetPageInput):
    pm_id: PositiveId | None = None
    scope: Literal["mine", "supervision"] = "mine"


class OperatingProjectsInput(SearchPageInput):
    start: date | None = None
    end: date | None = None


class OperatingReportsListInput(SearchPageInput):
    project_id: PositiveId | None = None
    pm_id: PositiveId | None = None
    start: date | None = None
    end: date | None = None
    calculation_status: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED"] | None = None
    has_issues: bool = False


class OperatingWeeklyGroupsInput(OffsetPageInput):
    start: date | None = None
    end: date | None = None
    pm_id: PositiveId | None = None
    project_ids: Annotated[str, Field(max_length=1000)] | None = None
    group_ids: Annotated[str, Field(max_length=1000)] | None = None


class OperatingReportIdInput(StrictSchema):
    report_id: PositiveId


class OperatingUnsubmittedListInput(SearchPageInput):
    project_id: PositiveId | None = None
    pm_id: PositiveId | None = None
    start: date | None = None
    end: date | None = None


class OperatingUnsubmittedPreviewInput(StrictSchema):
    project_id: PositiveId
    week_start: date


class ProjectCostProfitInput(OffsetPageInput):
    project_id: PositiveId
    date_from: date | None = None
    date_to: date | None = None


# Ordinary write inputs
OperatingReportCreateCliInput = strict_input_from(
    "CliOperatingReportCreateInput",
    OperatingReportCreate,
    require_idempotency_key=True,
)
OperatingReportUpdateCliInput = strict_input_from(
    "CliOperatingReportUpdateInput",
    OperatingReportUpdate,
    extra_fields={"report_id": (PositiveId, ...)},
)
OperatingReportCommentCliInput = strict_input_from(
    "CliOperatingReportCommentInput",
    OperatingCommentUpdate,
    extra_fields={"report_id": (PositiveId, ...)},
)

# Sensitive write inputs (operating cost parameters directly affect profit calculation)
OperatingExternalRateCliInput = strict_input_from(
    "CliOperatingExternalRateInput",
    ExternalRateInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
OperatingMonthDaysCliInput = strict_input_from(
    "CliOperatingMonthDaysInput",
    MonthDaysInput,
    extra_fields={"project_id": (PositiveId, ...)},
)


# ---------------------------------------------------------------------------
# Operation Specifications (24 commands)
# ---------------------------------------------------------------------------

READ_SPECS: tuple[OperationSpec, ...] = (
    # Dashboard analytics (6)
    read_spec(
        "operating.dashboard.read",
        "operating:read",
        OperatingDashboardReadInput,
        OperatingDashboardOut,
        f"GET {_PREFIX}operations/dashboard/read",
        group="operating",
        title_zh="读取经营分析看板综合数据",
    ),
    read_spec(
        "operating.summary",
        "operating:read",
        OperatingSummaryInput,
        OperatingSummaryOut,
        f"GET {_PREFIX}operations/summary",
        group="operating",
        title_zh="读取经营汇总指标",
    ),
    read_spec(
        "operating.trend",
        "operating:read",
        OperatingTrendInput,
        OperatingTrendOut,
        f"GET {_PREFIX}operations/trend",
        group="operating",
        title_zh="读取经营趋势数据",
    ),
    read_spec(
        "operating.comparison",
        "operating:read",
        OperatingComparisonInput,
        OperatingComparisonOut,
        f"GET {_PREFIX}operations/comparison",
        group="operating",
        title_zh="读取项目经营对比",
    ),
    read_spec(
        "operating.comparison-periods",
        "operating:read",
        OperatingFilterBase,
        OperatingPeriodComparisonOut,
        f"GET {_PREFIX}operations/comparison-periods",
        group="operating",
        title_zh="读取经营周期环比对比",
    ),
    read_spec(
        "operating.explanations",
        "operating:read",
        OperatingExplanationsInput,
        paged_output(OperatingExplanationsOut),
        f"GET {_PREFIX}operations/explanations",
        group="operating",
        title_zh="读取经营口径与异常解释明细",
    ),
    # Reports & supervision (9)
    read_spec(
        "operating.capabilities",
        "operating:read",
        EmptyInput,
        OperatingCapabilities,
        f"GET {_PREFIX}operations/capabilities",
        group="operating",
        title_zh="读取经营模块权限能力",
    ),
    read_spec(
        "operating.managers",
        "operating:read",
        EmptyInput,
        OperatingManagerPage,
        f"GET {_PREFIX}operations/managers",
        group="operating",
        title_zh="读取经营督导可选项目经理",
    ),
    read_spec(
        "operating.issues",
        "operating:read",
        OperatingIssuesInput,
        paged_output(OperatingWorkItemPage),
        f"GET {_PREFIX}operations/issues",
        group="operating",
        title_zh="读取经营周报待办与异常事项",
    ),
    read_spec(
        "operating.projects",
        "operating:read",
        OperatingProjectsInput,
        paged_output(OperatingProjectPage),
        f"GET {_PREFIX}operations/projects",
        group="operating",
        title_zh="读取经营项目清单",
    ),
    read_spec(
        "operating.reports.list",
        "operating:read",
        OperatingReportsListInput,
        paged_output(OperatingReportPage),
        f"GET {_PREFIX}operations/reports",
        group="operating",
        title_zh="读取经营周报列表",
    ),
    read_spec(
        "operating.reports.weekly-groups",
        "operating:read",
        OperatingWeeklyGroupsInput,
        paged_output(OperatingWeeklyGroupsPage),
        f"GET {_PREFIX}operations/reports/weekly-groups",
        group="operating",
        title_zh="读取经营周报按周分组汇总",
    ),
    read_spec(
        "operating.reports.get",
        "operating:read",
        OperatingReportIdInput,
        OperatingReportOut,
        f"GET {_PREFIX}operations/reports/{{report_id}}",
        group="operating",
        title_zh="读取经营周报详情",
    ),
    read_spec(
        "operating.unsubmitted.list",
        "operating:read",
        OperatingUnsubmittedListInput,
        paged_output(OperatingUnsubmittedPage),
        f"GET {_PREFIX}operations/unsubmitted",
        group="operating",
        title_zh="读取未提交经营周报清单",
    ),
    read_spec(
        "operating.unsubmitted.preview",
        "operating:read",
        OperatingUnsubmittedPreviewInput,
        OperatingUnsubmittedOut,
        f"GET {_PREFIX}operations/projects/{{project_id}}/weeks/{{week_start}}",
        group="operating",
        title_zh="预览指定周经营核算数据",
    ),
    # Operating sources (2)
    read_spec(
        "operating.sources.options",
        "operating:read",
        EmptyInput,
        OperatingSourceOptionsOut,
        f"GET {_PREFIX}operating-sources/options",
        group="operating",
        title_zh="读取经营成本来源配置选项",
    ),
    read_spec(
        "operating.sources.get",
        "operating:read",
        ProjectIdInput,
        OperatingSourcesOut,
        f"GET {_PREFIX}operating-sources/{{project_id}}",
        group="operating",
        title_zh="读取项目经营成本参数来源",
    ),
    # Project cost-profit (2)
    read_spec(
        "operating.project.cost-profit",
        "operating:read",
        ProjectCostProfitInput,
        ProjectCostProfitOut,
        f"GET {_PREFIX}projects/{{project_id}}/cost-profit",
        group="operating",
        title_zh="读取项目成本利润核算明细",
        pagination_mode="none",
    ),
    read_spec(
        "operating.project.member-financial-summary",
        "operating:read",
        ProjectIdInput,
        ProjectMemberFinancialSummaryOut,
        f"GET {_PREFIX}projects/{{project_id}}/member-financial-summary",
        group="operating",
        title_zh="读取项目成员财务摘要",
    ),
)

WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "operating.reports.create",
        "operating:write",
        OperatingReportCreateCliInput,
        OperatingReportOut,
        f"POST {_PREFIX}operations/reports",
        group="operating",
        title_zh="提交项目经营周报",
    ),
    write_spec(
        "operating.reports.update",
        "operating:write",
        OperatingReportUpdateCliInput,
        OperatingReportOut,
        f"PATCH {_PREFIX}operations/reports/{{report_id}}",
        group="operating",
        title_zh="更新项目经营周报",
    ),
    write_spec(
        "operating.reports.comment",
        "operating:write",
        OperatingReportCommentCliInput,
        OperatingReportOut,
        f"PATCH {_PREFIX}operations/reports/{{report_id}}/comment",
        group="operating",
        title_zh="保存经营周报点评",
    ),
)

SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "operating.sources.rate.save",
        "operating:sources:write",
        OperatingExternalRateCliInput,
        ExternalRateOut,
        f"POST {_PREFIX}operating-sources/{{project_id}}/rates",
        group="operating",
        title_zh="保存项目外部人员成本单价",
        confirmation_mode="session",
    ),
    write_spec(
        "operating.sources.monthly-days.save",
        "operating:sources:write",
        OperatingMonthDaysCliInput,
        MonthDaysOut,
        f"POST {_PREFIX}operating-sources/{{project_id}}/monthly-days",
        group="operating",
        title_zh="保存项目客户月度折算天数",
        confirmation_mode="session",
    ),
)

READ_IDS = frozenset(spec.command_id for spec in READ_SPECS)
WRITE_IDS = frozenset(spec.command_id for spec in WRITE_SPECS)
SENSITIVE_IDS = frozenset(spec.command_id for spec in SENSITIVE_SPECS)


def operations() -> tuple[OperationSpec, ...]:
    return (*READ_SPECS, *WRITE_SPECS, *SENSITIVE_SPECS)


# ---------------------------------------------------------------------------
# Read Dispatch
# ---------------------------------------------------------------------------


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "operating.dashboard.read":
        return services.operating_dashboard_read(actor, **params)
    if command_id == "operating.summary":
        return services.operating_summary(actor, **params)
    if command_id == "operating.trend":
        return services.operating_trend(actor, **params)
    if command_id == "operating.comparison":
        return services.operating_comparison(actor, **params)
    if command_id == "operating.comparison-periods":
        return services.operating_comparison_periods(actor, **params)
    if command_id == "operating.explanations":
        return with_pagination(services.operating_explanations(actor, **params), params)
    if command_id == "operating.capabilities":
        return services.operating_capabilities(actor)
    if command_id == "operating.managers":
        return {
            "items": [
                {"pm_id": row["pm_id"], "pm_name": row["pm__name"]}
                for row in services.operating_supervision_managers(actor)
            ]
        }
    if command_id == "operating.issues":
        return with_pagination(services.operating_issues(actor, **params), params)
    if command_id == "operating.projects":
        return with_pagination(services.operating_projects(actor, **params), params)
    if command_id == "operating.reports.list":
        return with_pagination(services.operating_report_page(actor, **params), params)
    if command_id == "operating.reports.weekly-groups":
        return with_pagination(services.operating_weekly_groups(actor, **params), params)
    if command_id == "operating.reports.get":
        return services.operating_report_detail(actor, params["report_id"])
    if command_id == "operating.unsubmitted.list":
        return with_pagination(services.operating_unsubmitted(actor, **params), params)
    if command_id == "operating.unsubmitted.preview":
        return services.operating_week_preview(actor, params["project_id"], params["week_start"])
    if command_id == "operating.sources.options":
        return services.operating_source_options(actor)
    if command_id == "operating.sources.get":
        return services.list_operating_sources(actor, params["project_id"])
    if command_id == "operating.project.cost-profit":
        data = dict(params)
        project_id = data.pop("project_id")
        return services.project_cost_profit(actor, project_id, **data)
    if command_id == "operating.project.member-financial-summary":
        return services.project_member_financial_summary(actor, params["project_id"])
    raise ValueError(f"Unknown operating read command: {command_id}")


# ---------------------------------------------------------------------------
# Ordinary Write Dispatch & Replay
# ---------------------------------------------------------------------------


def cli_write(actor, command_id: str, params: dict):
    from . import services

    data = dict(params)
    if command_id == "operating.reports.create":
        result = services.create_operating_report(actor, data)
        return {"report_id": result["id"]}, result
    if command_id == "operating.reports.update":
        report_id = data.pop("report_id")
        result = services.update_operating_report(actor, report_id, data)
        return {"report_id": report_id}, result
    if command_id == "operating.reports.comment":
        report_id = data.pop("report_id")
        result = services.comment_operating_report(actor, report_id, data)
        return {"report_id": report_id}, result
    raise ValueError(f"Unknown operating write command: {command_id}")


def cli_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {
        "operating.reports.create",
        "operating.reports.update",
        "operating.reports.comment",
    }:
        return services.operating_report_detail(actor, reference["report_id"])
    raise ValueError(f"Unknown operating write result command: {command_id}")


# ---------------------------------------------------------------------------
# Sensitive Preview, Authorization, Execution & Replay
# ---------------------------------------------------------------------------


def _serialize_operating_row(row, schema):
    if isinstance(row, dict):
        return to_json_safe(row)
    return schema.model_validate(row).model_dump(mode="json")


def _row_id(row):
    return row["id"] if isinstance(row, dict) else getattr(row, "pk", getattr(row, "id", None))


def sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .use_cases.access import project_for_actor

    if lock:
        lock_structure_mutation()

    canonical = to_json_safe(params)
    project_id = params["project_id"]
    if lock:
        project_for_actor(actor, project_id, lock=True)
    current = services.list_operating_sources(actor, project_id)

    if command_id == "operating.sources.rate.save":
        if not current.get("can_manage_external_rates"):
            raise HttpError(403, "当前无权维护项目外部人员单价")
        serialized_rates = [
            _serialize_operating_row(row, ExternalRateOut) for row in current.get("rates", [])
        ]
        bindings = {
            "project_id": project_id,
            "rates_digest": facts_digest(serialized_rates),
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "person_type": params["person_type"],
            "work_stage": params.get("work_stage", "PRODUCTION"),
            "pricing_method": params["pricing_method"],
            "effective_from": str(params["effective_from"]),
        }
        return SensitivePreview(canonical, bindings, impact)

    if command_id == "operating.sources.monthly-days.save":
        if not current.get("can_manage_month_days"):
            raise HttpError(403, "当前无权维护项目月度折算天数")
        serialized_days = [
            _serialize_operating_row(row, MonthDaysOut) for row in current.get("monthly_days", [])
        ]
        bindings = {
            "project_id": project_id,
            "monthly_days_digest": facts_digest(serialized_days),
        }
        impact = {
            "action": command_id,
            "project_id": project_id,
            "month": str(params["month"]),
            "required_days": str(params["required_days"]),
        }
        return SensitivePreview(canonical, bindings, impact)

    raise ValueError(f"Unknown operating sensitive command: {command_id}")


def sensitive_authorize_plan(actor, command_id: str, params: dict, bindings: dict, impact: dict):
    return sensitive_preview(actor, command_id, params, lock=False)


def sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from datetime import date as date_cls

    from . import services

    data = dict(params)
    project_id = data.pop("project_id")
    if command_id == "operating.sources.rate.save":
        if isinstance(data.get("effective_from"), str):
            data["effective_from"] = date_cls.fromisoformat(data["effective_from"])
        result = services.save_operating_external_rate(actor, project_id, **data)
        serialized = _serialize_operating_row(result, ExternalRateOut)
        return {
            "project_id": project_id,
            "id": _row_id(result),
            "snapshot": serialized,
        }, serialized
    if command_id == "operating.sources.monthly-days.save":
        if isinstance(data.get("month"), str):
            data["month"] = date_cls.fromisoformat(data["month"])
        result = services.save_operating_month_days(actor, project_id, **data)
        serialized = _serialize_operating_row(result, MonthDaysOut)
        return {
            "project_id": project_id,
            "id": _row_id(result),
            "snapshot": serialized,
        }, serialized
    raise ValueError(f"Unknown operating sensitive execute command: {command_id}")


def sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    sources = services.list_operating_sources(actor, reference["project_id"])
    is_rate = command_id == "operating.sources.rate.save"
    bucket = "rates" if is_rate else "monthly_days"
    schema = ExternalRateOut if is_rate else MonthDaysOut
    for row in sources.get(bucket, []):
        if _row_id(row) == reference["id"]:
            return _serialize_operating_row(row, schema)
    return reference["snapshot"]
