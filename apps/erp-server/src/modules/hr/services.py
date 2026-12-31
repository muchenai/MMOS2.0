"""HR 公开用例入口；事务由内部用例持有。"""

from .cli import (
    cli_download_command as cli_download_command,
)
from .cli import (
    cli_operations as cli_operations,
)
from .cli import (
    cli_read as cli_read,
)
from .cli import (
    cli_sensitive_authorize_plan as cli_sensitive_authorize_plan,
)
from .cli import (
    cli_sensitive_execute as cli_sensitive_execute,
)
from .cli import (
    cli_sensitive_prepare as cli_sensitive_prepare,
)
from .cli import (
    cli_sensitive_preview as cli_sensitive_preview,
)
from .cli import (
    cli_sensitive_result as cli_sensitive_result,
)
from .cli import (
    cli_upload_command as cli_upload_command,
)
from .cli import (
    cli_upload_command_result as cli_upload_command_result,
)
from .cli import (
    cli_upload_command_with_reference as cli_upload_command_with_reference,
)
from .cli import (
    cli_upload_result_from_reference as cli_upload_result_from_reference,
)
from .cli import (
    cli_write as cli_write,
)
from .cli import (
    cli_write_result as cli_write_result,
)
from .external_presence_policy import evaluate_external_inactivity as evaluate_external_inactivity
from .lifecycle_policy import resignation_effective_at
from .use_cases.approval_changes import (
    apply_approval_change,
    due_approval_event_ids,
    hold_unprocessable_approval_change,
    reconcile_revoked_approval,
    release_past_change,
    resume_approval_change,
    stage_approval_change,
)
from .use_cases.assignment import change_primary_assignment
from .use_cases.assignment_preview import preview_assignment
from .use_cases.assignment_submission import submit_assignment
from .use_cases.assignment_validation import current_employee_q
from .use_cases.assignment_validation import valid_employee as is_current_employee
from .use_cases.company_assignment_queries import (
    assignment_history,
    assignment_options,
)
from .use_cases.company_backfill import (
    backfill_company_ownership,
    company_backfill_inventory,
    lock_company_backfill,
)
from .use_cases.contract_dispatch_rules import (
    create_contract_dispatch_rule,
    list_contract_dispatch_rules,
    simulate_contract_dispatch_rule,
    toggle_contract_dispatch_rule,
    update_contract_dispatch_rule,
)
from .use_cases.contract_renewals import (
    complete_contract_renewal_from_contract,
    contract_renewal_decision_preview,
    contract_renewal_decision_receipt,
    contract_renewal_detail,
    contract_renewal_todo_detail,
    contract_renewals_page,
    record_contract_renewal_employee_decision,
    record_contract_renewal_manual_result,
    record_contract_renewal_pm_decision,
    restart_contract_renewal,
    transfer_contract_renewal_to_hr,
)
from .use_cases.contract_signing_entities import (
    create_contract_signing_entity,
    list_contract_signing_entities,
    update_contract_signing_entity,
    verify_contract_signing_entity,
)
from .use_cases.contract_templates import (
    create_contract_template,
    delete_contract_template_draft,
    download_contract_template_version,
    get_contract_template_detail,
    get_contract_template_variables,
    list_contract_templates,
    preview_contract_template_version_pdf,
    update_contract_template,
    upload_contract_template_version,
)
from .use_cases.directory_person import import_directory_person
from .use_cases.display_names import person_display_names
from .use_cases.employment_sync import (
    apply_directory_employment_states,
    require_employment_sync_admin,
)
from .use_cases.employment_types import (
    contract_template_blocker,
    employment_type_display,
    normalize_onboarding_employment_type,
    resolve_contract_type,
    scheduling_employment_category,
)
from .use_cases.execution_recruitment import execution_recruitment_demands
from .use_cases.group_audience import group_department_staff, group_people, group_person_options
from .use_cases.historical_assignments import (
    historical_assignment_options,
    historical_assignments,
    save_historical_assignment,
)
from .use_cases.historical_person import (
    apply_historical_person,
    historical_person_options,
    preview_historical_person,
)
from .use_cases.manager_sync import (
    PersonManagerSyncError,
    reconcile_person_manager_from_scheduling,
    sync_person_manager_for_historical_transfer,
    update_person_manager_for_project_transfer,
    update_person_manager_for_rest_resume,
    validate_person_manager_for_project_transfer,
)
from .use_cases.monthly_cost_labels import (
    apply_payroll_monthly_cost_label,
    apply_payroll_monthly_cost_labels_batch,
    current_monthly_cost_labels,
    effective_monthly_cost_labels_for_pricing,
    import_monthly_cost_label,
    monthly_cost_label_import_batch,
    monthly_cost_labels,
    person_monthly_cost_label,
    save_person_monthly_cost_label,
)
from .use_cases.operating_positions import operating_position_projection
from .use_cases.payroll_closing import (
    payroll_closing_people as payroll_closing_people,
)
from .use_cases.payroll_closing import payroll_confirmed_exits as payroll_confirmed_exits
from .use_cases.payroll_closing import (
    payroll_latest_contract_companies as payroll_latest_contract_companies,
)
from .use_cases.payroll_closing import payroll_period_assignments as payroll_period_assignments
from .use_cases.payroll_closing import (
    payroll_trial_person_meta as payroll_trial_person_meta,
)
from .use_cases.payroll_closing import (
    verified_training_payroll_owners as verified_training_payroll_owners,
)
from .use_cases.people import import_directory_people, require_people_admin, save_person
from .use_cases.people_dashboard import people_dashboard, people_dashboard_details
from .use_cases.people_queries import (
    historical_person_check,
    people_page,
    people_projection,
    visible_directory_people,
)
from .use_cases.person_bank_accounts import (
    auto_initialize_person_payroll_bank_card,
    is_cmb_bank_name,
    person_bank_accounts,
    person_payroll_bank_cards,
    reveal_person_bank_account,
    reveal_person_payroll_bank_card_number,
    switch_person_payroll_bank_card,
    sync_person_bank_account_from_intake,
)
from .use_cases.person_contact_identity import (
    resolve_people_contact_identities,
    resolve_person_contact_identity,
    scan_or_backfill_person_identities,
    sync_person_identity_from_hr,
)
from .use_cases.person_dossier import reveal_person_sensitive_dossier
from .use_cases.personnel_queries import (
    person_detail,
    personnel_change_detail,
    personnel_change_references,
    personnel_change_status_projection,
    personnel_changes_page,
)
from .use_cases.personnel_source_sync import sync_person_fields_from_verified_facts
from .use_cases.project_staffing_profile import (
    download_project_person_education_attachment,
    project_people_staffing_backgrounds,
    project_person_staffing_profile,
)
from .use_cases.project_training_periods import (
    save_training_policy,
    training_policies,
    training_policy,
)
from .use_cases.renewal_detail import restricted_renewal_detail
from .use_cases.renewal_discovery import discover_contract_renewals, scan_contract_renewals
from .use_cases.renewal_policy import record_person_id as renewal_person_id
from .use_cases.renewal_reminders import refresh_contract_renewal_reminders
from .use_cases.renewal_tasks import sync_contract_renewal_pm_tasks
from .use_cases.training_checkout_identity import (
    complete_checkout_oauth,
    start_checkout_oauth,
)
from .use_cases.training_checkouts import (
    arrival_candidate_page,
    own_training_checkout,
    resolve_training_checkout,
    submit_training_checkout,
    training_checkout_page,
)
from .use_cases.trial_recruitment import confirm_trial_recruitment_person
from .use_cases.trial_recruitment_dispatch import (
    complete_trial_recruitment_dispatch,
    fail_trial_recruitment_dispatch,
    prepare_trial_recruitment_dispatch,
    recoverable_trial_recruitment_dispatches,
)
from .use_cases.trial_recruitment_external import (
    confirm_external_trial_recruitment_person,
)
from .use_cases.work_locations import (
    apply_approved_work_location_change,
    apply_onboarding_work_location,
    onboarding_work_location,
    person_onboarding_work_locations,
    prepare_person_work_location,
    save_onboarding_work_location,
)


def reveal_submitted_material_sensitive(actor, intake_id: int):
    from .use_cases.onboarding_material_intake import (
        reveal_submitted_material_sensitive as execute,
    )

    return execute(actor, intake_id)


def delete_unlinked_onboarding_material(actor, intake_id: int, *, reason: str):
    from .use_cases.onboarding_material_intake import (
        delete_unlinked_onboarding_material as execute,
    )

    return execute(actor, intake_id, reason=reason)


def personnel_source_attachment(actor, person_id, field_id, key):
    from modules.integration.services import personnel_source_attachment as execute

    return execute(actor, person_id, field_id, key)


def refresh_personnel_source(actor, person_id):
    from modules.integration import services as integration_services

    return integration_services.refresh_personnel_source(actor, person_id)


def sync_all_personnel_sources(actor):
    from modules.integration import services as integration_services

    return integration_services.request_personnel_source_sync(actor)


def personnel_source_sync_status(actor, job_id: int):
    from modules.integration import services as integration_services

    return integration_services.get_personnel_source_sync_status(actor, job_id)


def require_onboarding_offer_sync_access(actor) -> None:
    from django.core.exceptions import PermissionDenied

    from .use_cases.onboarding_access import (
        permits_material_review,
        permits_offer_material_issuance,
    )

    if not (permits_material_review(actor) or permits_offer_material_issuance(actor)):
        raise PermissionDenied


def sync_onboarding_offer_sources_action(actor):
    from modules.integration import services as integration_services

    return integration_services.request_onboarding_offer_sync(actor)


def onboarding_offer_sync_status_action(actor, job_id: int):
    from modules.integration import services as integration_services

    return integration_services.get_onboarding_offer_sync_status(actor, job_id)


def _require_global_hr_backfill(actor, *, kind="person"):
    from django.core.exceptions import PermissionDenied
    from ninja.errors import HttpError

    from modules.iam import services as iam

    from .use_cases.onboarding_access import onboarding_enabled
    from .use_cases.people import require_people_admin

    if kind == "person":
        if iam.business_permissions_enabled():
            if iam.business_permission_scope(actor, "hr.edit_person") != "all":
                raise PermissionDenied
        else:
            require_people_admin(actor, "edit_person")
        return
    if not onboarding_enabled():
        raise HttpError(404, "候选人和入职办理尚未启用")
    if not actor or not actor.is_active:
        raise PermissionDenied
    if iam.business_permissions_enabled():
        if iam.business_permission_scope(actor, "hr.assess_onboarding_candidates") != "all":
            raise PermissionDenied
    elif not (actor.has_perm("hr.change_candidate") or actor.has_perm("hr.manage_people")):
        raise PermissionDenied


def sync_feishu_employment_action(
    actor, *, batch_key, app_profile="directory", expected_digest=None
):
    import logging

    from ninja.errors import HttpError

    from modules.integration import services as integration_services

    try:
        return integration_services.sync_feishu_employment(
            actor,
            batch_key=batch_key,
            expected_digest=expected_digest,
            app_profile=app_profile,
        )
    except integration_services.FeishuError as exc:
        logging.getLogger(__name__).warning(
            "feishu_employment_sync failed error_type=%s", type(exc).__name__
        )
        raise HttpError(503, "飞书通讯录读取失败，请稍后重试") from None


def backfill_work_experience_action(actor, *, kind, after_id=0, page_size=200, max_pages=5):
    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation

    _require_global_hr_backfill(actor, kind=kind)
    pages = 0
    scanned = 0
    scheduled = 0
    last_id = after_id
    has_more = False
    try:
        while pages < max_pages:
            result = backfill_work_experience_page(kind=kind, after_id=last_id, limit=page_size)
            pages += 1
            scanned += result["scanned"]
            scheduled += result["scheduled"]
            last_id = result["last_id"]
            if result["scanned"] < page_size:
                has_more = False
                break
            has_more = True
    except ValueError as exc:
        if str(exc) == "work_experience_disabled":
            raise HttpError(409, "当前环境未开启工作经历提取功能") from None
        raise HttpError(422, f"工作经历补提参数无效：{exc}") from None
    summary = {
        "kind": kind,
        "pages": pages,
        "scanned": scanned,
        "scheduled": scheduled,
        "last_id": last_id,
        "has_more": has_more,
    }
    record_business_operation(
        actor=actor,
        action="work_experience.backfill_requested",
        object_type="work_experience",
        object_id=last_id,
        after=summary,
    )
    return summary


def backfill_personnel_attachment_archives_action(actor, *, apply=False, after_id=0, limit=200):
    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation
    from modules.integration import services as integration_services

    _require_global_hr_backfill(actor, kind="person")
    try:
        result = integration_services.backfill_personnel_attachment_archives(
            after_id=after_id, limit=limit, apply=apply
        )
    except ValueError as exc:
        if str(exc) == "personnel_source_unconfigured":
            raise HttpError(409, "尚未配置飞书人员主库来源映射") from None
        raise HttpError(422, f"人员附件补齐参数无效：{exc}") from None
    summary = {
        "apply": apply,
        "matched": result["matched"],
        "after_id": result["after_id"],
        "has_more": result["matched"] >= limit,
    }
    if apply:
        record_business_operation(
            actor=actor,
            action="personnel_source.attachment_backfill_requested",
            object_type="personnel_source",
            object_id=summary["after_id"],
            after=summary,
        )
    return summary


def training_checkout_session(request):
    from django.conf import settings

    from .use_cases.training_checkout_identity import checkout_principal
    from .use_cases.training_checkouts import LANGUAGES, LOCATIONS, session_training_checkout

    configured = bool(settings.HR_ONBOARDING_ENABLED)
    submission = None
    if configured:
        submission = session_training_checkout(request.session.get("hr_training_checkout_id"))
        if submission is None:
            principal = checkout_principal(request, required=False)
            if principal:
                submission = own_training_checkout(principal)
    return {
        "authenticated": configured,
        "configured": configured,
        "locations": list(LOCATIONS),
        "languages": list(LANGUAGES),
        "submission": submission,
    }


def submit_personal_training_checkout(request, **payload):
    from .use_cases.training_checkout_identity import checkout_principal

    principal = checkout_principal(request, required=False)
    result = submit_training_checkout(principal, **payload)
    request.session["hr_training_checkout_id"] = str(result["id"])
    return result


def update_personal_training_checkout(request, **payload):
    from .use_cases.training_checkout_identity import checkout_principal
    from .use_cases.training_checkouts import update_pending_training_checkout

    principal = checkout_principal(request, required=False)
    result = update_pending_training_checkout(
        checkout_id=request.session.get("hr_training_checkout_id"),
        principal=principal,
        **payload,
    )
    request.session["hr_training_checkout_id"] = str(result["id"])
    return result


def reset_personal_training_checkout_session(request):
    request.session.pop("hr_training_checkout_id", None)
    return training_checkout_session(request)


def is_training_checkout_callback(request, state):
    from .use_cases.training_checkout_identity import is_training_checkout_callback as execute

    return execute(request, state)


def assess_project_training(actor, candidate_id, **payload):
    from .use_cases.project_training import assess_project_training as execute

    return execute(actor, candidate_id, **payload)


def project_training_detail(actor, candidate_id):
    from .use_cases.project_training import project_training_detail as execute

    return execute(actor, candidate_id)


def repair_training_schedule(actor, candidate_id):
    from .use_cases.project_training import repair_training_schedule as execute

    return execute(actor, candidate_id)


def retry_training_writeback(actor, candidate_id):
    from .use_cases.project_training import retry_training_writeback as execute

    return execute(actor, candidate_id)


def project_candidates(actor, project_id, *, q="", status="", page=1, page_size=20):
    from .use_cases.project_training import project_candidates as execute

    return execute(actor, project_id, q=q, status=status, page=page, page_size=page_size)


def training_task_candidate(actor, project_id):
    from .use_cases.project_training_periods import assessment_project_ids

    return project_id in assessment_project_ids(actor)


def training_task_ids(actor, *, tab):
    from .use_cases.training_reminders import training_task_ids as execute

    return execute(actor, tab=tab)


def training_reminder_detail(actor, reminder_id, *, task_id=None):
    from .use_cases.training_reminders import training_reminder_detail as execute

    return execute(actor, reminder_id, task_id=task_id)


def training_reminder_notifications(actor):
    from .use_cases.training_reminders import training_reminder_notifications as execute

    return execute(actor)


def read_training_notifications(actor, ids=None):
    from .use_cases.training_reminders import read_training_notifications as execute

    return execute(actor, ids)


def write_candidate_training(pk):
    from .use_cases.training_effects import write_candidate_training as execute

    return execute(pk)


def deliver_training_notification(pk):
    from .use_cases.training_reminders import deliver_training_notification as execute

    return execute(pk)


def maintain_project_training():
    from .use_cases.onboarding_handoffs import recover_training_handoffs
    from .use_cases.training_effects import recover_training_effects
    from .use_cases.training_reminders import (
        recover_training_notifications,
        schedule_training_operations,
    )

    handoffs = recover_training_handoffs()
    result = schedule_training_operations()
    result["handoffs"] = handoffs
    result["writebacks"] = recover_training_effects()
    recover_training_notifications()
    return result


def project_training_personnel(actor, project_id):
    from .use_cases.project_training import project_training_personnel as execute

    return execute(actor, project_id)


def project_training_personnel_states(project_ids):
    from .use_cases.project_training import project_training_personnel_states as execute

    return execute(project_ids)


def assessable_project_training_candidates(actor, candidates):
    from .use_cases.project_training import assessable_project_training_candidates as execute

    return execute(actor, candidates)


def attendance_approval_records(actor, person_id, **query):
    from .use_cases.attendance_records import attendance_approval_records as execute

    return execute(actor, person_id, **query)


def attendance_daily_records(actor, person_id, **query):
    from .use_cases.attendance_records import attendance_daily_records as execute

    return execute(actor, person_id, **query)


def _enrich_person_attendance_summary(payload: dict, person_id: int, month) -> dict:
    from modules.integration import services as integration_services

    approval_summary = integration_services.monthly_attendance_approval_summary(person_id, month)
    existing_summary = (
        dict(payload.get("summary")) if isinstance(payload.get("summary"), dict) else {}
    )
    existing_summary["leave_days"] = approval_summary["leave_days"]
    if approval_summary["overtime_hours"] is not None:
        existing_summary["overtime_hours"] = approval_summary["overtime_hours"]
    elif existing_summary.get("overtime_hours") in (None, ""):
        existing_summary["overtime_hours"] = "0"
    return {**payload, "summary": existing_summary}


def person_attendance(actor, person_id, month):
    from zoneinfo import ZoneInfo

    from django.utils import timezone

    from modules.annotation import services as annotation_services
    from modules.integration import services as integration_services

    current_month = timezone.localdate(timezone=ZoneInfo("Asia/Shanghai")).replace(day=1)
    is_future_month = month.replace(day=1) > current_month
    payload = annotation_services.person_attendance(actor, person_id, month)
    enriched = _enrich_person_attendance_summary(payload, person_id, month)
    return {
        **enriched,
        "can_refresh": (
            not is_future_month and integration_services.can_refresh_personal_attendance(actor)
        ),
    }


def refresh_personal_attendance(actor, person_id, month):
    from modules.integration import services as integration_services

    payload = integration_services.refresh_personal_attendance(actor, person_id, month)
    return _enrich_person_attendance_summary(payload, person_id, month)


__all__ = [
    "training_policies",
    "training_policy",
    "save_training_policy",
    "submit_training_checkout",
    "own_training_checkout",
    "training_checkout_page",
    "resolve_training_checkout",
    "arrival_candidate_page",
    "start_checkout_oauth",
    "complete_checkout_oauth",
    "apply_directory_employment_states",
    "require_employment_sync_admin",
    "current_monthly_cost_labels",
    "import_monthly_cost_label",
    "monthly_cost_label_import_batch",
    "monthly_cost_labels",
    "person_monthly_cost_label",
    "save_person_monthly_cost_label",
    "person_detail",
    "project_people_staffing_backgrounds",
    "project_person_staffing_profile",
    "download_project_person_education_attachment",
    "can_access_person_sensitive_field",
    "person_bank_accounts",
    "sync_person_bank_account_from_intake",
    "personnel_change_detail",
    "personnel_change_references",
    "personnel_change_status_projection",
    "personnel_changes_page",
    "refresh_personnel_source",
    "sync_all_personnel_sources",
    "personnel_source_sync_status",
    "onboarding_offer_sync_status_action",
    "require_onboarding_offer_sync_access",
    "refresh_personal_attendance",
    "person_attendance",
    "apply_approval_change",
    "due_approval_event_ids",
    "hold_unprocessable_approval_change",
    "reconcile_revoked_approval",
    "release_past_change",
    "resume_approval_change",
    "stage_approval_change",
    "resignation_effective_at",
    "import_directory_person",
    "preview_assignment",
    "submit_assignment",
    "backfill_company_ownership",
    "company_backfill_inventory",
    "lock_company_backfill",
    "person_display_names",
    "scheduling_employment_category",
    "assignment_history",
    "historical_assignments",
    "historical_assignment_options",
    "save_historical_assignment",
    "assignment_options",
    "contract_renewals_page",
    "contract_renewal_decision_preview",
    "contract_renewal_decision_receipt",
    "contract_renewal_detail",
    "restricted_renewal_detail",
    "contract_renewal_todo_detail",
    "record_contract_renewal_employee_decision",
    "record_contract_renewal_pm_decision",
    "restart_contract_renewal",
    "complete_contract_renewal_from_contract",
    "record_contract_renewal_manual_result",
    "transfer_contract_renewal_to_hr",
    "refresh_contract_renewal_reminders",
    "sync_contract_renewal_pm_tasks",
    "renewal_person_id",
    "discover_contract_renewals",
    "scan_contract_renewals",
    "change_primary_assignment",
    "import_directory_people",
    "apply_historical_person",
    "historical_person_check",
    "historical_person_options",
    "preview_historical_person",
    "people_page",
    "people_projection",
    "visible_directory_people",
    "people_dashboard",
    "people_dashboard_details",
    "save_person",
    "confirm_trial_recruitment_person",
    "confirm_external_trial_recruitment_person",
    "prepare_trial_recruitment_dispatch",
    "complete_trial_recruitment_dispatch",
    "fail_trial_recruitment_dispatch",
    "recoverable_trial_recruitment_dispatches",
    "execution_recruitment_demands",
    "reconcile_person_manager_from_scheduling",
    "sync_person_manager_for_historical_transfer",
]

__all__ += ["group_people", "group_department_staff", "group_person_options"]

# 在职判断唯一口径：同时看 status 与 employment_status（P1-01）。
__all__ += ["current_employee_q", "is_current_employee"]


__all__ += ["operating_position_projection"]

__all__ += [
    "assign_recruitment_requests",
    "end_recruitment_request",
    "read_recruitment_assignment_receipt",
    "read_recruitment_request_detail",
    "read_recruitment_requests_page",
    "recruitment_end_reason",
    "recruitment_manager_eligible",
    "recruitment_request_detail",
    "recruitment_request_options",
    "recruitment_requests_page",
    "reassign_recruitment_request",
    "recruitment_task_scope",
    "resubmit_recruitment_request",
    "retry_recruitment_request",
    "review_recruitment_request",
    "submit_recruitment_request",
    "terminate_project_recruitment_requests",
    "dispatch_recruitment_delivery",
    "recover_recruitment_deliveries",
    "schedule_recruitment_delivery",
    "expire_recruitment_requests",
]


def dispatch_recruitment_delivery(job_id):
    from .use_cases.recruitment_delivery import dispatch_recruitment_delivery as dispatch

    return dispatch(job_id)


def import_recruitment_history(*args, **kwargs):
    from .use_cases.recruitment_import import import_recruitment_history as execute

    return execute(*args, **kwargs)


__all__ += ["import_recruitment_history"]


def recover_recruitment_deliveries():
    from .use_cases.recruitment_delivery import recover_recruitment_deliveries as recover

    return recover()


def schedule_recruitment_delivery(job_id):
    from .use_cases.recruitment_delivery import schedule_recruitment_delivery as schedule

    return schedule(job_id)


def expire_recruitment_requests():
    from .models import RecruitmentRequest

    count = 0
    for row in RecruitmentRequest.objects.exclude(status="ENDED").iterator():
        ended = end_recruitment_request(row)
        count += ended.status == "ENDED"
    return count


def assign_recruitment_requests(*args, **kwargs):
    from .use_cases.recruitment_requests import assign_recruitment_requests as execute

    return execute(*args, **kwargs)


def end_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import end_recruitment_request as execute

    return execute(*args, **kwargs)


def recruitment_end_reason(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_end_reason as execute

    return execute(*args, **kwargs)


def recruitment_manager_eligible(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_manager_eligible as execute

    return execute(*args, **kwargs)


def recruitment_manager_eligibilities(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_manager_eligibilities as execute

    return execute(*args, **kwargs)


def read_recruitment_assignment_receipt(actor, snapshot):
    from .use_cases.recruitment_requests import read_recruitment_assignment_receipt as execute

    return execute(actor, snapshot)


def read_recruitment_request_detail(*args, **kwargs):
    from .use_cases.recruitment_requests import read_recruitment_request_detail as execute

    return execute(*args, **kwargs)


def read_recruitment_requests_page(*args, **kwargs):
    from .use_cases.recruitment_requests import read_recruitment_requests_page as execute

    return execute(*args, **kwargs)


def recruitment_request_detail(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_request_detail as execute

    return execute(*args, **kwargs)


def project_recruitment_progress(*args, **kwargs):
    from .use_cases.recruitment_requests import project_recruitment_progress as execute

    return execute(*args, **kwargs)


def recruitment_request_options(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_request_options as execute

    return execute(*args, **kwargs)


def recruitment_requests_page(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_requests_page as execute

    return execute(*args, **kwargs)


def reassign_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import reassign_recruitment_request as execute

    return execute(*args, **kwargs)


def recruitment_task_scope(*args, **kwargs):
    from .use_cases.recruitment_requests import recruitment_task_scope as execute

    return execute(*args, **kwargs)


def resubmit_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import resubmit_recruitment_request as execute

    return execute(*args, **kwargs)


def retry_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import retry_recruitment_request as execute

    return execute(*args, **kwargs)


def review_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import review_recruitment_request as execute

    return execute(*args, **kwargs)


def submit_recruitment_request(*args, **kwargs):
    from .use_cases.recruitment_requests import submit_recruitment_request as execute

    return execute(*args, **kwargs)


def terminate_project_recruitment_requests(*args, **kwargs):
    from .use_cases.recruitment_requests import terminate_project_recruitment_requests as execute

    return execute(*args, **kwargs)


__all__ += [
    "prepare_person_work_location",
    "apply_approved_work_location_change",
    "apply_onboarding_work_location",
    "onboarding_work_location",
    "person_onboarding_work_locations",
    "save_onboarding_work_location",
]


def candidate_sample_confirmations(actor):
    from .use_cases.candidate_sample_supplement import candidate_sample_confirmations as execute

    return execute(actor)


def confirm_candidate_samples(actor, source_ids, *, recruitment_number=None):
    from .use_cases.candidate_sample_supplement import confirm_candidate_samples as execute

    return execute(actor, source_ids, recruitment_number=recruitment_number)


def preview_candidate_source(rows, *, started_at):
    from .use_cases.candidate_intake import summarize_candidate_source

    return summarize_candidate_source(rows, started_at=started_at)


def supplement_candidate_copy(actor, records, *, criteria, apply=False):
    from .use_cases.candidate_copy_supplement import supplement_candidate_copy as execute

    return execute(actor, records, criteria=criteria, apply=apply)


def supplement_candidate_copy_by_dates(actor, records, *, arrival_from, arrival_through, apply):
    from .use_cases.candidate_intake import CandidateSupplementCriteria

    criteria = CandidateSupplementCriteria(
        arrival_from=arrival_from, arrival_through=arrival_through
    )
    return supplement_candidate_copy(actor, records, criteria=criteria, apply=apply)


def record_verified_material_offer_source(**source):
    from .use_cases.onboarding_material_intake import (
        record_verified_material_offer_source as execute,
    )

    return execute(**source)


def apply_verified_material_offer_snapshot(prefix, records):
    from .use_cases.onboarding_material_intake import (
        apply_verified_material_offer_snapshot as execute,
    )

    return execute(prefix, records)


def material_offer_sources(actor, *, search):
    from .use_cases.onboarding_material_intake import material_offer_sources as execute

    return execute(actor, search=search)


def issue_offer_material_link(actor, source_id):
    from .use_cases.onboarding_material_intake import issue_offer_material_link as execute

    return execute(actor, source_id)


def issue_manual_material_link(actor):
    from .use_cases.onboarding_material_intake import issue_manual_material_link as execute

    return execute(actor)


def issue_material_link(actor, candidate_id):
    from .use_cases.onboarding_material_intake import issue_material_link as execute

    return execute(actor, candidate_id)


def exchange_material_link(token):
    from .use_cases.onboarding_material_intake import exchange_material_link as execute

    return execute(token)


def list_submitted_materials(actor, **filters):
    from .use_cases.onboarding_material_intake import list_submitted_materials as execute

    return execute(actor, **filters)


def retry_material_match(actor, intake_id):
    retry_material_match_result(actor, intake_id)
    return True


def retry_material_match_result(actor, intake_id):
    from .use_cases.onboarding_material_intake import retry_material_match_result as execute

    return execute(actor, intake_id)


def read_submitted_material(actor, intake_id):
    from .use_cases.onboarding_material_intake import read_submitted_material as execute

    return execute(actor, intake_id)


def correct_material_contacts(actor, intake_id, payload):
    from .use_cases.onboarding_material_corrections import correct_material as run

    return run(actor, intake_id, payload)


def contact_correction_history(actor, intake_id, *, offset):
    from .use_cases.onboarding_material_corrections import correction_history as run

    return run(actor, intake_id, offset=offset)


def correct_material_education(actor, intake_id, payload):
    from .use_cases.onboarding_material_corrections import EDUCATION, correct_material

    return correct_material(actor, intake_id, payload, category=EDUCATION)


def education_correction_history(actor, intake_id, *, offset):
    from .use_cases.onboarding_material_corrections import EDUCATION, correction_history

    return correction_history(actor, intake_id, offset=offset, category=EDUCATION)


def correct_material_profile(actor, intake_id, payload, *, category):
    from .use_cases.onboarding_material_corrections import correct_material

    return correct_material(actor, intake_id, payload, category=category)


def material_profile_correction_history(actor, intake_id, *, category, offset):
    from .use_cases.onboarding_material_corrections import correction_history

    return correction_history(actor, intake_id, category=category, offset=offset)


def correct_material_attachment(actor, intake_id, **kwargs):
    from .use_cases.onboarding_material_attachments import correct_material_attachment as execute

    return execute(actor, intake_id, **kwargs)


def attachment_history(actor, intake_id, *, field, offset=0):
    from .use_cases.onboarding_material_attachments import attachment_history as execute

    return execute(actor, intake_id, field=field, offset=offset)


def submitted_material_detail(actor, intake_id):
    from .use_cases.onboarding_material_intake import submitted_material_detail as run

    return run(actor, intake_id)


def material_intake_for_session(intake_id):
    from .use_cases.onboarding_material_intake import material_intake_for_session as execute

    return execute(intake_id)


def submit_material_intake(intake_id, fields, files):
    from .use_cases.onboarding_material_intake import submit_material_intake as execute

    return execute(intake_id, fields, files)


def receive_verified_onboarding_material(*, source_submission_key, recruitment_number):
    from .use_cases.onboarding_material_matching import (
        receive_verified_onboarding_material as execute,
    )

    return execute(
        source_submission_key=source_submission_key, recruitment_number=recruitment_number
    )


def candidate_page(actor, *, query):
    from .use_cases.formal_candidate_queries import candidate_page as execute

    return execute(actor, query=query)


def candidate_detail(actor, candidate_id, *, refresh_source=False):
    from .use_cases.formal_candidate_queries import candidate_detail as execute

    return execute(actor, candidate_id, refresh_source=refresh_source)


def candidate_attachment(actor, candidate_id, field, key):
    from .use_cases.formal_candidate_queries import candidate_attachment as execute

    return execute(actor, candidate_id, field, key)


def retry_formal_training_link(actor, candidate_id):
    from .use_cases.candidate_training import retry_formal_training_link as execute

    return execute(actor, candidate_id)


def formal_candidate_refresh_limit(source):
    from .use_cases.formal_candidate_intake import formal_candidate_refresh_limit as execute

    return execute(source)


def formal_candidate_refresh_page(source, **kwargs):
    from .use_cases.formal_candidate_intake import formal_candidate_refresh_page as execute

    return execute(source, **kwargs)


def note_formal_candidate_read_issue(**kwargs):
    from .use_cases.formal_candidate_intake import note_formal_candidate_read_issue as execute

    return execute(**kwargs)


def apply_formal_candidate_observation(**kwargs):
    from .use_cases.formal_candidate_intake import apply_formal_candidate_observation as execute

    return execute(**kwargs)


def initialize_candidate_numbers(**kwargs):
    from .use_cases.candidate_numbers import initialize_candidate_numbers as execute

    return execute(**kwargs)


def onboarding_page_capabilities(actor):
    from .use_cases.onboarding_access import onboarding_page_capabilities as execute

    return execute(actor)


def training_scope_options(actor, *, kind, search):
    from .use_cases.candidate_training import training_scope_options as execute

    return execute(actor, kind=kind, search=search)


def assign_training_scope(actor, candidate_id, **scope):
    from .use_cases.candidate_training import assign_training_scope as execute

    return execute(actor, candidate_id, **scope)


def retry_training_subsidy(actor, candidate_id):
    from .use_cases.candidate_training import retry_training_subsidy as execute

    return execute(actor, candidate_id)


def record_local_training_pass(actor, candidate_id, *, day, **assessment):
    from .use_cases.candidate_training import record_local_training_pass as execute

    return execute(actor, candidate_id, day=day, **assessment)


def record_local_account_result(actor, onboarding_id, *, account_id, activated=False):
    from .use_cases.local_onboarding_account import record_local_account_result as execute

    return execute(actor, onboarding_id, account_id=account_id, activated=activated)


def list_local_onboarding_accounts(actor, *, person_id=None, onboarding_id=None):
    from .use_cases.local_onboarding_account import list_local_onboarding_accounts as execute

    return execute(actor, person_id=person_id, onboarding_id=onboarding_id)


def list_local_onboarding_account_page(actor, **filters):
    from .use_cases.local_onboarding_account import list_local_onboarding_account_page as execute

    return execute(actor, **filters)


def refresh_onboarding_anomalies(actor, *, run_date=None):
    from .use_cases.onboarding_anomalies import _view
    from .use_cases.onboarding_anomalies import refresh_onboarding_anomalies as execute

    return [_view(item) for item in execute(actor, run_date=run_date)]


def refresh_configured_onboarding_anomalies():
    """Scheduled refresh acting as the configured, still-active HR business owner."""
    from django.conf import settings

    from modules.iam.models import User

    from .use_cases.onboarding_anomalies import refresh_onboarding_anomalies as execute

    owner_id = getattr(settings, "HR_ONBOARDING_BUSINESS_OWNER_USER_ID", None)
    owner = User.objects.filter(pk=owner_id, is_active=True).first() if owner_id else None
    if owner is None:
        return {"state": "SKIPPED", "reason": "未配置有效的人事业务负责人"}
    rows = execute(owner)
    return {"state": "COMPLETED", "created": len(rows)}


def business_permissions_enabled():
    """Whether granular business permissions replaced the legacy HR write routes."""
    from modules.iam.services import business_permissions_enabled as enabled

    return enabled()


def list_onboarding_anomalies(actor, onboarding_id):
    from .use_cases.onboarding_anomalies import list_onboarding_anomalies as execute

    return execute(actor, onboarding_id)


def recheck_onboarding_anomaly(actor, anomaly_id):
    from .use_cases.onboarding_anomalies import recheck_onboarding_anomaly as execute

    return execute(actor, anomaly_id, require_resolved=False)


def resolve_onboarding_anomaly(actor, anomaly_id):
    from .use_cases.onboarding_anomalies import recheck_onboarding_anomaly as execute

    return execute(actor, anomaly_id, require_resolved=True)


def handoff_project_onboarding_items(
    actor, *, project_id, trigger, previous_pm_id=None, new_pm_id=None
):
    from .use_cases.onboarding_handoffs import handoff_project_onboarding_items as execute

    return execute(
        actor,
        project_id=project_id,
        trigger=trigger,
        previous_pm_id=previous_pm_id,
        new_pm_id=new_pm_id,
    )


def list_onboarding_handoffs(actor, *, project_id=None, onboarding_id=None):
    from .use_cases.onboarding_handoffs import list_onboarding_handoffs as execute

    return execute(actor, project_id=project_id, onboarding_id=onboarding_id)


def onboarding_followup_scope(actor, *, history=False):
    from .use_cases.onboarding_anomalies import onboarding_followup_scope as execute

    return execute(actor, history=history).values("pk")


def onboarding_followup_detail(actor, dispatch_id):
    from .use_cases.onboarding_anomalies import onboarding_followup_detail as execute

    return execute(actor, dispatch_id)


def onboarding_followup_metadata(dispatch_ids):
    from .use_cases.onboarding_anomalies import onboarding_followup_metadata as execute

    return execute(dispatch_ids)


def onboarding_followup_search_ids(actor, term):
    from .use_cases.onboarding_anomalies import onboarding_followup_search_ids as execute

    return execute(actor, term)


def can_access_person_sensitive_field(actor, person_id, permission_code):
    """人员查看范围与具体敏感操作的范围须同时覆盖目标员工。"""
    from erp_server.person_sensitive_permissions import PERSON_SENSITIVE_CODES
    from modules.iam.services import business_authorization_summary

    from .models import Person

    if type(person_id) is not int or permission_code not in PERSON_SENSITIVE_CODES:
        return False
    # 两项范围来自同一次 IAM 求值，避免拼接授权变更前后的范围。LEGACY 返回空范围。
    decision = business_authorization_summary(actor)
    people = decision["read_scopes"].get("hr.view_people")
    sensitive = decision["object_scopes"].get(permission_code)
    if not people or not sensitive:
        return False
    return Person.objects.filter(
        people.people_filter(), sensitive.people_filter(), pk=person_id
    ).exists()


def can_view_onboarding_person(actor, person_id):
    from .use_cases.local_onboarding_account import _visible_onboarding_people

    return _visible_onboarding_people(actor).filter(pk=person_id).exists()


def visible_project_onboarding_case_ids(actor, case_ids):
    from .use_cases.local_onboarding_account import visible_project_onboarding_case_ids as execute

    return execute(actor, case_ids)


def effective_signed_main_contract_types(person_ids, *, as_of, lock=False):
    from .use_cases.historical_contracts import effective_signed_main_contract_types as execute

    return execute(person_ids, as_of=as_of, lock=lock)


def historical_contract_people(actor, *, search):
    from .use_cases.historical_contracts import historical_contract_people as execute

    return execute(actor, search=search)


def list_historical_contracts(
    actor,
    *,
    search,
    offset,
    person_id=None,
    include_deleted=False,
    contract_type="",
    signing_status="",
    execution_state="",
):
    from .use_cases.historical_contracts import list_historical_contracts as execute

    return execute(
        actor,
        search=search,
        offset=offset,
        person_id=person_id,
        include_deleted=include_deleted,
        contract_type=contract_type,
        signing_status=signing_status,
        execution_state=execution_state,
    )


def add_historical_contract(actor, payload, upload):
    from .use_cases.historical_contracts import add_historical_contract as execute

    return execute(actor, payload, upload)


def update_historical_contract(actor, contract_id, payload, upload):
    from .use_cases.historical_contracts import update_historical_contract as execute

    return execute(actor, contract_id, payload, upload)


def set_historical_contract_deleted(actor, contract_id, *, deleted, reason, expected_revision):
    from .use_cases.historical_contracts import set_historical_contract_deleted as execute

    return execute(
        actor, contract_id, deleted=deleted, reason=reason, expected_revision=expected_revision
    )


def export_historical_contracts(actor, contract_ids):
    from .use_cases.historical_contracts import export_historical_contracts as execute

    return execute(actor, contract_ids)


def list_historical_contract_changes(actor, contract_id, *, offset):
    from .use_cases.historical_contracts import list_historical_contract_changes as execute

    return execute(actor, contract_id, offset=offset)


def view_historical_contract_pdf(actor, contract_id, *, download=True, version=None):
    from .use_cases.historical_contracts import view_historical_contract_pdf as execute

    return execute(actor, contract_id, download=download, version=version)


def list_local_onboarding_contracts(actor, *, person_id=None):
    from .use_cases.local_onboarding_account import list_local_onboarding_contracts as execute

    return execute(actor, person_id=person_id)


def list_local_onboarding_contract_page(actor, **filters):
    from .use_cases.local_onboarding_account import list_local_onboarding_contract_page as execute

    return execute(actor, **filters)


def local_registration_options(actor, onboarding_id, **filters):
    from .use_cases.local_onboarding_account import local_registration_options as execute

    return execute(actor, onboarding_id, **filters)


def onboarding_preparation(actor, onboarding_id):
    from .use_cases.local_onboarding_account import onboarding_preparation as run

    return run(actor, onboarding_id)


def save_onboarding_preparation(actor, onboarding_id, payload):
    from .use_cases.local_onboarding_account import save_onboarding_preparation as run

    return run(actor, onboarding_id, payload)


def onboarding_preparation_options(actor, onboarding_id, **filters):
    from .use_cases.local_onboarding_account import onboarding_preparation_options as run

    return run(actor, onboarding_id, **filters)


def record_local_onboarding_contract_termination(actor, onboarding_id, payload):
    from .use_cases.local_onboarding_account import (
        record_local_onboarding_contract_termination as execute,
    )

    return execute(actor, onboarding_id, payload)


def record_local_onboarding_contract_terms(actor, onboarding_id, payload):
    from .use_cases.local_onboarding_account import (
        record_local_onboarding_contract_terms as execute,
    )

    return execute(actor, onboarding_id, payload)


def export_local_onboarding_contracts(actor, onboarding_ids):
    from .use_cases.local_onboarding_account import export_local_onboarding_contracts as execute

    return execute(actor, onboarding_ids)


def view_local_onboarding_contract_pdf(actor, onboarding_id):
    from .use_cases.local_onboarding_account import view_local_onboarding_contract_pdf as execute

    return execute(actor, onboarding_id)


def schedule_formal_onboarding_registration(onboarding_id):
    from .use_cases.formal_onboarding_registration import schedule_registration

    return schedule_registration(onboarding_id)


def process_formal_onboarding_registration(onboarding_id, *, actor=None, expected_version=None):
    from .use_cases.formal_onboarding_registration import process_registration

    return process_registration(onboarding_id, actor=actor, expected_version=expected_version)


def apply_formal_onboarding_signing_result(**observation):
    """Consume a normalized result from the trusted integration reader."""
    from .use_cases.formal_onboarding_signing import apply_signing_result

    return apply_signing_result(**observation)


def recover_formal_onboarding_registrations():
    from .use_cases.formal_onboarding_registration import recover_registrations

    return recover_registrations()


def register_local_onboarding_person(actor, onboarding_id, payload):
    from .use_cases.local_onboarding_account import register_local_onboarding_person as execute

    return execute(actor, onboarding_id, payload)


def request_local_onboarding_exit(actor, onboarding_id, *, reason):
    from .use_cases.local_onboarding_account import request_local_onboarding_exit as execute

    return execute(actor, onboarding_id, reason=reason)


def simulate_local_onboarding_account(actor, onboarding_id, *, stage):
    from .use_cases.local_onboarding_account import simulate_local_onboarding_account as execute

    return execute(actor, onboarding_id, stage=stage)


def local_training_candidates(actor, *, recruitment_number=None):
    from .use_cases.candidate_training import local_training_candidates as execute

    return execute(actor, recruitment_number=recruitment_number)


def verify_local_recruitment_number(actor, candidate_id, *, recruitment_number=None):
    from .use_cases.candidate_training import verify_local_recruitment_number as execute

    return execute(actor, candidate_id, recruitment_number=recruitment_number)


def simulate_local_contract_receipt(actor, onboarding_id, *, signed):
    from .use_cases.local_onboarding_account import simulate_local_contract_receipt as execute

    return execute(actor, onboarding_id, signed=signed)


def simulate_local_contract_launch(actor, onboarding_id, *, action):
    from .use_cases.local_onboarding_account import simulate_local_contract_launch as execute

    return execute(actor, onboarding_id, action=action)


def request_direct_onboarding_contract(onboarding_id, *, followup_only=False):
    from django.db import transaction

    from .tasks import process_direct_onboarding_contract_task

    def publish():
        try:
            if followup_only:
                process_direct_onboarding_contract_task.delay(onboarding_id, followup_only=True)
            else:
                process_direct_onboarding_contract_task.delay(onboarding_id)
        except Exception:
            import logging

            logging.getLogger("modules.hr.onboarding").warning(
                "onboarding_contract onboarding_id=%s step=publish followup_only=%s result=failed",
                onboarding_id,
                followup_only,
            )

    transaction.on_commit(publish)


def recover_direct_contract(actor, onboarding_id, **request):
    from .use_cases.direct_onboarding_contract import recover_direct_contract as execute

    return execute(actor, onboarding_id, **request)


def approve_direct_contract_retry(actor, onboarding_id, **request):
    from .use_cases.direct_onboarding_contract import approve_direct_contract_retry as execute

    return execute(actor, onboarding_id, **request)


def retry_terminal_direct_contract(actor, onboarding_id, **request):
    from .use_cases.direct_onboarding_contract import retry_terminal_direct_contract as execute

    return execute(actor, onboarding_id, **request)


def process_direct_onboarding_contract(onboarding_id, *, followup_only=False):
    from .use_cases.direct_onboarding_contract import process_direct_onboarding_contract as execute

    return execute(onboarding_id, followup_only=followup_only)


def queue_direct_contract_followups():
    from .use_cases.direct_onboarding_contract import queue_direct_contract_followups as execute

    return execute()


def request_onboarding_company_account(actor, onboarding_id):
    from .use_cases.onboarding_company_account import request_onboarding_company_account as execute

    return execute(actor, onboarding_id)


def process_onboarding_account(pk):
    from .use_cases.onboarding_company_account import process_onboarding_account as execute

    return execute(pk)


def recover_onboarding_account_requests():
    from .use_cases.onboarding_company_account import recover_onboarding_account_requests as execute

    return execute()


def bind_onboarding_feishu_account(onboarding_id, **identity):
    from .use_cases.onboarding_feishu_activation import bind_onboarding_feishu_account as execute

    return execute(onboarding_id, **identity)


def enqueue_activation_for_feishu_event(**identity):
    from .use_cases.onboarding_feishu_activation import (
        enqueue_activation_for_feishu_event as execute,
    )

    return execute(**identity)


def poll_onboarding_feishu_activation():
    from .use_cases.onboarding_feishu_activation import poll_onboarding_feishu_activation as execute

    return execute()


def verify_onboarding_feishu_activation(onboarding_id):
    from .use_cases.onboarding_feishu_activation import (
        verify_onboarding_feishu_activation as execute,
    )

    return execute(onboarding_id)


def process_renewal_signing(renewal_id, **options):
    from .use_cases.renewal_signing import process_renewal_signing as execute

    return execute(renewal_id, **options)


def maintain_renewal_execution():
    from .use_cases.renewal_notifications import maintain_renewal_notifications
    from .use_cases.renewal_signing import maintain_renewal_signing

    maintain_renewal_signing()
    maintain_renewal_notifications()


def manage_renewal_signing(actor, renewal_id, **request):
    from .use_cases.renewal_signing import manage_renewal_signing as execute

    return execute(actor, renewal_id, **request)


def deliver_renewal_notification(pk):
    from .use_cases.renewal_notifications import deliver_renewal_notification as execute

    return execute(pk)


def record_renewal_card_decision(actor, token, decision):
    from .use_cases.renewal_notifications import record_renewal_card_decision as execute

    return execute(actor, token, decision)


def renewal_pdf(actor, renewal_id, **query):
    from .use_cases.renewal_detail import renewal_pdf as execute

    return execute(actor, renewal_id, **query)


def assign_renewal_confirmer(actor, renewal_id, **request):
    from .use_cases.renewal_confirmer import assign_renewal_confirmer as execute

    return execute(actor, renewal_id, **request)


def renewal_confirmer_id(record, person):
    from .use_cases.renewal_notifications import current_manager_id

    return current_manager_id(record, person)


def request_renewal_contract_followup(contract_id):
    from .models import RenewalSigningAttempt
    from .use_cases.renewal_signing import schedule_renewal_signing

    attempt = RenewalSigningAttempt.objects.filter(contract_id=contract_id).first()
    if attempt:
        schedule_renewal_signing(attempt.renewal_id, attempt_id=attempt.pk, followup_only=True)
    return attempt is not None


def renewal_contract_pdf(actor, contract_id, **query):
    from .use_cases.renewal_detail import renewal_contract_pdf as execute

    return execute(actor, contract_id, **query)


def bank_account_storage_ready():
    from .use_cases.person_bank_accounts import bank_account_storage_ready as execute

    return execute()


def apply_personal_information_change(*args, **kwargs):
    from .use_cases.personal_information import apply_personal_information_change as execute

    return execute(*args, **kwargs)


def personal_information_digest(*args, **kwargs):
    from .use_cases.personal_information import personal_information_digest as execute

    return execute(*args, **kwargs)


def reconcile_personal_information_change(*args, **kwargs):
    from .use_cases.personal_information import reconcile_personal_information_change as execute

    return execute(*args, **kwargs)


__all__ += [
    "apply_personal_information_change",
    "bank_account_storage_ready",
    "personal_information_digest",
    "reconcile_personal_information_change",
]


def process_work_experience(job_id, *, provider=None, source_lookup=None):
    from .use_cases.work_experience import process_work_experience as execute

    return execute(job_id, provider=provider, source_lookup=source_lookup)


def backfill_work_experience_page(*, kind, after_id=0, limit=200):
    from .use_cases.work_experience import backfill_work_experience_page as execute

    return execute(kind=kind, after_id=after_id, limit=limit)


def recover_work_experience():
    from .use_cases.work_experience import recover_work_experience as execute

    return execute()


def is_person_in_training_on(person_id: int, day) -> bool:
    """只读判定指定人员在某业务日是否处于有效新人项目培训期内。"""
    from zoneinfo import ZoneInfo

    from django.db.models import Q
    from django.utils import timezone

    from .models import (
        Candidate,
        OnboardingSigningReceipt,
        PendingOnboarding,
        ProjectTrainingEnrollment,
    )

    candidate_ids: set[int] = set()
    source_keys: set[str] = set()
    for details in PendingOnboarding.objects.filter(person_id=person_id).values_list(
        "details", flat=True
    ):
        if not isinstance(details, dict):
            continue
        local_cid = details.get("local_training_candidate_id")
        if type(local_cid) is int:
            candidate_ids.add(local_cid)
        formal_src = details.get("formal_candidate_source")
        if isinstance(formal_src, str) and formal_src.strip():
            source_keys.add(formal_src.strip())
    for key in OnboardingSigningReceipt.objects.filter(onboarding__person_id=person_id).values_list(
        "candidate_source_key", flat=True
    ):
        if isinstance(key, str) and key.strip():
            source_keys.add(key.strip())
    if source_keys:
        candidate_ids.update(
            Candidate.objects.filter(source_key__in=source_keys).values_list("pk", flat=True)
        )
    if not candidate_ids:
        return False
    shanghai = ZoneInfo("Asia/Shanghai")
    enrollments = ProjectTrainingEnrollment.objects.filter(
        candidate_id__in=candidate_ids,
        started_on__lte=day,
    ).exclude(state=ProjectTrainingEnrollment.State.ELIMINATED)
    enrollments = enrollments.filter(Q(deadline_on__isnull=True) | Q(deadline_on__gte=day))
    for enrollment in enrollments:
        if enrollment.state == ProjectTrainingEnrollment.State.PASSED and enrollment.assessed_at:
            assessed_day = timezone.localtime(enrollment.assessed_at, shanghai).date()
            if day > assessed_day:
                continue
        return True
    return False


def apply_offer_compensation_snapshots(records):
    from .use_cases.offer_compensation import apply_offer_compensation_snapshots as execute

    return execute(records)


from .use_cases.certificate_dispatch import (  # noqa: E402
    create_certificate_application as create_certificate_application,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    dispatch_certificate_batch as dispatch_certificate_batch,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    download_certificate_record_pdf as download_certificate_record_pdf,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    evaluate_resignation_certificate_readiness as evaluate_resignation_certificate_readiness,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    get_certificate_batch_detail as get_certificate_batch_detail,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    get_certificate_record_detail as get_certificate_record_detail,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    list_certificate_applications as list_certificate_applications,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    list_certificate_records as list_certificate_records,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    preflight_certificate_batch as preflight_certificate_batch,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    preview_certificate_batch_pdf as preview_certificate_batch_pdf,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    process_certificate_record_delivery as process_certificate_record_delivery,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    query_certificate_delivery_status as query_certificate_delivery_status,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    retry_certificate_delivery as retry_certificate_delivery,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    reverify_certificate_record as reverify_certificate_record,
)
from .use_cases.certificate_dispatch import (  # noqa: E402
    trigger_resignation_certificate_evaluation_api,
)
from .use_cases.certificate_templates import (  # noqa: E402
    create_certificate_baseplate as create_certificate_baseplate,
)
from .use_cases.certificate_templates import (  # noqa: E402
    create_certificate_template as create_certificate_template,
)
from .use_cases.certificate_templates import (  # noqa: E402
    delete_certificate_template_draft as delete_certificate_template_draft,
)
from .use_cases.certificate_templates import (  # noqa: E402
    download_certificate_template_version as download_certificate_template_version,
)
from .use_cases.certificate_templates import (  # noqa: E402
    get_certificate_template_detail as get_certificate_template_detail,
)
from .use_cases.certificate_templates import (  # noqa: E402
    get_certificate_variables as get_certificate_variables,
)
from .use_cases.certificate_templates import (  # noqa: E402
    list_certificate_baseplates as list_certificate_baseplates,
)
from .use_cases.certificate_templates import (  # noqa: E402
    list_certificate_templates as list_certificate_templates,
)
from .use_cases.certificate_templates import (  # noqa: E402
    list_dispatchable_certificate_template_options,
)
from .use_cases.certificate_templates import (  # noqa: E402
    preview_certificate_template_version_pdf as preview_certificate_template_version_pdf,
)
from .use_cases.certificate_templates import (  # noqa: E402
    update_certificate_baseplate_status as update_certificate_baseplate_status,
)
from .use_cases.certificate_templates import (  # noqa: E402
    update_certificate_template as update_certificate_template,
)
from .use_cases.certificate_templates import (  # noqa: E402
    upload_certificate_template_version as upload_certificate_template_version,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    StageARetryableError as StageARetryableError,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    cancel_fadada_contract as cancel_fadada_contract,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    claim_external_fadada_contract as claim_external_fadada_contract,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    dispatch_contract_batch as dispatch_contract_batch,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    get_contract_batch_detail as get_contract_batch_detail,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    get_contract_signing_url as get_contract_signing_url,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    list_contract_batches as list_contract_batches,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    list_dispatchable_contract_template_options as list_dispatchable_contract_template_options,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    mark_contract_dispatch_item_stage_a_failed as mark_contract_dispatch_item_stage_a_failed,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    preflight_contract_batch as preflight_contract_batch,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    preview_contract_batch_pdf as preview_contract_batch_pdf,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    process_contract_dispatch_item as process_contract_dispatch_item,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    process_word_pdf_contract_followup as process_word_pdf_contract_followup,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    queue_auto_dispatch_word_pdf_contracts as queue_auto_dispatch_word_pdf_contracts,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    queue_word_pdf_contract_followups as queue_word_pdf_contract_followups,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    request_word_pdf_contract_followup as request_word_pdf_contract_followup,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    resolve_contract_batch_people as resolve_contract_batch_people,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    retry_contract_batch_item as retry_contract_batch_item,
)
from .use_cases.contract_batch_dispatch import (  # noqa: E402
    rollback_contract_batch_item_source as rollback_contract_batch_item_source,
)
from .use_cases.contract_company_resolution import (  # noqa: E402
    resolve_contract_company_for_event as resolve_contract_company_for_event,
)
from .use_cases.contract_company_resolution import (  # noqa: E402
    validate_template_fixed_company_consistency as validate_template_fixed_company_consistency,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    batch_backfill_historical_contracts as batch_backfill_historical_contracts,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    batch_create_social_security_confirmations as batch_create_social_security_confirmations,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    compute_intern_probation_deduction as compute_intern_probation_deduction,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    create_intern_retention_draft as create_intern_retention_draft,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    create_social_security_confirmation as create_social_security_confirmation,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    dispatch_cross_company_resign as dispatch_cross_company_resign,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    dispatch_cross_company_resign_batch as dispatch_cross_company_resign_batch,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_contract_scenario_options as list_contract_scenario_options,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_intern_retention_drafts as list_intern_retention_drafts,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_missing_main_contracts as list_missing_main_contracts,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_part_time_exception_requests as list_part_time_exception_requests,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_person_contracts_for_scenarios as list_person_contracts_for_scenarios,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    list_social_security_confirmations as list_social_security_confirmations,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    preflight_cross_company_resign as preflight_cross_company_resign,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    preflight_cross_company_resign_batch as preflight_cross_company_resign_batch,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    resolve_contract_company_api as resolve_contract_company_api,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    review_part_time_exception_request as review_part_time_exception_request,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    submit_part_time_exception_requests as submit_part_time_exception_requests,
)
from .use_cases.contract_scenarios import (  # noqa: E402
    update_intern_retention_draft as update_intern_retention_draft,
)
from .use_cases.school_documents import (  # noqa: E402
    download_school_document_file as download_school_document_file,
)
from .use_cases.school_documents import (  # noqa: E402
    list_school_documents as list_school_documents,
)
from .use_cases.school_documents import (  # noqa: E402
    update_school_document_seal as update_school_document_seal,
)
from .use_cases.school_documents import (  # noqa: E402
    upload_school_document as upload_school_document,
)

__all__ += [
    "list_certificate_baseplates",
    "create_certificate_baseplate",
    "update_certificate_baseplate_status",
    "get_certificate_variables",
    "list_certificate_templates",
    "list_dispatchable_certificate_template_options",
    "get_certificate_template_detail",
    "create_certificate_template",
    "upload_certificate_template_version",
    "update_certificate_template",
    "delete_certificate_template_draft",
    "preview_certificate_template_version_pdf",
    "download_certificate_template_version",
    "list_certificate_applications",
    "create_certificate_application",
    "preflight_certificate_batch",
    "preview_certificate_batch_pdf",
    "dispatch_certificate_batch",
    "get_certificate_batch_detail",
    "process_certificate_record_delivery",
    "list_certificate_records",
    "get_certificate_record_detail",
    "download_certificate_record_pdf",
    "query_certificate_delivery_status",
    "retry_certificate_delivery",
    "reverify_certificate_record",
    "evaluate_resignation_certificate_readiness",
    "trigger_resignation_certificate_evaluation_api",
    "list_school_documents",
    "upload_school_document",
    "update_school_document_seal",
    "download_school_document_file",
    "resolve_contract_company_for_event",
    "validate_template_fixed_company_consistency",
    "resolve_contract_company_api",
    "list_contract_scenario_options",
    "preflight_cross_company_resign",
    "dispatch_cross_company_resign",
    "preflight_cross_company_resign_batch",
    "dispatch_cross_company_resign_batch",
    "batch_create_social_security_confirmations",
    "compute_intern_probation_deduction",
    "list_intern_retention_drafts",
    "create_intern_retention_draft",
    "update_intern_retention_draft",
    "submit_part_time_exception_requests",
    "list_part_time_exception_requests",
    "list_person_contracts_for_scenarios",
    "review_part_time_exception_request",
    "batch_backfill_historical_contracts",
    "list_missing_main_contracts",
    "create_social_security_confirmation",
    "list_social_security_confirmations",
    "apply_offer_compensation_snapshots",
    "StageARetryableError",
    "preflight_contract_batch",
    "preview_contract_batch_pdf",
    "dispatch_contract_batch",
    "list_contract_batches",
    "list_dispatchable_contract_template_options",
    "mark_contract_dispatch_item_stage_a_failed",
    "get_contract_batch_detail",
    "claim_external_fadada_contract",
    "get_contract_signing_url",
    "cancel_fadada_contract",
    "resolve_contract_batch_people",
    "retry_contract_batch_item",
    "rollback_contract_batch_item_source",
    "process_contract_dispatch_item",
    "process_word_pdf_contract_followup",
    "request_word_pdf_contract_followup",
    "queue_word_pdf_contract_followups",
    "queue_auto_dispatch_word_pdf_contracts",
    "PersonManagerSyncError",
    "cli_download_command",
    "cli_operations",
    "cli_read",
    "cli_sensitive_authorize_plan",
    "cli_sensitive_execute",
    "cli_sensitive_prepare",
    "cli_sensitive_preview",
    "cli_sensitive_result",
    "cli_upload_command",
    "cli_upload_command_result",
    "cli_upload_command_with_reference",
    "cli_upload_result_from_reference",
    "cli_write",
    "cli_write_result",
    "contract_template_blocker",
    "is_person_in_training_on",
    "employment_type_display",
    "normalize_onboarding_employment_type",
    "require_people_admin",
    "resolve_contract_type",
    "apply_payroll_monthly_cost_label",
    "apply_payroll_monthly_cost_labels_batch",
    "effective_monthly_cost_labels_for_pricing",
    "auto_initialize_person_payroll_bank_card",
    "is_cmb_bank_name",
    "payroll_trial_person_meta",
    "person_payroll_bank_cards",
    "reveal_person_payroll_bank_card_number",
    "switch_person_payroll_bank_card",
    "sync_person_fields_from_verified_facts",
    "update_person_manager_for_project_transfer",
    "update_person_manager_for_rest_resume",
    "validate_person_manager_for_project_transfer",
    "get_contract_template_variables",
    "list_contract_templates",
    "get_contract_template_detail",
    "create_contract_template",
    "upload_contract_template_version",
    "update_contract_template",
    "delete_contract_template_draft",
    "download_contract_template_version",
    "preview_contract_template_version_pdf",
    "list_contract_dispatch_rules",
    "create_contract_dispatch_rule",
    "update_contract_dispatch_rule",
    "toggle_contract_dispatch_rule",
    "simulate_contract_dispatch_rule",
    "list_contract_signing_entities",
    "create_contract_signing_entity",
    "update_contract_signing_entity",
    "verify_contract_signing_entity",
    "resolve_person_contact_identity",
    "resolve_people_contact_identities",
    "sync_person_identity_from_hr",
    "scan_or_backfill_person_identities",
    "reveal_person_sensitive_dossier",
    "reveal_person_bank_account",
    "reveal_submitted_material_sensitive",
    "delete_unlinked_onboarding_material",
]
