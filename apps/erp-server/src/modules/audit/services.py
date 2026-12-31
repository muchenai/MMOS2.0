from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.db.models import Q
from ninja.errors import HttpError

from .cli import cli_operations as cli_operations
from .cli import cli_read as cli_read
from .context import audit_request as audit_request
from .context import cli_audit_context as cli_audit_context
from .context import request_fields as request_fields
from .models import AuditEvent, BusinessOperation
from .use_cases.deliveries import (
    deliver_card as deliver_card,
)
from .use_cases.deliveries import (
    operation_notifications as operation_notifications,
)
from .use_cases.deliveries import (
    read_operation_notifications as read_operation_notifications,
)
from .use_cases.deliveries import (
    recover_deliveries as recover_deliveries,
)
from .use_cases.operations import actor_snapshot as actor_snapshot

_SHANGHAI = ZoneInfo("Asia/Shanghai")
_CLI_SUCCESS_ACTIONS = ("cli_plan_created", "cli_plan_confirmed", "cli_command")


def security_event_page(
    actor,
    *,
    page=1,
    actor_search="",
    action="",
    outcome="",
    date_from=None,
    date_to=None,
):
    from modules.iam.models import User
    from modules.iam.services import attach_user_names

    query = visible_security_events(actor)
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HttpError(422, "结束日期不能早于开始日期")
    actor_term = actor_search.strip()
    if actor_term:
        matching_users = User.objects.filter(
            Q(username__icontains=actor_term)
            | Q(logingrant__display_name__icontains=actor_term)
            | Q(logingrant__employee_no__icontains=actor_term)
            | Q(userpersonlink__person__name__icontains=actor_term)
            | Q(userpersonlink__person__employee_no__icontains=actor_term)
        ).values("pk")
        actor_q = Q(actor_id__in=matching_users)
        if actor_term in "系统/未认证":
            actor_q |= Q(actor__isnull=True)
        query = query.filter(actor_q)
    action_term = action.strip()
    if action_term:
        query = query.filter(action=action_term)
    outcome_term = outcome.strip()
    if outcome_term:
        success_q = (~Q(action="login_failed")) & (
            Q(outcome__in=("ok", "approved")) | Q(action__in=_CLI_SUCCESS_ACTIONS)
        )
        if outcome_term == "success":
            query = query.filter(success_q)
        elif outcome_term == "failure":
            query = query.exclude(success_q)
        else:
            query = query.filter(outcome=outcome_term)
    if date_from is not None:
        query = query.filter(
            created_at__gte=datetime.combine(date_from, time.min, tzinfo=_SHANGHAI)
        )
    if date_to is not None and date_to < date.max:
        query = query.filter(
            created_at__lt=datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=_SHANGHAI)
        )
    offset = (page - 1) * 20
    rows = list(query[offset : offset + 20])
    attach_user_names(rows)
    attach_user_names(rows, id_field="target_user_id", name_field="target_user_name")
    for row in rows:
        if row.target_user_id is None:
            row.target_user_name = "—"
    return {"items": rows, "total": query.count()}


SECURITY_ACTIONS = {
    "business_request_rejected",
    "cli_pairing_created",
    "cli_consent",
    "cli_tokens_issued",
    "cli_cancelled",
    "cli_refresh_reused",
    "cli_refreshed",
    "cli_revoked",
    "cli_command",
    "cli_plan_created",
    "cli_plan_confirmed",
    "login_started",
    "login_succeeded",
    "login_failed",
    "logout",
    "session_revoked",
    "access_provisioned",
    "identity_bound",
    "access_disabled",
}

# Explicit business fields only; credentials, raw JSON, profiles and payroll are excluded.
BUSINESS_FIELDS = {
    "work_experience_job": {
        "executor",
        "candidate_id",
        "person_id",
        "attachment_fingerprint",
        "state",
        "attempt",
        "retry_scheduled",
    },
    "onboarding_anomaly": {
        "state",
        "kind",
        "recipient_key",
        "recipient_role",
        "recipient_user_id",
        "handoff_basis",
        "created",
        "merged_into_anomaly_id",
    },
    "onboarding_handoff": {"item_kind", "trigger", "recipient_key", "state", "created"},
    "onboarding_material_intake": {"candidate_id", "offer_source_id", "version", "changed_fields"},
    "onboarding_material_receipt": {"candidate_id", "onboarding_id", "match_status", "match_issue"},
    "employment_contract_export": {
        "onboarding_ids",
        "contract_ids",
        "document_versions",
        "missing_count",
    },
    "employment_contract": {
        "revision",
        "term_type",
        "starts_on",
        "ends_on",
        "termination_effective_on",
        "termination_source",
        "contract_category",
        "person_id",
        "has_original",
        "has_task",
        "changed_fields",
        "contract_number",
        "contract_type",
        "employment_type_snapshot",
        "sign_template_id",
        "onboarding_id",
        "contract_form",
        "affiliation",
        "signed_at",
        "original_digest",
        "launch_reference",
        "provider_evidence_id",
        "provider_confirmed_at",
        "previous_task_id",
        "superseded_receipt_id",
        "change_id",
        "effective_on",
        "error",
        "relaunch_reason",
        "requested_at",
        "provider_status",
        "status",
        "batch_id",
        "error_code",
        "cross_page_seal_applied",
        "pdf_sha256",
        "company_id",
        "already_signed",
    },
    "contract_renewal": {
        "stage",
        "assignee_kind",
        "assignee_name",
        "decision",
        "employee_decision",
        "pm_decision",
        "pm_person_id",
        "round_no",
        "reminder_key",
        "due_days",
        "recipient_kind",
        "previous_manager_person_id",
        "current_manager_person_id",
        "result",
        "contract_id",
        "task_round",
        "current_round",
        "original_contract_id",
        "discovery_state",
        "issue_codes",
    },
    "candidate": {
        "source_record_id",
        "batch_id",
        "mapping_version",
        "issues",
        "changed_fields",
        "employee_no",
        "training_day",
        "training_outcome",
        "training_project_id",
        "training_department_id",
        "onboarding_id",
        "subsidy_days",
        "subsidy_amount",
    },
    "recruitment_request": {
        "actor_name",
        "version",
        "status",
        "reason",
        "previous_status",
        "decision",
        "request_hash",
        "before",
        "after",
        "delivery_id",
        "delivery_ids",
        "assignment_version",
        "operation",
    },
    "cash_book": {"version", "opening_version"},
    "billing_application": {
        "status",
        "version",
        "company_id",
        "company_confirmed_by_id",
        "company_confirmed_at",
    },
    "attendance_test_clock": {"frozen_at", "expires_at", "revision", "mode"},
    "output_person_type": {
        "code",
        "billing_key",
        "name",
        "aliases",
        "enabled",
        "notes",
        "version",
        "registry_version",
    },
    "output_work_types": {
        "batch",
        "applied_groups",
        "restored_rows",
        "conflict_groups",
        "failed_groups",
    },
    "output_type_reclassification": {
        "reclassification_id",
        "project_id",
        "registry_version",
        "source_version",
        "changed_count",
        "conflict_count",
        "unchanged_count",
        "status",
    },
    "operating_report_attempt": {"operation", "reason_code", "project_id", "report_id"},
    "operating_report": {
        "project_id",
        "week_start",
        "version",
        "comment_version",
        "changed_fields",
    },
    "operating_source": {"project_id", "kind", "version"},
    "company_calendar": {
        "company_id",
        "day",
        "version",
        "is_working_day",
        "source",
        "saved",
        "days",
    },
    "company_calendar_annual": {
        "company_id",
        "year",
        "digest",
        "changed_count",
        "pending_count",
        "confirm_history",
        "changes",
        "affected_months",
        "enabled",
        "version",
        "granted_by_id",
    },
    "cash_journal": {"version", "status"},
    "person_employment": {"employment_status", "status", "batch_key", "app_id", "digest"},
    "employment_sync": {"batch_key", "digest", "counts", "updated", "read_at", "app_id", "issues"},
    "hr_approval_authority": {"company_id", "enabled", "operations", "valid_until"},
    "hr_approval_policy": {
        "config_id",
        "enabled",
        "version",
        "enabled_types",
        "started_at",
        "valid_until",
        "principal_id",
        "job_id",
    },
    "project_group_execution": {
        "state",
        "reason_code",
        "request_id",
        "attempt_started_at",
        "excluded_person_ids",
        "excluded_member_count",
    },
    "project_group_configuration": {
        "enabled",
        "version",
        "ceo_person_id",
        "pmo_department_id",
        "person_ids",
        "department_ids",
    },
    "quotation_amendment": {"status", "version", "quote_id", "quotation_policy"},
    "quotation_adjustment": {"resolution_id", "method", "amount", "target_receipt_id"},
    "approval_target_mapping": {"kind", "target_id", "version", "external_fingerprint"},
    "personnel_change": {
        "person_id",
        "change_type",
        "status",
        "effective_at",
        "source_event_id",
        "error_code",
    },
    "directory_account_confirmation": {
        "confirmation_id",
        "accounts_created",
        "identities_bound",
        "people_linked",
        "ready",
    },
    "historical_person_import": {
        "assignment_id",
        "assignment_date",
        "hire_date",
        "source_reference",
        "account_evidence_reference",
        "request_digest",
    },
    "directory_person_import": {
        "company_id",
        "organization_id",
        "position_id",
        "assignment_id",
        "assignment_version",
        "receipt_id",
        "changed",
    },
    "feishu_sync_item": {
        "batch_id",
        "entity_kind",
        "decision",
        "action",
        "status",
        "version",
        "decided_by_id",
        "batch_version",
        "preview_digest",
    },
    "feishu_directory_batch": {"config_id", "status", "version", "preview_digest", "error_code"},
    "feishu_person_mapping": {"kind", "target_id", "version", "external_fingerprint"},
    "feishu_department_mapping": {"kind", "target_id", "version", "external_fingerprint"},
    "feishu_position_mapping": {"kind", "target_id", "version", "external_fingerprint"},
    "feishu_sync_config": {"kind", "target_id", "version", "config_version"},
    "company": {"name", "status", "version"},
    "company_mapping": {"inventory_digest", "manifest_digest", "changes"},
    "company_upgrade": {"inventory_digest", "manifest_digest", "root_department_ids"},
    "project_quote": {
        "quotation_policy",
        "aidp_project_id",
        "aidp_subproject_id",
        "signing_confirmation_result",
        "signing_confirmed_at",
        "signing_file_id",
        "signing_required_at_review",
        "id",
        "project_id",
        "trial_result_revision_id",
        "round",
        "previous_quote_id",
        "status",
        "pricing_method",
        "unit_price",
        "quoted_efficiency",
        "currency",
        "project_plan",
        "theoretical_output",
        "profit_file_id",
        "profit_url",
        "version",
        "submitted_at",
        "submitted_by_id",
        "source",
    },
    "controlled_file": {
        "project_id",
        "purpose",
        "size",
        "content_type",
        "owner_kind",
        "owner_reference",
    },
    "acceptance_batch": {
        "manual_closure_id",
        "quote_id",
        "tax_basis",
        "tax_amount",
        "net_amount",
        "tax_confirmed_by_id",
        "tax_confirmed_at",
        "company_id",
        "company_snapshot",
        "acceptance_no",
        "period_start",
        "period_end",
        "quantity_description",
        "evidence_file_id",
        "acceptance_file_id",
        "acceptance_url",
        "remarks",
        "sequence",
        "title",
        "delivery_scope",
        "amount",
        "material_url",
        "is_final",
        "status",
        "version",
        "submission_number",
        "evidence_url",
        "confirmed_on",
    },
    "acceptance_billing_request": {"status"},
    "directory_account_sync": {
        "ready",
        "accounts_created",
        "identities_bound",
        "people_linked",
        "people_imported",
        "assignment_pending",
        "review_required",
        "conflict",
        "person_missing",
        "disabled",
        "skipped_inactive_or_missing",
    },
    "authorization": {"configuration"},
    "person": {
        "employee_no",
        "name",
        "status",
        "manager_id",
        "manager_name",
        "assignment_id",
        "assignment_version",
        "transfer_id",
        "rest_id",
        "effective_date",
        "fields",
        "account_id",
        "personnel_change_id",
        "change_source",
        "skipped_reason",
        "current_manager_id",
        "current_manager_name",
        "target_manager_id",
        "target_manager_name",
    },
    "person_monthly_cost_label": {
        "batch_id",
        "pending",
        "month",
        "person_id",
        "label",
        "delivery_line",
        "version",
        "source",
        "status",
        "reason",
        "special_daily_rate",
        "functional_override",
        "source_label",
        "source_record_id",
        "affected_project_ids",
        "saved_report_count",
        "unsubmitted_week_count",
        "recalculation_id",
        "write_source",
    },
    "department": {
        "organization_name",
        "parent_id",
        "status",
        "company_id",
        "version",
        "assignment_access_preserved",
        "sort_order",
        "remarks",
        "manager_user_id",
    },
    "position": {
        "position_name",
        "organization_id",
        "status",
        "company_id",
        "version",
        "assignment_access_preserved",
        "department_id",
        "default_manager_id",
        "validity_mode",
        "valid_from",
        "valid_until",
    },
    "work_location": {"name", "address", "status", "validity_mode", "valid_from", "valid_until"},
    "assignment": {
        "company_id",
        "organization_id",
        "position_id",
        "manager_id",
        "assignment_id",
        "assignment_version",
    },
    "assignment_history": {
        "id",
        "person_id",
        "assignment_id",
        "record_version",
        "source_reference",
        "evidence_reference",
        "effective_from",
        "effective_to",
        "before",
        "after",
        "reason",
        "status",
        "review_issues",
        "updated_at",
    },
    "person_link": {"user_id", "person_id"},
    "customer": {
        "customer_code",
        "customer_name",
        "customer_full_name",
        "taxpayer_id",
        "contact_name",
        "invoice_project_name",
        "tax_classification_code",
        "payment_terms_days",
        "project_prefix",
        "status",
        "requires_quotation_signing",
    },
    "requirement": {
        "requirement_code",
        "name",
        "customer_id",
        "business_type",
        "pricing_method",
        "confidentiality_level",
        "business_tags",
        "domain_knowledge",
        "languages",
        "tool_capabilities",
        "rule_document_url",
        "claim_deadline",
        "expires_at",
        "unpublished_at",
        "unpublish_source",
        "personnel_profile",
        "headcount",
        "personnel_level",
        "expected_city",
        "resource_start_date",
        "resource_end_date",
        "target_efficiency",
        "target_accuracy",
        "accepts_part_time",
        "daily_hours",
        "version",
        "status",
        "missing_fields",
        "application_id",
        "project_id",
        "responsible_pm_id",
    },
    "project": {
        "project_type",
        "terminal",
        "customer_manager",
        "project_tag",
        "pa_id",
        "qa_lead_id",
        "pa_ids",
        "qa_lead_ids",
        "pa_people",
        "qa_lead_people",
        "deputy_pm_id",
        "mentor_pm_id",
        "pa_name",
        "qa_lead_name",
        "deputy_pm_name",
        "mentor_pm_name",
        "commercial_workflow_version",
        "evidence",
        "record_id",
        "record_type",
        "project_name",
        "project_code",
        "requirement_id",
        "purpose",
        "customer_id",
        "parent_id",
        "pm_id",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "risk_level",
        "quoted_efficiency",
        "started_on",
        "ended_on",
        "status",
        "version",
    },
    "project_initiation_request": {
        "file_ids",
        "application_id",
        "supplement",
        "price_changed",
        "auto_create_feishu_group",
        "requires_trial",
        "quotation_timing",
        "group_decision",
        "requirement_id",
        "source_requirement_id",
        "edit_reason",
        "quotation_policy",
        "project_fields",
        "pm_id",
        "parent_id",
        "method",
        "actor_id",
        "basis",
        "at",
        "decision",
        "reason",
        "reviewer_id",
        "round",
        "decided_at",
        "project_id",
        "status",
        "version",
    },
    "project_trial": {
        "started_at",
        "failure_flow",
        "failure_description",
        "evidence_text",
        "evidence_url",
        "confirmation_round",
        "failure_revision",
        "project_id",
        "pm_id",
        "failure_category",
        "failure_reason_code",
        "responsibility_code",
        "failure_explanation",
        "round",
        "revision",
        "revision_id",
        "flow_revision",
        "responsibility",
        "status",
        "result",
        "first_result_at",
        "retrospective_completed_at",
        "failure_reason",
        "retrospective_content",
        "lessons_learned",
        "improvement_actions",
        "material_url",
        "version",
    },
    "trial_resource_request": {
        "trial_id",
        "pool",
        "status",
        "candidate_count",
        "error_code",
        "version",
    },
    "trial_secondment_request": {
        "trial_id",
        "candidate_id",
        "recruitment_person_id",
        "person_id",
        "status",
        "dispatch_status",
        "error_code",
        "version",
    },
    "settlement_receivable": {"due_date"},
    "recruitment_demand": {
        "project_id",
        "trial_id",
        "application_id",
        "headcount",
        "status",
        "dispatch_status",
        "error_code",
        "version",
    },
}
BUSINESS_ACTIONS = {
    "hr.recruitment_request.submitted",
    "hr.recruitment_request.resubmitted",
    "hr.recruitment_request.reviewed",
    "hr.recruitment_request.assigned",
    "hr.recruitment_request.reassigned",
    "hr.recruitment_request.ended",
    "hr.recruitment_request.retry",
    "cash_balance.opening_confirmed",
    "billing_application.submitted",
    "billing_application.returned",
    "billing_application.cancelled",
    "billing_application.invoiced",
    "billing_application.completed_zero",
    "billing_application.company_confirmed",
    "attendance.test_clock_set",
    "attendance.test_clock_reset",
    "output_person_type.saved",
    "output_person_type_reclassification.previewed",
    "output_person_type_reclassification.applied",
    "output_work_types.apply",
    "output_work_types.rollback",
    "project.output_source_validation_failed",
    "operating_report.failed",
    "operating_report.created",
    "operating_report.updated",
    "operating_report.commented",
    "operating_source.saved",
    "company_calendar.saved",
    "company_calendar.batch_saved",
    "company_calendar.annual_applied",
    "company_calendar.sync_policy_saved",
    "cash_journal.returned",
    "cash_journal.corrected",
    "cash_journal.history_review",
    "cash_balance.reconciled",
    "cash_journal.created",
    "cash_journal.updated",
    "cash_journal.allocated",
    "cash_journal.changed",
    "cash_journal.unlinked",
    "cash_journal.voided",
    "person.employment_synced",
    "employment_sync.completed",
    "employment_sync.failed",
    "hr_approval.authority_updated",
    "hr_approval.policy_updated",
    "hr_approval.execution_retried",
    "person_identity_link.previewed",
    "person_identity_link.confirmed",
    "person_identity_link.applied",
    "person_identity_link.failed",
    "project_group.execution_resumed",
    "project_group.members_filtered",
    "project_group.configuration_updated",
    "subproject.draft_saved",
    "subproject.withdrawn",
    "output_sync.request",
    "output_sync.review",
    "output_sync.cancelled",
    "quotation.amend",
    "quotation.terminate",
    "quotation_amendment.terminate",
    "quotation_amendment.submit",
    "quotation_amendment.apply",
    "quotation_amendment.approve",
    "quotation_amendment.return",
    "quotation_amendment.withdraw",
    "quotation_adjustment.resolve",
    "lifecycle.staged",
    "lifecycle.resumed",
    "lifecycle.applied",
    "lifecycle.late_rejudged",
    "lifecycle.past_released",
    "lifecycle.review_required",
    "lifecycle.processing_blocked",
    "directory_accounts.confirmed",
    "feishu_directory.import_cancelled",
    "feishu_directory.authority_switched",
    "feishu_directory.import_finished",
    "feishu_directory.import_confirmed",
    "directory_person.applied",
    "candidate.sample_supplemented",
    "candidate.source_observation_applied",
    "hr.work_experience_processed",
    "hr.work_experience_carried",
    "candidate.employee_number_assigned",
    "candidate.training_passed",
    "candidate.training_onboarding_linked",
    "candidate.training_assessed",
    "candidate.training_corrected",
    "candidate.training_scope_assigned",
    "onboarding.material_match_changed",
    "onboarding.material_link_issued",
    "onboarding.material_contacts_corrected",
    "onboarding.material_education_corrected",
    "onboarding.material_personal_corrected",
    "onboarding.material_bank_corrected",
    "onboarding.account_requested",
    "onboarding.account_result",
    "onboarding.training_account_exit_started",
    "onboarding.training_account_exit_receipt_observed",
    "onboarding.training_account_request_stopped",
    "onboarding.formal_registration_waiting",
    "onboarding.formal_registration_failed",
    "onboarding.formal_registration_registered",
    "onboarding.material_submitted",
    "candidate.local_number_verified",
    "onboarding.local_account_result",
    "onboarding.local_activation_check",
    "onboarding.local_hiring_confirmed",
    "onboarding.local_materials_verified",
    "onboarding.local_contract_receipt",
    "onboarding.direct_signature_applied",
    "onboarding.word_pdf_signature_applied",
    "onboarding.contract_terminated",
    "onboarding.signing_table_observed",
    "onboarding.signing_table_applied",
    "onboarding.local_exit_requested",
    "onboarding.local_contract_launch",
    "onboarding.anomaly_evaluated",
    "onboarding.anomaly_rechecked",
    "onboarding.anomaly_resolved",
    "onboarding.handoff_recorded",
    "employment_contract.terms_recorded",
    "employment_contract.historical_added",
    "employment_contract.historical_updated",
    "employment_contract.historical_deleted",
    "employment_contract.historical_restored",
    "employment_contract.direct_task_recovered",
    "employment_contract.direct_launch_claimed",
    "employment_contract.direct_retry_approved",
    "employment_contract.direct_retry_requested",
    "employment_contract.originals_exported",
    "employment_contract.termination_recorded",
    "employment_contract.terminated_by_exit",
    "employment_contract.exit_link_recorded",
    "employment_contract.exit_link_failed",
    "contract_renewal.transferred_to_hr",
    "contract_renewal.manual_result_recorded",
    "contract_renewal.employee_decision_recorded",
    "contract_renewal.pm_decision_recorded",
    "contract_renewal.restarted",
    "contract_renewal.reminder_scheduled",
    "contract_renewal.pm_task_reassigned",
    "contract_renewal.pm_task_cancelled",
    "contract_renewal.discovery_created",
    "contract_renewal.discovery_updated",
    "onboarding.local_registered",
    "person.historical_imported",
    "feishu_mapping.saved",
    "feishu_mapping.synced_from_sso",
    "feishu_directory.requested",
    "feishu_directory.previewed",
    "feishu_directory.failed",
    "feishu_directory.item_decided",
    "feishu_mapping.config_changed",
    "company.created",
    "company.updated",
    "company_mapping.applied",
    "company_upgrade.initialized",
    "feishu_sync.config_initialized",
    "quotation.create",
    "quotation.edit",
    "quotation.submit",
    "quotation.signing_confirmed",
    "quotation.approve",
    "quotation.return",
    "quotation.review",
    "project.quotation_workflow_upgraded",
    "file.uploaded",
    "file.cli_cleanup_confirmed",
    "file.cli_deleted",
    "file.downloaded",
    "file.previewed",
    "file.info_read",
    "acceptance.create",
    "acceptance.update",
    "acceptance.submit",
    "acceptance.approve",
    "acceptance.tax_confirm",
    "acceptance.tax_correct",
    "acceptance.reject",
    "acceptance.confirm",
    "acceptance.customer_reject",
    "acceptance.void",
    "acceptance.return",
    "acceptance.withdraw",
    "acceptance.billing_zero_completed",
    "acceptance.billing_zero_reopened",
    "project.delivery",
    "project.output_recovery",
    "project.startup_link",
    "settlement.invoice_created",
    "settlement.receivable_due_date_recalculated",
    "settlement.receipt_created",
    "settlement.receipt_allocated",
    "settlement.record_reversed",
    "settlement.allocation_reversed",
    "authorization.permissions_converted",
    "directory_accounts.synced",
    "authorization.pmo_initialized",
    "authorization.pmo_policy_configured",
    "application.direct_initiated",
    "application.pmo_created",
    "application.pm_assigned",
    "authorization.changed",
    "authorization.deleted",
    "person.created",
    "person.updated",
    "person.monthly_cost_label_imported",
    "person.monthly_cost_label_corrected",
    "department.deleted",
    "position.deleted",
    "department.created",
    "department.updated",
    "department.reparented",
    "position.created",
    "position.updated",
    "work_location.created",
    "work_location.updated",
    "work_location.deleted",
    "assignment.changed",
    "assignment.history_saved",
    "person_link.created",
    "person_link.auto_created_on_sso",
    "customer.created",
    "customer.updated",
    "customer.deleted",
    "requirement.created",
    "requirement.updated",
    "requirement.submitted",
    "requirement.unpublished",
    "requirement.relisted",
    "requirement.expired",
    "requirement.claimed",
    "requirement.claim_completed",
    "requirement.withdrawn",
    "requirement.force_withdrawn",
    "project.created",
    "project.created_from_application",
    "project.updated",
    "project.reassigned",
    "project.voided",
    "application.returned",
    "application.approved",
    "application.submitted",
    "application.draft_saved",
    "application.withdrawn",
    "project.trial_result_recorded",
    "project.trial_retrospective_started",
    "project.trial_retrospective_completed",
    "project.trial_result_corrected",
    "trial.cost_transferred",
    "trial.cost_reversed",
    "trial.failure_registered",
    "trial.failure_external_closed",
    "trial.failure_resubmitted",
    "trial.failure_withdrawn",
    "trial.failure_approved",
    "trial.failure_returned",
    "trial.failure_reviewed",
    "trial.result_recorded",
    "trial.retrospective_started",
    "trial.retrospective_completed",
    "trial.result_corrected",
    "trial.recommendation_requested",
    "trial.secondment_requested",
    "trial.recruitment_requested",
    "project.execution_recruitment_requested",
    "project.execution_recruitment_retry",
}
BUSINESS_FIELDS["project_output_sync_job"] = {
    "status_history_id",
    "project_id",
    "actor_id",
    "source_version",
    "date_from",
    "date_to",
    "reason",
    "authority_mode",
    "status",
    "version",
}
BUSINESS_FIELDS["project"].update({"source_kind", "error_code", "missing_columns"})
BUSINESS_FIELDS["attendance_approval_history"] = {
    "start_date",
    "through_date",
    "job_ids",
    "request_key",
    "approval_types",
    "approval_type",
    "approval_codes",
    "async",
    "read_only_historical",
}
BUSINESS_FIELDS["onboarding_offer_source"] = {
    "state",
    "synced",
    "needs_review",
    "deactivated",
}
BUSINESS_FIELDS["work_experience"] = {
    "kind",
    "pages",
    "scanned",
    "scheduled",
    "last_id",
    "has_more",
}
BUSINESS_FIELDS["personnel_source"] = {
    "apply",
    "matched",
    "after_id",
    "has_more",
}
BUSINESS_FIELDS["hr_background_sync_job"] = {"kind", "job_id", "scope_key"}
BUSINESS_FIELDS["approval_display_metadata"] = {
    "instance_code",
    "matched",
    "unmatched_reason_code",
}
BUSINESS_ACTIONS.update(
    {
        "project.output_personnel_reconciled",
        "project.output_membership_reconciled",
        "attendance_approval_history.backfill_requested",
        "hr_approval.sync_requested",
        "outing_approval.sync_requested",
        "hr_approval.rematched",
        "outing_approval.rematched",
        "onboarding_offer_source.synced",
        "onboarding_offer_source.sync_queued",
        "personnel_source.sync_queued",
        "work_experience.backfill_requested",
        "personnel_source.attachment_backfill_requested",
    }
)
BUSINESS_FIELDS["project_output_personnel"] = {"project_id", "created", "updated", "skipped"}
BUSINESS_ACTIONS.update(
    {
        "external_people.verified",
        "external_people.linked",
        "external_people.split",
        "external_people.reconciled",
    }
)
BUSINESS_FIELDS["external_people"] = {
    "members",
    "member_id",
    "version",
    "identity_status",
    "subject_type",
    "target_subject_id",
    "target_version",
    "project_ids",
    "fact_ids",
    "project_id",
    "created",
    "linked",
    "skipped",
}
BUSINESS_FIELDS["person_identity_link"] = {
    "batch",
    "item",
    "person",
    "profile",
    "config",
    "version",
    "result",
    "error_code",
}
BUSINESS_FIELDS["permission_diagnosis"] = {
    "evaluator_id",
    "person_id",
    "subject_user_id",
    "object_type",
    "object_id",
    "operation",
    "outcome",
    "reason_codes",
}
BUSINESS_ACTIONS.update({"authorization.diagnosed", "onboarding.anomaly_recipient_changed"})


BUSINESS_FIELDS["company_history"] = {"source_model", "source_id", "company_id", "digest", "status"}
BUSINESS_FIELDS["project_member_permissions"] = {"version", "defaults", "members"}
BUSINESS_FIELDS["onboarding_material_intake"] |= {
    "field",
    "attachment_version",
    "intake_id",
    "fields",
}
BUSINESS_ACTIONS.add("onboarding.material_attachment_corrected")
BUSINESS_ACTIONS.add("project.member_permissions_updated")
BUSINESS_ACTIONS.update(
    {"company.history_applied", "company.history_pending", "company.history_replayed"}
)


BUSINESS_FIELDS["project_training"] = {
    "days",
    "version",
    "project_id",
    "department_id",
    "candidate_id",
    "state",
    "assessed_day",
    "onboarding_id",
    "subsidy_days",
    "subsidy_amount",
    "remaining_count",
    "error_code",
}
BUSINESS_FIELDS["training_checkout"] = {
    "candidate_id",
    "project_id",
    "department_id",
    "state",
    "version",
}
BUSINESS_FIELDS["project_training_policy"] = {"days", "version", "project_id"}
BUSINESS_FIELDS["candidate_training_writeback"] = {"candidate_id", "version", "state", "error_code"}
BUSINESS_FIELDS["project_training_reminder"] = {"project_id", "remaining_count", "state"}
BUSINESS_FIELDS["training_notification"] = {"state", "error_code"}
BUSINESS_ACTIONS.update(
    {
        "training_checkout.submitted",
        "training_checkout.updated",
        "training_checkout.matched",
        "project_training.policy_saved",
        "project_training.assessed",
        "project_training.schedule_repaired",
        "project_training.writeback",
        "project_training.notification",
        "project_training.writeback_retried",
        "project_training.reminder_created",
    }
)
BUSINESS_FIELDS["contract_template"] = {
    "code",
    "name",
    "contract_type",
    "status",
    "version_no",
    "uploaded_version_no",
    "current_version_id",
    "enable_cross_page_seal",
    "publish_immediately",
    "file_sha256",
}
BUSINESS_FIELDS["contract_dispatch_rule"] = {
    "name",
    "scene",
    "trigger_mode",
    "priority",
    "is_enabled",
    "template_id",
    "condition_fingerprint",
}
BUSINESS_FIELDS["contract_signing_entity_config"] = {
    "company_id",
    "silent_sign_enabled",
    "is_enabled",
    "default_seal_id_set",
    "ok",
    "code",
}
BUSINESS_FIELDS["contract_dispatch_batch"] = {
    "entry_source",
    "selection_mode",
    "total_count",
    "queued_count",
    "skipped_count",
    "preview_fingerprint",
}
BUSINESS_FIELDS["contract_dispatch_batch_item"] = {
    "batch_id",
    "contract_id",
    "person_id",
    "item_status",
}
BUSINESS_FIELDS["intern_retention_draft"] = {
    "person_id",
    "status",
    "attendance_source",
    "suggested_probation_display",
    "confirmed_probation_months",
}
BUSINESS_FIELDS["part_time_exception_request"] = {
    "project_id",
    "status",
    "company_id",
    "has_external_subject",
}
BUSINESS_FIELDS["certificate_baseplate"] = {
    "code",
    "company_id",
    "file_type",
    "status",
}
BUSINESS_FIELDS["certificate_template"] = {
    "code",
    "company_id",
    "certificate_type",
    "status",
    "version_no",
    "baseplate_id",
}
BUSINESS_FIELDS["certificate_application"] = {
    "person_id",
    "certificate_type",
    "source_channel",
    "approval_status",
}
BUSINESS_FIELDS["certificate_dispatch_batch"] = {
    "template_id",
    "template_version_id",
    "total_count",
    "queued_count",
    "skipped_count",
    "preview_fingerprint",
}
BUSINESS_FIELDS["certificate_record"] = {
    "person_id",
    "company_id",
    "certificate_type",
    "status",
    "attempt_no",
    "delivery_channel",
    "message_id",
    "error_code",
}
BUSINESS_FIELDS["school_document"] = {
    "person_id",
    "doc_type",
    "company_id",
    "seal_requested",
    "seal_status",
    "has_final_file",
}
BUSINESS_ACTIONS.update(
    {
        "onboarding.material_deleted",
        "contract_template.created",
        "contract_template.version_uploaded",
        "contract_template.updated",
        "contract_template.published",
        "contract_template.disabled",
        "contract_template.deleted",
        "contract_dispatch_rule.created",
        "contract_dispatch_rule.updated",
        "contract_dispatch_rule.toggled",
        "contract_signing_entity.created",
        "contract_signing_entity.updated",
        "contract_signing_entity.verified",
        "contract_dispatch_batch.created",
        "contract_batch.auto_dispatched",
        "contract_dispatch_batch_item.retried",
        "contract_scenario.cross_company_resign_dispatched",
        "intern_retention_draft.created",
        "intern_retention_draft.updated",
        "intern_retention_draft.rolled_back",
        "part_time_exception.submitted",
        "part_time_exception.reviewed",
        "part_time_exception.rolled_back",
        "employment_contract.word_pdf_launched",
        "employment_contract.word_pdf_failed",
        "employment_contract.word_pdf_needs_review",
        "employment_contract.word_pdf_archived",
        "employment_contract.external_fadada_claimed",
        "employment_contract.signing_url_fetched",
        "employment_contract.signing_task_cancelled",
        "employment_contract.superseded_by_replacement",
        "employment_contract.terminated_by_agreement",
        "employment_contract.social_security_confirmation_created",
        "certificate_baseplate.created",
        "certificate_baseplate.status_updated",
        "certificate_template.created",
        "certificate_template.version_uploaded",
        "certificate_template.updated",
        "certificate_template.published",
        "certificate_template.disabled",
        "certificate_template.deleted",
        "certificate_application.created",
        "certificate_dispatch_batch.created",
        "certificate_record.resignation_auto_queued",
        "certificate_record.resignation_reverified",
        "certificate_record.delivered",
        "certificate_record.delivery_failed",
        "certificate_record.delivery_result_pending",
        "certificate_record.delivery_checked",
        "certificate_record.delivery_retried",
        "certificate_record.reverified",
        "school_document.uploaded",
        "school_document.seal_updated",
        "company_calendar.statutory_paid_saved",
    }
)
BUSINESS_FIELDS["onboarding_material_intake"] |= {"intake_id"}
BUSINESS_FIELDS["contract_template"] |= {"deleted"}
BUSINESS_FIELDS["certificate_template"] |= {"name", "deleted"}
BUSINESS_FIELDS["employment_contract"] |= {
    "state",
    "provider_task_id",
    "already_revoked_remotely",
}
BUSINESS_FIELDS["company_calendar"] |= {
    "month",
    "paid_dates",
    "source_ref",
    "calendar_digest",
}


def record_business_operation(
    *, actor, action, object_type, object_id, before=None, after=None, reason="", attribution=None
):
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    before, after = before or {}, after or {}
    if actor is None and (action, object_type) not in {
        ("approval.work_completed", "project_work_item"),
        ("trial.cost_transferred", "project_trial"),
        ("trial.cost_reversed", "project_trial"),
        ("person.monthly_cost_label_imported", "person_monthly_cost_label"),
        ("person.monthly_cost_label_auto_updated", "person_monthly_cost_label"),
        ("payroll_special_cost_plan.expired_reverted", "payroll_special_cost_plan"),
        ("training_checkout.submitted", "training_checkout"),
        ("training_checkout.updated", "training_checkout"),
        ("training_checkout.matched", "training_checkout"),
        ("project_training.writeback", "candidate_training_writeback"),
        ("project_training.notification", "training_notification"),
        ("project_training.reminder_created", "project_training_reminder"),
        ("project_group.execution_resumed", "project_group_execution"),
        ("project_group.members_filtered", "project_group_execution"),
        ("requirement.expired", "requirement"),
        ("candidate.source_observation_applied", "candidate"),
        ("hr.work_experience_processed", "work_experience_job"),
        ("hr.work_experience_carried", "work_experience_job"),
        ("candidate.employee_number_assigned", "candidate"),
        ("onboarding.account_requested", "onboarding_account_request"),
        ("onboarding.account_result", "onboarding_account_request"),
        ("onboarding.formal_registration_waiting", "pending_onboarding"),
        ("onboarding.formal_registration_failed", "pending_onboarding"),
        ("onboarding.formal_registration_registered", "pending_onboarding"),
        ("candidate.training_onboarding_linked", "candidate"),
        ("onboarding.material_match_changed", "onboarding_material_receipt"),
        ("onboarding.material_submitted", "onboarding_material_intake"),
        ("onboarding.direct_signature_applied", "pending_onboarding"),
        ("onboarding.word_pdf_signature_applied", "pending_onboarding"),
        ("onboarding.contract_terminated", "pending_onboarding"),
        ("onboarding.signing_table_observed", "pending_onboarding"),
        ("onboarding.signing_table_applied", "pending_onboarding"),
        ("onboarding.anomaly_evaluated", "onboarding_anomaly"),
        ("onboarding.handoff_recorded", "onboarding_handoff"),
        ("onboarding.training_account_exit_receipt_observed", "training_account_exit"),
        ("hr.recruitment_request.ended", "recruitment_request"),
        ("project.output_recovery", "project"),
        ("project.output_membership_reconciled", "project_member"),
        ("project.external_member_inactivity_ended", "project_member"),
        ("lifecycle.processing_blocked", "personnel_change"),
        ("finance_approval.queued", "finance_approval_record"),
        ("finance_approval.read_succeeded", "finance_approval_record"),
        ("finance_approval.read_failed", "finance_approval_record"),
        ("part_time_identity.matched", "part_time_identity"),
        ("personnel_schedule.transfer_activated", "personnel_schedule"),
        ("hr.person_manager_updated_by_transfer", "person"),
        ("hr.person_manager_updated_by_rest", "person"),
        ("hr.person_manager_updated_by_historical_transfer", "person"),
        ("hr.historical_transfer_manager_review_noted", "person"),
        ("hr.person_manager_reconciled_by_scheduling", "person"),
        ("personnel_schedule.loan_started", "personnel_schedule"),
        ("personnel_schedule.loan_ended", "personnel_schedule"),
        ("personnel_schedule.rest_started", "personnel_schedule"),
        ("personnel_schedule.rest_resumed", "personnel_schedule"),
        ("personnel_schedule.rest_corrected", "personnel_schedule"),
        ("personnel_schedule.planned_rest_expired", "personnel_schedule"),
        ("contract_renewal.reminder_scheduled", "contract_renewal"),
        ("contract_renewal.pm_task_reassigned", "contract_renewal"),
        ("contract_renewal.pm_task_restored", "contract_renewal"),
        ("contract_renewal.pm_task_cancelled", "contract_renewal"),
        ("contract_renewal.discovery_created", "contract_renewal"),
        ("contract_renewal.discovery_updated", "contract_renewal"),
        ("contract_renewal.signing_updated", "contract_renewal"),
        ("feishu_personal_attendance.refreshed", "feishu_personal_attendance_read"),
        ("feishu_mapping.synced_from_sso", "feishu_person_mapping"),
        ("employment_contract.terminated_by_exit", "employment_contract"),
        ("employment_contract.exit_link_recorded", "employment_contract"),
        ("employment_contract.exit_link_failed", "employment_contract"),
        ("employment_contract.direct_launch_claimed", "employment_contract"),
        ("employment_contract.word_pdf_launched", "employment_contract"),
        ("employment_contract.word_pdf_failed", "employment_contract"),
        ("employment_contract.word_pdf_needs_review", "employment_contract"),
        ("employment_contract.word_pdf_archived", "employment_contract"),
        ("employment_contract.superseded_by_replacement", "employment_contract"),
        ("employment_contract.terminated_by_agreement", "employment_contract"),
        ("certificate_record.delivered", "certificate_record"),
        ("certificate_record.delivery_failed", "certificate_record"),
        ("certificate_record.delivery_result_pending", "certificate_record"),
        ("certificate_record.resignation_auto_queued", "certificate_record"),
        ("certificate_record.resignation_reverified", "certificate_record"),
        ("intern_retention_draft.rolled_back", "intern_retention_draft"),
        ("part_time_exception.rolled_back", "part_time_exception_request"),
        ("contract_batch.auto_dispatched", "contract_dispatch_batch"),
        ("feishu_mapping.saved", "feishu_person_mapping"),
        ("person_identity_link.previewed", "person_identity_link"),
        ("person_identity_link.confirmed", "person_identity_link"),
        ("person_identity_link.applied", "person_identity_link"),
        ("person_identity_link.failed", "person_identity_link"),
    }:
        raise ValueError("Only approved system operations may omit an actor")
    allowed = BUSINESS_FIELDS.get(object_type, set())
    if action not in BUSINESS_ACTIONS or not (set(before) | set(after)) <= allowed:
        raise ValueError("Unapproved business audit fields or action")
    from .use_cases.operations import append_operation

    return append_operation(
        attribution=attribution,
        actor=actor,
        action=action,
        object_type=object_type,
        object_id=object_id,
        before=json.loads(json.dumps(before, cls=DjangoJSONEncoder)),
        after=json.loads(json.dumps(after, cls=DjangoJSONEncoder)),
        reason=reason,
    )


def business_operations_for_object(*, actor, object_type, object_id):
    """Internal read projection; calling domain must authorize its object first."""
    if not actor.is_active:
        raise PermissionDenied
    return BusinessOperation.objects.filter(object_type=object_type, object_id=object_id).order_by(
        "id"
    )


def objects_with_business_actions(*, object_type: str, object_ids, actions) -> set[str]:
    """Return object_id strings that have any recorded business operation in ``actions``."""
    ids = [str(item) for item in object_ids if item is not None]
    action_list = [str(item) for item in actions if item]
    if not ids or not action_list:
        return set()
    return set(
        BusinessOperation.objects.filter(
            object_type=object_type,
            object_id__in=ids,
            action__in=action_list,
        ).values_list("object_id", flat=True)
    )


def record_security_event(
    action,
    outcome="ok",
    *,
    actor=None,
    target_user=None,
    request_id=None,
    command_id=None,
    execution_id=None,
    grant_id=None,
    client_source=None,
):
    if action not in SECURITY_ACTIONS:
        raise ValueError("Unknown security action")
    return AuditEvent.objects.create(
        action=action,
        outcome=outcome,
        actor=actor,
        target_user=target_user,
        request_id=request_id,
        command_id=command_id,
        execution_id=execution_id,
        grant_id=grant_id,
        client_source=client_source,
    )


def visible_security_events(actor):
    """权限和范围必须在 count、分页和明细查询之前应用。"""
    from modules.iam.services import audit_permission_scope, business_permissions_enabled

    if business_permissions_enabled():
        scope = audit_permission_scope(actor)
        if scope == "none":
            raise PermissionDenied
        query = AuditEvent.objects.order_by("-created_at", "-id")
        if scope == "self":
            return query.filter(actor_id=actor.pk)
        if scope == "all_except_self":
            return query.exclude(actor_id=actor.pk)
        return query
    if not actor.is_active or not actor.has_perm("audit.view_auditevent"):
        raise PermissionDenied
    query = AuditEvent.objects.order_by("-created_at", "-id")
    if not actor.has_perm("audit.view_all_audit_events"):
        query = query.filter(actor=actor)
    return query


BUSINESS_FIELDS["monthly_attendance_submission"] = {
    "project_id",
    "month",
    "read_status",
    "approval_status",
    "valid_count",
    "error_count",
}
BUSINESS_FIELDS["monthly_attendance_submission"].update({"source_row_id", "version", "batch_id"})
BUSINESS_FIELDS["attendance_batch"] = {
    "month",
    "valid_count",
    "excluded_source_rows",
    "confirmed_name_project_ids",
    "version",
}
BUSINESS_FIELDS["attendance_batch"].update({"read_status", "error_code", "replacement_id"})
BUSINESS_FIELDS["monthly_attendance_submission"].add("error_code")
BUSINESS_ACTIONS.update(
    {
        "attendance_batch.create",
        "attendance_batch.confirm",
        "attendance_batch.read",
        "attendance_batch.reread",
    }
)
BUSINESS_ACTIONS.update(
    {
        "monthly_attendance.submit",
        "monthly_attendance.read",
        "monthly_attendance.edit",
        "monthly_attendance.review",
    }
)

BUSINESS_FIELDS["project_approval_policy"] = {"project_type", "version", "enabled"}
BUSINESS_FIELDS["approval_task"] = {"candidates", "version"}
BUSINESS_ACTIONS.update({"approval.policy_published", "approval.task_reassigned"})
BUSINESS_ACTIONS.add("authorization.quotation_bypass_converted")
BUSINESS_ACTIONS.add("authorization.permissions_refined")
BUSINESS_ACTIONS.add("authorization.finance_fields_converted")
BUSINESS_ACTIONS.add("authorization.quotation_permission_transition")
BUSINESS_FIELDS["quotation_approval_policy"] = {"kind", "version", "mode"}
BUSINESS_ACTIONS.add("approval.quotation_policy_published")
BUSINESS_FIELDS["project"].update({"project_origin", "historical_import_metadata"})
BUSINESS_FIELDS["historical_project_import_batch"] = {"created_count", "fingerprint"}
BUSINESS_ACTIONS.update({"project.historical_imported", "historical_project_import.confirmed"})
BUSINESS_FIELDS["historical_output_import_batch"] = {
    "projects",
    "created_facts",
    "updated_facts",
    "created_external_subjects",
    "created_participations",
    "fingerprint",
}
BUSINESS_ACTIONS.add("historical_output_import.confirmed")
BUSINESS_FIELDS["historical_weekly_import_batch"] = {
    "projects",
    "created_reports",
    "created_events",
    "calculated_succeeded",
    "calculated_failed",
    "reconciled_work_items_done",
    "fingerprint",
}
BUSINESS_ACTIONS.add("historical_weekly_import.confirmed")


BUSINESS_FIELDS["position_cost_import"] = {"created_count", "unchanged_count", "digest"}
BUSINESS_ACTIONS.add("position_cost_import.applied")
BUSINESS_FIELDS["contract_source"] = {"mapping_version", "generation", "sync_enabled", "job_id"}
BUSINESS_ACTIONS.add("contract_source.configured")
BUSINESS_ACTIONS.add("contract_source.deleted")
BUSINESS_FIELDS["feishu_personnel_source"] = {
    "state",
    "mapped_field_count",
    "mapping_digest",
    "source_record_id",
    "last_attempt_at",
    "last_success_at",
    "failure_reason",
    "total_people",
    "source_records",
    "synced",
    "unmatched",
    "ambiguous",
}
BUSINESS_ACTIONS.update(
    {"feishu_personnel_source.refreshed", "feishu_personnel_source.batch_synced"}
)
BUSINESS_ACTIONS.update({"person_information.applied", "person_information.review_required"})
BUSINESS_FIELDS["person_information_change"] = {
    "person_id",
    "evidence_id",
    "fields",
    "bank_source_id",
    "approved_at",
}
BUSINESS_FIELDS["feishu_personal_attendance_read"] = {
    "person_id",
    "month",
    "state",
    "version",
    "total_hours",
    "total_days",
    "failure_reason",
    "read_mode",
}
BUSINESS_ACTIONS.add("feishu_personal_attendance.refreshed")
BUSINESS_FIELDS["contract_source"].add("deleted_at")
BUSINESS_ACTIONS.add("contract_sync.requested")
BUSINESS_ACTIONS.update(
    {
        "external_people.project_conflict_resolved",
        "contract_renewal.signing_updated",
        "contract_renewal.signing_managed",
        "contract_renewal.confirmer_assigned",
        "contract_renewal.pm_task_restored",
    }
)
BUSINESS_FIELDS["contract_attachment"] = {"contract_id", "size"}
BUSINESS_FIELDS["contract_source"].update(
    {"contracts", "attachments", "ready", "failed", "last_id", "limit", "after_id"}
)
BUSINESS_ACTIONS.update(
    {
        "contract.attachment_previewed",
        "contract.attachment_downloaded",
        "contract.attachment_retried",
        "contract.attachments_backfill_requested",
        "contract.attachments_backfilled",
    }
)
BUSINESS_FIELDS["position_cost_mapping"] = {"mapped_count", "anomaly_count", "digest"}
BUSINESS_ACTIONS.add("position_cost_mapping.applied")
BUSINESS_FIELDS["position_cost_change"] = {
    "change_id",
    "position_id",
    "company_id",
    "changed_count",
    "interval_count",
    "before_version",
    "after_version",
    "permission_codes",
}
BUSINESS_FIELDS["position_cost_change"].add("generation")
BUSINESS_ACTIONS.update({"position_cost_batch.applied", "position_cost_batch.retried"})
BUSINESS_FIELDS["monthly_cost_label_rate"] = {"change_id", "label", "effective_month", "version"}
BUSINESS_ACTIONS.add("payroll.cost_grade_rate_changed")

BUSINESS_FIELDS["people_dashboard_read"] = {
    "endpoint",
    "preset",
    "date_from",
    "date_to",
    "dimension",
    "event_type",
    "offset",
    "limit",
}
BUSINESS_ACTIONS.add("people_dashboard.read_failed")

BUSINESS_FIELDS["finance_approval_record"] = {
    "read_status",
    "job_id",
    "generation",
    "version",
    "source_digest",
    "error_code",
}
BUSINESS_ACTIONS.update(
    {"finance_approval.queued", "finance_approval.read_succeeded", "finance_approval.read_failed"}
)

BUSINESS_FIELDS["project_signing"] = {
    "required",
    "state",
    "version",
    "aidp_project_id",
    "aidp_subproject_id",
    "signing_confirmed_at",
    "signing_file_id",
    "signing_file_name",
    "signing_file_content_type",
    "remarks",
}
BUSINESS_ACTIONS.add("project_signing.saved")
BUSINESS_ACTIONS.add("project.signing_reconciled")
BUSINESS_FIELDS["project"].add("state")


# Restricted visit text belongs only to its separately authorized business history.
BUSINESS_FIELDS["customer_contacts"] = {
    "company_id",
    "company_snapshot",
    "customer_id",
    "contact_id",
    "project_id",
    "name",
    "version",
    "operation",
}
BUSINESS_ACTIONS.update(
    {
        "customer_contacts.created",
        "customer_contacts.updated",
        "customer_contacts.read",
        "customer_contacts.denied",
        "customer_contacts.failed",
        "customer_contacts.visit_created",
        "customer_contacts.visit_updated",
        "customer_contacts.project_initialized",
        "customer_contacts.project_updated",
    }
)

BUSINESS_FIELDS["customer"].update({"target_type", "target_id", "error", "deleted"})
BUSINESS_ACTIONS.update(
    {
        "customer.create_replayed",
        "customer.disable_replayed",
        "customer.delete_replayed",
        "customer.finance_sync",
        "customer.finance_sync_retried",
    }
)

BUSINESS_ACTIONS.update({"customer.failed", "customer.denied"})

BUSINESS_ACTIONS.update({"customer_contacts.replayed", "customer_contacts.unchanged"})
BUSINESS_FIELDS["position"].update({"key_position_type", "bonus_level"})

BUSINESS_ACTIONS.add("customer.unchanged")
BUSINESS_FIELDS["file_migration"] = {"batch_id", "item_count", "item_id", "kind"}
BUSINESS_ACTIONS.update(
    {
        "file_migration.inventoried",
        "file_migration.registered",
        "file_migration.copied",
    }
)

BUSINESS_FIELDS["contract_sync"] = {"retry_cycle"}
BUSINESS_ACTIONS.add("contract_sync.retried")

BUSINESS_FIELDS["project_incentive_attachment"] = {"plan_id", "group", "size"}
BUSINESS_FIELDS["project_incentive"] = {"project_id", "version", "source_id", "instance_code"}
BUSINESS_ACTIONS.add("project_incentive.associated")
BUSINESS_FIELDS["project_incentive_source"] = {"source_id", "generation", "enabled", "company_id"}
BUSINESS_FIELDS["project_incentive_retry"] = {"source_id", "job_id", "generation"}
BUSINESS_ACTIONS.update(
    {
        "project_incentive_source_created",
        "project_incentive_source_updated",
        "project_incentive_retry_requested",
    }
)

BUSINESS_FIELDS["project_incentive_backfill"] = {
    "source_id",
    "generation",
    "start_at",
    "end_at",
    "instance_count",
}
BUSINESS_ACTIONS.update(
    {"project_incentive_backfill_previewed", "project_incentive_backfill_confirmed"}
)


BUSINESS_FIELDS["project_output_person_read"] = {
    "project_id",
    "logical_source_id",
    "person_key",
    "person_id",
    "external_subject_id",
    "employee_no",
    "date_from",
    "date_to",
    "confirmation_status",
    "work_type",
    "offset",
    "limit",
    "result_count",
    "outcome",
    "request_id",
}
BUSINESS_ACTIONS.update({"project.output_person_read", "project.output_person_read_denied"})


def record_output_person_read(
    *, actor, project_id, query, outcome, result_count=0, identity=None, request=None
):
    """Safe read audit; request-local dedup never suppresses a later HTTP request."""
    import json
    from contextlib import suppress
    from uuid import UUID

    from django.core.serializers.json import DjangoJSONEncoder

    fields = {
        key: query[key]
        for key in ("date_from", "date_to", "confirmation_status", "work_type", "offset", "limit")
        if key in query
    }
    fields.update(project_id=project_id, outcome=outcome, result_count=result_count)
    if outcome == "succeeded":
        fields["logical_source_id"] = query.get("logical_source_id", "")
        fields.update(identity or {})
    elif outcome != "denied":
        raise ValueError("Unknown output person read outcome")
    raw_request_id = getattr(request, "request_id", None) if request is not None else None
    if isinstance(raw_request_id, (UUID, str)):
        with suppress(ValueError):
            fields["request_id"] = str(UUID(str(raw_request_id)))
    dedup_key = (
        getattr(actor, "pk", None),
        json.dumps(fields, sort_keys=True, cls=DjangoJSONEncoder),
    )
    seen = getattr(request, "_output_person_read_audits", None) if request is not None else None
    if isinstance(seen, set) and dedup_key in seen:
        return None
    event = record_business_operation(
        actor=actor,
        action="project.output_person_read"
        if outcome == "succeeded"
        else "project.output_person_read_denied",
        object_type="project_output_person_read",
        object_id=project_id,
        after=fields,
    )
    if request is not None:
        if not isinstance(seen, set):
            seen = set()
            request._output_person_read_audits = seen
        seen.add(dedup_key)
    return event


BUSINESS_FIELDS["attendance_scope"] = {
    "owner_pm_id",
    "project_id",
    "department_id",
    "from_month",
    "to_month",
    "pa_delegate_ids",
    "active",
    "version",
}
BUSINESS_FIELDS["attendance_duplicate_review"] = {
    "month",
    "person_id",
    "project_id",
    "fingerprint",
    "outcome",
}
BUSINESS_FIELDS["attendance_month_change"] = {
    "month_id",
    "owner_pm_id",
    "month",
    "version",
    "status",
    "kind",
    "valid_count",
    "error_count",
}
BUSINESS_ACTIONS.update(
    {
        "attendance.scope_changed",
        "attendance.duplicate_reconciled",
        "attendance.month_submitted",
        "attendance.month_confirmed",
        "attendance.month_reviewed",
        "attendance.month_read_requested",
        "attendance.month_read",
    }
)
BUSINESS_ACTIONS.add("attendance.month_cancelled")


BUSINESS_FIELDS["customer_company"] = {
    "company_id",
    "company_code",
    "customer_id",
    "customer_code",
    "customer_name",
    "short_name",
    "full_name",
    "taxpayer_id",
    "invoice_project_name",
    "tax_classification_code",
    "payment_terms_days",
    "status",
    "version",
    "operation",
}
BUSINESS_ACTIONS.update(
    {
        "company.created",
        "company.updated",
        "company.deleted",
        "company.denied",
        "company.failed",
        "company.replayed",
    }
)


BUSINESS_ACTIONS.update({"company.finance_sync", "company.finance_sync_retried"})
BUSINESS_FIELDS["customer_company"].update({"target_type", "target_id", "error"})

BUSINESS_FIELDS["pending_onboarding"] = {
    "signing_receipt_id",
    "signing_lookup_missing",
    "trigger",
    "blockers",
    "employment_status",
    "contract_id",
    "state",
    "account_cleanup",
    "subsidy_amount",
    "activation_check",
    "hiring_confirmed",
    "hiring_intent",
    "employment_type",
    "department_id",
    "position_id",
    "manager_id",
    "materials_verified",
    "contract_launch_status",
    "contract_status",
    "account_status",
    "onboarding_id",
    "work_location_id",
    "version",
    "applied_at",
    "person_id",
    "person_location_id",
    "provider_status",
    "reason",
    "anomaly_id",
    "task_id",
}
BUSINESS_ACTIONS.update(
    {
        "onboarding.work_location_saved",
        "onboarding.work_location_applied",
        "onboarding.preparation_saved",
    }
)

BUSINESS_FIELDS["onboarding_account_request"] = {"onboarding_id", "state", "issue"}
BUSINESS_FIELDS["training_account_exit"] = {"onboarding_id", "state"}

BUSINESS_FIELDS["project_member"] = {"status", "exited_at", "job_id", "last_work_date"}
BUSINESS_FIELDS["project_member"].add("source_change_id")
BUSINESS_FIELDS["project_member"].add("source")
BUSINESS_ACTIONS.update(
    {
        "project.external_member_inactivity_ended",
        "project.resignation_members_ended",
        "project.members_ended",
    }
)

BUSINESS_FIELDS["personnel_schedule"] = {
    "handling_pm_id",
    "handling_project_id",
    "handling_management_period_id",
    "handling_management_version",
    "handling_management_evidence_id",
    "handling_manager_evidence_id",
    "handling_work_id",
    "prior_person_manager_id",
    "person_manager_changed",
    "person_manager_before_id",
    "person_manager_after_id",
    "person_manager_skipped_reason",
    "arrangement_id",
    "person_id",
    "kind",
    "status",
    "project_id",
    "manager_id",
    "starts_on",
    "ends_on",
    "planned_ends_on",
    "planned_rest_ends_on",
    "actual_returned_on",
    "resume_work_on",
    "return_mode",
    "overdue_days",
    "rest_mode",
    "resolution_kind",
    "source_pm_id",
    "source_pm_name",
    "loan_subtype",
    "confirmed_at",
    "version",
    "represented_pm_id",
    "original_pm_id",
    "original_project_id",
    "release_id",
    "decided_at",
    "decision_reason",
    "management_period_id",
    "management_period_version",
    "management_confirmed_by_id",
    "management_confirmed_at",
    "authorized_actor_id",
    "taken_release_id",
    "evidence_id",
    "historical_evidence_ids",
    "historical_confirmation",
    "classification",
    "classification_evidence_id",
    "work_arrangement_ids",
    "project_manager_period_ids",
    "closed_member_ids",
    "target_member_id",
    "closed_work_ids",
    "target_work_id",
    "leave_record_id",
    "leave_version",
    "restored_on",
    "claim_id",
    "target_project_id",
    "actor_kind",
    "ownership_reason",
    "prior_trigger_id",
    "trigger_id",
    "baseline",
    "match",
    "period_id",
    "work_id",
    "member_id",
}
BUSINESS_ACTIONS.update(
    {
        "personnel_schedule.roster_confirmed",
        "personnel_schedule.release_published",
        "personnel_schedule.release_changed",
        "personnel_schedule.release_withdrawn",
        "personnel_schedule.transfer_requested",
        "personnel_schedule.transfer_confirmed",
        "personnel_schedule.transfer_rejected",
        "personnel_schedule.transfer_changed",
        "personnel_schedule.transfer_cancelled",
        "personnel_schedule.transfer_activated",
        "personnel_schedule.loan_requested",
        "personnel_schedule.loan_confirmed",
        "personnel_schedule.loan_rejected",
        "personnel_schedule.loan_cancelled",
        "personnel_schedule.loan_started",
        "personnel_schedule.loan_returned",
        "personnel_schedule.loan_ended",
        "personnel_schedule.rest_planned",
        "personnel_schedule.rest_edited",
        "personnel_schedule.rest_recalled",
        "personnel_schedule.rest_converted_to_direct",
        "personnel_schedule.planned_rest_expired",
        "personnel_schedule.rest_cancelled",
        "personnel_schedule.rest_started",
        "personnel_schedule.rest_claimed",
        "personnel_schedule.rest_claim_cancelled",
        "personnel_schedule.rest_resumed",
        "personnel_schedule.rest_corrected",
        "hr.person_manager_updated_by_transfer",
        "hr.person_manager_updated_by_rest",
        "hr.person_manager_updated_by_historical_transfer",
        "hr.historical_transfer_manager_review_noted",
        "hr.person_manager_reconciled_by_scheduling",
    }
)


# Bank audit records carry identifiers and versions only, never bank source values.
BUSINESS_FIELDS["bank_account"] = {"version"}
BUSINESS_ACTIONS.update(
    {
        "bank." + action
        for action in (
            "created",
            "updated",
            "account_created",
            "account_updated",
            "opening_confirmed",
            "legacy_assigned",
            "activated",
            "reconciled",
        )
    }
)
BUSINESS_ACTIONS.update(
    {
        "cash_journal." + action
        for action in (
            "bank_posted",
            "bank_cancelled",
            "bank_assigned",
            "legacy_channel",
            "transfer_paired",
            "transfer_unpair",
            "in_transit",
            "transit_cancel",
        )
    }
)

BUSINESS_FIELDS["bank_import"] = {"status", "version"}
BUSINESS_ACTIONS.update(
    {
        "bank_import.previewed",
        "bank_import.confirmed",
        "bank_import.cancelled",
        "bank_import.source_downloaded",
    }
)


BUSINESS_FIELDS["expense_loan_offset"] = {"reversed", "line_count"}
BUSINESS_ACTIONS.update({"expense_loan_offset.create", "expense_loan_offset.reverse"})

BUSINESS_FIELDS["part_time_identity"] = {"version", "subject_id", "result"}
BUSINESS_ACTIONS.update(
    {"part_time_identity.revealed", "part_time_identity.linked", "part_time_identity.matched"}
)

# 薪资体系一期非敏元数据登记：金额/银行卡号/身份证号严禁写入公共 BusinessOperation，
# 仅允许记录对象标识、版本、状态、审计记录 ID 与导出指纹。
BUSINESS_ACTIONS.add("payroll.arrears.imported")
BUSINESS_FIELDS["payroll_arrears_import"] = {"draft_id", "row_count", "audit_log_id"}
BUSINESS_ACTIONS.add("payroll.monthly_adjustment.revised")
BUSINESS_FIELDS["monthly_salary_adjustment"] = {"draft_id", "version", "audit_log_id"}
BUSINESS_ACTIONS.add("payroll.rate_approval.saved")
BUSINESS_FIELDS["payroll_rate_approval"] = {"cycle_id", "version", "audit_log_id"}
BUSINESS_FIELDS["payroll_entity"] = {"code", "name", "is_enabled", "version", "change_id"}
BUSINESS_FIELDS["payroll_profile"] = {
    "person_id",
    "version",
    "version_id",
    "change_type",
    "status",
    "salary_line",
    "payroll_entity_id",
    "cost_label",
    "audit_log_id",
}
BUSINESS_FIELDS["payroll_bank_card"] = {
    "person_id",
    "from_account_id",
    "to_account_id",
    "entrypoint",
    "change_log_id",
    "audit_log_id",
}
BUSINESS_FIELDS["payroll_special_cost_plan"] = {
    "person_id",
    "plan_id",
    "label",
    "effective_from",
    "effective_to",
    "effective_month",
    "after_status",
    "is_active",
    "version",
}
BUSINESS_FIELDS["payroll_sensitive_access"] = {
    "person_id",
    "action",
    "row_count",
    "export_sha256",
    "audit_log_id",
}
BUSINESS_FIELDS["payroll_attendance_cycle"] = {
    "month",
    "status",
    "version",
    "blocking_issue_count",
    "warning_issue_count",
    "fusion_row_count",
    "push_log_id",
    "import_id",
    "row_count",
    "matched_count",
    "error_count",
    "export_sha256",
    "audit_log_id",
}
BUSINESS_FIELDS["payroll_subsidy_ledger"] = {
    "policy_key",
    "month",
    "status",
    "version",
    "record_id",
    "anomaly_id",
    "batch_id",
    "push_log_id",
    "synced_count",
    "excluded_count",
    "unmatched_count",
    "imported_count",
    "skipped_duplicate_count",
    "error_count",
    "row_count",
    "recipient_count",
    "open_anomaly_count",
    "export_sha256",
    "audit_log_id",
}
BUSINESS_FIELDS["payroll_retention_tenure"] = {
    "month",
    "cutoff_month",
    "person_id",
    "tenure_id",
    "batch_id",
    "status",
    "processed_count",
    "qualified_count",
    "cancelled_count",
    "resigned_reset_count",
    "imported_count",
    "error_count",
    "row_count",
    "export_sha256",
    "audit_log_id",
}
BUSINESS_ACTIONS.update(
    {
        "payroll_entity.created",
        "payroll_entity.updated",
        "payroll_entity.enabled",
        "payroll_entity.disabled",
        "payroll_profile.created",
        "payroll_profile.version_created",
        "payroll_profile.conflict_resolved",
        "payroll_profile.line_segment_added",
        "payroll_profile.retention_subsidy_updated",
        "payroll_profile.identity_updated",
        "payroll_bank_card.auto_initialized",
        "payroll_bank_card.switched",
        "payroll_special_cost_plan.created",
        "payroll_special_cost_plan.updated",
        "payroll_special_cost_plan.deactivated",
        "payroll_cost_grade.recalculated",
        "payroll_sensitive.revealed",
        "payroll_sensitive.exported",
        "payroll_attendance_cycle.prechecked",
        "payroll_attendance_cycle.issue_resolved",
        "payroll_attendance_cycle.issues_pushed",
        "payroll_attendance_cycle.baseline_frozen",
        "payroll_attendance_cycle.functional_reread",
        "payroll_attendance_cycle.resigned_imported",
        "payroll_attendance_cycle.fused",
        "payroll_attendance_cycle.sealed",
        "payroll_attendance_cycle.verification_exported",
        "payroll_attendance_cycle.fusion_exported",
        "payroll_subsidy.policy_updated",
        "payroll_subsidy.special_synced",
        "payroll_subsidy.special_monthly_checked",
        "payroll_subsidy.special_exported",
        "payroll_subsidy.referrals_synced",
        "payroll_subsidy.referrals_imported",
        "payroll_subsidy.referrals_exported",
        "payroll_subsidy.internship_exported",
        "payroll_subsidy.commute_exported",
        "payroll_subsidy.anomalies_scanned",
        "payroll_subsidy.anomalies_pushed",
        "payroll_subsidy.anomaly_resolved",
        "payroll_subsidy.training_exported",
        "payroll_retention.opening_imported",
        "payroll_retention.month_synced",
        "payroll_retention.qualified_exported",
        "payroll_commission.batch_imported",
        "payroll_commission.row_remarks_updated",
        "payroll_commission.loss_alert_acknowledged",
        "payroll_commission.pm_loss_opening_imported",
        "payroll_commission.pm_loss_entry_saved",
        "payroll_commission.final_calculated",
        "payroll_commission.final_exported",
        "payroll_commission.positive_manager_pool_exported",
        "payroll_social.profile_saved",
        "payroll_social.tasks_synced",
        "payroll_social.tasks_merged",
        "payroll_social.task_submitted",
        "payroll_social.task_completed",
        "payroll_social.task_failed",
        "payroll_social.tasks_exported",
        "payroll_social.stop_reminders_pushed",
        "payroll_social.payments_imported",
        "payroll_social.reconciled",
        "payroll_social.alert_resolved",
        "payroll_social.alerts_pushed",
        "payroll_social.ledger_exported",
        "payroll_social.overdue_expenses_exported",
        "payroll_social.overdue_expense_recorded",
    }
)
BUSINESS_FIELDS["payroll_commission_ledger"] = {
    "month",
    "batch_id",
    "batch_version",
    "row_id",
    "entry_id",
    "person_id",
    "person_category",
    "row_count",
    "loss_alert_count",
    "hit_guarantee_count",
    "guarantee_no_project_count",
    "export_sha256",
    "audit_log_id",
    "version",
    "source_type",
}
BUSINESS_FIELDS["payroll_social_security"] = {
    "month",
    "fee_month",
    "entity_id",
    "profile_id",
    "task_id",
    "batch_id",
    "alert_id",
    "person_id",
    "status",
    "task_type",
    "batch_round",
    "version",
    "file_id",
    "file_count",
    "row_count",
    "imported_count",
    "skipped_duplicate_count",
    "tax_receipt_count",
    "alert_count",
    "overdue_count",
    "recipient_count",
    "export_sha256",
    "audit_log_id",
    "include_plaintext_id",
    "source_type",
}


BUSINESS_ACTIONS.update(
    {
        "approval.work_completed",
        "approval.decided",
        "approval.cancelled",
        "application.review_edited",
    }
)
BUSINESS_FIELDS["project_work_item"] = {
    "project_id",
    "kind",
    "source_key",
    "completed_at",
    "status",
    "reason",
}
BUSINESS_FIELDS["approval_task"].update(
    {"round", "status", "project_id", "application_id", "approval_type", "object_id"}
)


def operation_page(actor, criteria, *, export=False):
    from .use_cases.history import operation_page as execute

    return execute(actor, criteria, export=export)


BUSINESS_ACTIONS.update({"requirement.attachments_bound", "requirement.ocr_extracted"})
BUSINESS_FIELDS["requirement"].update({"file_ids", "supplement", "application_id"})

BUSINESS_ACTIONS.update({"audit.exported", "project.output_configured"})
BUSINESS_ACTIONS.update(
    {
        "hr.person_sensitive_dossier_revealed",
        "hr.person_bank_account_revealed",
        "hr.onboarding_material_sensitive_revealed",
    }
)
BUSINESS_FIELDS["business_audit"] = {"count", "source"}
BUSINESS_FIELDS["monthly_cost_label_rate"].add("recalculation_id")
BUSINESS_FIELDS["cost_grade_standard"] = {
    "month",
    "label",
    "display_name",
    "salary_lower",
    "salary_upper",
    "median_value",
    "median_unit",
    "positioning",
    "persona_length",
    "version",
}
BUSINESS_FIELDS["cost_grade_reevaluation_batch"] = {
    "audit_log_id",
    "batch_id",
    "target_month",
    "mode",
    "status",
    "preview_digest",
    "total_evaluated",
    "upgraded_count",
    "downgraded_count",
    "added_count",
    "cancelled_count",
    "special_preserved_count",
    "recalculation_ids",
}
BUSINESS_FIELDS["cost_grade_recalculation"] = {"change_id", "generation", "status"}
BUSINESS_ACTIONS.update(
    {
        "person.monthly_cost_label_auto_updated",
        "payroll_special_cost_plan.expired_reverted",
        "payroll.cost_grade_standard_updated",
        "payroll.cost_grade_reevaluation_published",
        "payroll.cost_grade_recalculation_retried",
    }
)


def record_rejected_request(request, status):
    """Record a denial after its domain transaction has exited, without request data."""
    user = getattr(request, "auth", None)
    if not user or not getattr(user, "is_authenticated", False):
        return
    match = request.resolver_match
    operation = (match.url_name or match.func.__name__) if match else "unknown"
    pk = next((str(v) for v in (match.kwargs.values() if match else []) if str(v).isdecimal()), "")
    record_security_event(
        "business_request_rejected",
        f"{status}:{request.method}:{operation}:{pk}"[:64],
        actor=user,
        request_id=request.request_id,
        client_source="web",
    )
