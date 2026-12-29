from datetime import date
from uuid import UUID

from django.http import HttpResponse
from ninja import File, Form, Query, Router
from ninja.errors import HttpError
from ninja.files import UploadedFile

from erp_server.business import ERRORS, Error, PositiveId

from . import (
    arrears_api,
    closing_api,
    commissions_api,
    coverage_api,
    filing_api,
    funding_api,
    payslips_api,
    services,
)
from .draft_api import router as draft_router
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
from .schemas_monthly_trial import MonthlySalaryTrialOut, MonthlySalaryTrialQuery

router = Router(tags=["payroll"])


@router.get("monthly-trial", response={200: MonthlySalaryTrialOut, **ERRORS})
def monthly_salary_trial(request, response: HttpResponse, query: Query[MonthlySalaryTrialQuery]):
    response["Cache-Control"] = "private, no-store"
    return services.monthly_salary_trial(request.auth, **query.model_dump())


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
def payroll_sensitive_reveal(
    request, response: HttpResponse, person_id: PositiveId, payload: PayrollSensitiveRevealIn
):
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return services.reveal_payroll_sensitive(request.auth, person_id, **payload.model_dump())


@router.get("sensitive-audit-logs", response={200: PayrollSensitiveAuditLogPageOut, **ERRORS})
def payroll_sensitive_audit_logs(request, query: Query[PayrollSensitiveAuditLogQuery]):
    return services.list_payroll_sensitive_audit_logs(request.auth, **query.model_dump())


# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环三（双线考勤采集、新版 8 条预检与融合）
# ---------------------------------------------------------------------------

from .schemas_attendance_fusion import (  # noqa: E402
    AttendanceBaselineDiffOut,
    AttendanceBaselineDiffQuery,
    AttendanceBaselineFreezeIn,
    AttendanceCsvExportOut,
    AttendanceCycleOverviewOut,
    AttendanceCycleSealIn,
    AttendanceExportIn,
    AttendanceFusionBuildIn,
    AttendanceFusionMonthQuery,
    AttendanceFusionPageOut,
    AttendanceFusionRowOut,
    AttendanceFusionRowsQuery,
    AttendanceIssuesPushIn,
    AttendancePrecheckIssueResolveIn,
    AttendancePrecheckIssueResolveOut,
    AttendancePrecheckIssuesOut,
    AttendancePrecheckIssuesQuery,
    AttendancePrecheckRunIn,
    AttendancePushLogOut,
    FunctionalAttendanceRereadIn,
    FunctionalImportRowOut,
    FunctionalImportsOut,
)


@router.get("attendance-fusion/overview", response={200: AttendanceCycleOverviewOut, **ERRORS})
def payroll_attendance_fusion_overview(request, query: Query[AttendanceFusionMonthQuery]):
    return services.attendance_fusion_overview(request.auth, **query.model_dump())


@router.get(
    "attendance-fusion/precheck/issues", response={200: AttendancePrecheckIssuesOut, **ERRORS}
)
def payroll_attendance_precheck_issues(request, query: Query[AttendancePrecheckIssuesQuery]):
    return services.list_attendance_precheck_issues(request.auth, **query.model_dump())


@router.post(
    "attendance-fusion/precheck/run", response={200: AttendancePrecheckIssuesOut, **ERRORS}
)
def payroll_attendance_precheck_run(request, payload: AttendancePrecheckRunIn):
    return services.run_attendance_precheck(request.auth, **payload.model_dump(exclude_unset=True))


@router.post(
    "attendance-fusion/precheck/issues/{issue_id}/resolve",
    response={200: AttendancePrecheckIssueResolveOut, **ERRORS},
)
def payroll_attendance_precheck_issue_resolve(
    request, issue_id: PositiveId, payload: AttendancePrecheckIssueResolveIn
):
    return services.resolve_attendance_precheck_issue(
        request.auth,
        issue_id=issue_id,
        **payload.model_dump(),
    )


@router.post("attendance-fusion/precheck/push", response={200: AttendancePushLogOut, **ERRORS})
def payroll_attendance_precheck_push(request, payload: AttendanceIssuesPushIn):
    return services.push_attendance_precheck_issues(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get("attendance-fusion/baseline/diff", response={200: AttendanceBaselineDiffOut, **ERRORS})
def payroll_attendance_baseline_diff(request, query: Query[AttendanceBaselineDiffQuery]):
    return services.attendance_baseline_diff(request.auth, **query.model_dump())


@router.post(
    "attendance-fusion/baseline/freeze", response={200: AttendanceBaselineDiffOut, **ERRORS}
)
def payroll_attendance_baseline_freeze(request, payload: AttendanceBaselineFreezeIn):
    return services.freeze_attendance_baseline(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.post(
    "attendance-fusion/verification/export", response={200: AttendanceCsvExportOut, **ERRORS}
)
def payroll_attendance_verification_export(request, payload: AttendanceExportIn):
    return services.export_attendance_verification_sheet(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get("attendance-fusion/functional/imports", response={200: FunctionalImportsOut, **ERRORS})
def payroll_attendance_functional_imports(request, query: Query[AttendanceFusionMonthQuery]):
    return {
        "items": services.list_functional_attendance_imports(request.auth, **query.model_dump())
    }


@router.post(
    "attendance-fusion/functional/reread", response={200: FunctionalImportRowOut, **ERRORS}
)
def payroll_attendance_functional_reread(request, payload: FunctionalAttendanceRereadIn):
    return services.reread_functional_attendance(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


_MAX_RESIGNED_IMPORT_BYTES = 10 * 1024 * 1024


@router.post(
    "attendance-fusion/functional/resigned-import",
    response={200: FunctionalImportRowOut, 400: Error, **ERRORS},
)
def payroll_attendance_resigned_import(
    request, month: str, file: File[UploadedFile], note: str = ""
):
    from ninja.errors import HttpError

    raw_bytes = file.read(_MAX_RESIGNED_IMPORT_BYTES + 1)
    if len(raw_bytes) > _MAX_RESIGNED_IMPORT_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.import_resigned_functional_attendance(
        request.auth,
        month=month,
        filename=file.name or "resigned-attendance.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )


@router.get("attendance-fusion/rows", response={200: AttendanceFusionPageOut, **ERRORS})
def payroll_attendance_fusion_rows(request, query: Query[AttendanceFusionRowsQuery]):
    return services.list_attendance_fusion_rows(request.auth, **query.model_dump())


@router.get("attendance-fusion/rows/{person_id}", response={200: AttendanceFusionRowOut, **ERRORS})
def payroll_attendance_fusion_row_detail(request, person_id: PositiveId, month: str):
    return services.attendance_fusion_row_detail(request.auth, month=month, person_id=person_id)


@router.post("attendance-fusion/build", response={200: AttendanceCycleOverviewOut, **ERRORS})
def payroll_attendance_fusion_build(request, payload: AttendanceFusionBuildIn):
    return services.build_attendance_fusion(request.auth, **payload.model_dump())


@router.post("attendance-fusion/seal", response={200: AttendanceCycleOverviewOut, **ERRORS})
def payroll_attendance_fusion_seal(request, payload: AttendanceCycleSealIn):
    return services.seal_attendance_cycle(request.auth, **payload.model_dump(exclude_unset=True))


@router.post("attendance-fusion/export", response={200: AttendanceCsvExportOut, **ERRORS})
def payroll_attendance_fusion_export(request, payload: AttendanceExportIn):
    return services.export_attendance_fusion_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


# ---------------------------------------------------------------------------
# MMOS 2.16.0 Phase 1 Loop 2 — 补贴资格台账与稳岗累计出勤引擎
# ---------------------------------------------------------------------------

from .schemas_subsidies import (  # noqa: E402
    ReferralBonusImportBatchOut,
    ReferralBonusListOut,
    ReferralBonusQuery,
    ReferralMasterSyncIn,
    ReferralMasterSyncOut,
    RetentionListOut,
    RetentionOpeningBatchOut,
    RetentionPersonDetailOut,
    RetentionQuery,
    RetentionSyncMonthIn,
    RetentionSyncMonthOut,
    SpecialSubsidyListOut,
    SpecialSubsidyMonthlyCheckIn,
    SpecialSubsidyQuery,
    SpecialSubsidyRecordOut,
    SpecialSubsidySyncIn,
    SpecialSubsidySyncOut,
    SubsidyAnomaliesPushIn,
    SubsidyAnomalyOut,
    SubsidyAnomalyResolveIn,
    SubsidyCsvExportIn,
    SubsidyCsvExportOut,
    SubsidyEligibilityOut,
    SubsidyMonthQuery,
    SubsidyOverviewOut,
    SubsidyPoliciesOut,
    SubsidyPolicyOut,
    SubsidyPolicyUpdateIn,
    SubsidyPushLogOut,
    TrainingSubsidyListOut,
    TrainingSubsidyQuery,
)

_MAX_SUBSIDY_UPLOAD_BYTES = 10 * 1024 * 1024


@router.get("subsidies/overview", response={200: SubsidyOverviewOut, **ERRORS})
def payroll_subsidies_overview(request, query: Query[SubsidyMonthQuery]):
    return services.subsidy_ledgers_overview(request.auth, **query.model_dump())


@router.get("subsidies/policies", response={200: SubsidyPoliciesOut, **ERRORS})
def payroll_subsidies_policies(request):
    return services.list_subsidy_policies(request.auth)


@router.post("subsidies/policies/update", response={200: SubsidyPolicyOut, **ERRORS})
def payroll_subsidies_policy_update(request, payload: SubsidyPolicyUpdateIn):
    return services.update_subsidy_policy(request.auth, **payload.model_dump(exclude_unset=True))


@router.get("subsidies/special", response={200: SpecialSubsidyListOut, **ERRORS})
def payroll_subsidies_special_list(request, query: Query[SpecialSubsidyQuery]):
    return services.list_special_subsidies(request.auth, **query.model_dump())


@router.post("subsidies/special/sync", response={200: SpecialSubsidySyncOut, **ERRORS})
def payroll_subsidies_special_sync(request, payload: SpecialSubsidySyncIn):
    return services.sync_special_subsidy_approvals(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.post(
    "subsidies/special/{record_id}/monthly-check",
    response={200: SpecialSubsidyRecordOut, **ERRORS},
)
def payroll_subsidies_special_monthly_check(
    request, record_id: PositiveId, payload: SpecialSubsidyMonthlyCheckIn
):
    return services.confirm_special_subsidy_monthly_check(
        request.auth, record_id=record_id, **payload.model_dump(exclude_unset=True)
    )


@router.post("subsidies/special/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_special_export(request, payload: SubsidyCsvExportIn):
    return services.export_special_subsidies_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get("subsidies/referrals", response={200: ReferralBonusListOut, **ERRORS})
def payroll_subsidies_referrals_list(request, query: Query[ReferralBonusQuery]):
    return services.list_referral_bonuses(request.auth, **query.model_dump())


@router.post("subsidies/referrals/sync-master", response={200: ReferralMasterSyncOut, **ERRORS})
def payroll_subsidies_referrals_sync_master(request, payload: ReferralMasterSyncIn):
    return services.sync_referral_bonuses_from_hr_master(request.auth, **payload.model_dump())


@router.post("subsidies/referrals/import", response={200: ReferralBonusImportBatchOut, **ERRORS})
def payroll_subsidies_referrals_import(
    request, month: str, file: File[UploadedFile], note: str = ""
):
    from ninja.errors import HttpError

    raw_bytes = file.read(_MAX_SUBSIDY_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_SUBSIDY_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.import_referral_bonuses_file(
        request.auth,
        month=month,
        filename=file.name or "referral-bonuses.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )


@router.post("subsidies/referrals/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_referrals_export(request, payload: SubsidyCsvExportIn):
    return services.export_referral_bonuses_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get("subsidies/eligibility", response={200: SubsidyEligibilityOut, **ERRORS})
def payroll_subsidies_eligibility(request, query: Query[SubsidyMonthQuery]):
    return services.list_subsidy_eligibility(request.auth, **query.model_dump())


@router.post("subsidies/internship/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_internship_export(request, payload: SubsidyCsvExportIn):
    return services.export_internship_subsidies_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.post("subsidies/commute/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_commute_export(request, payload: SubsidyCsvExportIn):
    return services.export_commute_subsidies_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.post("subsidies/anomalies/scan", response={200: SubsidyEligibilityOut, **ERRORS})
def payroll_subsidies_anomalies_scan(request, payload: SubsidyMonthQuery):
    return services.scan_subsidy_anomalies(request.auth, **payload.model_dump())


@router.post("subsidies/anomalies/push", response={200: SubsidyPushLogOut, **ERRORS})
def payroll_subsidies_anomalies_push(request, payload: SubsidyAnomaliesPushIn):
    return services.push_subsidy_anomalies(request.auth, **payload.model_dump(exclude_unset=True))


@router.post(
    "subsidies/anomalies/{anomaly_id}/resolve",
    response={200: SubsidyAnomalyOut, **ERRORS},
)
def payroll_subsidies_anomaly_resolve(
    request, anomaly_id: PositiveId, payload: SubsidyAnomalyResolveIn
):
    return services.resolve_subsidy_anomaly(
        request.auth, anomaly_id=anomaly_id, **payload.model_dump()
    )


@router.get("subsidies/retention", response={200: RetentionListOut, **ERRORS})
def payroll_subsidies_retention_list(request, query: Query[RetentionQuery]):
    return services.list_retention_tenures(request.auth, **query.model_dump())


@router.post(
    "subsidies/retention/opening-import",
    response={200: RetentionOpeningBatchOut, **ERRORS},
)
def payroll_subsidies_retention_opening_import(
    request, cutoff_month: str, file: File[UploadedFile], note: str = ""
):
    from ninja.errors import HttpError

    raw_bytes = file.read(_MAX_SUBSIDY_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_SUBSIDY_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.import_retention_opening_days(
        request.auth,
        cutoff_month=cutoff_month,
        filename=file.name or "retention-opening.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )


@router.post("subsidies/retention/sync-month", response={200: RetentionSyncMonthOut, **ERRORS})
def payroll_subsidies_retention_sync_month(request, payload: RetentionSyncMonthIn):
    return services.sync_retention_month(request.auth, **payload.model_dump())


@router.post("subsidies/retention/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_retention_export(request, payload: SubsidyCsvExportIn):
    return services.export_retention_qualified_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get(
    "subsidies/retention/{int:person_id}", response={200: RetentionPersonDetailOut, **ERRORS}
)
def payroll_subsidies_retention_detail(request, person_id: PositiveId):
    return services.retention_person_detail(request.auth, person_id=person_id)


@router.get("subsidies/training", response={200: TrainingSubsidyListOut, **ERRORS})
def payroll_subsidies_training_list(request, query: Query[TrainingSubsidyQuery]):
    return services.list_training_subsidies_readonly(request.auth, **query.model_dump())


@router.post("subsidies/training/export", response={200: SubsidyCsvExportOut, **ERRORS})
def payroll_subsidies_training_export(request, payload: SubsidyCsvExportIn):
    return services.export_training_subsidies_csv(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


# ===========================================================================
# 闭环五：财务提成导入、PM 历史亏损台账与 Offer 保底就高核算
# ===========================================================================

from .schemas_commission_ledgers import (  # noqa: E402
    CommissionBatchesListOut,
    CommissionCalculateIn,
    CommissionCalculateOut,
    CommissionCsvExportOut,
    CommissionExportIn,
    CommissionImportConfirmOut,
    CommissionImportPreviewOut,
    CommissionImportRowOut,
    CommissionImportRowRemarksIn,
    CommissionLossAlertAckIn,
    CommissionMonthQuery,
    CommissionOverviewOut,
    CommissionResultsListOut,
    CommissionResultsQuery,
    PmLossEntryOut,
    PmLossEntrySaveIn,
    PmLossListOut,
    PmLossListQuery,
    PmLossOpeningImportOut,
    PmLossPersonOptionsOut,
    PmLossPersonOptionsQuery,
    PositiveManagerPoolOut,
)

_MAX_COMMISSION_UPLOAD_BYTES = 10 * 1024 * 1024


@router.get("commissions/overview", response={200: CommissionOverviewOut, **ERRORS})
def payroll_commissions_overview(request, query: Query[CommissionMonthQuery]):
    return services.commissions_overview(request.auth, **query.model_dump())


@router.get("commissions/batches", response={200: CommissionBatchesListOut, **ERRORS})
def payroll_commissions_batches(request, query: Query[CommissionMonthQuery]):
    return services.list_commission_batches(request.auth, **query.model_dump())


@router.get("commissions/results", response={200: CommissionResultsListOut, **ERRORS})
def payroll_commissions_results(request, query: Query[CommissionResultsQuery]):
    return services.list_commission_results(request.auth, **query.model_dump())


@router.post(
    "commissions/import/preview",
    response={200: CommissionImportPreviewOut, **ERRORS},
)
def payroll_commissions_import_preview(request, month: str, file: File[UploadedFile]):
    raw_bytes = file.read(_MAX_COMMISSION_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_COMMISSION_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.preview_commission_import(
        request.auth,
        month=month,
        filename=file.name or "commission-summary.xlsx",
        raw_bytes=raw_bytes,
    )


@router.post(
    "commissions/import/confirm",
    response={200: CommissionImportConfirmOut, **ERRORS},
)
def payroll_commissions_import_confirm(
    request, month: str, file: File[UploadedFile], note: str = ""
):
    raw_bytes = file.read(_MAX_COMMISSION_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_COMMISSION_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.confirm_commission_import(
        request.auth,
        month=month,
        filename=file.name or "commission-summary.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )


@router.post(
    "commissions/import-rows/{row_id}/remarks",
    response={200: CommissionImportRowOut, **ERRORS},
)
def payroll_commissions_row_remarks(
    request, row_id: PositiveId, payload: CommissionImportRowRemarksIn
):
    return services.update_commission_row_remarks(
        request.auth, row_id=row_id, **payload.model_dump()
    )


@router.post(
    "commissions/import-rows/{row_id}/acknowledge-loss",
    response={200: CommissionImportRowOut, **ERRORS},
)
def payroll_commissions_acknowledge_loss(
    request, row_id: PositiveId, payload: CommissionLossAlertAckIn
):
    return services.acknowledge_commission_loss_alert(
        request.auth, row_id=row_id, **payload.model_dump()
    )


@router.get("commissions/pm-losses", response={200: PmLossListOut, **ERRORS})
def payroll_commissions_pm_losses(request, query: Query[PmLossListQuery]):
    return services.list_pm_loss_entries(request.auth, **query.model_dump())


@router.get(
    "commissions/pm-losses/person-options",
    response={200: PmLossPersonOptionsOut, **ERRORS},
)
def payroll_commissions_pm_loss_person_options(request, query: Query[PmLossPersonOptionsQuery]):
    return services.list_pm_loss_person_options(request.auth, **query.model_dump())


@router.post(
    "commissions/pm-losses/opening-import",
    response={200: PmLossOpeningImportOut, **ERRORS},
)
def payroll_commissions_pm_loss_opening_import(
    request, month: str, file: File[UploadedFile], note: str = ""
):
    raw_bytes = file.read(_MAX_COMMISSION_UPLOAD_BYTES + 1)
    if len(raw_bytes) > _MAX_COMMISSION_UPLOAD_BYTES:
        raise HttpError(422, "上传文件大小不能超过 10MB")
    return services.import_pm_loss_opening(
        request.auth,
        month=month,
        filename=file.name or "pm-loss-opening.xlsx",
        raw_bytes=raw_bytes,
        note=note,
    )


@router.post("commissions/pm-losses/save", response={200: PmLossEntryOut, **ERRORS})
def payroll_commissions_pm_loss_save(request, payload: PmLossEntrySaveIn):
    return services.save_pm_loss_entry(request.auth, **payload.model_dump())


@router.post("commissions/calculate", response={200: CommissionCalculateOut, **ERRORS})
def payroll_commissions_calculate(request, payload: CommissionCalculateIn):
    return services.calculate_commissions_for_month(request.auth, **payload.model_dump())


@router.get(
    "commissions/positive-manager-pool",
    response={200: PositiveManagerPoolOut, **ERRORS},
)
def payroll_commissions_positive_manager_pool(request, query: Query[CommissionMonthQuery]):
    return services.list_positive_manager_pool(request.auth, **query.model_dump())


@router.post("commissions/export/final", response={200: CommissionCsvExportOut, **ERRORS})
def payroll_commissions_export_final(request, payload: CommissionExportIn):
    return services.export_final_commissions_csv(request.auth, **payload.model_dump())


@router.post(
    "commissions/export/positive-manager-pool",
    response={200: CommissionCsvExportOut, **ERRORS},
)
def payroll_commissions_export_positive_manager_pool(request, payload: CommissionExportIn):
    return services.export_positive_manager_pool_csv(request.auth, **payload.model_dump())


# ===========================================================================
# 闭环四：社保（五险）独立参保台账、两轮增减员与重庆/成都双模板对账
# ===========================================================================

from .schemas_social_security import (  # noqa: E402
    PersonSocialSecuritySummaryOut,
    SocialAlertResolveIn,
    SocialAlertsPushIn,
    SocialAlertsPushOut,
    SocialChangeTaskListOut,
    SocialChangeTaskOut,
    SocialCsvExportOut,
    SocialImportConfirmOut,
    SocialImportPreviewOut,
    SocialLedgerExportIn,
    SocialOverviewQuery,
    SocialPaymentsLedgerOut,
    SocialPaymentsLedgerQuery,
    SocialPersonOptionsQuery,
    SocialProfilesQuery,
    SocialReconcileIn,
    SocialReconcileOut,
    SocialReconciliationAlertOut,
    SocialSecurityOverviewOut,
    SocialSecurityPersonOptionsOut,
    SocialSecurityProfileListOut,
    SocialSecurityProfileOut,
    SocialSecurityProfileUpsertIn,
    SocialStopReminderQuery,
    SocialTaskExportIn,
    SocialTaskFailIn,
    SocialTasksMergeNextMonthIn,
    SocialTasksMergeNextMonthOut,
    SocialTasksQuery,
    SocialTasksSyncIn,
    SocialTasksSyncOut,
    SocialTaskSubmitIn,
    StopReminderOverviewOut,
    StopReminderPushIn,
    StopReminderPushOut,
)

_MAX_SOCIAL_UPLOAD_BYTES = 15 * 1024 * 1024
_MAX_SOCIAL_BATCH_FILES = 30


def _read_social_uploads(files: list[UploadedFile]) -> list[tuple[str, bytes]]:
    if not files:
        raise HttpError(422, "请至少上传 1 个 .xls 或 .xlsx 文件")
    if len(files) > _MAX_SOCIAL_BATCH_FILES:
        raise HttpError(422, f"单次最多同时上传 {_MAX_SOCIAL_BATCH_FILES} 个文件")
    out: list[tuple[str, bytes]] = []
    for f in files:
        data = f.read(_MAX_SOCIAL_UPLOAD_BYTES + 1)
        if len(data) > _MAX_SOCIAL_UPLOAD_BYTES:
            raise HttpError(422, f"文件「{f.name or 'upload'}」大小不能超过 15MB")
        out.append((f.name or "upload.xlsx", data))
    return out


@router.get("social-security/overview", response={200: SocialSecurityOverviewOut, **ERRORS})
def payroll_social_security_overview(request, query: Query[SocialOverviewQuery]):
    return services.social_security_overview(request.auth, **query.model_dump())


@router.get("social-security/profiles", response={200: SocialSecurityProfileListOut, **ERRORS})
def payroll_social_security_profiles(request, query: Query[SocialProfilesQuery]):
    return services.list_social_security_profiles(request.auth, **query.model_dump())


@router.get(
    "social-security/profiles/person-options",
    response={200: SocialSecurityPersonOptionsOut, **ERRORS},
)
def payroll_social_security_person_options(request, query: Query[SocialPersonOptionsQuery]):
    return services.list_social_security_person_options(request.auth, **query.model_dump())


@router.post("social-security/profiles/save", response={200: SocialSecurityProfileOut, **ERRORS})
def payroll_social_security_profile_save(request, payload: SocialSecurityProfileUpsertIn):
    return services.upsert_social_security_profile(request.auth, **payload.model_dump())


@router.get(
    "social-security/people/{person_id}/summary",
    response={200: PersonSocialSecuritySummaryOut, **ERRORS},
)
def payroll_social_security_person_summary(request, person_id: PositiveId):
    return services.person_social_security_summary(request.auth, person_id)


@router.get("social-security/tasks", response={200: SocialChangeTaskListOut, **ERRORS})
def payroll_social_security_tasks(request, query: Query[SocialTasksQuery]):
    return services.list_social_change_tasks(request.auth, **query.model_dump())


@router.post("social-security/tasks/sync", response={200: SocialTasksSyncOut, **ERRORS})
def payroll_social_security_tasks_sync(request, payload: SocialTasksSyncIn):
    return services.sync_social_change_tasks(request.auth, **payload.model_dump())


@router.post(
    "social-security/tasks/merge-next-month",
    response={200: SocialTasksMergeNextMonthOut, **ERRORS},
)
def payroll_social_security_tasks_merge(request, payload: SocialTasksMergeNextMonthIn):
    return services.merge_second_half_tasks_to_next_month(request.auth, **payload.model_dump())


@router.post(
    "social-security/tasks/{task_id}/submit",
    response={200: SocialChangeTaskOut, **ERRORS},
)
def payroll_social_security_task_submit(request, task_id: PositiveId, payload: SocialTaskSubmitIn):
    return services.submit_social_change_task(request.auth, task_id=task_id, **payload.model_dump())


@router.post(
    "social-security/tasks/{task_id}/complete",
    response={200: SocialChangeTaskOut, **ERRORS},
)
def payroll_social_security_task_complete(
    request,
    task_id: PositiveId,
    receipt: File[UploadedFile],
    version: Form[int],
    effective_month: Form[str | None] = None,
    note: Form[str] = "",
):
    return services.complete_social_change_task(
        request.auth,
        task_id=task_id,
        version=version,
        upload=receipt,
        effective_month=effective_month or None,
        note=note,
    )


@router.post(
    "social-security/tasks/{task_id}/fail",
    response={200: SocialChangeTaskOut, **ERRORS},
)
def payroll_social_security_task_fail(request, task_id: PositiveId, payload: SocialTaskFailIn):
    return services.fail_social_change_task(request.auth, task_id=task_id, **payload.model_dump())


@router.post("social-security/tasks/export", response={200: SocialCsvExportOut, **ERRORS})
def payroll_social_security_tasks_export(request, payload: SocialTaskExportIn):
    return services.export_social_change_tasks_csv(request.auth, **payload.model_dump())


@router.get(
    "social-security/stop-reminders",
    response={200: StopReminderOverviewOut, **ERRORS},
)
def payroll_social_security_stop_reminders(request, query: Query[SocialStopReminderQuery]):
    return services.get_stop_insurance_reminders(request.auth, **query.model_dump())


@router.post(
    "social-security/stop-reminders/push",
    response={200: StopReminderPushOut, **ERRORS},
)
def payroll_social_security_stop_reminders_push(request, payload: StopReminderPushIn):
    return services.push_stop_insurance_reminders(request.auth, **payload.model_dump())


@router.post(
    "social-security/payments/preview",
    response={200: SocialImportPreviewOut, **ERRORS},
)
def payroll_social_security_payments_preview(
    request,
    payroll_entity_id: int,
    default_month: str,
    files: File[list[UploadedFile]],
    file_overrides_json: Form[str] = "",
):
    return services.preview_social_payment_import(
        request.auth,
        payroll_entity_id=payroll_entity_id,
        default_month=default_month,
        files=_read_social_uploads(files),
        file_overrides_json=file_overrides_json,
    )


@router.post(
    "social-security/payments/confirm",
    response={200: SocialImportConfirmOut, **ERRORS},
)
def payroll_social_security_payments_confirm(
    request,
    payroll_entity_id: int,
    default_month: str,
    files: File[list[UploadedFile]],
    file_overrides_json: Form[str] = "",
    note: Form[str] = "",
):
    return services.confirm_social_payment_import(
        request.auth,
        payroll_entity_id=payroll_entity_id,
        default_month=default_month,
        files=_read_social_uploads(files),
        file_overrides_json=file_overrides_json,
        note=note,
    )


@router.get(
    "social-security/payments/ledger",
    response={200: SocialPaymentsLedgerOut, **ERRORS},
)
def payroll_social_security_payments_ledger(request, query: Query[SocialPaymentsLedgerQuery]):
    return services.get_social_payments_ledger(request.auth, **query.model_dump())


@router.post(
    "social-security/payments/reconcile",
    response={200: SocialReconcileOut, **ERRORS},
)
def payroll_social_security_payments_reconcile(request, payload: SocialReconcileIn):
    return services.reconcile_social_security_month(request.auth, **payload.model_dump())


@router.post(
    "social-security/alerts/{alert_id}/resolve",
    response={200: SocialReconciliationAlertOut, **ERRORS},
)
def payroll_social_security_alert_resolve(
    request, alert_id: PositiveId, payload: SocialAlertResolveIn
):
    return services.resolve_social_reconciliation_alert(
        request.auth, alert_id=alert_id, **payload.model_dump()
    )


@router.post(
    "social-security/alerts/push",
    response={200: SocialAlertsPushOut, **ERRORS},
)
def payroll_social_security_alerts_push(request, payload: SocialAlertsPushIn):
    return services.push_social_reconciliation_alerts(request.auth, **payload.model_dump())


@router.post(
    "social-security/ledger/export",
    response={200: SocialCsvExportOut, **ERRORS},
)
def payroll_social_security_ledger_export(request, payload: SocialLedgerExportIn):
    return services.export_social_monthly_ledger_csv(request.auth, **payload.model_dump())


@router.post(
    "social-security/overdue-expenses/export",
    response={200: SocialCsvExportOut, **ERRORS},
)
def payroll_social_security_overdue_export(request, payload: SocialLedgerExportIn):
    return services.export_social_overdue_expenses_csv(request.auth, **payload.model_dump())


# ---------------------------------------------------------------------------
# MMOS 2.0 人员成本等级动态变更与配置中心（F01/F02/F03/F07/F09）
# ---------------------------------------------------------------------------


@router.get("cost-grade-center/standards", response={200: CostGradeStandardsOut, **ERRORS})
def cost_grade_center_standards(request, month: str | None = None):
    return services.list_cost_grade_standards(request.auth, month)


@router.put("cost-grade-center/standards/{label}", response={200: CostGradeStandardsOut, **ERRORS})
def cost_grade_center_standard_update(
    request, label: str, payload: CostGradeStandardMetadataUpdateIn
):
    return services.update_cost_grade_standard_metadata(request.auth, label, **payload.model_dump())


@router.get("cost-grade-center/mappings", response={200: CostGradeMappingsOut, **ERRORS})
def cost_grade_center_mappings(request, month: str | None = None):
    return services.get_cost_grade_mappings(request.auth, month)


@router.post(
    "cost-grade-center/mappings/validate",
    response={200: CostGradeMappingValidateOut, **ERRORS},
)
def cost_grade_center_mappings_validate(request, payload: CostGradeMappingValidateIn):
    return services.validate_cost_grade_mapping_draft(request.auth, **payload.model_dump())


@router.post(
    "cost-grade-center/reevaluations/preview",
    response={200: CostGradeReevaluationBatchOut, **ERRORS},
)
def cost_grade_center_reevaluation_preview(
    request, response: HttpResponse, payload: CostGradeReevaluationPreviewIn
):
    response["Cache-Control"] = "private, no-store"
    return services.preview_cost_grade_reevaluation(
        request.auth, **payload.model_dump(exclude_unset=True)
    )


@router.get(
    "cost-grade-center/reevaluations",
    response={200: CostGradeReevaluationBatchListOut, **ERRORS},
)
def cost_grade_center_reevaluations_list(request, query: Query[CostGradeReevaluationBatchQuery]):
    return services.list_cost_grade_reevaluation_batches(request.auth, **query.model_dump())


@router.get(
    "cost-grade-center/reevaluations/{batch_id}",
    response={200: CostGradeReevaluationBatchOut, **ERRORS},
)
def cost_grade_center_reevaluation_detail(
    request,
    response: HttpResponse,
    batch_id: PositiveId,
    query: Query[CostGradeReevaluationDetailQuery],
):
    response["Cache-Control"] = "private, no-store"
    return services.get_cost_grade_reevaluation_batch(request.auth, batch_id, **query.model_dump())


@router.post(
    "cost-grade-center/reevaluations/{batch_id}/publish",
    response={200: CostGradeReevaluationBatchOut, **ERRORS},
)
def cost_grade_center_reevaluation_publish(
    request,
    response: HttpResponse,
    batch_id: PositiveId,
    payload: CostGradeReevaluationPublishIn,
):
    response["Cache-Control"] = "private, no-store"
    return services.publish_cost_grade_reevaluation(request.auth, batch_id, **payload.model_dump())


@router.get(
    "cost-grade-center/people/{person_id}/timeline",
    response={200: CostGradeTimelineOut, **ERRORS},
)
def cost_grade_center_person_timeline(
    request, person_id: PositiveId, query: Query[CostGradeTimelineQuery]
):
    return services.person_cost_grade_timeline(request.auth, person_id, **query.model_dump())


@router.get(
    "cost-grade-center/reviews/specialist-m-nonzero",
    response={200: SpecialistMNonzeroReviewOut, **ERRORS},
)
def cost_grade_center_specialist_m_nonzero(
    request, response: HttpResponse, query: Query[SpecialistMNonzeroQuery]
):
    response["Cache-Control"] = "private, no-store"
    return services.list_specialist_m_nonzero_review(request.auth, **query.model_dump())


@router.get(
    "cost-grade-center/recalculations",
    response={200: CostGradeRecalculationsOut, **ERRORS},
)
def cost_grade_center_recalculations(request, query: Query[CostGradeRecalculationsQuery]):
    return services.list_cost_grade_recalculations(request.auth, **query.model_dump())


@router.post(
    "cost-grade-center/recalculations/{change_id}/retry",
    response={200: CostGradeRecalcRetryOut, **ERRORS},
)
def cost_grade_center_recalculation_retry(request, change_id: UUID):
    return services.retry_cost_grade_recalculation(request.auth, change_id)


router.add_router("", draft_router)
router.add_router("arrears", arrears_api.router)
router.add_router("closing", closing_api.router)
router.add_router("commissions", commissions_api.router)
router.add_router("coverage", coverage_api.router)
router.add_router("tax-filings", filing_api.router)
router.add_router("funding", funding_api.router)
router.add_router("payslips", payslips_api.router)
