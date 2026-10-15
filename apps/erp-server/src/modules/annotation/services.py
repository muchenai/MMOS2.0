"""标注项目全流程的用例、事务、权限校验和跨模块公开服务。"""

from .use_cases.acceptance_billing import billing_requests, complete_zero_request
from .use_cases.acceptance_eligibility import acceptance_project_options
from .use_cases.acceptance_v2 import (
    acceptance_retry_billing_v2,
    acceptance_review_v2,
    acceptance_task_scope,
    acceptance_withdraw_v2,
)
from .use_cases.acceptances import (
    acceptance_confirm,
    acceptance_create,
    acceptance_detail,
    acceptance_list,
    acceptance_review,
    acceptance_submit,
    acceptance_update,
    acceptance_void,
)
from .use_cases.access import capabilities
from .use_cases.application_candidates import application_candidates
from .use_cases.applications import (
    application_detail,
    application_people_options,
    applications,
    claim_requirement,
    direct_initiate_application,
    force_withdraw_application,
    review_application,
    save_application,
    submit_application,
    withdraw_application,
)
from .use_cases.catalog import (
    available_requirements,
    customers,
    options,
    requirement_detail,
    requirements,
    save_customer,
    save_requirement,
    submit_requirement,
)
from .use_cases.creation import create_project
from .use_cases.delivery import project_delivery_action, project_settlement_summary
from .use_cases.execution_recruitment import (
    create_execution_recruitment_request,
    execution_recruitment_demands,
    retry_execution_recruitment_request,
)
from .use_cases.file_access import project_file_access
from .use_cases.overview import project_overview, project_overview_summary
from .use_cases.preflight import permission_conversion_blockers, project_v1_preflight
from .use_cases.projects import (
    project_detail,
    project_filter_options,
    project_history,
    projects,
    reassign_project,
    update_project,
    void_project,
)
from .use_cases.quotation_queries import (
    quotation_context,
    quotation_detail,
    quotation_task_scope,
    quotations,
)
from .use_cases.quotation_reviews import quotation_review
from .use_cases.quotations import quotation_create, quotation_submit, quotation_update
from .use_cases.requirement_lifecycle import expire_requirements, unpublish_requirement
from .use_cases.settlement_options import settlement_allocation_options, settlement_invoice_options
from .use_cases.settlements import (
    settlement_allocate_receipt,
    settlement_create_invoice,
    settlement_create_receipt,
    settlement_invoices,
    settlement_receipts,
    settlement_receivables,
    settlement_reverse_allocation,
    settlement_reverse_invoice,
    settlement_reverse_receipt,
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
from .use_cases.trial_recruitment import create_trial_recruitment_request
from .use_cases.trial_secondments import apply_secondment_result, create_secondment_request
from .use_cases.trials import (
    complete_trial_retrospective,
    correct_trial_result,
    record_trial_result,
    start_trial_retrospective,
    trial_detail,
    trials,
)
from .use_cases.workflow_summaries import application_summary, trial_summary

__all__ = [
    "application_summary",
    "trial_summary",
    "acceptance_review_v2",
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
    "settlement_invoices",
    "settlement_invoice_options",
    "settlement_allocation_options",
    "settlement_receipts",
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
    "acceptance_create",
    "acceptance_update",
    "acceptance_submit",
    "acceptance_review",
    "acceptance_confirm",
    "acceptance_void",
    "permission_conversion_blockers",
    "capabilities",
    "customers",
    "options",
    "requirement_detail",
    "requirements",
    "save_customer",
    "save_requirement",
    "submit_requirement",
    "unpublish_requirement",
    "expire_requirements",
    "available_requirements",
    "create_project",
    "claim_requirement",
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
    "project_detail",
    "project_filter_options",
    "project_history",
    "projects",
    "project_overview_summary",
    "project_overview",
    "reassign_project",
    "update_project",
    "void_project",
    "trial_detail",
    "trials",
    "record_trial_result",
    "start_trial_retrospective",
    "complete_trial_retrospective",
    "correct_trial_result",
    "create_recommendation_request",
    "apply_recommendation_result",
    "prepare_trial_resource_dispatch",
    "complete_trial_resource_dispatch",
    "fail_trial_resource_dispatch",
    "recoverable_trial_resource_dispatches",
    "apply_external_recommendation_result",
    "apply_external_secondment_result",
    "create_secondment_request",
    "apply_secondment_result",
    "create_trial_recruitment_request",
    "create_execution_recruitment_request",
    "execution_recruitment_demands",
    "retry_execution_recruitment_request",
    "project_v1_preflight",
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


def project_output_configuration(actor, project_id):
    from .use_cases.project_notifications import output_configuration

    return output_configuration(actor, project_id)


def update_project_output_configuration(actor, project_id, data):
    from .use_cases.project_notifications import update_output_configuration

    return update_output_configuration(actor, project_id, data)
