"""标注项目全流程的用例、事务、权限校验和跨模块公开服务。"""

from modules.integration.services import (
    CONTRACT_FIELDS,
    download_contract_attachment,
    part_time_settlement_attachment,
    retry_contract_attachment,
    retry_part_time_processing,
    start_part_time_history_sync,
)

from .attendance_month_queries import project_member_attendance
from .attendance_queries import effective_project_attendance
from .cli import cli_operations as cli_operations
from .cli import cli_read as cli_read
from .project_flow_preflight import project_flow_rev7_preflight
from .subproject_queries import (
    subproject_field_options,
    subproject_inheritance,
    subproject_parent_options,
)
from .use_cases.acceptance_batch import acceptance_batch_approve, acceptance_batch_preview
from .use_cases.acceptance_billing import billing_requests, complete_zero_request
from .use_cases.acceptance_eligibility import acceptance_project_options
from .use_cases.acceptance_tax import correct_acceptance_tax
from .use_cases.acceptance_v2 import (
    acceptance_retry_billing_v2,
    acceptance_review_v2,
    acceptance_task_scope,
    acceptance_withdraw_v2,
)
from .use_cases.acceptances import (
    acceptance_create,
    acceptance_detail,
    acceptance_list,
    acceptance_review,
    acceptance_submit,
    acceptance_update,
)
from .use_cases.access import capabilities, project_for_actor, visible_projects
from .use_cases.application_candidates import application_candidates
from .use_cases.applications import (
    application_detail,
    application_people_options,
    applications,
    claim_requirement,
    create_pmo_application,
    direct_initiate_application,
    force_withdraw_application,
    review_application,
    save_application,
    submit_application,
    withdraw_application,
)
from .use_cases.attendance_month_approval import attendance_month_history_allowed
from .use_cases.banking.access import require_bank_action
from .use_cases.banking.accounts import (
    assign_cash_bank_account,
    bank_account,
    bank_account_create,
    bank_account_for_cash,
    bank_account_opening,
    bank_account_options,
    bank_account_update,
    bank_accounts,
    bank_create,
    bank_opening_history,
    bank_update,
    banks,
)
from .use_cases.banking.balances import (
    bank_balances,
    bank_reconcile,
    bank_reconciliations,
)
from .use_cases.banking.posting import cancel_bank_import_entry, post_bank_import_entry
from .use_cases.banking.transfers import (
    bank_transfer_cancel,
    bank_transfer_candidates,
    bank_transfer_create,
    bank_transfer_intent_cancel,
    bank_transfer_intent_create,
)
from .use_cases.catalog import (
    available_requirements,
    customer_detail,
    customer_summary,
    customers,
    delete_customer,
    options,
    requirement_customer_options,
    requirement_detail,
    requirements,
    save_customer,
    save_requirement,
    submit_requirement,
)
from .use_cases.creation import create_project
from .use_cases.delivery import project_delivery_action, project_settlement_summary
from .use_cases.execution_recruitment import (
    can_submit_project_recruitment,
    execution_recruitment_demands,
)
from .use_cases.external_people import (
    external_people,
    external_people_reconcile_capabilities,
    external_person_detail,
    external_person_facts,
    link_external_person,
    reconcile_external_people,
    resolve_external_project_conflict,
    split_external_person,
    verify_external_person,
)
from .use_cases.file_access import project_file_access
from .use_cases.operations.access import capabilities as operating_capabilities
from .use_cases.operations.cash_adjustments import (
    cash_correct_entry,
    cash_reconcile_balance,
    cash_reconciliations,
    cash_refund_entry,
    confirm_cash_history,
    preview_cash_history,
)
from .use_cases.operations.cash_balance import (
    cash_balance,
    cash_opening_history,
    confirm_cash_opening,
    legacy_cash_balance,
    preview_cash_opening,
)
from .use_cases.operations.cash_business_links import cash_targets, finance_approval_cash_totals
from .use_cases.operations.cash_commands import (
    cash_append_allocations,
    cash_change_allocation,
    cash_create_entry,
    cash_unlink_allocation,
    cash_update_entry,
    cash_void_entry,
)
from .use_cases.operations.cash_queries import cash_entries, cash_entry, cash_overview, cash_summary
from .use_cases.operations.invoice_receipts import register_invoice_receipt
from .use_cases.operations.report_queries import detail as operating_report_detail
from .use_cases.operations.report_queries import financial_summary as operating_finance_summary
from .use_cases.operations.report_queries import page as operating_report_page
from .use_cases.operations.report_queries import projects as operating_projects
from .use_cases.operations.source_maintenance import list_operating_sources
from .use_cases.operations.source_maintenance import (
    save_external_rate as save_operating_external_rate,
)
from .use_cases.operations.source_maintenance import save_month_days as save_operating_month_days
from .use_cases.operations.sources import calculate_report as calculate_operating_report
from .use_cases.operations.supervision import (
    supervision_business_todos as operating_supervision_business_todos,
)
from .use_cases.operations.weekly_commands import audited_command as _audited_operating_command
from .use_cases.operations.weekly_commands import comment as _comment_operating_report
from .use_cases.operations.weekly_commands import create as _create_operating_report
from .use_cases.operations.weekly_commands import record_failure as record_operating_report_failure
from .use_cases.operations.weekly_commands import update as _update_operating_report
from .use_cases.operations.work_items import (
    operating_issue_count,
    operating_issues,
    schedule_operating_weekly_reminders,
)
from .use_cases.operations.work_items import supervision_managers as operating_supervision_managers
from .use_cases.overview import project_overview, project_overview_summary
from .use_cases.payroll_allocation import payroll_cost_weights as payroll_cost_weights
from .use_cases.pmo_initiation import pmo_pm_options, pmo_requirement_options
from .use_cases.preflight import permission_conversion_blockers, project_v1_preflight
from .use_cases.project_finance_reads import (
    project_billing_request_detail,
    project_billing_requests,
    project_finance_group_detail,
    project_finance_groups,
    project_settlement_invoice_detail,
    project_settlement_invoices,
    project_settlement_receipt_detail,
    project_settlement_receipts,
    project_settlement_receivables,
)
from .use_cases.project_group_events import (
    authorize_project_group_read,
    project_group_approval_candidates,
    project_group_approval_proof,
    project_group_undelivered_result,
    publish_project_group_approval,
)
from .use_cases.project_lifecycle_cutover import (
    reconcile_initiation_paths as reconcile_initiation_paths,
)
from .use_cases.project_startup import (
    evaluate_project_startup,
    project_startup,
    recover_project_flow_events,
    retry_project_startup,
    submit_project_startup_link,
)
from .use_cases.project_work_items import (
    invoice_todo_count,
    pending_startup_count,
    project_work_items,
    reconcile_startup_work_items,
    visible_shared_work,
)
from .use_cases.projects import (
    project_children,
    project_detail,
    project_filter_options,
    project_history,
    projects,
    reassign_project,
    update_project,
)
from .use_cases.quotation_queries import (
    quotation_context,
    quotation_detail,
    quotation_task_scope,
    quotations,
)
from .use_cases.quotation_reviews import quotation_review
from .use_cases.quotations import quotation_create, quotation_submit, quotation_update
from .use_cases.requirement_attachments import (
    authorize_requirement_upload as authorize_requirement_upload,
)
from .use_cases.requirement_attachments import (
    read_requirement_files as read_requirement_files,
)
from .use_cases.requirement_lifecycle import (
    expire_requirements,
    relist_requirement,
    unpublish_requirement,
)
from .use_cases.settlement_options import settlement_allocation_options, settlement_invoice_options
from .use_cases.settlements import (
    settlement_allocate_receipt,
    settlement_billing_trend,
    settlement_create_invoice,
    settlement_create_receipt,
    settlement_invoice_detail,
    settlement_invoice_summary,
    settlement_invoices,
    settlement_receipt_detail,
    settlement_receipt_summary,
    settlement_receipts,
    settlement_receivable_aging,
    settlement_receivable_summary,
    settlement_receivables,
    settlement_reverse_allocation,
    settlement_reverse_invoice,
    settlement_reverse_receipt,
)
from .use_cases.subproject_applications import save_subproject_application
from .use_cases.subproject_reviews import (
    direct_initiate_subproject_application,
    review_subproject_application,
    submit_subproject_application,
    withdraw_subproject_application,
)
from .use_cases.trial_dispatch import (
    complete_trial_resource_dispatch,
    fail_trial_resource_dispatch,
    prepare_trial_resource_dispatch,
    recoverable_trial_resource_dispatches,
)
from .use_cases.trial_external_results import (
    apply_external_recommendation_result,
    apply_external_secondment_result,
)
from .use_cases.trial_recommendations import (
    apply_recommendation_result,
    create_recommendation_request,
)
from .use_cases.trial_resources import trial_resources
from .use_cases.trial_revision7 import retry_trial_review_work, sync_trial_review_work
from .use_cases.trial_secondments import apply_secondment_result, create_secondment_request
from .use_cases.trials import (
    complete_trial_retrospective,
    correct_trial_result,
    record_trial_result,
    start_trial_retrospective,
    trial_detail,
    trial_readable_project_ids,
    trial_task_scope,
    trials,
)
from .use_cases.unified_initiation import new_initiation_people, write_unified_application
from .use_cases.workflow_summaries import application_summary, trial_summary


def create_operating_report(actor, data):
    return _audited_operating_command(
        actor, data, command=_create_operating_report, operation="CREATE"
    )


def update_operating_report(actor, report_id, data):
    return _audited_operating_command(
        actor, data, command=_update_operating_report, operation="UPDATE", report_id=report_id
    )


def comment_operating_report(actor, report_id, data):
    return _audited_operating_command(
        actor, data, command=_comment_operating_report, operation="COMMENT", report_id=report_id
    )


def profit_commission_sources(*, start, end_exclusive):
    """内部薪资投影；不得直接作为项目经理或普通经营查询接口公开。"""
    from .use_cases.commission_sources import profit_commission_sources as read

    return read(start=start, end_exclusive=end_exclusive)


__all__ = [
    "CONTRACT_FIELDS",
    "download_contract_attachment",
    "part_time_settlement_attachment",
    "retry_contract_attachment",
    "retry_part_time_processing",
    "start_part_time_history_sync",
    "profit_commission_sources",
    "external_people",
    "external_people_reconcile_capabilities",
    "external_person_detail",
    "external_person_facts",
    "link_external_person",
    "reconcile_external_people",
    "split_external_person",
    "verify_external_person",
    "resolve_external_project_conflict",
    "record_operating_report_failure",
    "operating_finance_summary",
    "operating_issue_count",
    "operating_issues",
    "schedule_operating_weekly_reminders",
    "operating_supervision_managers",
    "operating_supervision_business_todos",
    "cash_create_entry",
    "cash_correct_entry",
    "cash_refund_entry",
    "preview_cash_history",
    "confirm_cash_history",
    "cash_reconcile_balance",
    "cash_reconciliations",
    "register_invoice_receipt",
    "cash_append_allocations",
    "cash_change_allocation",
    "cash_unlink_allocation",
    "cash_targets",
    "finance_approval_cash_totals",
    "cash_update_entry",
    "cash_void_entry",
    "cash_entries",
    "cash_entry",
    "cash_overview",
    "cash_summary",
    "cash_balance",
    "legacy_cash_balance",
    "cash_opening_history",
    "preview_cash_opening",
    "confirm_cash_opening",
    "list_operating_sources",
    "save_operating_external_rate",
    "save_operating_month_days",
    "calculate_operating_report",
    "operating_capabilities",
    "operating_report_detail",
    "operating_report_page",
    "operating_projects",
    "comment_operating_report",
    "create_operating_report",
    "update_operating_report",
    "evaluate_project_startup",
    "project_startup",
    "recover_project_flow_events",
    "retry_project_startup",
    "submit_project_startup_link",
    "project_work_items",
    "pending_startup_count",
    "invoice_todo_count",
    "reconcile_startup_work_items",
    "visible_shared_work",
    "attendance_month_history_allowed",
    "retry_trial_review_work",
    "sync_trial_review_work",
    "relist_requirement",
    "subproject_parent_options",
    "subproject_inheritance",
    "subproject_field_options",
    "save_subproject_application",
    "application_summary",
    "trial_summary",
    "acceptance_batch_approve",
    "acceptance_batch_preview",
    "acceptance_review_v2",
    "correct_acceptance_tax",
    "acceptance_withdraw_v2",
    "acceptance_task_scope",
    "acceptance_retry_billing_v2",
    "billing_requests",
    "complete_zero_request",
    "quotations",
    "quotation_context",
    "quotation_detail",
    "quotation_task_scope",
    "quotation_create",
    "quotation_update",
    "quotation_submit",
    "quotation_review",
    "project_file_access",
    "project_settlement_summary",
    "project_delivery_action",
    "settlement_invoice_detail",
    "settlement_invoice_summary",
    "settlement_invoices",
    "settlement_invoice_options",
    "settlement_allocation_options",
    "settlement_receipt_detail",
    "settlement_receipt_summary",
    "settlement_receipts",
    "settlement_receivable_summary",
    "settlement_receivable_aging",
    "settlement_billing_trend",
    "settlement_receivables",
    "settlement_create_invoice",
    "settlement_create_receipt",
    "settlement_allocate_receipt",
    "settlement_reverse_invoice",
    "settlement_reverse_receipt",
    "settlement_reverse_allocation",
    "acceptance_list",
    "acceptance_project_options",
    "acceptance_detail",
    "member_progress",
    "acceptance_create",
    "acceptance_update",
    "acceptance_submit",
    "acceptance_review",
    "permission_conversion_blockers",
    "capabilities",
    "create_pmo_application",
    "pmo_pm_options",
    "pmo_requirement_options",
    "direct_initiate_subproject_application",
    "customers",
    "customer_detail",
    "customer_summary",
    "delete_customer",
    "options",
    "requirement_detail",
    "requirements",
    "requirement_customer_options",
    "save_customer",
    "save_requirement",
    "submit_requirement",
    "unpublish_requirement",
    "expire_requirements",
    "available_requirements",
    "create_project",
    "claim_requirement",
    "write_unified_application",
    "new_initiation_people",
    "application_detail",
    "application_people_options",
    "direct_initiate_application",
    "applications",
    "application_candidates",
    "save_application",
    "submit_application",
    "withdraw_application",
    "force_withdraw_application",
    "review_application",
    "project_children",
    "project_detail",
    "project_filter_options",
    "project_history",
    "projects",
    "project_overview_summary",
    "project_overview",
    "reassign_project",
    "update_project",
    "project_member_permissions",
    "update_project_member_permissions",
    "member_delegation_assignment",
    "member_project_ids",
    "trial_detail",
    "trial_readable_project_ids",
    "trial_task_scope",
    "trials",
    "record_trial_result",
    "start_trial_retrospective",
    "complete_trial_retrospective",
    "correct_trial_result",
    "create_recommendation_request",
    "trial_resources",
    "apply_recommendation_result",
    "prepare_trial_resource_dispatch",
    "complete_trial_resource_dispatch",
    "fail_trial_resource_dispatch",
    "recoverable_trial_resource_dispatches",
    "apply_external_recommendation_result",
    "apply_external_secondment_result",
    "create_secondment_request",
    "apply_secondment_result",
    "can_submit_project_recruitment",
    "execution_recruitment_demands",
    "project_v1_preflight",
    "project_flow_rev7_preflight",
]


def quotation_amendment_context(actor, *args, **kwargs):
    from .use_cases.quotation_amendment_queries import quotation_amendment_context as execute

    return execute(actor, *args, **kwargs)


def quotation_history_candidates(actor, *args, **kwargs):
    from .use_cases.quotation_amendment_queries import quotation_history_candidates as execute

    return execute(actor, *args, **kwargs)


def quotation_amendments(actor, *args, **kwargs):
    from .use_cases.quotation_amendment_queries import quotation_amendments as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_detail(actor, *args, **kwargs):
    from .use_cases.quotation_amendment_queries import quotation_amendment_detail as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_task_scope(actor, *args, **kwargs):
    from .use_cases.quotation_amendment_queries import quotation_amendment_task_scope as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_preview(actor, *args, **kwargs):
    from .use_cases.quotation_amendments import quotation_amendment_preview as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_submit(actor, *args, **kwargs):
    from .use_cases.quotation_amendments import quotation_amendment_submit as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_review(actor, *args, **kwargs):
    from .use_cases.quotation_amendments import quotation_amendment_review as execute

    return execute(actor, *args, **kwargs)


def quotation_amendment_withdraw(actor, *args, **kwargs):
    from .use_cases.quotation_amendments import quotation_amendment_withdraw as execute

    return execute(actor, *args, **kwargs)


def quotation_adjustments(actor, *args, **kwargs):
    from .use_cases.quotation_adjustments import quotation_adjustments as execute

    return execute(actor, *args, **kwargs)


def quotation_adjustment_resolve(actor, *args, **kwargs):
    from .use_cases.quotation_adjustments import quotation_adjustment_resolve as execute

    return execute(actor, *args, **kwargs)


def quotation_adjustment_resolution_context(actor, *args, **kwargs):
    from .use_cases.quotation_adjustments import quotation_adjustment_resolution_context as execute

    return execute(actor, *args, **kwargs)


def project_personnel(actor, project_id):
    from .use_cases.project_personnel import project_personnel as execute

    return execute(actor, project_id)


def project_personnel_profile(actor, project_id, key):
    from .use_cases.project_personnel import project_personnel_profile as execute

    return execute(actor, project_id, key)


def download_project_personnel_education_attachment(actor, project_id, key, attachment_key):
    from .use_cases.project_personnel import (
        download_project_personnel_education_attachment as execute,
    )

    return execute(actor, project_id, key, attachment_key)


def project_personnel_output_history(actor, project_id, key, **query):
    from .use_cases.project_personnel import project_personnel_output_history as execute

    return execute(actor, project_id, key, **query)


def project_personnel_summary(actor, **query):
    from .use_cases.project_personnel import project_personnel_summary as execute

    return execute(actor, **query)


def authorize_personnel_handoff(actor, project_id, trigger, *, previous_pm_id=None, new_pm_id=None):
    from .use_cases.project_personnel import authorize_personnel_handoff as execute

    return execute(actor, project_id, trigger, previous_pm_id=previous_pm_id, new_pm_id=new_pm_id)


def end_person_project_members(*, actor, person_id, effective_at, source_change_id):
    from .use_cases.person_lifecycle import end_person_project_members as execute

    return execute(
        actor=actor,
        person_id=person_id,
        effective_at=effective_at,
        source_change_id=source_change_id,
    )


def end_project_members(*, actor, project_id, effective_at, source):
    from .use_cases.person_lifecycle import end_project_members as execute

    return execute(
        actor=actor,
        project_id=project_id,
        effective_at=effective_at,
        source=source,
    )


def person_project_associations(actor, person_id):
    from .use_cases.person_projects import person_project_associations as execute

    return execute(actor, person_id)


def person_project_manager_history(actor, person):
    from .use_cases.person_manager_history import person_project_manager_history as execute

    return execute(actor, person)


def project_member_permissions(actor, project_id, *, proposed=None):
    from .use_cases.member_permissions import project_member_permissions as execute

    return execute(actor, project_id, proposed=proposed)


def update_project_member_permissions(actor, project_id, payload):
    from .use_cases.member_permissions import update_project_member_permissions as execute

    return execute(actor, project_id, payload)


def member_delegation_assignment(actor, project_id, person_id, key):
    from .use_cases.member_permissions import member_delegation_assignment as execute

    return execute(actor, project_id, person_id, key)


def member_project_ids(actor, key):
    from .use_cases.member_permissions import member_project_ids as execute

    return execute(actor, key)


def reconcile_output_personnel(*, actor, project_id, apply=False):
    from .use_cases.output_participation import reconcile_output_personnel as execute

    return execute(actor=actor, project_id=project_id, apply=apply)


def project_people_options(actor, project_id, **query):
    from .use_cases.project_people import project_people_options as execute

    return execute(actor, project_id, **query)


def record_project_notification(*, actor, project_id, event, reason=""):
    from .use_cases.project_notifications import record_project_notification as execute

    return execute(actor=actor, project_id=project_id, event=event, reason=reason)


def project_notification_list(actor, **query):
    from .use_cases.project_notifications import notification_list

    return notification_list(actor, **query)


def project_notification_read(actor, notification_id):
    from .use_cases.project_notifications import notification_read

    return notification_read(actor, notification_id)


def reconcile_trial_output_work(*, apply=False):
    from .use_cases.trial_output import reconcile_trial_output_work as reconcile

    return reconcile(apply=apply)


def project_output_configuration(actor, project_id):
    from .use_cases.output_sources import output_configuration

    return output_configuration(actor, project_id)


def update_project_output_configuration(actor, project_id, data):
    from .use_cases.output_sources import save_output_source as update_output_configuration

    return update_output_configuration(actor, project_id, data)


def save_output_source(actor, project_id, data, *, on_publish=None):
    from .use_cases.output_sources import save_output_source as execute

    return execute(actor, project_id, data, on_publish=on_publish)


def output_source_options(actor, project_id, url):
    from .use_cases.output_sources import output_source_options as execute

    return execute(actor, project_id, url)


def reconcile_output_sources():
    from .use_cases.output_reconciliation import reconcile_output_sources as execute

    return execute()


def output_sources(actor, **query):
    from .use_cases.output_sources import output_sources as execute

    return execute(actor, **query)


def output_source_project_options(actor, **query):
    from .use_cases.output_sources import output_source_project_options as execute

    return execute(actor, **query)


def execute_output_sync(job_id):
    from .use_cases.output_sync import execute_output_sync as execute

    return execute(job_id)


def verify_output_source_deletions(job_id):
    from .use_cases.output_deletion import verify_output_source_deletions as execute

    return execute(job_id)


def output_person_records(actor, project_id, person_key, query, *, request=None):
    from .use_cases.output_queries import output_person_records as execute

    return execute(actor, project_id, person_key, query, request=request)


def output_records(actor, project_id, query):
    from .use_cases.output_queries import output_records as execute

    return execute(actor, project_id, query)


def output_jobs(actor, project_id, query):
    from .use_cases.output_queries import output_jobs as execute

    return execute(actor, project_id, query)


def output_job_detail(actor, job_id, query):
    from .use_cases.output_queries import output_job_detail as execute

    return execute(actor, job_id, query)


def output_projects(actor, query):
    from .use_cases.output_queries import output_projects as execute

    return execute(actor, query)


def output_summary(actor, project_id, query):
    from .use_cases.output_queries import output_summary as execute

    return execute(actor, project_id, query)


def output_sync_allowed(actor, project):
    from .use_cases.output_access import output_sync_allowed as execute

    return execute(actor, project)


def output_fact_project(actor, project_id, *, sync=False, lock=False):
    from .use_cases.output_access import output_fact_project as execute

    return execute(actor, project_id, sync=sync, lock=lock)


def request_output_sync(actor, project_id, data):
    from .use_cases.output_requests import request_output_sync as execute

    return execute(actor, project_id, data)


def review_output_sync(actor, request_id, data, *, task_id=None):
    from .use_cases.output_requests import review_output_sync as execute

    return execute(actor, request_id, data, task_id=task_id)


def cancel_unstarted_output_sync(project_id, *, actor_id=None):
    from .use_cases.output_requests import cancel_unstarted_output_sync as execute

    return execute(project_id, actor_id=actor_id)


def output_backfill_task_scope(actor, *, review=False, history=False, authorization=None):
    from .use_cases.output_requests import output_backfill_task_scope as execute

    return execute(actor, review=review, history=history, authorization=authorization)


def output_backfill_request_detail(actor, request_id):
    from .use_cases.output_requests import output_backfill_request_detail as execute

    return execute(actor, request_id)


def output_project_detail(actor, project_id):
    from .use_cases.output_queries import output_project_detail as execute

    return execute(actor, project_id)


def recover_output_sync_jobs(*, stale_seconds=300, limit=100):
    from .use_cases.output_dispatch import recover_output_sync_jobs as execute

    return execute(stale_seconds=stale_seconds, limit=limit)


def schedule_output_sync(*, slot, at=None):
    from .use_cases.output_dispatch import schedule_output_sync as execute

    return execute(slot=slot, at=at)


def run_output_sync_job(job_id):
    from .use_cases.output_dispatch import run_output_sync_job as execute

    return execute(job_id)


def notify_output_sync(job_id):
    from .use_cases.output_notifications import notify_output_sync as execute

    return execute(job_id)


def output_notices(actor, query):
    from .use_cases.output_notifications import output_notices as execute

    return execute(actor, query)


def read_output_notice(actor, notice_id):
    from .use_cases.output_notifications import read_output_notice as execute

    return execute(actor, notice_id)


def recover_output_notifications(*, stale_seconds=300, limit=100):
    from .use_cases.output_notifications import recover_output_notifications as execute

    return execute(stale_seconds=stale_seconds, limit=limit)


__all__ += ["effective_project_attendance", "project_member_attendance"]


__all__ += [
    "submit_subproject_application",
    "withdraw_subproject_application",
    "review_subproject_application",
]


__all__ += [
    "project_group_approval_proof",
    "project_group_undelivered_result",
    "publish_project_group_approval",
    "project_group_approval_candidates",
    "authorize_project_group_read",
]


def output_workspace(actor, query):
    from .use_cases.output_workspace import output_workspace as execute

    return execute(actor, query)


def preview_output_source(actor, project_id, data):
    from .use_cases.output_sources import preview_output_source as execute

    return execute(actor, project_id, data)


__all__ += ["output_workspace", "preview_output_source"]


def confirm_quotation_signing(actor, quote_id, data):
    from .use_cases.quotation_signing import confirm_quotation_signing as execute

    return execute(actor, quote_id, data)


__all__ += ["confirm_quotation_signing"]


def create_billing_application_invoice(actor, data):
    from .use_cases.billing_application_invoices import (
        create_billing_application_invoice as execute,
    )

    return execute(actor, data)


def create_group_invoice(actor, data):
    from .use_cases.group_invoices import create_group_invoice as execute

    return execute(actor, data)


__all__ += ["create_group_invoice", "create_billing_application_invoice"]


def close_project_manually(actor, project_id, data):
    from .use_cases.project_manual_close import close_project_manually as execute

    return execute(actor, project_id, data)


def record_project_maintenance(actor, project_id, data):
    from .use_cases.project_maintenance import record_project_maintenance as execute

    return execute(actor, project_id, data)


def process_project_maintenance_event(event_id):
    from .use_cases.project_maintenance import process_project_maintenance_event as execute

    return execute(event_id)


def recover_project_maintenance_events():
    from .use_cases.project_maintenance import recover_project_maintenance_events as execute

    return execute()


def get_project_output_activity(project_id, *, now=None):
    from .use_cases.project_output_activity import get_project_output_activity as execute

    return execute(project_id, now=now)


def restore_project_from_output(project_id, *, now=None):
    from .use_cases.project_output_activity import restore_project_from_output as execute

    return execute(project_id, now=now)


def schedule_project_monthly_maintenance(*, now=None):
    from .use_cases.project_reminders import schedule_project_monthly_maintenance as execute

    return execute(now=now)


def schedule_project_inactivity_reminders(*, now=None):
    from .use_cases.project_reminders import schedule_project_inactivity_reminders as execute

    return execute(now=now)


__all__ += [
    "close_project_manually",
    "record_project_maintenance",
    "process_project_maintenance_event",
    "recover_project_maintenance_events",
    "get_project_output_activity",
    "restore_project_from_output",
    "schedule_project_monthly_maintenance",
    "schedule_project_inactivity_reminders",
]


def project_maintenance_history(actor, project_id):
    from .use_cases.project_maintenance import project_maintenance_history as execute

    return execute(actor, project_id)


def retry_project_maintenance_event(actor, project_id, event_id):
    from .use_cases.project_maintenance import retry_project_maintenance_event as execute

    return execute(actor, project_id, event_id)


__all__ += ["project_maintenance_history", "retry_project_maintenance_event"]


def acceptance_group_candidates(actor, **kwargs):
    from .use_cases.acceptance_groups import acceptance_group_candidates as execute

    return execute(actor, **kwargs)


def acceptance_group_detail(actor, group_id, **kwargs):
    from .use_cases.acceptance_groups import acceptance_group_detail as execute

    return execute(actor, group_id, **kwargs)


def acceptance_groups(actor, **kwargs):
    from .use_cases.acceptance_groups import acceptance_groups as execute

    return execute(actor, **kwargs)


def approve_acceptance_group(actor, data):
    from .use_cases.acceptance_groups import approve_acceptance_group as execute

    return execute(actor, data)


def complete_zero_acceptance_group(actor, group_id, data):
    from .use_cases.acceptance_group_handoff import complete_zero_acceptance_group as execute

    return execute(actor, group_id, data)


def process_group_handoff(group_id):
    from .use_cases.acceptance_group_handoff import process_group_handoff as execute

    return execute(group_id)


def retry_acceptance_group_handoff(actor, group_id, data):
    from .use_cases.acceptance_group_handoff import retry_acceptance_group_handoff as execute

    return execute(actor, group_id, data)


__all__ += [
    "acceptance_group_candidates",
    "acceptance_group_detail",
    "acceptance_groups",
    "approve_acceptance_group",
    "complete_zero_acceptance_group",
    "process_group_handoff",
    "retry_acceptance_group_handoff",
]


# Operating calculation facade: task and source modules call only this public boundary.
def schedule_operating_report_recalculation(report_id):
    from .use_cases.operations.recalculation import (
        schedule_operating_report_recalculation as execute,
    )

    return execute(report_id)


def invalidate_operating_sources(
    project_id=None, *, date_from=None, date_to=None, week_starts=None
):
    from .use_cases.operations.recalculation import invalidate_operating_sources as execute

    return execute(project_id, date_from=date_from, date_to=date_to, week_starts=week_starts)


def recalculate_december_preview(target_id):
    from .use_cases.operations.december_previews import recalculate_december_preview as execute

    return execute(target_id)


def invalidate_person_cost_labels(person_ids, month, *, until_month=None):
    from .use_cases.operations.grade_recalculation import invalidate_costs

    return invalidate_costs(month, until_month, person_ids=person_ids)


def invalidate_grade_costs(label, start_month, until_month):
    from .use_cases.operations.grade_recalculation import invalidate_costs

    return invalidate_costs(start_month, until_month, grade=label)


def invalidate_operating_calendar(company_id, day):
    from .use_cases.operations.recalculation import invalidate_operating_calendar as execute

    return execute(company_id, day)


def invalidate_operating_calendar_months(company_id, months):
    from .use_cases.operations.recalculation import invalidate_operating_calendar_months as execute

    return execute(company_id, months)


def recalculate_operating_report(report_id, target_version):
    from .use_cases.operations.recalculation import recalculate_operating_report as execute

    return execute(report_id, target_version)


def recover_operating_calculations():
    from .use_cases.operations.recalculation import recover_operating_calculations as execute

    return execute()


def operating_report_computation(report):
    from .use_cases.operations.recalculation import operating_report_computation as execute

    return execute(report)


def operating_summary(actor, **query):
    from .use_cases.operations.dashboard import summary

    return summary(actor, **query)


def operating_explanations(actor, **query):
    from .use_cases.operations.explanations import explanations

    return explanations(actor, **query)


def operating_trend(actor, **query):
    from .use_cases.operations.dashboard import trend

    return trend(actor, **query)


def operating_comparison(actor, **query):
    from .use_cases.operations.dashboard import comparison

    return comparison(actor, **query)


def operating_comparison_periods(actor, **query):
    from .use_cases.operations.dashboard import comparison_periods

    return comparison_periods(actor, **query)


def operating_source_options(actor):
    from .use_cases.operations.source_maintenance import operating_source_options as execute

    return execute(actor)


__all__ += [
    "operating_summary",
    "operating_explanations",
    "operating_trend",
    "operating_comparison",
    "operating_comparison_periods",
    "operating_source_options",
]


def operating_unsubmitted(actor, **query):
    from .use_cases.operations.unsubmitted import operating_unsubmitted as execute

    return execute(actor, **query)


def operating_week_preview(actor, project_id, week_start):
    from .use_cases.operations.unsubmitted import operating_week_preview as execute

    return execute(actor, project_id, week_start)


__all__ += ["operating_unsubmitted", "operating_week_preview"]


def source_operating_work_items(project_id=None):
    from .use_cases.operations.work_items import source_operating_work_items as execute

    return execute(project_id)


__all__ += ["source_operating_work_items"]


def project_cost_profit(actor, project_id, **query):
    from .use_cases.operations.project_costs import project_cost_profit as execute

    return execute(actor, project_id, **query)


def project_member_financial_summary(actor, project_id):
    from .use_cases.operations.report_queries import member_financial_summary

    return member_financial_summary(actor, project_id)


__all__ += ["project_cost_profit", "project_member_financial_summary"]


def submit_project_startup_documents(actor, project_id, data):
    from .use_cases.project_startup_documents import submit_project_startup_documents as execute

    return execute(actor, project_id, data)


__all__ += ["submit_project_startup_documents"]


def project_metrics(actor, project_id, **query):
    from .use_cases.project_metrics import project_metrics as execute

    return execute(actor, project_id, **query)


def lock_recruitment_projects(project_ids):
    """Hold the owner's project rows until the enclosing recruitment transaction finishes."""
    from .models import Project

    list(
        Project.objects.select_for_update()
        .filter(pk__in=project_ids)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def member_progress(actor, project_id, section, *, offset=0, limit=20):
    from .use_cases.member_progress import member_progress as execute

    return execute(actor, project_id, section, offset=offset, limit=limit)


def update_output_metric_basis(actor, project_id, data):
    from .use_cases.output_metric_basis import update_output_metric_basis as execute

    return execute(actor, project_id, data)


def project_metric_data_issues(actor, project_id, **query):
    from .use_cases.project_metrics import project_metric_data_issues as execute

    return execute(actor, project_id, **query)


def project_person_type_issues(actor, project_id, **query):
    from .use_cases.project_metrics import project_person_type_issues as execute

    return execute(actor, project_id, **query)


def project_signing(actor, project_id):
    from .use_cases.project_signing_management import project_signing as execute

    return execute(actor, project_id)


def update_project_signing(actor, project_id, data, *, prepared=None):
    from .use_cases.project_signing_management import update_project_signing as execute

    return execute(actor, project_id, data, prepared=prepared)


def ensure_project_signing(project):
    from .use_cases.project_signing_management import ensure_project_signing as execute

    return execute(project)


def sync_project_signing_work(project):
    from .use_cases.project_signing_management import sync_project_signing_work as execute

    return execute(project)


def sync_project_quotation_work(project):
    from .use_cases.project_quotation_work import sync_project_quotation_work as execute

    return execute(project)


def quotation_pending_inbox_items(actor, *, authorization=None):
    from .use_cases.project_quotation_work import quotation_pending_inbox_items as execute

    return execute(actor, authorization=authorization)


def quotation_todo_count(actor, *, authorization=None):
    from .use_cases.project_quotation_work import quotation_todo_count as execute

    return execute(actor, authorization=authorization)


def reconcile_quotation_work_items(*, apply=False):
    from .use_cases.project_quotation_work import reconcile_quotation_work_items as execute

    return execute(apply=apply)


def signing_todos(actor, **query):
    from .use_cases.project_signing_management import signing_todos as execute

    return execute(actor, **query)


def signing_todo_count(actor, *, authorization=None):
    from .use_cases.project_signing_management import signing_todo_count as execute

    return execute(actor, authorization=authorization)


def reconcile_project_signing(*, actor=None, apply=False, project_id=None):
    from .use_cases.signing_reconciliation import reconcile_project_signing as execute

    return execute(actor=actor, apply=apply, project_id=project_id)


def reconcile_trial_review_titles(*, apply=False):
    from .use_cases.trial_revision7 import reconcile_trial_review_titles as execute

    return execute(apply=apply)


__all__ += [
    "reconcile_trial_review_titles",
    "project_signing",
    "update_project_signing",
    "ensure_project_signing",
    "sync_project_signing_work",
    "sync_project_quotation_work",
    "quotation_pending_inbox_items",
    "quotation_todo_count",
    "reconcile_quotation_work_items",
    "signing_todos",
    "signing_todo_count",
    "reconcile_project_signing",
]


def customer_contact_capabilities(*args, **kwargs):
    from .use_cases.customer_contacts import customer_contact_capabilities as execute

    return execute(*args, **kwargs)


def customer_contacts(*args, **kwargs):
    from .use_cases.customer_contacts import customer_contacts as execute

    return execute(*args, **kwargs)


def customer_contact_detail(*args, **kwargs):
    from .use_cases.customer_contacts import customer_contact_detail as execute

    return execute(*args, **kwargs)


def create_customer_contact(*args, **kwargs):
    from .use_cases.customer_contacts import create_customer_contact as execute

    return execute(*args, **kwargs)


def update_customer_contact(*args, **kwargs):
    from .use_cases.customer_contacts import update_customer_contact as execute

    return execute(*args, **kwargs)


def customer_contact_projects(*args, **kwargs):
    from .use_cases.customer_contacts import customer_contact_projects as execute

    return execute(*args, **kwargs)


def customer_contact_options(*args, **kwargs):
    from .use_cases.customer_contacts import customer_contact_options as execute

    return execute(*args, **kwargs)


def project_customer_information(*args, **kwargs):
    from .use_cases.customer_contacts import project_customer_information as execute

    return execute(*args, **kwargs)


def update_project_customer_information(*args, **kwargs):
    from .use_cases.customer_contacts import update_project_customer_information as execute

    return execute(*args, **kwargs)


def project_customer_history(*args, **kwargs):
    from .use_cases.customer_contacts import project_customer_history as execute

    return execute(*args, **kwargs)


def customer_projects(*args, **kwargs):
    from .use_cases.customer_contacts import customer_projects as execute

    return execute(*args, **kwargs)


def customer_visit_ledger(*args, **kwargs):
    from .use_cases.customer_contacts import customer_visit_ledger as execute

    return execute(*args, **kwargs)


def customer_visit_contact_options(*args, **kwargs):
    from .use_cases.customer_contacts import customer_visit_contact_options as execute

    return execute(*args, **kwargs)


def customer_visits(*args, **kwargs):
    from .use_cases.customer_contacts import customer_visits as execute

    return execute(*args, **kwargs)


def customer_visit_summary(*args, **kwargs):
    from .use_cases.customer_contacts import customer_visit_summary as execute

    return execute(*args, **kwargs)


def create_customer_visit(*args, **kwargs):
    from .use_cases.customer_contacts import create_customer_visit as execute

    return execute(*args, **kwargs)


def update_customer_visit(*args, **kwargs):
    from .use_cases.customer_contacts import update_customer_visit as execute

    return execute(*args, **kwargs)


def customer_visit_history(*args, **kwargs):
    from .use_cases.customer_contacts import customer_visit_history as execute

    return execute(*args, **kwargs)


__all__ += [
    "customer_contact_capabilities",
    "customer_contacts",
    "customer_contact_detail",
    "create_customer_contact",
    "update_customer_contact",
    "customer_contact_projects",
    "customer_contact_options",
    "project_customer_information",
    "update_project_customer_information",
    "project_customer_history",
    "customer_projects",
    "customer_visit_ledger",
    "customer_visit_contact_options",
    "customer_visits",
    "customer_visit_summary",
    "create_customer_visit",
    "update_customer_visit",
    "customer_visit_history",
]


def process_customer_finance_sync(*args, **kwargs):
    from .use_cases.customer_finance_sync import process_customer_finance_sync as execute

    return execute(*args, **kwargs)


def retry_customer_finance_sync(*args, **kwargs):
    from .use_cases.customer_finance_sync import retry_customer_finance_sync as execute

    return execute(*args, **kwargs)


__all__ += ["process_customer_finance_sync", "retry_customer_finance_sync"]


def apply_contract_source_row(*args, **kwargs):
    from .use_cases.contracts import apply_contract_source_row as execute

    return execute(*args, **kwargs)


def list_contracts(*args, **kwargs):
    from .use_cases.contracts import list_contracts as execute

    return execute(*args, **kwargs)


def get_contract(*args, **kwargs):
    from .use_cases.contracts import get_contract as execute

    return execute(*args, **kwargs)


def contract_filter_options(*args, **kwargs):
    from .use_cases.contracts import contract_filter_options as execute

    return execute(*args, **kwargs)


def contract_summary(*args, **kwargs):
    from .use_cases.contracts import contract_summary as execute

    return execute(*args, **kwargs)


__all__ += [
    "apply_contract_source_row",
    "list_contracts",
    "get_contract",
    "contract_filter_options",
    "contract_summary",
]


def preview_position_cost_impact(*, position_id, company_id, intervals):
    from .use_cases.operations.position_cost_impact import preview_position_cost_impact as execute

    return execute(position_id=position_id, company_id=company_id, intervals=intervals)


def invalidate_position_cost_changes(*, change_ids):
    from .use_cases.operations.position_cost_impact import (
        invalidate_position_cost_changes as execute,
    )

    return execute(change_ids=change_ids)


def position_cost_recalculation_status(*, change_ids):
    from .use_cases.operations.position_cost_impact import (
        position_cost_recalculation_status as execute,
    )

    return execute(change_ids=change_ids)


def recover_position_cost_recalculations(*, limit=100):
    from .use_cases.operations.position_cost_impact import (
        recover_position_cost_recalculations as execute,
    )

    return execute(limit=limit)


def retry_position_cost_recalculation(*, change_id, generation):
    from .use_cases.operations.position_cost_impact import (
        retry_position_cost_recalculation as execute,
    )

    return execute(change_id=change_id, generation=generation)


def invalidate_position_cost_mapping(*, mapping_digest, mappings, generation):
    from .use_cases.operations.position_cost_impact import (
        invalidate_position_cost_mapping as execute,
    )

    return execute(mapping_digest=mapping_digest, mappings=mappings, generation=generation)


def invalidate_legacy_position_cost_snapshots(*, cutover_id, limit=100):
    from .use_cases.operations.position_cost_impact import (
        invalidate_legacy_position_cost_snapshots as execute,
    )

    return execute(cutover_id=cutover_id, limit=limit)


__all__ += [
    "preview_position_cost_impact",
    "invalidate_position_cost_changes",
    "position_cost_recalculation_status",
    "retry_position_cost_recalculation",
    "recover_position_cost_recalculations",
    "invalidate_grade_costs",
    "invalidate_person_cost_labels",
    "invalidate_position_cost_mapping",
    "invalidate_legacy_position_cost_snapshots",
    "retry_position_cost_identity_job",
    "list_monthly_label_recalculations",
    "retry_monthly_label_recalculation",
]


def retry_position_cost_identity_job(*, kind, identity):
    from .use_cases.operations.position_cost_impact import (
        retry_position_cost_identity_job as execute,
    )

    return execute(kind=kind, identity=identity)


def list_monthly_label_recalculations(*, status=None, page=1, limit=20):
    from .use_cases.operations.position_cost_impact import (
        list_monthly_label_recalculations as execute,
    )

    return execute(status=status, page=page, limit=limit)


def retry_monthly_label_recalculation(*, change_id):
    from .use_cases.operations.position_cost_impact import (
        retry_monthly_label_recalculation as execute,
    )

    return execute(change_id=change_id)


def apply_contract_sync_row(*args, **kwargs):
    from .use_cases.contracts import apply_contract_sync_row as execute

    return execute(*args, **kwargs)


__all__ += ["apply_contract_sync_row"]


def mark_contract_sync_missing(*args, **kwargs):
    from .use_cases.contracts import mark_contract_sync_missing as execute

    return execute(*args, **kwargs)


__all__ += ["mark_contract_sync_missing"]


def operating_dashboard_read(actor, **query):
    from .use_cases.operations.dashboard import dashboard_read

    return dashboard_read(actor, **query)


def operating_weekly_groups(actor, **query):
    from .use_cases.operations.weekly_groups import weekly_groups

    return weekly_groups(actor, **query)


__all__ += ["operating_dashboard_read", "operating_weekly_groups"]


def person_type_permissions(actor):
    from .use_cases.output_person_type_settings import person_type_permissions as execute

    return execute(actor)


def require_person_type_access(actor, *, manage=False):
    from .use_cases.output_person_type_settings import require_person_type_access as execute

    return execute(actor, manage=manage)


def list_output_person_types(actor, **query):
    from .use_cases.output_person_type_settings import list_output_person_types as execute

    return execute(actor, **query)


def create_output_person_type(actor, **data):
    from .use_cases.output_person_type_settings import create_output_person_type as execute

    return execute(actor, **data)


def update_output_person_type(actor, type_id, **data):
    from .use_cases.output_person_type_settings import update_output_person_type as execute

    return execute(actor, type_id, **data)


__all__ += [
    "person_type_permissions",
    "require_person_type_access",
    "list_output_person_types",
    "create_output_person_type",
    "update_output_person_type",
]


def close_external_trial_failures(*, actor, apply=False):
    from .use_cases.retire_trial_confirmations import close_external_trial_failures as execute

    return execute(actor=actor, apply=apply)


def correct_output_work_types(actor, project_id, **options):
    from .use_cases.output_work_type_corrections import correct_output_work_types as execute

    return execute(actor, project_id, **options)


def output_person_type_reclassification_projects(actor, **query):
    from .use_cases.output_person_type_reclassification import (
        output_person_type_reclassification_projects as execute,
    )

    return execute(actor, **query)


def preview_output_person_type_reclassification(actor, **data):
    from .use_cases.output_person_type_reclassification import (
        preview_output_person_type_reclassification as execute,
    )

    return execute(actor, **data)


def confirm_output_person_type_reclassification(actor, preview_id, **data):
    from .use_cases.output_person_type_reclassification import (
        confirm_output_person_type_reclassification as execute,
    )

    return execute(actor, preview_id, **data)


__all__ += [
    "correct_output_work_types",
    "close_external_trial_failures",
    "output_person_type_reclassification_projects",
    "preview_output_person_type_reclassification",
    "confirm_output_person_type_reclassification",
]


def output_runtime_health(actor):
    from .use_cases.output_health import output_runtime_health as execute

    return execute(actor)


__all__ += ["output_runtime_health"]


# Reminder reads always reload current domain authorization.
def reconcile_reminders(*, limit=200):
    from .use_cases.reminders import reconcile_reminders as execute

    return execute(limit=limit)


def reminder_list(actor, *, status="open", offset=0, limit=20):
    from .use_cases.reminders import reminder_list as execute

    return execute(actor, status=status, offset=offset, limit=limit)


def reminder_unread_count(actor):
    from .use_cases.reminders import reminder_unread_count as execute

    return execute(actor)


def reminder_read(actor, incident_id):
    from .use_cases.reminders import reminder_read as execute

    return execute(actor, incident_id)


def reminder_read_all(actor):
    from .use_cases.reminders import reminder_read_all as execute

    return execute(actor)


__all__ += [
    "reconcile_reminders",
    "reminder_list",
    "reminder_unread_count",
    "reminder_read",
    "reminder_read_all",
]


def notification_center_list(actor, **query):
    from .use_cases.notification_center import notification_center_list as execute

    return execute(actor, **query)


def notification_center_unread_count(actor):
    from .use_cases.notification_center import notification_center_unread_count as execute

    return execute(actor)


def notification_center_read(actor, notification_id):
    from .use_cases.notification_center import notification_center_read as execute

    return execute(actor, notification_id)


def notification_center_read_all(actor, *, category="all"):
    from .use_cases.notification_center import notification_center_read_all as execute

    return execute(actor, category=category)


__all__ += [
    "notification_center_list",
    "notification_center_unread_count",
    "notification_center_read",
    "notification_center_read_all",
]


def apply_project_incentive_source(source_id, generation, instance_code, values):
    from .use_cases.project_incentives import apply_project_incentive_source as execute

    return execute(source_id, generation, instance_code, values)


def project_incentive_plans(actor, project_id, offset=0, limit=20):
    from .use_cases.project_incentives import project_incentive_plans as execute

    return execute(actor, project_id, offset=offset, limit=limit)


def project_incentive_plan_detail(actor, plan_id):
    from .use_cases.project_incentives import project_incentive_plan_detail as execute

    return execute(actor, plan_id)


def unmatched_project_incentive_plans(actor, offset=0, limit=20):
    from .use_cases.project_incentives import unmatched_project_incentive_plans as execute

    return execute(actor, offset=offset, limit=limit)


def project_incentive_association_options(actor, plan_id, search="", offset=0, limit=20):
    from .use_cases.project_incentives import project_incentive_association_options as execute

    return execute(actor, plan_id, search=search, offset=offset, limit=limit)


def associate_project_incentive_plan(actor, plan_id, values):
    from .use_cases.project_incentives import associate_project_incentive_plan as execute

    return execute(actor, plan_id, values)


def authorize_project_incentive_attachment(actor, plan_id, sensitive=False):
    from .use_cases.project_incentives import authorize_project_incentive_attachment as execute

    return execute(actor, plan_id, sensitive=sensitive)


def project_incentive_visible_plan_labels(actor, pairs):
    from .use_cases.project_incentives import project_incentive_visible_plan_labels as execute

    return execute(actor, pairs)


__all__ += [
    "apply_project_incentive_source",
    "project_incentive_plans",
    "project_incentive_plan_detail",
    "unmatched_project_incentive_plans",
    "project_incentive_association_options",
    "associate_project_incentive_plan",
    "authorize_project_incentive_attachment",
    "project_incentive_visible_plan_labels",
]


# PM-month domain public read and configuration services.


def attendance_month_capabilities(*args, **kwargs):
    from .attendance_month_queries import month_capabilities

    return month_capabilities(*args, **kwargs)


def attendance_month_owners(*args, **kwargs):
    from .attendance_month_queries import month_owners

    return month_owners(*args, **kwargs)


def attendance_month_targets(*args, **kwargs):
    from .attendance_month_queries import month_targets

    return month_targets(*args, **kwargs)


def attendance_month_roster(*args, **kwargs):
    from .attendance_month_queries import month_roster

    return month_roster(*args, **kwargs)


def attendance_month_summary(*args, **kwargs):
    from .attendance_month_queries import month_summary

    return month_summary(*args, **kwargs)


def attendance_month_duplicates(*args, **kwargs):
    from .attendance_month_queries import month_duplicates

    return month_duplicates(*args, **kwargs)


def attendance_months(*args, **kwargs):
    from .attendance_month_queries import month_list

    return month_list(*args, **kwargs)


def attendance_month_detail(*args, **kwargs):
    from .attendance_month_queries import month_detail

    return month_detail(*args, **kwargs)


def attendance_month_effective(*args, **kwargs):
    from .attendance_month_queries import month_effective

    return month_effective(*args, **kwargs)


def attendance_scope_options(*args, **kwargs):
    from .use_cases.attendance_scope import scope_options

    return scope_options(*args, **kwargs)


def attendance_scopes(*args, **kwargs):
    from .use_cases.attendance_scope import attendance_scopes

    return attendance_scopes(*args, **kwargs)


def save_attendance_scope(*args, **kwargs):
    from .use_cases.attendance_scope import save_attendance_scope

    return save_attendance_scope(*args, **kwargs)


def reconcile_attendance_duplicate(*args, **kwargs):
    from .use_cases.attendance_scope import reconcile_duplicate

    return reconcile_duplicate(*args, **kwargs)


def ensure_attendance_month(*args, **kwargs):
    from .use_cases.attendance_month_changes import ensure_attendance_month as execute

    return execute(*args, **kwargs)


def create_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import create_attendance_month_change as execute

    return execute(*args, **kwargs)


def attendance_month_change_detail(*args, **kwargs):
    from .use_cases.attendance_month_changes import attendance_month_change_detail as execute

    return execute(*args, **kwargs)


def attendance_month_changes(*args, **kwargs):
    from .use_cases.attendance_month_changes import attendance_month_changes as execute

    return execute(*args, **kwargs)


def preview_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import preview_attendance_month_change as execute

    return execute(*args, **kwargs)


def confirm_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import confirm_attendance_month_change as execute

    return execute(*args, **kwargs)


def fill_attendance_month(*args, **kwargs):
    from .use_cases.attendance_month_changes import fill_attendance_month as execute

    return execute(*args, **kwargs)


def edit_attendance_month_effective(*args, **kwargs):
    from .use_cases.attendance_month_changes import edit_attendance_month_effective as execute

    return execute(*args, **kwargs)


def review_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import review_attendance_month_change as execute

    return execute(*args, **kwargs)


def retry_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import retry_attendance_month_change as execute

    return execute(*args, **kwargs)


def read_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import read_attendance_month_change as execute

    return execute(*args, **kwargs)


def recover_attendance_month_changes(*args, **kwargs):
    from .use_cases.attendance_month_jobs import recover_attendance_month_changes as execute

    return execute(*args, **kwargs)


def attendance_month_task_scope(*args, **kwargs):
    from .use_cases.attendance_month_approval import attendance_month_task_scope as execute

    return execute(*args, **kwargs)


def attendance_month_review_request_detail(*args, **kwargs):
    from .use_cases.attendance_month_approval import (
        attendance_month_review_request_detail as execute,
    )

    return execute(*args, **kwargs)


def cancel_attendance_month_change(*args, **kwargs):
    from .use_cases.attendance_month_changes import cancel_attendance_month_change as execute

    return execute(*args, **kwargs)


def authorize_contract_attachment(*args, **kwargs):
    from .use_cases.contracts import authorize_contract_attachment as execute

    return execute(*args, **kwargs)


def _cli_extension_adapter(command_id, attr):
    from . import (
        cli_customers,
        cli_execution,
        cli_finance_extra,
        cli_operating,
        cli_output_attendance,
        cli_project_extra,
    )

    for adapter in (
        cli_project_extra,
        cli_execution,
        cli_output_attendance,
        cli_operating,
        cli_finance_extra,
        cli_customers,
    ):
        ids = getattr(adapter, attr, ())
        if command_id in ids:
            return adapter
    return None


def cli_write(actor, command_id, params, **options):
    adapter = _cli_extension_adapter(command_id, "WRITE_IDS")
    if adapter is not None:
        return adapter.cli_write(actor, command_id, params, **options)
    from .cli_writes import write

    return write(actor, command_id, params, **options)


def cli_write_result(actor, command_id, reference):
    adapter = _cli_extension_adapter(command_id, "WRITE_IDS")
    if adapter is not None:
        return adapter.cli_write_result(actor, command_id, reference)
    kind = "application" if command_id == "requirement.claim" else command_id.split(".")[0]
    readers = {
        "requirement": requirement_detail,
        "application": application_detail,
        "quotation": quotation_detail,
        "acceptance": acceptance_detail,
        "project": project_detail,
    }
    from .cli import with_effective_actions

    return with_effective_actions(kind, readers[kind](actor, reference["id"]))


def cli_download_command(actor, command_id, params):
    adapter = _cli_extension_adapter(command_id, "DOWNLOAD_IDS")
    if adapter is not None:
        return adapter.cli_download_command(actor, command_id, params)
    from erp_server.cli import CliError

    raise CliError("UNKNOWN_COMMAND", 404)


def cli_upload_command(
    actor,
    command_id,
    params,
    *,
    idempotency_key,
    operation_revision,
    upload,
    grant_id,
    request_id,
):
    adapter = _cli_extension_adapter(command_id, "UPLOAD_IDS")
    if adapter is not None:
        return adapter.cli_upload_command(
            actor,
            command_id,
            params,
            idempotency_key=idempotency_key,
            operation_revision=operation_revision,
            upload=upload,
            grant_id=grant_id,
            request_id=request_id,
        )
    from erp_server.cli import CliError

    raise CliError("UNKNOWN_COMMAND", 404)


def cli_upload_command_result(actor, command_id, idempotency_key):
    adapter = _cli_extension_adapter(command_id, "UPLOAD_IDS")
    if adapter is not None:
        return adapter.cli_upload_command_result(actor, command_id, idempotency_key)
    from erp_server.cli import CliError

    raise CliError("UNKNOWN_COMMAND", 404)


def cli_sensitive_preview(actor, command_id, params, *, lock=False):
    adapter = _cli_extension_adapter(command_id, "SENSITIVE_IDS")
    if adapter is not None:
        return adapter.sensitive_preview(actor, command_id, params, lock=lock)
    from .cli_sensitive import preview

    return preview(actor, command_id, params, lock=lock)


def cli_sensitive_authorize_plan(actor, command_id, params, bindings, impact):
    adapter = _cli_extension_adapter(command_id, "SENSITIVE_IDS")
    if adapter is not None:
        return adapter.sensitive_authorize_plan(actor, command_id, params, bindings, impact)
    from .cli_sensitive import authorize_plan

    return authorize_plan(actor, command_id, params, bindings, impact)


def cli_sensitive_prepare(actor, command_id, params):
    adapter = _cli_extension_adapter(command_id, "SENSITIVE_IDS")
    if adapter is not None:
        prepare_fn = getattr(adapter, "sensitive_prepare", None)
        return prepare_fn(actor, command_id, params) if prepare_fn is not None else None
    from .cli_sensitive import prepare

    return prepare(actor, command_id, params)


def cli_sensitive_execute(actor, command_id, params, *, key, prepared):
    adapter = _cli_extension_adapter(command_id, "SENSITIVE_IDS")
    if adapter is not None:
        return adapter.sensitive_execute(actor, command_id, params, key=key, prepared=prepared)
    from .cli_sensitive import execute

    return execute(actor, command_id, params, key=key, prepared=prepared)


def cli_sensitive_result(actor, command_id, reference):
    # 旧回执引用验收组，而不是同号的单张验收。这里只读，不注册旧写入口。
    if command_id == "acceptance.group.approve":
        return acceptance_group_detail(actor, reference["id"])
    adapter = _cli_extension_adapter(command_id, "SENSITIVE_IDS")
    if adapter is not None:
        return adapter.sensitive_result(actor, command_id, reference)
    from .cli_sensitive import result

    return result(actor, command_id, reference)


from .use_cases.cli_approval_preview import preview as cli_approval_preview  # noqa: E402

__all__ += [
    "cli_approval_preview",
    "cli_download_command",
    "cli_upload_command",
    "cli_upload_command_result",
]


def settlement_create_invoice_prepared(actor, data, *, prepared):
    return settlement_create_invoice(actor, data)


def create_group_invoice_prepared(actor, data, *, prepared):
    return create_group_invoice(actor, data)


def create_billing_application_invoice_prepared(actor, data, *, prepared):
    from django.db import IntegrityError
    from ninja.errors import HttpError

    from .use_cases.billing_application_invoices import _create

    try:
        return _create(actor, data, prepared=prepared)
    except IntegrityError:
        raise HttpError(409, "发票号码或申请状态发生冲突，请刷新核对") from None


__all__ += [
    "settlement_create_invoice_prepared",
    "create_group_invoice_prepared",
    "create_billing_application_invoice_prepared",
]

from .cli_finance import execute_prepared as cli_finance_execute_prepared  # noqa: E402, F401
from .cli_finance import prepare as cli_finance_prepare  # noqa: E402, F401

__all__ += ["cli_finance_prepare", "cli_finance_execute_prepared"]


def runtime_job_summary(actor):
    from .use_cases.runtime_job_summary import runtime_job_summary as execute

    return execute(actor)


def permission_diagnosis_options(evaluator, *, object_type, search="", offset=0, limit=20):
    from .use_cases.permission_diagnosis import permission_diagnosis_options as execute

    return execute(evaluator, object_type=object_type, search=search, offset=offset, limit=limit)


def permission_diagnosis_facts(evaluator, subject, *, object_type, object_id, operation):
    from .use_cases.permission_diagnosis import permission_diagnosis_facts as execute

    return execute(
        evaluator, subject, object_type=object_type, object_id=object_id, operation=operation
    )


__all__ += [
    "project_settlement_invoices",
    "project_settlement_invoice_detail",
    "project_settlement_receipts",
    "project_settlement_receipt_detail",
    "project_settlement_receivables",
]


__all__ += [
    "project_billing_requests",
    "project_billing_request_detail",
    "project_finance_groups",
    "project_finance_group_detail",
]


from .use_cases.customer_companies import (  # noqa: E402
    company_for_customer,
    company_snapshot,
    customer_companies,
    customer_company_detail,
    customer_company_options,
    delete_customer_company,
    save_customer_company,
)

__all__ += [
    "company_for_customer",
    "company_snapshot",
    "customer_companies",
    "customer_company_detail",
    "customer_company_options",
    "delete_customer_company",
    "save_customer_company",
]


def project_company_information(*args, **kwargs):
    from .use_cases.customer_contacts import project_company_information as execute

    return execute(*args, **kwargs)


def change_project_company(*args, **kwargs):
    from .use_cases.customer_contacts import change_project_company as execute

    return execute(*args, **kwargs)


__all__ += ["project_company_information", "change_project_company"]


def process_company_finance_sync(*args, **kwargs):
    from .use_cases.company_finance_sync import process_company_finance_sync as execute

    return execute(*args, **kwargs)


def retry_company_finance_sync(*args, **kwargs):
    from .use_cases.company_finance_sync import retry_company_finance_sync as execute

    return execute(*args, **kwargs)


__all__ += ["process_company_finance_sync", "retry_company_finance_sync"]


def customer_company_preflight(actor, *, sources=None):
    from .use_cases.company_history import customer_company_preflight as execute

    return execute(actor, sources=sources)


def reconcile_customer_companies(actor, manifest, *, apply=False):
    from .use_cases.company_history import reconcile_customer_companies as execute

    return execute(actor, manifest, apply=apply)


__all__ += ["customer_company_preflight", "reconcile_customer_companies"]


def attendance_test_clock_status(actor):
    from .attendance_clock import attendance_test_clock_status as query

    return query(actor)


def set_attendance_test_clock(actor, data):
    from .attendance_clock import set_attendance_test_clock as execute

    return execute(actor, data)


def reset_attendance_test_clock(actor, data):
    from .attendance_clock import reset_attendance_test_clock as execute

    return execute(actor, data)


__all__ += [
    "attendance_test_clock_status",
    "set_attendance_test_clock",
    "reset_attendance_test_clock",
]


def billing_application_candidates(*args, **kwargs):
    from .use_cases.billing_applications import billing_application_candidates as execute

    return execute(*args, **kwargs)


def billing_applications(*args, **kwargs):
    from .use_cases.billing_applications import billing_applications as execute

    return execute(*args, **kwargs)


def billing_application_create(*args, **kwargs):
    from .use_cases.billing_applications import billing_application_create as execute

    return execute(*args, **kwargs)


def billing_application_detail(*args, **kwargs):
    from .use_cases.billing_applications import billing_application_detail as execute

    return execute(*args, **kwargs)


def billing_application_action(*args, **kwargs):
    from .use_cases.billing_applications import billing_application_action as execute

    return execute(*args, **kwargs)


__all__ += [
    "billing_application_candidates",
    "billing_applications",
    "billing_application_create",
    "billing_application_detail",
    "billing_application_action",
]


def reconcile_billing_applications(actor, *, apply=False):
    from .use_cases.billing_application_migration import reconcile_billing_applications as execute

    return execute(actor, apply=apply)


__all__ += ["reconcile_billing_applications"]


def invoice_matters(*args, **kwargs):
    from .use_cases.invoice_matters import invoice_matters as query

    return query(*args, **kwargs)


def project_billing_application_detail(*args, **kwargs):
    from .use_cases.billing_applications import project_billing_application_detail as query

    return query(*args, **kwargs)


__all__ += ["invoice_matters", "project_billing_application_detail"]


def billing_application_confirm_company(*args, **kwargs):
    from .use_cases.billing_application_company import (
        billing_application_confirm_company as execute,
    )

    return execute(*args, **kwargs)


def billing_application_companies(*args, **kwargs):
    from .use_cases.billing_application_company import billing_application_companies as query

    return query(*args, **kwargs)


__all__ += ["billing_application_confirm_company", "billing_application_companies"]

# Bank commands are public annotation service boundaries.


def bank_import_preview(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_import_preview as execute

    return execute(*args, **kwargs)


def bank_imports(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_imports as query

    return query(*args, **kwargs)


def bank_import_detail(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_import_detail as query

    return query(*args, **kwargs)


def bank_import_confirm(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_import_confirm as execute

    return execute(*args, **kwargs)


def bank_import_cancel(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_import_cancel as execute

    return execute(*args, **kwargs)


def bank_import_source(*args, **kwargs):
    from .use_cases.bank_imports.service import bank_import_source as query

    return query(*args, **kwargs)


__all__ += [
    "bank_import_preview",
    "bank_imports",
    "bank_import_detail",
    "bank_import_confirm",
    "bank_import_cancel",
    "bank_import_source",
]

__all__ += [
    "require_bank_action",
    "banks",
    "bank_create",
    "bank_update",
    "bank_accounts",
    "bank_account",
    "bank_account_create",
    "bank_account_update",
    "bank_account_opening",
    "bank_opening_history",
    "bank_account_for_cash",
    "assign_cash_bank_account",
    "bank_balances",
    "bank_reconcile",
    "bank_reconciliations",
    "bank_transfer_candidates",
    "bank_transfer_create",
    "bank_transfer_intent_create",
    "bank_transfer_intent_cancel",
    "bank_transfer_cancel",
    "post_bank_import_entry",
    "cancel_bank_import_entry",
]

__all__ += ["bank_account_options"]


def attendance_month_effective_targets(*args, **kwargs):
    from .attendance_month_queries import month_effective_targets

    return month_effective_targets(*args, **kwargs)


def finance_approval_net_cash_totals(record_ids):
    from .use_cases.operations.cash_business_links import (
        finance_approval_net_cash_totals as execute,
    )

    return execute(record_ids)


def lock_finance_settlement():
    """Serialize source refresh and cash/offset commands in the shared lock order."""
    from modules.organization.services import lock_structure_mutation

    from .use_cases.operations.cash_balance import lock_cash_book

    lock_structure_mutation()
    lock_cash_book()


def finance_approval_loan_offset_totals(record_ids):
    from .use_cases.operations.cash_business_links import (
        finance_approval_loan_offset_totals as execute,
    )

    return execute(record_ids)


def expense_loan_offset_totals(record_ids):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_totals as execute

    return execute(record_ids)


def loan_allocation_offset_totals(record_ids):
    from .use_cases.operations.expense_loan_offsets import loan_allocation_offset_totals as execute

    return execute(record_ids)


def expense_loan_offset_detail(actor, expense_id):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_detail as execute

    return execute(actor, expense_id)


def expense_loan_offset_candidates(actor, expense_id, offset=0, limit=50):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_candidates as execute

    return execute(actor, expense_id, offset=offset, limit=limit)


def expense_loan_offset_create(actor, expense_id, data):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_create as execute

    return execute(actor, expense_id, data)


def expense_loan_offset_reverse(actor, expense_id, offset_id, data):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_reverse as execute

    return execute(actor, expense_id, offset_id, data)


def expense_loan_offset_conflict(actor, record_id):
    from .use_cases.operations.expense_loan_offsets import expense_loan_offset_conflict as execute

    return execute(actor, record_id)


from .use_cases.external_output_identity import (  # noqa: E402
    create_external_subject as create_external_subject,
)
from .use_cases.intern_rests import (  # noqa: E402
    available_intern_rests as available_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    cancel_intern_rest_claims as cancel_intern_rest_claims,
)
from .use_cases.intern_rests import (  # noqa: E402
    cancel_intern_rests as cancel_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    claim_intern_rests as claim_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    convert_intern_rests_to_direct as convert_intern_rests_to_direct,
)
from .use_cases.intern_rests import (  # noqa: E402
    edit_intern_rests as edit_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    expire_planned_intern_rest as expire_planned_intern_rest,
)
from .use_cases.intern_rests import (  # noqa: E402
    personnel_rest_intervals as personnel_rest_intervals,
)
from .use_cases.intern_rests import (  # noqa: E402
    plan_intern_rests as plan_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    recall_intern_rests as recall_intern_rests,
)
from .use_cases.intern_rests import (  # noqa: E402
    resume_intern_rest as resume_intern_rest,
)
from .use_cases.intern_rests import (  # noqa: E402
    start_intern_rest as start_intern_rest,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    link_part_time_settlement_person as link_part_time_settlement_person,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    part_time_settlement_candidates as part_time_settlement_candidates,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    part_time_settlement_records as part_time_settlement_records,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    part_time_settlement_rows as part_time_settlement_rows,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    reveal_part_time_confirmation as reveal_part_time_confirmation,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    reveal_part_time_identity as reveal_part_time_identity,
)
from .use_cases.part_time_settlement_access import (  # noqa: E402
    reveal_part_time_remark as reveal_part_time_remark,
)
from .use_cases.part_time_settlement_cost import (  # noqa: E402
    ensure_part_time_approval_cost as ensure_part_time_approval_cost,
)
from .use_cases.part_time_settlement_cost import (  # noqa: E402
    part_time_cost_projection as part_time_cost_projection,
)
from .use_cases.part_time_settlement_cost import (  # noqa: E402
    queue_part_time_approval_cost as queue_part_time_approval_cost,
)
from .use_cases.part_time_settlement_cost import (  # noqa: E402
    recover_part_time_approval_costs as recover_part_time_approval_costs,
)
from .use_cases.part_time_settlement_cost import (  # noqa: E402
    reset_part_time_cost_failures as reset_part_time_cost_failures,
)
from .use_cases.part_time_settlement_import import (  # noqa: E402
    import_part_time_attachment as import_part_time_attachment,
)


def request_part_time_attachment_import(record_id, attachment_id, *, generation):
    """Queue the annotation-owned import of an archived part-time attachment."""
    from .tasks import import_part_time_attachment_task

    import_part_time_attachment_task.delay(record_id, attachment_id, generation=generation)


from .use_cases.feishu_project_master_sync import (  # noqa: E402
    recover_project_feishu_master_syncs as recover_project_feishu_master_syncs,
)
from .use_cases.feishu_project_master_sync import (  # noqa: E402
    schedule_project_feishu_master_sync as schedule_project_feishu_master_sync,
)
from .use_cases.feishu_project_master_sync import (  # noqa: E402
    sync_project_to_feishu_master as sync_project_to_feishu_master,
)
from .use_cases.part_time_settlement_import import (  # noqa: E402
    match_part_time_settlement_people as match_part_time_settlement_people,
)
from .use_cases.part_time_settlement_import import (  # noqa: E402
    reset_part_time_import_failures as reset_part_time_import_failures,
)
from .use_cases.part_time_settlement_queries import (  # noqa: E402
    part_time_settlement_detail as part_time_settlement_detail,
)
from .use_cases.part_time_settlement_queries import (  # noqa: E402
    part_time_settlement_lines as part_time_settlement_lines,
)
from .use_cases.part_time_settlement_queries import (  # noqa: E402
    part_time_settlements as part_time_settlements,
)
from .use_cases.person_attendance import (  # noqa: E402
    person_attendance as person_attendance,
)
from .use_cases.personnel_backfills import (  # noqa: E402
    decide_personnel_backfills as decide_personnel_backfills,
)
from .use_cases.personnel_backfills import (  # noqa: E402
    request_personnel_backfills as request_personnel_backfills,
)
from .use_cases.personnel_digest import (  # noqa: E402
    deliver_personnel_digest as deliver_personnel_digest,
)
from .use_cases.personnel_direct_manager_reconcile import (  # noqa: E402
    reconcile_scheduling_direct_managers as reconcile_scheduling_direct_managers,
)
from .use_cases.personnel_jobs import (  # noqa: E402
    discover_personnel_jobs as discover_personnel_jobs,
)
from .use_cases.personnel_jobs import (  # noqa: E402
    recover_personnel_schedules as recover_personnel_schedules,
)
from .use_cases.personnel_jobs import (  # noqa: E402
    run_personnel_job as run_personnel_job,
)
from .use_cases.personnel_loans import (  # noqa: E402
    cancel_personnel_loans as cancel_personnel_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    decide_personnel_loans as decide_personnel_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    expire_personnel_loan as expire_personnel_loan,
)
from .use_cases.personnel_loans import (  # noqa: E402
    personnel_project_loans as personnel_project_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    request_intern_rest_loans as request_intern_rest_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    request_personnel_loans as request_personnel_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    return_personnel_loans as return_personnel_loans,
)
from .use_cases.personnel_loans import (  # noqa: E402
    start_personnel_loan as start_personnel_loan,
)
from .use_cases.personnel_notices import (  # noqa: E402
    deliver_personnel_notice as deliver_personnel_notice,  # noqa: E402
)
from .use_cases.personnel_notices import (  # noqa: E402
    retry_personnel_schedule_notice as retry_personnel_schedule_notice,  # noqa: E402
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    cleanup_historical_source_inactive_cases as cleanup_historical_source_inactive_cases,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    personnel_output_case as personnel_output_case,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    personnel_output_reviews as personnel_output_reviews,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    process_personnel_observations as process_personnel_observations,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    project_manager_on as project_manager_on,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    reconcile_person_attendance_anomalies as reconcile_person_attendance_anomalies,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    reconcile_personnel_output_fact as reconcile_personnel_output_fact,
)
from .use_cases.personnel_reconciliation import (  # noqa: E402
    refresh_output_cases as refresh_output_cases,
)
from .use_cases.personnel_releases import (  # noqa: E402
    available_personnel_releases as available_personnel_releases,
)
from .use_cases.personnel_releases import (  # noqa: E402
    change_personnel_releases as change_personnel_releases,
)
from .use_cases.personnel_releases import (  # noqa: E402
    publish_personnel_releases as publish_personnel_releases,
)
from .use_cases.personnel_releases import (  # noqa: E402
    withdraw_personnel_releases as withdraw_personnel_releases,
)
from .use_cases.personnel_roster import (  # noqa: E402
    confirm_personnel_roster as confirm_personnel_roster,
)
from .use_cases.personnel_scheduling_access import (  # noqa: E402
    personnel_schedule_project as personnel_schedule_project,
)
from .use_cases.personnel_scheduling_state import (  # noqa: E402
    is_person_managed_by_project_scheduling as is_person_managed_by_project_scheduling,
)
from .use_cases.personnel_todos import (  # noqa: E402
    personnel_schedule_todo_counts as personnel_schedule_todo_counts,
)
from .use_cases.personnel_todos import (  # noqa: E402
    personnel_schedule_todos as personnel_schedule_todos,  # noqa: E402
)
from .use_cases.personnel_todos import (  # noqa: E402
    scheduling_pending_inbox_items as scheduling_pending_inbox_items,
)
from .use_cases.personnel_transfers import (  # noqa: E402
    activate_personnel_transfer as activate_personnel_transfer,
)
from .use_cases.personnel_transfers import (  # noqa: E402
    cancel_personnel_transfers as cancel_personnel_transfers,
)
from .use_cases.personnel_transfers import (  # noqa: E402
    change_personnel_transfers as change_personnel_transfers,
)
from .use_cases.personnel_transfers import (  # noqa: E402
    decide_personnel_transfers as decide_personnel_transfers,
)
from .use_cases.personnel_transfers import (  # noqa: E402
    request_personnel_transfers as request_personnel_transfers,
)
from .use_cases.scheduling_commands import scheduling_command as scheduling_command  # noqa: E402
from .use_cases.scheduling_workspace import (  # noqa: E402
    scheduling_rows as scheduling_rows,
)
from .use_cases.scheduling_workspace import (  # noqa: E402
    scheduling_workspace as scheduling_workspace,
)

__all__ += [
    "sync_project_to_feishu_master",
    "schedule_project_feishu_master_sync",
    "recover_project_feishu_master_syncs",
    "is_person_managed_by_project_scheduling",
    "reconcile_scheduling_direct_managers",
    "edit_intern_rests",
    "recall_intern_rests",
    "convert_intern_rests_to_direct",
    "expire_planned_intern_rest",
    "request_intern_rest_loans",
]

project_for_actor = project_for_actor


def visible_project_ids(actor, *, include_members=False):
    return set(
        visible_projects(actor, include_members=include_members).values_list("pk", flat=True)
    )


def upload_requirement_attachment(actor, upload, *, application_id=None, initiation=False):
    from datetime import timedelta

    from modules.integration.services import stage_requirement_file

    ref = f"APP:{application_id}" if application_id else "NEW" if initiation else "WEB"
    row = stage_requirement_file(actor, upload, ref)
    return {
        "file_id": row.pk,
        "name": row.original_name,
        "expires_at": row.created_at + timedelta(hours=24),
        "status": row.status,
    }
