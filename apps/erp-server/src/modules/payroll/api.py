from datetime import date
from uuid import UUID

from ninja import File, Query, Router
from ninja.errors import HttpError
from ninja.files import UploadedFile

from erp_server.business import ERRORS, Error, PositiveId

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


# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环一（发薪主体、薪资档案、发薪卡、16项成本定级、敏感审计）
# ---------------------------------------------------------------------------


@router.get("entities", response={200: PayrollEntityListOut, **ERRORS})
def payroll_entities(request, query: Query[PayrollEntityQuery]):
    return services.list_payroll_entities(request.auth, **query.model_dump())


@router.get("entities/options", response={200: PayrollEntityOptionsOut, **ERRORS})
def payroll_entity_options(request, query: Query[PayrollEntityOptionsQuery]):
    return {"items": services.payroll_entity_options(request.auth, **query.model_dump())}


@router.post("entities", response={200: PayrollEntityRow, **ERRORS})
def payroll_entity_create(request, payload: PayrollEntityCreateIn):
    return services.create_payroll_entity(request.auth, **payload.model_dump())


@router.put("entities/{entity_id}", response={200: PayrollEntityRow, **ERRORS})
def payroll_entity_update(request, entity_id: PositiveId, payload: PayrollEntityUpdateIn):
    return services.update_payroll_entity(request.auth, entity_id, **payload.model_dump())


@router.post("entities/{entity_id}/status", response={200: PayrollEntityRow, **ERRORS})
def payroll_entity_set_status(request, entity_id: PositiveId, payload: PayrollEntityStatusIn):
    return services.set_payroll_entity_enabled(request.auth, entity_id, **payload.model_dump())


@router.get("entities/{entity_id}/changes", response={200: PayrollEntityChangesOut, **ERRORS})
def payroll_entity_changes(request, entity_id: PositiveId):
    return {"items": services.payroll_entity_changes(request.auth, entity_id)}


@router.get("cost-grade-catalog", response={200: CostGradeCatalogOut, **ERRORS})
def payroll_cost_grade_catalog(request):
    return {"items": services.cost_grade_catalog(request.auth)}


@router.get("profiles", response={200: PayrollProfilePageOut, **ERRORS})
def payroll_profiles(request, query: Query[PayrollProfileListQuery]):
    return services.list_payroll_profiles(request.auth, **query.model_dump())


@router.get("profiles/person-options", response={200: PayrollProfilePersonOptionsOut, **ERRORS})
def payroll_profile_person_options(request, query: Query[PayrollProfilePersonOptionsQuery]):
    return {"items": services.payroll_profile_person_options(request.auth, **query.model_dump())}


@router.post("profiles", response={200: PayrollProfileDetailOut, 503: Error, **ERRORS})
def payroll_profile_create(request, payload: PayrollProfileCreateIn):
    return services.create_payroll_profile(request.auth, **payload.model_dump())


@router.post(
    "profiles/sensitive/export", response={200: PayrollSensitiveExportOut, 503: Error, **ERRORS}
)
def payroll_sensitive_export(request, payload: PayrollSensitiveExportIn):
    return services.export_payroll_profiles_csv(request.auth, **payload.model_dump())


@router.get("profiles/{person_id}", response={200: PayrollProfileDetailOut, **ERRORS})
def payroll_profile_detail(request, person_id: PositiveId, as_of: date | None = None):
    return services.payroll_profile_detail(request.auth, person_id, as_of=as_of)


@router.get(
    "profiles/{person_id}/summary", response={200: PayrollPersonProfileSummaryOut, **ERRORS}
)
def payroll_profile_summary(request, person_id: PositiveId):
    return services.payroll_person_profile_summary(request.auth, person_id)


@router.post("profiles/{person_id}/versions", response={200: PayrollProfileDetailOut, **ERRORS})
def payroll_profile_version_create(
    request, person_id: PositiveId, payload: PayrollProfileVersionCreateIn
):
    return services.create_payroll_profile_version(
        request.auth, person_id, **payload.model_dump(exclude_unset=True)
    )


@router.post(
    "profiles/{person_id}/conflicts/resolve", response={200: PayrollProfileDetailOut, **ERRORS}
)
def payroll_profile_conflict_resolve(
    request, person_id: PositiveId, payload: PayrollConflictResolveIn
):
    return services.resolve_same_day_conflict(request.auth, person_id, **payload.model_dump())


@router.post(
    "profiles/{person_id}/line-segments", response={200: PayrollProfileDetailOut, **ERRORS}
)
def payroll_profile_line_segment_create(
    request, person_id: PositiveId, payload: PayrollLineSegmentCreateIn
):
    return services.add_payroll_line_segment(request.auth, person_id, **payload.model_dump())


@router.put(
    "profiles/{person_id}/identity", response={200: PayrollIdentityOut, 503: Error, **ERRORS}
)
def payroll_profile_identity_update(
    request, person_id: PositiveId, payload: PayrollIdentityUpdateIn
):
    return services.update_payroll_person_identity(request.auth, person_id, **payload.model_dump())


@router.put(
    "profiles/{person_id}/retention-subsidy", response={200: PayrollProfileDetailOut, **ERRORS}
)
def payroll_profile_retention_subsidy_update(
    request, person_id: PositiveId, payload: PayrollRetentionSubsidyIn
):
    return services.update_retention_subsidy_action(request.auth, person_id, **payload.model_dump())


@router.get("profiles/{person_id}/bank-cards", response={200: PayrollCardOverviewOut, **ERRORS})
def payroll_profile_bank_cards(request, person_id: PositiveId):
    return services.person_payroll_card_overview(request.auth, person_id)


@router.post(
    "profiles/{person_id}/bank-cards/switch",
    response={200: PayrollCardSwitchOut, 503: Error, **ERRORS},
)
def payroll_profile_bank_card_switch(request, person_id: PositiveId, payload: PayrollCardSwitchIn):
    return services.switch_payroll_card(request.auth, person_id, **payload.model_dump())


@router.get(
    "profiles/{person_id}/special-cost-plans",
    response={200: PayrollSpecialCostPlanListOut, **ERRORS},
)
def payroll_special_cost_plans(request, person_id: PositiveId):
    return {"items": services.list_special_cost_plans(request.auth, person_id)}


@router.post(
    "profiles/{person_id}/special-cost-plans",
    response={200: PayrollSpecialCostPlanRow, **ERRORS},
)
def payroll_special_cost_plan_create(
    request, person_id: PositiveId, payload: PayrollSpecialCostPlanCreateIn
):
    return services.create_special_cost_plan(request.auth, person_id, **payload.model_dump())


@router.post(
    "profiles/{person_id}/special-cost-plans/{plan_id}/deactivate",
    response={200: PayrollSpecialCostPlanRow, **ERRORS},
)
def payroll_special_cost_plan_deactivate(
    request,
    person_id: PositiveId,
    plan_id: PositiveId,
    payload: PayrollSpecialCostPlanDeactivateIn,
):
    return services.deactivate_special_cost_plan(
        request.auth, person_id, plan_id, **payload.model_dump()
    )


@router.post(
    "profiles/{person_id}/sensitive/reveal",
    response={200: PayrollSensitiveRevealOut, 503: Error, **ERRORS},
)
def payroll_sensitive_reveal(request, person_id: PositiveId, payload: PayrollSensitiveRevealIn):
    return services.reveal_payroll_sensitive(request.auth, person_id, **payload.model_dump())


@router.get("sensitive-audit-logs", response={200: PayrollSensitiveAuditLogPageOut, **ERRORS})
def payroll_sensitive_audit_logs(request, query: Query[PayrollSensitiveAuditLogQuery]):
    return services.list_payroll_sensitive_audit_logs(request.auth, **query.model_dump())
