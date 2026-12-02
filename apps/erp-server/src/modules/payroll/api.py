from uuid import UUID

from ninja import File, Query, Router
from ninja.errors import HttpError
from ninja.files import UploadedFile

from erp_server.business import ERRORS, Error

from . import services
from .schemas import (
    CostGradeRates,
    CostGradeRateUpdate,
    PositionCostBatchApply,
    PositionCostBatchPreview,
    PositionCostBatchPreviewOut,
    PositionCostBatchResult,
    PositionCostChangesOut,
    PositionCostChangesQuery,
    PositionCostCreate,
    PositionCostImport,
    PositionCostImportArchivePage,
    PositionCostImportArchiveQuery,
    PositionCostImportFileOut,
    PositionCostImportOut,
    PositionCostOptionsOut,
    PositionCostOptionsQuery,
    PositionCostPage,
    PositionCostQuery,
    PositionCostRetryOut,
    PositionCostRow,
    PositionCostSummaryOut,
    PositionCostSummaryQuery,
)

router = Router(tags=["payroll"])


@router.get("cost-grade-rates", response={200: CostGradeRates, **ERRORS})
def cost_grade_rates(request, month: str | None = None):
    return services.cost_grade_rates(request.auth, month)


@router.put("cost-grade-rates/{label}", response={200: CostGradeRates, **ERRORS})
def update_cost_grade_rate(request, label: str, payload: CostGradeRateUpdate):
    return services.set_cost_grade_rate(request.auth, label, **payload.model_dump())


@router.get("position-costs/options", response={200: PositionCostOptionsOut, **ERRORS})
def position_cost_options(request, query: Query[PositionCostOptionsQuery]):
    return services.position_cost_options(request.auth, **query.model_dump())


@router.post("position-costs/batch/preview", response={200: PositionCostBatchPreviewOut, **ERRORS})
def position_cost_batch_preview(request, payload: PositionCostBatchPreview):
    return services.preview_position_cost_batch(request.auth, payload.model_dump()["commands"])


@router.post("position-costs/batch/apply", response={200: PositionCostBatchResult, **ERRORS})
def position_cost_batch_apply(request, payload: PositionCostBatchApply):
    return services.apply_position_cost_batch(request.auth, **payload.model_dump())


@router.get("position-costs/changes", response={200: PositionCostChangesOut, **ERRORS})
def position_cost_changes(request, query: Query[PositionCostChangesQuery]):
    return services.list_position_cost_changes(request.auth, **query.model_dump())


@router.post(
    "position-costs/changes/{change_id}/retry", response={200: PositionCostRetryOut, **ERRORS}
)
def position_cost_retry(request, change_id: UUID):
    return services.retry_position_cost_change_recalculation(request.auth, change_id)


@router.get("position-costs/summary/current", response={200: PositionCostSummaryOut, **ERRORS})
def position_cost_current_summary(request, query: Query[PositionCostSummaryQuery]):
    if set(request.GET) - {"offset", "limit"}:
        raise HttpError(422, "不支持的查询参数")
    return services.current_position_cost_summary(request.auth, **query.model_dump())


@router.get("position-costs", response={200: PositionCostPage, **ERRORS})
def position_costs(request, query: Query[PositionCostQuery]):
    return services.list_position_costs(request.auth, **query.model_dump())


@router.post("position-costs/versions", response={200: PositionCostRow, **ERRORS})
def position_cost_create(request, payload: PositionCostCreate):
    return services.create_position_cost(request.auth, **payload.model_dump())


@router.post(
    "position-costs/import/file", response={200: PositionCostImportFileOut, 503: Error, **ERRORS}
)
def position_cost_import_file(request, file: File[UploadedFile]):
    return services.upload_position_cost_import_file(request.auth, file)


@router.get(
    "position-costs/import/archives", response={200: PositionCostImportArchivePage, **ERRORS}
)
def position_cost_import_archives(request, query: Query[PositionCostImportArchiveQuery]):
    return services.list_position_cost_import_archives(request.auth, **query.model_dump())


@router.post("position-costs/import", response={200: PositionCostImportOut, 503: Error, **ERRORS})
def position_cost_import(request, payload: PositionCostImport):
    return services.import_position_costs(request.auth, **payload.model_dump())
