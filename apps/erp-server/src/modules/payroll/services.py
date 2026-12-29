"""薪资计算、复核和结果的用例、事务与跨模块公开服务。"""

from . import commissions_services as commissions
from . import coverage_services as coverage
from . import funding_services as funding
from . import payslips_services as payslips
from .use_cases.close_costs import (
    approved_pay_facts,
    approved_project_costs,
    approved_project_wages,
)
from .use_cases.close_notices import (
    deliver_close_notice,
    recover_close_notices,
    retry_close_notice,
    scan_close_preflight,
)
from .use_cases.cost_grade_rates import cost_grade_rates, monthly_cost_rates, set_cost_grade_rate
from .use_cases.native_salary_inputs import closing_training_options, collect_native_inputs
from .use_cases.position_cost_commands import (
    apply_position_cost_batch,
    fail_position_cost_finalization,
    get_position_cost_change,
    position_cost_batch_change_ids,
    position_cost_changes_pending_finalization,
    position_cost_finalization_batch,
    preview_position_cost_batch,
    retry_position_cost_change_recalculation,
    set_position_cost_change_recalculation,
)
from .use_cases.position_cost_import_files import (
    import_position_costs,
    list_position_cost_import_archives,
    position_cost_import_file_access,
    position_cost_import_receipt,
    prepare_position_cost_import,
    upload_position_cost_import_file,
)
from .use_cases.position_cost_maintenance import (
    can_manage_position_costs,
    create_position_cost,
    current_position_cost_summary,
    list_position_cost_changes,
    list_position_costs,
    position_cost_capabilities,
    position_cost_options,
)
from .use_cases.position_cost_mapping import (
    apply_position_cost_mapping,
    finish_position_cost_mapping_intent,
    pending_position_cost_mapping_intents,
    position_cost_mapping_intent,
    preview_position_cost_mapping,
    record_position_cost_mapping_failure,
    retry_position_cost_identity_job,
    retry_position_cost_mapping_finalization,
)
from .use_cases.position_costs import (
    import_position_cost_csv,
    parse_position_cost_csv,
    resolve_position_cost,
    resolve_position_costs,
)
from .use_cases.salary_closing import (
    bind_salary_approval,
    calculated_salary_snapshot,
    close_dashboard,
    close_receipt,
    close_salary_month,
    closing_revisions,
    closing_waiver_candidates,
    invalidate_unarchived_salary_for_calendar,
    is_active_close,
    locked_export_identities,
    locked_salary_snapshot,
    prepare_salary,
    reopen_salary_month,
    salary_month_calendar_lock_status,
    set_tax_waiver,
    sync_salary_approval,
)

__all__ = [
    "cost_grade_rates",
    "monthly_cost_rates",
    "set_cost_grade_rate",
    "import_position_cost_csv",
    "parse_position_cost_csv",
    "resolve_position_cost",
    "resolve_position_costs",
    "apply_position_cost_mapping",
    "preview_position_cost_mapping",
    "position_cost_mapping_intent",
    "record_position_cost_mapping_failure",
    "retry_position_cost_mapping_finalization",
    "retry_position_cost_identity_job",
    "finish_position_cost_mapping_intent",
    "pending_position_cost_mapping_intents",
    "can_manage_position_costs",
    "create_position_cost",
    "import_position_costs",
    "list_position_cost_import_archives",
    "position_cost_import_file_access",
    "position_cost_import_receipt",
    "prepare_position_cost_import",
    "upload_position_cost_import_file",
    "list_position_costs",
    "position_cost_options",
    "current_position_cost_summary",
    "list_position_cost_changes",
    "position_cost_capabilities",
    "preview_position_cost_batch",
    "apply_position_cost_batch",
    "fail_position_cost_finalization",
    "get_position_cost_change",
    "position_cost_finalization_batch",
    "retry_position_cost_change_recalculation",
    "position_cost_changes_pending_finalization",
    "set_position_cost_change_recalculation",
    "position_cost_batch_change_ids",
]


__all__ += ["approved_pay_facts", "approved_project_costs", "approved_project_wages"]


def position_cost_reminder_company_scope(actor):
    """Return current cost-maintenance ownership for safe reminder routing."""
    from django.core.exceptions import PermissionDenied

    from .use_cases.position_cost_access import authorize

    for code in ("payroll.change_position_costs", "payroll.create_position_costs"):
        try:
            _, company_id = authorize(actor, "payroll.view_position_costs", code)
            from .use_cases.position_cost_projection import require_cost_input

            require_cost_input(
                actor,
                ("effective_month", "daily_cost")
                if code == "payroll.change_position_costs"
                else ("position_name", "effective_month", "daily_cost"),
            )
            return {"allowed": True, "company_id": company_id}
        except PermissionDenied:
            continue
    return {"allowed": False, "company_id": None}


__all__ += ["position_cost_reminder_company_scope"]


def parse_training_subsidy_days(value, *, maximum=2, decimal_places=1):
    from .use_cases.training_subsidy import training_days

    return training_days(value, maximum=maximum, decimal_places=decimal_places)


def record_training_subsidy(candidate_id, *, basis, days, actor_id, reason="", maximum=2):
    from .use_cases.training_subsidy import PayableAlreadyUsed
    from .use_cases.training_subsidy import record_training_subsidy as record

    try:
        record(
            candidate_id, basis=basis, days=days, actor_id=actor_id, reason=reason, maximum=maximum
        )
    except PayableAlreadyUsed:
        return False
    return True


def read_training_subsidies(candidate_ids, *, include_amount):
    from .use_cases.training_subsidy import read_training_subsidies as read

    return read(candidate_ids, include_amount=include_amount)


from .use_cases.cost_grade_mappings import (  # noqa: E402
    effective_delivery_scope,
    get_cost_grade_mappings,
    seed_default_cost_grade_mappings_for_month,
    validate_cost_grade_mapping_draft,
)
from .use_cases.cost_grade_reevaluation import (  # noqa: E402
    get_cost_grade_reevaluation_batch,
    list_cost_grade_recalculations,
    list_cost_grade_reevaluation_batches,
    preview_cost_grade_reevaluation,
    publish_cost_grade_reevaluation,
    retry_cost_grade_recalculation,
)
from .use_cases.cost_grade_standards import (  # noqa: E402
    list_cost_grade_standards,
    update_cost_grade_standard_metadata,
)
from .use_cases.december_cost_rates import (  # noqa: E402
    december_cost_labels,
    december_cost_rates,
    publish_december_cost_rates,
)
from .use_cases.payroll_access import (  # noqa: E402
    has_payroll_permission,
    payroll_foundation_capabilities,
)
from .use_cases.payroll_cards import (  # noqa: E402
    get_payroll_card_switch_receipt,
    person_payroll_card_overview,
    switch_payroll_card,
)
from .use_cases.payroll_cost_grading import (  # noqa: E402
    cost_grade_catalog,
    create_special_cost_plan,
    deactivate_special_cost_plan,
    effective_cost_grade_for_person,
    get_special_cost_plan,
    list_special_cost_plans,
    list_specialist_m_nonzero_review,
    person_cost_grade_timeline,
    recalculate_cost_grade_for_assignment,
    record_manual_cost_label_change,
    sweep_expired_special_cost_plans,
)


def effective_delivery_department_scope_for_month(month):
    """跨模块只读公开入口：返回 (是否已配置 F02 范围, 展开交付部门 ID 集合)。"""
    scope_ver, _, expanded = effective_delivery_scope(month)
    return (scope_ver is not None), expanded


from .use_cases.payroll_entities import (  # noqa: E402
    create_payroll_entity,
    get_payroll_entity,
    list_enabled_payroll_entities_internal,
    list_payroll_entities,
    payroll_entity_changes,
    payroll_entity_options,
    set_payroll_entity_enabled,
    update_payroll_entity,
)
from .use_cases.payroll_identity import (  # noqa: E402
    ID_CARD_PATTERN,
    canonical_id_number,
    decrypt_id_number,
    id_number_digest_for_lookup,
    payroll_identity_storage_ready,
    save_person_identity,
)
from .use_cases.payroll_profiles import (  # noqa: E402
    add_payroll_line_segment,
    create_payroll_profile,
    create_payroll_profile_version,
    export_payroll_profiles_csv,
    get_payroll_person_identity,
    get_payroll_sensitive_export_receipt,
    get_payroll_sensitive_reveal_receipt,
    list_payroll_profiles,
    list_payroll_sensitive_audit_logs,
    payroll_person_profile_summary,
    payroll_profile_detail,
    payroll_profile_person_options,
    pm_guaranteed_performance_internal,
    probation_due_profiles_internal,
    resolve_same_day_conflict,
    reveal_payroll_sensitive,
    set_retention_subsidy_status,
    update_payroll_person_identity,
    update_retention_subsidy_action,
    version_as_of_date,
)

__all__ += [
    "december_cost_labels",
    "december_cost_rates",
    "publish_december_cost_rates",
    "has_payroll_permission",
    "payroll_foundation_capabilities",
    "get_payroll_entity",
    "list_payroll_entities",
    "payroll_entity_options",
    "list_enabled_payroll_entities_internal",
    "create_payroll_entity",
    "update_payroll_entity",
    "set_payroll_entity_enabled",
    "payroll_entity_changes",
    "list_payroll_profiles",
    "payroll_profile_person_options",
    "payroll_profile_detail",
    "payroll_person_profile_summary",
    "create_payroll_profile",
    "create_payroll_profile_version",
    "resolve_same_day_conflict",
    "add_payroll_line_segment",
    "update_payroll_person_identity",
    "get_payroll_person_identity",
    "ID_CARD_PATTERN",
    "canonical_id_number",
    "decrypt_id_number",
    "id_number_digest_for_lookup",
    "payroll_identity_storage_ready",
    "save_person_identity",
    "set_retention_subsidy_status",
    "update_retention_subsidy_action",
    "reveal_payroll_sensitive",
    "get_payroll_sensitive_reveal_receipt",
    "export_payroll_profiles_csv",
    "get_payroll_sensitive_export_receipt",
    "list_payroll_sensitive_audit_logs",
    "person_payroll_card_overview",
    "switch_payroll_card",
    "get_payroll_card_switch_receipt",
    "cost_grade_catalog",
    "effective_cost_grade_for_person",
    "list_special_cost_plans",
    "get_special_cost_plan",
    "create_special_cost_plan",
    "deactivate_special_cost_plan",
    "effective_delivery_department_scope_for_month",
    "list_cost_grade_standards",
    "update_cost_grade_standard_metadata",
    "get_cost_grade_mappings",
    "validate_cost_grade_mapping_draft",
    "seed_default_cost_grade_mappings_for_month",
    "preview_cost_grade_reevaluation",
    "publish_cost_grade_reevaluation",
    "get_cost_grade_reevaluation_batch",
    "list_cost_grade_reevaluation_batches",
    "recalculate_cost_grade_for_assignment",
    "record_manual_cost_label_change",
    "sweep_expired_special_cost_plans",
    "person_cost_grade_timeline",
    "list_specialist_m_nonzero_review",
    "list_cost_grade_recalculations",
    "retry_cost_grade_recalculation",
    "probation_due_profiles_internal",
    "pm_guaranteed_performance_internal",
    "version_as_of_date",
]

__all__ += [
    "deliver_close_notice",
    "recover_close_notices",
    "retry_close_notice",
    "scan_close_preflight",
    "collect_native_inputs",
    "closing_training_options",
    "closing_revisions",
    "closing_waiver_candidates",
    "commissions",
    "coverage",
    "funding",
    "payslips",
    "calculated_salary_snapshot",
    "invalidate_unarchived_salary_for_calendar",
    "is_active_close",
    "salary_month_calendar_lock_status",
    "bind_salary_approval",
    "sync_salary_approval",
    "locked_salary_snapshot",
    "locked_export_identities",
    "close_dashboard",
    "prepare_salary",
    "close_salary_month",
    "reopen_salary_month",
    "set_tax_waiver",
    "close_receipt",
    "withdraw_person_calculated_drafts",
]
from .use_cases import arrears_import as arrears  # noqa: E402

__all__ += ["arrears"]
from .use_cases.monthly_adjustments import (  # noqa: E402
    adjustment_receipt,
    save_monthly_adjustment,
    withdraw_person_calculated_drafts,
)
from .use_cases.monthly_reconciliation import monthly_salary_reconciliation  # noqa: E402
from .use_cases.monthly_salary_trial import monthly_salary_trial  # noqa: E402
from .use_cases.rate_evidence import rate_approval_receipt, save_monthly_rate_approval  # noqa: E402


def confirmed_benefits_for_monthly_salary(*, month, person_ids):
    from .use_cases.monthly_source_releases import read_publication

    return read_publication("benefits", month=month, person_ids=person_ids)


def confirmed_performance_for_monthly_salary(*, month, person_ids):
    from .use_cases.monthly_source_releases import read_publication

    return read_publication("performance", month=month, person_ids=person_ids)


def confirmed_training_for_monthly_salary(*, month, person_ids):
    from .use_cases.monthly_source_releases import read_publication

    return read_publication("training", month=month, person_ids=person_ids)


def confirmed_social_for_monthly_salary(*, month, person_ids):
    from .use_cases.monthly_source_releases import read_publication

    return read_publication("insurance", month=month, person_ids=person_ids)


__all__ += [
    "confirmed_benefits_for_monthly_salary",
    "confirmed_performance_for_monthly_salary",
    "confirmed_training_for_monthly_salary",
    "confirmed_social_for_monthly_salary",
]


def statutory_entity_options(actor):
    from .use_cases.payroll_access import (
        PERM_CONFIRM_STATUTORY,
        PERM_MANAGE_STATUTORY,
        require_any_payroll_permission,
    )

    require_any_payroll_permission(actor, PERM_MANAGE_STATUTORY, PERM_CONFIRM_STATUTORY)
    return {
        "items": [
            {"id": row.pk, "name": row.name} for row in list_enabled_payroll_entities_internal()
        ]
    }


def stage_statutory_batch(actor, **kwargs):
    from .use_cases.statutory_batches import stage_statutory_batch as stage

    return stage(actor, **kwargs)


def list_statutory_batches(actor, **query):
    from .use_cases.statutory_batches import list_statutory_batches as read

    return read(actor, **query)


def get_statutory_batch(actor, batch_id):
    from .use_cases.statutory_batches import get_statutory_batch as read

    return read(actor, batch_id)


def review_statutory_row(actor, batch_id, **values):
    from .use_cases.statutory_batches import review_statutory_row as review

    return review(actor, batch_id, **values)


def confirm_statutory_batch(actor, batch_id, **values):
    from .use_cases.statutory_batches import confirm_statutory_batch as confirm

    return confirm(actor, batch_id, **values)


__all__ += [
    "monthly_salary_reconciliation",
    "statutory_entity_options",
    "stage_statutory_batch",
    "list_statutory_batches",
    "get_statutory_batch",
    "review_statutory_row",
    "confirm_statutory_batch",
]

from .use_cases.statutory_import import (  # noqa: E402
    MAX_BATCH_BYTES as STATUTORY_MAX_BATCH_BYTES,
)
from .use_cases.statutory_import import MAX_FILE_BYTES as STATUTORY_MAX_FILE_BYTES  # noqa: E402
from .use_cases.statutory_import import MAX_FILES as STATUTORY_MAX_FILES  # noqa: E402
from .use_cases.statutory_import import ImportProblem as StatutoryTemplateError  # noqa: E402
from .use_cases.statutory_import import inspect_statutory_template  # noqa: E402

__all__ += [
    "monthly_salary_trial",
    "save_monthly_adjustment",
    "adjustment_receipt",
    "save_monthly_rate_approval",
    "rate_approval_receipt",
    "inspect_statutory_template",
    "StatutoryTemplateError",
    "STATUTORY_MAX_FILES",
    "STATUTORY_MAX_FILE_BYTES",
    "STATUTORY_MAX_BATCH_BYTES",
]

# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环三（双线考勤预检与融合）
# ---------------------------------------------------------------------------

from .use_cases.attendance_fusion import (  # noqa: E402
    attendance_baseline_diff as attendance_baseline_diff,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    attendance_export_audit_replay as attendance_export_audit_replay,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    attendance_fusion_overview as attendance_fusion_overview,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    attendance_fusion_row_detail as attendance_fusion_row_detail,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    build_attendance_fusion as build_attendance_fusion,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    export_attendance_fusion_csv as export_attendance_fusion_csv,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    export_attendance_verification_sheet as export_attendance_verification_sheet,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    freeze_attendance_baseline as freeze_attendance_baseline,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    get_attendance_push_log as get_attendance_push_log,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    get_functional_attendance_import as get_functional_attendance_import,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    import_resigned_functional_attendance as import_resigned_functional_attendance,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    list_attendance_fusion_rows as list_attendance_fusion_rows,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    list_functional_attendance_imports as list_functional_attendance_imports,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    reread_functional_attendance as reread_functional_attendance,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    seal_attendance_cycle as seal_attendance_cycle,
)
from .use_cases.attendance_fusion import (  # noqa: E402
    sealed_attendance_fusion_for_month as sealed_attendance_fusion_for_month,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    get_attendance_precheck_issue_resolution as get_attendance_precheck_issue_resolution,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    list_attendance_precheck_issues as list_attendance_precheck_issues,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    payroll_attendance_notifications as payroll_attendance_notifications,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    push_attendance_precheck_issues as push_attendance_precheck_issues,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    read_payroll_attendance_notifications as read_payroll_attendance_notifications,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    resolve_attendance_precheck_issue as resolve_attendance_precheck_issue,
)
from .use_cases.attendance_precheck import (  # noqa: E402
    run_attendance_precheck as run_attendance_precheck,
)
from .use_cases.payroll_access import (  # noqa: E402
    can_manage_attendance_fusion as can_manage_attendance_fusion,
)

__all__ += [
    "can_manage_attendance_fusion",
    "attendance_fusion_overview",
    "run_attendance_precheck",
    "list_attendance_precheck_issues",
    "resolve_attendance_precheck_issue",
    "get_attendance_precheck_issue_resolution",
    "push_attendance_precheck_issues",
    "payroll_attendance_notifications",
    "read_payroll_attendance_notifications",
    "freeze_attendance_baseline",
    "attendance_baseline_diff",
    "reread_functional_attendance",
    "import_resigned_functional_attendance",
    "list_functional_attendance_imports",
    "get_functional_attendance_import",
    "get_attendance_push_log",
    "build_attendance_fusion",
    "seal_attendance_cycle",
    "list_attendance_fusion_rows",
    "attendance_fusion_row_detail",
    "export_attendance_verification_sheet",
    "export_attendance_fusion_csv",
    "attendance_export_audit_replay",
    "sealed_attendance_fusion_for_month",
]

# ---------------------------------------------------------------------------
# MMOS 2.16.0 薪资体系一期 · 闭环二（补贴资格台账与稳岗累计出勤引擎）
# ---------------------------------------------------------------------------

from .use_cases.retention_engine import (  # noqa: E402
    export_retention_qualified_csv as export_retention_qualified_csv,
)
from .use_cases.retention_engine import (  # noqa: E402
    get_retention_opening_batch as get_retention_opening_batch,
)
from .use_cases.retention_engine import (  # noqa: E402
    get_retention_sync_audit_replay as get_retention_sync_audit_replay,
)
from .use_cases.retention_engine import (  # noqa: E402
    import_retention_opening_days as import_retention_opening_days,
)
from .use_cases.retention_engine import (  # noqa: E402
    list_retention_tenures as list_retention_tenures,
)
from .use_cases.retention_engine import (  # noqa: E402
    retention_person_detail as retention_person_detail,
)
from .use_cases.retention_engine import (  # noqa: E402
    sync_retention_month as sync_retention_month,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    confirm_special_subsidy_monthly_check as confirm_special_subsidy_monthly_check,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    export_commute_subsidies_csv as export_commute_subsidies_csv,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    export_internship_subsidies_csv as export_internship_subsidies_csv,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    export_referral_bonuses_csv as export_referral_bonuses_csv,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    export_special_subsidies_csv as export_special_subsidies_csv,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    export_training_subsidies_csv as export_training_subsidies_csv,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_referral_import_batch as get_referral_import_batch,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_referral_sync_audit_replay as get_referral_sync_audit_replay,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_special_subsidy_record as get_special_subsidy_record,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_special_sync_audit_replay as get_special_sync_audit_replay,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_subsidy_anomaly as get_subsidy_anomaly,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_subsidy_export_audit_replay as get_subsidy_export_audit_replay,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_subsidy_policy as get_subsidy_policy,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    get_subsidy_push_log as get_subsidy_push_log,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    import_referral_bonuses_file as import_referral_bonuses_file,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    list_referral_bonuses as list_referral_bonuses,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    list_special_subsidies as list_special_subsidies,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    list_subsidy_eligibility as list_subsidy_eligibility,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    list_subsidy_policies as list_subsidy_policies,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    list_training_subsidies_readonly as list_training_subsidies_readonly,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    payroll_subsidy_notifications as payroll_subsidy_notifications,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    push_subsidy_anomalies as push_subsidy_anomalies,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    read_payroll_subsidy_notifications as read_payroll_subsidy_notifications,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    resolve_subsidy_anomaly as resolve_subsidy_anomaly,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    scan_subsidy_anomalies as scan_subsidy_anomalies,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    subsidy_ledgers_overview as subsidy_ledgers_overview,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    sync_referral_bonuses_from_hr_master as sync_referral_bonuses_from_hr_master,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    sync_special_subsidy_approvals as sync_special_subsidy_approvals,
)
from .use_cases.subsidy_ledgers import (  # noqa: E402
    update_subsidy_policy as update_subsidy_policy,
)

__all__ += [
    "subsidy_ledgers_overview",
    "list_subsidy_policies",
    "get_subsidy_policy",
    "update_subsidy_policy",
    "list_special_subsidies",
    "get_special_subsidy_record",
    "sync_special_subsidy_approvals",
    "get_special_sync_audit_replay",
    "confirm_special_subsidy_monthly_check",
    "export_special_subsidies_csv",
    "list_referral_bonuses",
    "get_referral_import_batch",
    "sync_referral_bonuses_from_hr_master",
    "get_referral_sync_audit_replay",
    "import_referral_bonuses_file",
    "export_referral_bonuses_csv",
    "list_subsidy_eligibility",
    "export_internship_subsidies_csv",
    "export_commute_subsidies_csv",
    "scan_subsidy_anomalies",
    "push_subsidy_anomalies",
    "get_subsidy_push_log",
    "resolve_subsidy_anomaly",
    "get_subsidy_anomaly",
    "payroll_subsidy_notifications",
    "read_payroll_subsidy_notifications",
    "list_retention_tenures",
    "retention_person_detail",
    "import_retention_opening_days",
    "get_retention_opening_batch",
    "sync_retention_month",
    "get_retention_sync_audit_replay",
    "export_retention_qualified_csv",
    "list_training_subsidies_readonly",
    "export_training_subsidies_csv",
    "get_subsidy_export_audit_replay",
]

# ---------------------------------------------------------------------------
# 闭环五：财务提成导入、PM 历史亏损台账与 Offer 保底就高核算
# ---------------------------------------------------------------------------
from .use_cases.commissions import (  # noqa: E402
    acknowledge_commission_loss_alert as acknowledge_commission_loss_alert,
)
from .use_cases.commissions import (  # noqa: E402
    calculate_commissions_for_month as calculate_commissions_for_month,
)
from .use_cases.commissions import (  # noqa: E402
    commissions_overview as commissions_overview,
)
from .use_cases.commissions import (  # noqa: E402
    confirm_commission_import as confirm_commission_import,
)
from .use_cases.commissions import (  # noqa: E402
    export_final_commissions_csv as export_final_commissions_csv,
)
from .use_cases.commissions import (  # noqa: E402
    export_positive_manager_pool_csv as export_positive_manager_pool_csv,
)
from .use_cases.commissions import (  # noqa: E402
    get_commission_calculate_replay as get_commission_calculate_replay,
)
from .use_cases.commissions import (  # noqa: E402
    get_commission_confirm_replay as get_commission_confirm_replay,
)
from .use_cases.commissions import (  # noqa: E402
    get_commission_export_replay as get_commission_export_replay,
)
from .use_cases.commissions import (  # noqa: E402
    get_commission_import_row as get_commission_import_row,
)
from .use_cases.commissions import (  # noqa: E402
    get_pm_loss_entry as get_pm_loss_entry,
)
from .use_cases.commissions import (  # noqa: E402
    get_pm_loss_opening_replay as get_pm_loss_opening_replay,
)
from .use_cases.commissions import (  # noqa: E402
    import_pm_loss_opening as import_pm_loss_opening,
)
from .use_cases.commissions import (  # noqa: E402
    list_commission_batches as list_commission_batches,
)
from .use_cases.commissions import (  # noqa: E402
    list_commission_results as list_commission_results,
)
from .use_cases.commissions import (  # noqa: E402
    list_pm_loss_entries as list_pm_loss_entries,
)
from .use_cases.commissions import (  # noqa: E402
    list_pm_loss_person_options as list_pm_loss_person_options,
)
from .use_cases.commissions import (  # noqa: E402
    list_positive_manager_pool as list_positive_manager_pool,
)
from .use_cases.commissions import (  # noqa: E402
    preview_commission_import as preview_commission_import,
)
from .use_cases.commissions import (  # noqa: E402
    read_positive_manager_commission_pool as read_positive_manager_commission_pool,
)
from .use_cases.commissions import (  # noqa: E402
    save_pm_loss_entry as save_pm_loss_entry,
)
from .use_cases.commissions import (  # noqa: E402
    update_commission_row_remarks as update_commission_row_remarks,
)

__all__ += [
    "commissions_overview",
    "list_commission_batches",
    "list_commission_results",
    "preview_commission_import",
    "confirm_commission_import",
    "update_commission_row_remarks",
    "acknowledge_commission_loss_alert",
    "import_pm_loss_opening",
    "save_pm_loss_entry",
    "list_pm_loss_entries",
    "list_pm_loss_person_options",
    "calculate_commissions_for_month",
    "read_positive_manager_commission_pool",
    "list_positive_manager_pool",
    "export_final_commissions_csv",
    "export_positive_manager_pool_csv",
    "get_commission_import_row",
    "get_commission_confirm_replay",
    "get_pm_loss_entry",
    "get_pm_loss_opening_replay",
    "get_commission_calculate_replay",
    "get_commission_export_replay",
]

from .use_cases.social_security import (  # noqa: E402
    complete_social_change_task as complete_social_change_task,
)
from .use_cases.social_security import (  # noqa: E402
    confirm_social_payment_import as confirm_social_payment_import,
)
from .use_cases.social_security import (  # noqa: E402
    export_social_change_tasks_csv as export_social_change_tasks_csv,
)
from .use_cases.social_security import (  # noqa: E402
    export_social_monthly_ledger_csv as export_social_monthly_ledger_csv,
)
from .use_cases.social_security import (  # noqa: E402
    export_social_overdue_expenses_csv as export_social_overdue_expenses_csv,
)
from .use_cases.social_security import (  # noqa: E402
    fail_social_change_task as fail_social_change_task,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_change_task as get_social_change_task,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_export_replay as get_social_export_replay,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_import_batch_replay as get_social_import_batch_replay,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_payments_ledger as get_social_payments_ledger,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_reconciliation_alert as get_social_reconciliation_alert,
)
from .use_cases.social_security import (  # noqa: E402
    get_social_security_profile as get_social_security_profile,
)
from .use_cases.social_security import (  # noqa: E402
    get_stop_insurance_reminders as get_stop_insurance_reminders,
)
from .use_cases.social_security import (  # noqa: E402
    list_social_change_tasks as list_social_change_tasks,
)
from .use_cases.social_security import (  # noqa: E402
    list_social_security_person_options as list_social_security_person_options,
)
from .use_cases.social_security import (  # noqa: E402
    list_social_security_profiles as list_social_security_profiles,
)
from .use_cases.social_security import (  # noqa: E402
    merge_second_half_tasks_to_next_month as merge_second_half_tasks_to_next_month,
)
from .use_cases.social_security import (  # noqa: E402
    payroll_social_security_notifications as payroll_social_security_notifications,
)
from .use_cases.social_security import (  # noqa: E402
    person_social_security_summary as person_social_security_summary,
)
from .use_cases.social_security import (  # noqa: E402
    preview_social_payment_import as preview_social_payment_import,
)
from .use_cases.social_security import (  # noqa: E402
    push_social_reconciliation_alerts as push_social_reconciliation_alerts,
)
from .use_cases.social_security import (  # noqa: E402
    push_stop_insurance_reminders as push_stop_insurance_reminders,
)
from .use_cases.social_security import (  # noqa: E402
    read_payroll_social_security_notifications as read_payroll_social_security_notifications,
)
from .use_cases.social_security import (  # noqa: E402
    read_social_security_monthly_ledger as read_social_security_monthly_ledger,
)
from .use_cases.social_security import (  # noqa: E402
    reconcile_social_security_month as reconcile_social_security_month,
)
from .use_cases.social_security import (  # noqa: E402
    record_payroll_overdue_social_expense as record_payroll_overdue_social_expense,
)
from .use_cases.social_security import (  # noqa: E402
    resolve_social_reconciliation_alert as resolve_social_reconciliation_alert,
)
from .use_cases.social_security import (  # noqa: E402
    social_security_overview as social_security_overview,
)
from .use_cases.social_security import (  # noqa: E402
    social_security_receipt_file_access as social_security_receipt_file_access,
)
from .use_cases.social_security import (  # noqa: E402
    submit_social_change_task as submit_social_change_task,
)
from .use_cases.social_security import (  # noqa: E402
    sync_social_change_tasks as sync_social_change_tasks,
)
from .use_cases.social_security import (  # noqa: E402
    upsert_social_security_profile as upsert_social_security_profile,
)

__all__ += [
    "social_security_receipt_file_access",
    "payroll_social_security_notifications",
    "read_payroll_social_security_notifications",
    "social_security_overview",
    "list_social_security_profiles",
    "get_social_security_profile",
    "list_social_security_person_options",
    "upsert_social_security_profile",
    "person_social_security_summary",
    "sync_social_change_tasks",
    "list_social_change_tasks",
    "get_social_change_task",
    "merge_second_half_tasks_to_next_month",
    "submit_social_change_task",
    "complete_social_change_task",
    "fail_social_change_task",
    "export_social_change_tasks_csv",
    "get_stop_insurance_reminders",
    "push_stop_insurance_reminders",
    "preview_social_payment_import",
    "confirm_social_payment_import",
    "get_social_import_batch_replay",
    "reconcile_social_security_month",
    "resolve_social_reconciliation_alert",
    "get_social_reconciliation_alert",
    "push_social_reconciliation_alerts",
    "get_social_payments_ledger",
    "export_social_monthly_ledger_csv",
    "export_social_overdue_expenses_csv",
    "get_social_export_replay",
    "read_social_security_monthly_ledger",
    "record_payroll_overdue_social_expense",
]

from .cli_delivery import cli_download_command as cli_download_command  # noqa: E402
from .cli_delivery import (  # noqa: E402
    cli_operations as cli_operations,
)
from .cli_delivery import (  # noqa: E402
    cli_read as cli_read,
)
from .cli_delivery import (  # noqa: E402
    cli_sensitive_authorize_plan as cli_sensitive_authorize_plan,
)
from .cli_delivery import (  # noqa: E402
    cli_sensitive_execute as cli_sensitive_execute,
)
from .cli_delivery import (  # noqa: E402
    cli_sensitive_prepare as cli_sensitive_prepare,
)
from .cli_delivery import (  # noqa: E402
    cli_sensitive_preview as cli_sensitive_preview,
)
from .cli_delivery import (  # noqa: E402
    cli_sensitive_result as cli_sensitive_result,
)
from .cli_delivery import (  # noqa: E402
    cli_upload_command as cli_upload_command,
)
from .cli_delivery import (  # noqa: E402
    cli_upload_command_result as cli_upload_command_result,
)
from .cli_delivery import (  # noqa: E402
    cli_upload_command_with_reference as cli_upload_command_with_reference,
)
from .cli_delivery import (  # noqa: E402
    cli_upload_result_from_reference as cli_upload_result_from_reference,
)
from .cli_delivery import (  # noqa: E402
    cli_write as cli_write,
)
from .cli_delivery import (  # noqa: E402
    cli_write_result as cli_write_result,
)
from .use_cases import tax_filings as tax_filings  # noqa: E402
from .use_cases.filing_access import set_payroll_entity_scope  # noqa: E402

__all__ += [
    "tax_filings",
    "set_payroll_entity_scope",
    "cli_operations",
    "cli_read",
    "cli_write",
    "cli_write_result",
    "cli_upload_command",
    "cli_upload_command_result",
    "cli_upload_command_with_reference",
    "cli_upload_result_from_reference",
    "cli_sensitive_preview",
    "cli_sensitive_authorize_plan",
    "cli_sensitive_prepare",
    "cli_sensitive_execute",
    "cli_sensitive_result",
]
