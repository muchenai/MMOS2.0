"""外部集成公开入口；既有 OAuth 适配契约显式导出。"""

from .adapters import trial_resource_capabilities
from .dto.finance_approval_source import FinanceApprovalSource, FinanceApprovalSourceError
from .feishu.finance_approval_channel import check_finance_approval_observation_config
from .feishu.oauth_client import AUTHORIZE_URL, FeishuError, FeishuOAuthClient
from .feishu.payroll_approval import (
    read_payroll_terminal_approval as read_payroll_terminal_approval,
)
from .feishu.project_master_client import ProjectMasterSyncError
from .feishu.recruitment_client import RecruitmentDeliveryError
from .use_cases.approval_display import (
    approval_display_attachment as approval_display_attachment,
)
from .use_cases.approval_display import (
    approval_display_detail,
    approval_display_page,
    approval_display_references,
    approved_attendance_display_records,
    approved_resignation_approval_dates,
    rematch_approval_display,
)
from .use_cases.approval_display_metadata import (
    enrich_approval_display,
    queue_approval_display_reads,
)
from .use_cases.approval_display_sync import (
    sync_hr_approval_instances,
    sync_hr_approvals,
    sync_outing_approval_instances,
)
from .use_cases.approval_inbox import receive_approval_request
from .use_cases.approval_instances import (
    apply_feishu_approval_instance,
    normalize_approval_instance,
)
from .use_cases.approval_mappings import (
    approval_target_mappings,
    approval_targets_match_evidence,
    save_approval_target_mapping,
)
from .use_cases.approval_observation import (
    check_approval_observation_config,
    observe_approval_event,
    verify_salary_approval,
)
from .use_cases.approval_processing import (
    process_approval_inbox_event,
    process_due_approval_changes,
)
from .use_cases.approval_recovery import recover_approval_events
from .use_cases.avatars import (
    avatar_backfill_scope,
    login_avatar_status,
    open_avatar,
    person_avatar_urls,
    queue_grant_avatar,
    queue_login_avatar,
    queue_person_avatars,
    refresh_avatars,
)
from .use_cases.contract_fields import (
    CONTRACT_FIELDS,
    KNOWN_SOURCE_MAPPING,
    filter_contract_fields,
    validate_contract_mapping,
)
from .use_cases.contract_fields import field_status as contract_field_status
from .use_cases.controlled_files import (
    download_file,
    file_info,
    upload_file,
    upload_social_security_receipt,
    validate_file_reference,
)
from .use_cases.directory_accounts import preview_directory_accounts, provision_directory_accounts
from .use_cases.directory_confirmation import cancel_directory_import, confirm_directory_import
from .use_cases.directory_execution import execute_directory_import
from .use_cases.directory_mappings import directory_mappings, save_directory_mapping
from .use_cases.directory_queries import directory_batch, directory_items, recent_directory_batches
from .use_cases.directory_recovery import recover_directory_imports
from .use_cases.directory_resolution import preflight_directory_import, resolve_directory_sync_item
from .use_cases.directory_review import (
    build_directory_preview,
    confirm_directory_accounts,
    confirm_directory_batch,
    request_directory_sync,
    resolve_directory_department,
    resolve_directory_item,
)
from .use_cases.directory_snapshot import (
    read_directory_preview,
    recover_directory_previews,
    request_directory_preview,
)
from .use_cases.employment_sync import sync_feishu_employment
from .use_cases.fadada_callback import receive_callback as receive_fadada_callback
from .use_cases.finance_approval_history import (
    process_part_time_history_sync,
    recover_part_time_history_sync,
    start_part_time_history_sync,
)
from .use_cases.finance_approval_reads import (
    observe_finance_approval_event,
    process_finance_approval_read_job,
    recover_finance_approval_reads,
    retry_finance_approval_read,
)
from .use_cases.finance_approval_records import (
    finance_approval_connection,
    finance_approval_detail,
    finance_approval_records,
)
from .use_cases.finance_approval_source import (
    read_finance_approval_snapshot,
    read_finance_approval_source,
)
from .use_cases.finance_approval_summary import finance_approval_payment_summary
from .use_cases.finance_part_time_snapshot import part_time_source_snapshot
from .use_cases.historical_person_source import (
    historical_person_source_configured,
    link_verified_feishu_mapping,
    lookup_historical_person_source,
)
from .use_cases.holiday_calendar import (
    HolidayCalendarError,
    fetch_holiday_calendar,
    validate_holiday_year,
)
from .use_cases.hr_app_migration import prepare_hr_application
from .use_cases.hr_approval_definitions import hr_approval_definitions
from .use_cases.login_mapping_reconciliation import reconcile_login_mappings
from .use_cases.outing_approval import (
    outing_detail,
    outing_page,
    preview_outing,
    rematch_outing_approval,
    retry_outing_read,
    submit_outing,
    sync_outing_approvals,
)
from .use_cases.outing_pilot import (
    advance_outing_test,
    outing_test_requests,
    preview_outing_test,
    queue_due_outing_tests,
    refresh_outing_test,
    start_outing_test,
)
from .use_cases.person_link_access import (
    person_link_people,
    person_link_status,
    verified_hr_account_person_ids,
)
from .use_cases.personal_attendance import (
    can_refresh_personal_attendance,
    clocked_person_days,
    monthly_attendance_approval_summary,
    person_all_clocked_days,
    person_month_clocked_days,
    personal_attendance,
    refresh_personal_attendance,
    refresh_personal_attendance_for_payroll,
)
from .use_cases.personal_attendance_schedule import (
    read_daily_personal_attendance,
    read_monthly_personal_attendance,
    recover_daily_personal_attendance,
    recover_monthly_personal_attendance,
    schedule_daily_personal_attendance,
    schedule_monthly_personal_attendance,
)
from .use_cases.personnel_source import (
    download_personnel_project_education_attachment,
    personnel_project_education_attachments,
    personnel_project_profile_fields,
    personnel_project_profile_fields_by_person,
    personnel_snapshot_employment_types,
    personnel_snapshot_resignation_dates,
    personnel_source_snapshot,
    refresh_personnel_source,
    sync_all_personnel_sources,
)
from .use_cases.personnel_source_preflight import (
    check_personnel_source,
    read_all_personnel_records,
    read_personnel_record,
)
from .use_cases.requirement_files import (
    bind_requirement_files as bind_requirement_files,
)
from .use_cases.requirement_files import (
    list_requirement_files as list_requirement_files,
)
from .use_cases.requirement_files import (
    read_requirement_file as read_requirement_file,
)
from .use_cases.requirement_files import (
    recognize_requirement_images as recognize_requirement_images,
)
from .use_cases.requirement_files import (
    stage_requirement_file as stage_requirement_file,
)
from .use_cases.sso_person_mapping import (
    SsoMappingSyncResult,
    backfill_person_mappings_from_sso,
    sync_person_mapping_from_sso,
)
from .use_cases.sync_configuration import directory_configs
from .use_cases.sync_initialization import initialize_directory_config
from .use_cases.trial_resource_dispatch import (
    dispatch_trial_resource_request,
    recover_trial_resource_dispatches,
    schedule_trial_resource_dispatch,
)
from .use_cases.trial_resource_inbox import ingest_verified_trial_resource_event
from .use_cases.trial_resource_processing import (
    RetryableInboxProcessingError,
    mark_trial_resource_inbox_retry_exhausted,
    process_trial_resource_inbox_event,
    recover_trial_resource_inbox_events,
)
from .work_experience_provider import ResumeError as ResumeError
from .work_experience_provider import experience_provider as experience_provider
from .work_experience_provider import inspect_resume_metadata as inspect_resume_metadata

__all__ = [
    "avatar_backfill_scope",
    "login_avatar_status",
    "open_avatar",
    "person_avatar_urls",
    "queue_grant_avatar",
    "queue_login_avatar",
    "queue_person_avatars",
    "refresh_avatars",
    "read_finance_approval_snapshot",
    "check_finance_approval_observation_config",
    "FinanceApprovalSource",
    "FinanceApprovalSourceError",
    "read_finance_approval_source",
    "historical_person_source_configured",
    "link_verified_feishu_mapping",
    "lookup_historical_person_source",
    "HolidayCalendarError",
    "fetch_holiday_calendar",
    "validate_holiday_year",
    "sync_feishu_employment",
    "person_link_people",
    "person_link_status",
    "check_personnel_source",
    "read_all_personnel_records",
    "read_personnel_record",
    "download_personnel_project_education_attachment",
    "personnel_project_education_attachments",
    "personnel_project_profile_fields",
    "personnel_project_profile_fields_by_person",
    "personnel_snapshot_employment_types",
    "personnel_snapshot_resignation_dates",
    "personnel_source_snapshot",
    "refresh_personnel_source",
    "sync_all_personnel_sources",
    "personal_attendance",
    "monthly_attendance_approval_summary",
    "clocked_person_days",
    "person_all_clocked_days",
    "person_month_clocked_days",
    "verified_hr_account_person_ids",
    "refresh_personal_attendance",
    "can_refresh_personal_attendance",
    "read_daily_personal_attendance",
    "recover_daily_personal_attendance",
    "schedule_daily_personal_attendance",
    "read_monthly_personal_attendance",
    "recover_monthly_personal_attendance",
    "schedule_monthly_personal_attendance",
    "prepare_hr_application",
    "SsoMappingSyncResult",
    "sync_person_mapping_from_sso",
    "backfill_person_mappings_from_sso",
    "reconcile_login_mappings",
    "approval_display_detail",
    "approval_display_page",
    "approval_display_references",
    "approved_attendance_display_records",
    "approved_resignation_approval_dates",
    "rematch_approval_display",
    "hr_approval_definitions",
    "outing_detail",
    "outing_page",
    "preview_outing",
    "rematch_outing_approval",
    "retry_outing_read",
    "submit_outing",
    "sync_outing_approvals",
    "advance_outing_test",
    "outing_test_requests",
    "preview_outing_test",
    "queue_due_outing_tests",
    "refresh_outing_test",
    "start_outing_test",
    "enrich_approval_display",
    "queue_approval_display_reads",
    "sync_outing_approval_instances",
    "sync_hr_approval_instances",
    "sync_hr_approvals",
    "approval_target_mappings",
    "approval_targets_match_evidence",
    "save_approval_target_mapping",
    "recover_approval_events",
    "process_approval_inbox_event",
    "process_due_approval_changes",
    "receive_approval_request",
    "receive_fadada_callback",
    "check_approval_observation_config",
    "observe_approval_event",
    "verify_salary_approval",
    "directory_configs",
    "initialize_directory_config",
    "preview_directory_accounts",
    "provision_directory_accounts",
    "confirm_directory_import",
    "cancel_directory_import",
    "execute_directory_import",
    "recover_directory_imports",
    "download_file",
    "file_info",
    "upload_file",
    "validate_file_reference",
    "build_directory_preview",
    "confirm_directory_batch",
    "confirm_directory_accounts",
    "directory_batch",
    "directory_items",
    "resolve_directory_sync_item",
    "preflight_directory_import",
    "request_directory_preview",
    "read_directory_preview",
    "recover_directory_previews",
    "directory_mappings",
    "save_directory_mapping",
    "recent_directory_batches",
    "request_directory_sync",
    "resolve_directory_department",
    "resolve_directory_item",
    "AUTHORIZE_URL",
    "FeishuError",
    "FeishuOAuthClient",
    "apply_feishu_approval_instance",
    "normalize_approval_instance",
    "trial_resource_capabilities",
    "dispatch_trial_resource_request",
    "schedule_trial_resource_dispatch",
    "recover_trial_resource_dispatches",
    "ingest_verified_trial_resource_event",
    "RetryableInboxProcessingError",
    "process_trial_resource_inbox_event",
    "mark_trial_resource_inbox_retry_exhausted",
    "recover_trial_resource_inbox_events",
]

from .dto.project_tables import (
    ATTENDANCE_COLUMNS,
    OUTPUT_COLUMNS,
    ProjectTableDeletionEvidence,
    ProjectTableLocator,
    ProjectTableRow,
    ProjectTableSnapshot,
    ProjectTableSourceError,
)
from .use_cases.output_source_options import (
    project_table_source_options,
    resolve_project_output_source,
)
from .use_cases.project_tables import (
    inspect_project_output_file,
    project_table_source_reference,
    read_project_table_source,
    resolve_project_table_source,
    verify_project_table_records,
)


def is_project_table_formula(value):
    """Identify formula text consistently for adapter and business validation."""
    from .use_cases.project_tables import _formula_text

    return _formula_text(value)


__all__ += [
    "ProjectTableSourceError",
    "OUTPUT_COLUMNS",
    "ProjectTableDeletionEvidence",
    "ProjectTableLocator",
    "ProjectTableRow",
    "ProjectTableSnapshot",
    "verify_project_table_records",
    "resolve_project_table_source",
    "project_table_source_options",
    "resolve_project_output_source",
    "project_table_source_reference",
    "read_project_table_source",
    "is_project_table_formula",
    "inspect_project_output_file",
]


__all__ += ["ATTENDANCE_COLUMNS"]


def attendance_source_columns() -> tuple[str, ...]:
    from .dto.project_tables import ATTENDANCE_SOURCE_COLUMNS

    return ATTENDANCE_SOURCE_COLUMNS


def attendance_header_error_columns(missing_fields: tuple[str, ...]) -> list[str]:
    from string import ascii_uppercase

    from .dto.project_tables import ATTENDANCE_SOURCE_FIELDS

    # The internal attendance projection also has a wage-days field absent from the sheet.
    return [
        ascii_uppercase[index]
        for index, name in enumerate(ATTENDANCE_SOURCE_FIELDS)
        if name in missing_fields
    ]


def hr_approval_codes_snapshot() -> dict[str, str]:
    """只读返回当前生效的飞书人事/考勤审批定义代码映射（含环境覆盖）。"""
    from .feishu.approval_field_mapping import DISPLAY_MAPPINGS

    return {key: mapping.approval_code for key, mapping in DISPLAY_MAPPINGS.items()}


def read_attendance_sheet_source(locator):
    from .use_cases.attendance_sheet import read_attendance_sheet_source as execute

    return execute(locator)


def inspect_attendance_sheet_structure(locator, *, transport=None):
    from .use_cases.attendance_sheet import inspect_attendance_sheet_structure as execute

    return execute(locator, transport=transport)


__all__ += [
    "attendance_header_error_columns",
    "attendance_source_columns",
    "hr_approval_codes_snapshot",
    "read_attendance_sheet_source",
    "inspect_attendance_sheet_structure",
    "refresh_personal_attendance_for_payroll",
]


def capture_project_group_audience(*args, **kwargs):
    from .use_cases.project_group_configuration import capture_project_group_audience as execute

    return execute(*args, **kwargs)


def project_group_configurations(*args, **kwargs):
    from .use_cases.project_group_configuration import project_group_configurations as execute

    return execute(*args, **kwargs)


def project_group_configuration_options(*args, **kwargs):
    from .use_cases.project_group_configuration import (
        project_group_configuration_options as execute,
    )

    return execute(*args, **kwargs)


def update_project_group_configuration(*args, **kwargs):
    from .use_cases.project_group_configuration import update_project_group_configuration as execute

    return execute(*args, **kwargs)


__all__ += [
    "capture_project_group_audience",
    "project_group_configurations",
    "project_group_configuration_options",
    "update_project_group_configuration",
]


def schedule_project_group_creation(*args, **kwargs):
    from .use_cases.project_groups import schedule_project_group_creation as execute

    return execute(*args, **kwargs)


def project_group_result(*args, **kwargs):
    from .use_cases.project_groups import project_group_result as execute

    return execute(*args, **kwargs)


def execute_project_group_creation(*args, **kwargs):
    from .use_cases.project_groups import execute_project_group_creation as execute

    return execute(*args, **kwargs)


def project_group_summaries(*args, **kwargs):
    from .use_cases.project_groups import project_group_summaries as execute

    return execute(*args, **kwargs)


def resume_disabled_project_group_creation(*args, **kwargs):
    from .use_cases.project_groups import resume_disabled_project_group_creation as execute

    return execute(*args, **kwargs)


def resume_project_group_creation(*args, **kwargs):
    from .use_cases.project_groups import resume_project_group_creation as execute

    return execute(*args, **kwargs)


def recover_project_group_deliveries(*args, **kwargs):
    from .use_cases.project_groups import recover_project_group_deliveries as execute

    return execute(*args, **kwargs)


def reconcile_project_group_results(*args, **kwargs):
    from .use_cases.project_groups import reconcile_project_group_results as execute

    return execute(*args, **kwargs)


__all__ += [
    "schedule_project_group_creation",
    "project_group_result",
    "execute_project_group_creation",
    "project_group_summaries",
    "resume_disabled_project_group_creation",
    "resume_project_group_creation",
    "recover_project_group_deliveries",
    "reconcile_project_group_results",
]


def verify_approval_execution_event(event_id):
    from .use_cases.approval_execution_policy import verify_approval_execution_event as execute

    return execute(event_id)


def approval_execution_configurations(*args, **kwargs):
    from .use_cases.approval_execution_policy import approval_execution_configurations as execute

    return execute(*args, **kwargs)


def save_approval_execution_configuration(*args, **kwargs):
    from .use_cases.approval_execution_policy import (
        save_approval_execution_configuration as execute,
    )

    return execute(*args, **kwargs)


def approval_execution_preflight(*args, **kwargs):
    from .use_cases.approval_execution_policy import approval_execution_preflight as execute

    return execute(*args, **kwargs)


def approval_execution_targets(*args, **kwargs):
    from .use_cases.approval_execution_policy import approval_execution_targets as execute

    return execute(*args, **kwargs)


def retry_approval_execution(*args, **kwargs):
    from .use_cases.approval_execution_policy import retry_approval_execution as execute

    return execute(*args, **kwargs)


def approval_execution_jobs(*args, **kwargs):
    from .use_cases.approval_execution_policy import approval_execution_jobs as execute

    return execute(*args, **kwargs)


def verify_approval_execution_retry(*args, **kwargs):
    from .use_cases.approval_execution_policy import verify_approval_execution_retry as execute

    return execute(*args, **kwargs)


def queue_approval_execution_observation(*args, **kwargs):
    from .use_cases.approval_execution import queue_approval_execution_observation as execute

    return execute(*args, **kwargs)


def enqueue_approval_execution_job(*args, **kwargs):
    from .use_cases.approval_execution import enqueue_approval_execution_job as execute

    return execute(*args, **kwargs)


def execute_approval_execution_job(*args, **kwargs):
    from .use_cases.approval_execution import execute_approval_execution_job as execute

    return execute(*args, **kwargs)


def recover_approval_execution_jobs(*args, **kwargs):
    from .use_cases.approval_execution import recover_approval_execution_jobs as execute

    return execute(*args, **kwargs)


def scan_approval_execution_instances(*args, **kwargs):
    from .use_cases.approval_execution import scan_approval_execution_instances as execute

    return execute(*args, **kwargs)


def backfill_recent_approval_execution_instances(*args, **kwargs):
    from .use_cases.approval_execution import (
        backfill_recent_approval_execution_instances as execute,
    )

    return execute(*args, **kwargs)


__all__ += [
    "verify_approval_execution_event",
    "verify_approval_execution_retry",
    "approval_execution_configurations",
    "save_approval_execution_configuration",
    "approval_execution_preflight",
    "approval_execution_targets",
    "approval_execution_jobs",
    "retry_approval_execution",
    "queue_approval_execution_observation",
    "enqueue_approval_execution_job",
    "execute_approval_execution_job",
    "recover_approval_execution_jobs",
    "scan_approval_execution_instances",
    "backfill_recent_approval_execution_instances",
]


def create_person_link_preview(actor, *, person_ids, profiles, idempotency_key):
    from .use_cases.person_link_preview import create_person_link_preview as execute

    return execute(actor, person_ids=person_ids, profiles=profiles, idempotency_key=idempotency_key)


def read_person_link_preview(batch_id):
    from .use_cases.person_link_preview import read_person_link_preview as execute

    return execute(batch_id)


def person_link_preview_detail(actor, batch_id):
    from .use_cases.person_link_preview import person_link_preview_detail as execute

    return execute(actor, batch_id)


def person_link_preview_items(actor, batch_id, *, offset=0, limit=20):
    from .use_cases.person_link_preview import person_link_preview_items as execute

    return execute(actor, batch_id, offset=offset, limit=limit)


__all__ += [
    "create_person_link_preview",
    "read_person_link_preview",
    "person_link_preview_detail",
    "person_link_preview_items",
]


def confirm_person_link_preview(actor, batch_id, *, version, item_ids, idempotency_key):
    from .use_cases.person_link_execution import confirm_person_link_preview as execute

    return execute(
        actor, batch_id, version=version, item_ids=item_ids, idempotency_key=idempotency_key
    )


def execute_person_link_batch(batch_id):
    from .use_cases.person_link_execution import execute_person_link_batch as execute

    return execute(batch_id)


def person_link_history(actor, person_id, *, offset=0, limit=20):
    from .use_cases.person_link_execution import person_link_history as execute

    return execute(actor, person_id, offset=offset, limit=limit)


__all__ += ["confirm_person_link_preview", "execute_person_link_batch", "person_link_history"]


def refresh_person_link_approvals(item_id: int) -> None:
    from .use_cases.person_link_refresh import refresh_person_link_approvals as execute

    execute(item_id)


__all__ += ["refresh_person_link_approvals"]


def apply_confirmed_directory_person(actor, item_id):
    from .use_cases.directory_mappings import apply_confirmed_directory_person as execute

    return execute(actor, item_id)


__all__ += ["apply_confirmed_directory_person"]


__all__ += [
    "finance_approval_records",
    "finance_approval_payment_summary",
    "finance_approval_connection",
    "finance_approval_detail",
    "observe_finance_approval_event",
    "retry_finance_approval_read",
    "process_finance_approval_read_job",
    "recover_finance_approval_reads",
]


def finance_approval_attachment(actor, record_id, attachment_index):
    from .use_cases.finance_approval_downloads import finance_approval_attachment as execute

    return execute(actor, record_id, attachment_index)


def finance_original_conversion_evidence(actor):
    from .use_cases.finance_conversion_evidence import (
        finance_original_conversion_evidence as execute,
    )

    return execute(actor)


__all__ += ["finance_original_conversion_evidence"]


def initialize_finance_approval_config(actor, *, login_user_id, company_id=None, apply=False):
    from .use_cases.finance_approval_setup import initialize_finance_approval_config as execute

    return execute(actor, login_user_id=login_user_id, company_id=company_id, apply=apply)


def check_finance_approval_readiness():
    from .use_cases.finance_approval_configuration import (
        check_finance_approval_readiness as execute,
    )

    return execute()


__all__ += ["initialize_finance_approval_config", "check_finance_approval_readiness"]


def list_finance_payment_targets(actor, *, search="", offset=0, limit=50):
    from .use_cases.finance_payment_targets import list_finance_payment_targets as execute

    return execute(actor, search=search, offset=offset, limit=limit)


def finance_payment_target(actor, record_id, *, lock=False):
    from .use_cases.finance_payment_targets import finance_payment_target as execute

    return execute(actor, record_id, lock=lock)


__all__ += ["list_finance_payment_targets", "finance_payment_target"]


def finance_approval_link_facts(actor, record_ids):
    from .use_cases.finance_approval_links import finance_approval_link_facts as execute

    return execute(actor, record_ids)


__all__ += ["finance_approval_link_facts"]


def authorize_contract(actor, code):
    from .use_cases.contract_access import authorize_contract as execute

    return execute(actor, code)


__all__ += ["authorize_contract"]

__all__ += [
    "CONTRACT_FIELDS",
    "KNOWN_SOURCE_MAPPING",
    "contract_field_status",
    "filter_contract_fields",
    "validate_contract_mapping",
]


def configure_contract_source(*args, **kwargs):
    from .use_cases.contract_configuration import configure_contract_source as execute

    return execute(*args, **kwargs)


__all__ += ["configure_contract_source"]


def contract_sync_plan_binding(actor, source_id, *, lock=False):
    from .use_cases.contract_sync import contract_sync_plan_binding as execute

    return execute(actor, source_id, lock=lock)


__all__ += ["contract_sync_plan_binding"]


def request_contract_sync(*args, **kwargs):
    from .use_cases.contract_sync import request_contract_sync as execute

    return execute(*args, **kwargs)


def claim_contract_sync(*args, **kwargs):
    from .use_cases.contract_sync import claim_contract_sync as execute

    return execute(*args, **kwargs)


def retry_contract_sync(*args, **kwargs):
    from .use_cases.contract_sync import retry_contract_sync as execute

    return execute(*args, **kwargs)


__all__ += ["request_contract_sync", "claim_contract_sync", "retry_contract_sync"]


def provision_contract_source(*args, **kwargs):
    from .use_cases.contract_configuration import provision_contract_source as execute

    return execute(*args, **kwargs)


__all__ += ["provision_contract_source"]


def publish_contract_sync_row(*args, **kwargs):
    from .use_cases.contract_sync import publish_contract_sync_row as execute

    return execute(*args, **kwargs)


def record_contract_sync_error(*args, **kwargs):
    from .use_cases.contract_sync import record_contract_sync_error as execute

    return execute(*args, **kwargs)


def finish_contract_sync(*args, **kwargs):
    from .use_cases.contract_sync import finish_contract_sync as execute

    return execute(*args, **kwargs)


__all__ += ["publish_contract_sync_row", "record_contract_sync_error", "finish_contract_sync"]


def execute_contract_sync(*args, **kwargs):
    from .use_cases.contract_sync import execute_contract_sync as execute

    return execute(*args, **kwargs)


__all__ += ["execute_contract_sync"]


def schedule_contract_syncs(*args, **kwargs):
    from .use_cases.contract_sync import schedule_contract_syncs as execute

    return execute(*args, **kwargs)


def recover_contract_syncs(*args, **kwargs):
    from .use_cases.contract_sync import recover_contract_syncs as execute

    return execute(*args, **kwargs)


__all__ += ["schedule_contract_syncs", "recover_contract_syncs"]


def get_contract_sync_status(*args, **kwargs):
    from .use_cases.contract_sync import get_contract_sync_status as execute

    return execute(*args, **kwargs)


__all__ += ["get_contract_sync_status"]


def list_contract_sources(*args, **kwargs):
    from .use_cases.contract_configuration import list_contract_sources as execute

    return execute(*args, **kwargs)


__all__ += ["list_contract_sources"]


def delete_contract_source(*args, **kwargs):
    from .use_cases.contract_configuration import delete_contract_source as execute

    return execute(*args, **kwargs)


__all__ += ["delete_contract_source"]


def preflight_contract_source(*args, **kwargs):
    from .use_cases.contract_configuration import preflight_contract_source as execute

    return execute(*args, **kwargs)


__all__ += ["preflight_contract_source"]


def list_contract_sync_sources(*args, **kwargs):
    from .use_cases.contract_sync import list_contract_sync_sources as execute

    return execute(*args, **kwargs)


def list_contract_sync_jobs(*args, **kwargs):
    from .use_cases.contract_sync import list_contract_sync_jobs as execute

    return execute(*args, **kwargs)


__all__ += ["list_contract_sync_sources", "list_contract_sync_jobs"]


def contract_configuration_companies(actor):
    from .use_cases.contract_configuration import contract_configuration_companies as execute

    return execute(actor)


__all__ += ["contract_configuration_companies"]


def contract_capabilities(actor):
    from .use_cases.contract_access import contract_capabilities as execute

    return execute(actor)


__all__ += ["contract_capabilities"]


def contract_source_page(*args, **kwargs):
    from .use_cases.contract_access import contract_source_page as execute

    return execute(*args, **kwargs)


__all__ += ["contract_source_page"]


def contract_sync_jobs_page(*args, **kwargs):
    from .use_cases.contract_sync import contract_sync_jobs_page as execute

    return execute(*args, **kwargs)


def contract_retry_options_page(*args, **kwargs):
    from .use_cases.contract_sync import contract_retry_options_page as execute

    return execute(*args, **kwargs)


__all__ += ["contract_sync_jobs_page", "contract_retry_options_page"]


# Project approval ingestion stays separate from HR/finance application contexts.
def project_incentive_sources(actor):
    from .use_cases.project_incentive_configuration import sources

    return sources(actor)


def create_project_incentive_source(actor, values):
    from .use_cases.project_incentive_configuration import create_source

    return create_source(actor, values)


def update_project_incentive_source(actor, source_id, values):
    from .use_cases.project_incentive_configuration import update_source

    return update_source(actor, source_id, values)


def project_incentive_jobs(actor, **query):
    from .use_cases.project_incentive_jobs import jobs

    return jobs(actor, **query)


def retry_project_incentive_job(actor, job_id, request_id):
    from .use_cases.project_incentive_jobs import retry_job

    return retry_job(actor, job_id, request_id)


def process_project_incentive_job(job_id):
    from .use_cases.project_incentive_jobs import process_job

    return process_job(job_id)


def recover_project_incentive_jobs():
    from .use_cases.project_incentive_jobs import recover_jobs

    return recover_jobs()


def observe_project_incentive_event(body):
    from .use_cases.project_incentive_jobs import observe_event

    return observe_event(body)


def project_incentive_attachment_metadata(actor, plan_id):
    from .use_cases.project_incentive_files import attachment_metadata

    return attachment_metadata(actor, plan_id)


def project_incentive_attachment_download(actor, plan_id, attachment_id, *, preview=False):
    from .use_cases.project_incentive_files import download_file

    return download_file(actor, plan_id, attachment_id, preview=preview)


def project_incentive_sync_summary(source_id, instance_code, generation=None):
    from .use_cases.project_incentive_files import sync_summary

    return sync_summary(source_id, instance_code, generation=generation)


def create_project_incentive_backfill_preview(actor, source_id, start_at, end_at):
    from .use_cases.project_incentive_backfill import create_preview

    return create_preview(actor, source_id, start_at, end_at)


def project_incentive_backfill_preview(actor, preview_id):
    from .use_cases.project_incentive_backfill import detail

    return detail(actor, preview_id)


def confirm_project_incentive_backfill(actor, preview_id, request_id):
    from .use_cases.project_incentive_backfill import confirm

    return confirm(actor, preview_id, request_id)


def process_project_incentive_backfill_preview(preview_id):
    from .use_cases.project_incentive_backfill import process_preview

    return process_preview(preview_id)


def project_incentive_sync_summaries(identities):
    from .use_cases.project_incentive_files import sync_summaries

    return sync_summaries(identities)


def project_incentive_accessible_source_ids(actor):
    from .use_cases.project_incentive_configuration import source_rows

    return source_rows(actor).filter(company__status="ACTIVE").values_list("pk", flat=True)


def project_incentive_source_options(actor):
    from .use_cases.project_incentive_configuration import source_options

    return source_options(actor)


def capture_file_storage():
    from .use_cases.file_locations import capture_file_storage as execute

    return execute()


def get_file_storage(file_object):
    from .use_cases.file_locations import get_file_storage as execute

    return execute(file_object)


def file_object_exists(file_id):
    from .use_cases.file_locations import file_object_exists as execute

    return execute(file_id)


def open_file_object(file_id):
    from .use_cases.file_locations import open_file_object as execute

    return execute(file_id)


def store_owned_file(actor, **data):
    from .use_cases.controlled_files import store_owned_file as execute

    return execute(actor, **data)


def cleanup_unpublished_files(*, limit=100):
    from .use_cases.controlled_files import cleanup_unpublished_files as execute
    from .use_cases.requirement_files import expire_staged_files

    expire_staged_files(limit)

    return execute(limit=limit)


def prepare_file_reference(actor, file_id, **options):
    from .use_cases.controlled_files import prepare_file_reference as execute

    return execute(actor, file_id, **options)


__all__ += [
    "capture_file_storage",
    "get_file_storage",
    "file_object_exists",
    "open_file_object",
    "store_owned_file",
    "cleanup_unpublished_files",
    "prepare_file_reference",
]


def create_file_migration_inventory(actor):
    from .use_cases.file_migration import create_file_migration_inventory as execute

    return execute(actor)


def register_local_file_locations(actor, batch_id):
    from .use_cases.file_migration import register_local_file_locations as execute

    return execute(actor, batch_id)


def run_file_migration(actor, batch_id, *, limit=100, item_id=None):
    from .use_cases.file_migration import run_file_migration as execute

    return execute(actor, batch_id, limit=limit, item_id=item_id)


def file_migration_status(actor, batch_id):
    from .use_cases.file_migration import file_migration_status as execute

    return execute(actor, batch_id)


__all__ += [
    "create_file_migration_inventory",
    "register_local_file_locations",
    "run_file_migration",
    "file_migration_status",
]


def project_incentive_attachment_info(actor, plan_id, attachment_id):
    from .use_cases.project_incentive_files import attachment_info

    return attachment_info(actor, plan_id, attachment_id)


def prepare_contract_attachments(*args, **kwargs):
    from .use_cases.contract_attachments import prepare_contract_attachments as execute

    return execute(*args, **kwargs)


def archive_contract_attachment(*args, **kwargs):
    from .use_cases.contract_attachments import archive_contract_attachment as execute

    return execute(*args, **kwargs)


def contract_attachment_metadata(*args, **kwargs):
    from .use_cases.contract_attachments import contract_attachment_metadata as execute

    return execute(*args, **kwargs)


def download_contract_attachment(*args, **kwargs):
    from .use_cases.contract_attachments import download_contract_attachment as execute

    return execute(*args, **kwargs)


def retry_contract_attachment(*args, **kwargs):
    from .use_cases.contract_attachments import retry_contract_attachment as execute

    return execute(*args, **kwargs)


def backfill_contract_attachments(*args, **kwargs):
    from .use_cases.contract_attachments import backfill_contract_attachments as execute

    return execute(*args, **kwargs)


def recover_contract_attachments(*args, **kwargs):
    from .use_cases.contract_attachments import recover_contract_attachments as execute

    return execute(*args, **kwargs)


__all__ += [
    "prepare_contract_attachments",
    "archive_contract_attachment",
    "contract_attachment_metadata",
    "download_contract_attachment",
    "retry_contract_attachment",
    "backfill_contract_attachments",
    "recover_contract_attachments",
]


def cli_upload_file(actor, **data):
    from .use_cases.cli_files import cli_upload_file as execute

    return execute(actor, **data)


def cli_upload_command(
    actor,
    command_id,
    arguments,
    *,
    idempotency_key,
    operation_revision,
    upload,
    grant_id,
    request_id,
):
    if command_id == "file.upload":
        return cli_upload_file(
            actor,
            project_id=arguments["project_id"],
            purpose=arguments["purpose"],
            idempotency_key=idempotency_key,
            operation_revision=operation_revision,
            upload=upload,
            grant_id=grant_id,
            request_id=request_id,
        )
    raise ValueError("Unknown CLI integration upload operation")


def cli_upload_result(actor, idempotency_key):
    from .use_cases.cli_files import cli_upload_result as execute

    return execute(actor, idempotency_key)


__all__ += ["cli_upload_file", "cli_upload_command", "cli_upload_result"]


def discover_cli_file_cleanup_candidates(**options):
    from .use_cases.cli_files import discover_cli_file_cleanup_candidates as execute

    return execute(**options)


def my_cli_file_cleanup_candidates(actor):
    from .use_cases.cli_files import my_cli_file_cleanup_candidates as execute

    return execute(actor)


def system_runtime_status(actor):
    from .use_cases.runtime_status import system_runtime_status as execute

    return execute(actor)


def confirm_cli_file_cleanup(actor, file_id):
    from .use_cases.cli_files import confirm_cli_file_cleanup as execute

    return execute(actor, file_id)


def execute_cli_file_cleanup(receipt_id):
    from .use_cases.cli_files import execute_cli_file_cleanup as execute

    return execute(receipt_id)


def recover_cli_file_cleanup(**options):
    from .use_cases.cli_files import recover_cli_file_cleanup as execute

    return execute(**options)


__all__ += [
    "discover_cli_file_cleanup_candidates",
    "my_cli_file_cleanup_candidates",
    "confirm_cli_file_cleanup",
    "execute_cli_file_cleanup",
    "recover_cli_file_cleanup",
]


def inspect_file_reference(actor, file_id, **options):
    from .use_cases.controlled_files import inspect_file_reference as execute

    return execute(actor, file_id, **options)


__all__ += ["inspect_file_reference"]

__all__ += ["system_runtime_status"]


def require_cash_approval_release(actor, record_id, *, lock=True):
    from .use_cases.finance_payment_targets import require_cash_approval_release as execute

    execute(actor, record_id, lock=lock)


def finance_payment_target_for_cash_write(actor, record_id, *, lock=False, allow_revoked=False):
    """Raw validated source facts for the cash command only; never return over HTTP."""
    from .use_cases.finance_payment_targets import finance_payment_target_for_cash_write as execute

    return execute(actor, record_id, lock=lock, allow_revoked=allow_revoked)


def prepare_recruitment_delivery(*args, **kwargs):
    from .use_cases.recruitment_delivery import prepare_recruitment_delivery as execute

    return execute(*args, **kwargs)


def send_recruitment_delivery(*args, **kwargs):
    from .use_cases.recruitment_delivery import send_recruitment_delivery as execute

    return execute(*args, **kwargs)


def read_recruitment_delivery(*args, **kwargs):
    from .use_cases.recruitment_delivery import read_recruitment_delivery as execute

    return execute(*args, **kwargs)


def send_recruitment_comment(*args, **kwargs):
    from .use_cases.recruitment_delivery import send_recruitment_comment as execute

    return execute(*args, **kwargs)


def send_recruitment_failure_notification(*args, **kwargs):
    from .use_cases.recruitment_delivery import send_recruitment_failure_notification as execute

    return execute(*args, **kwargs)


__all__ += [
    "RecruitmentDeliveryError",
    "prepare_recruitment_delivery",
    "send_recruitment_delivery",
    "read_recruitment_delivery",
    "send_recruitment_comment",
    "send_recruitment_failure_notification",
]


def sync_onboarding_signatures(*, check_only=False, transport=None):
    from .use_cases.onboarding_signing_sync import sync_onboarding_signatures as execute

    return execute(check_only=check_only, transport=transport)


def finance_offset_source(actor, record_id, *, write=False, lock=False):
    from .use_cases.finance_payment_targets import finance_offset_source as execute

    return execute(actor, record_id, write=write, lock=lock)


__all__ += ["finance_offset_source"]


def finance_offset_source_ids(actor):
    from .use_cases.finance_payment_targets import finance_offset_source_ids as execute

    return execute(actor)


def get_direct_contract_provider():
    from django.conf import settings
    from django.utils.module_loading import import_string

    factory = getattr(settings, "FADADA_ONBOARDING_PROVIDER_FACTORY", "")
    return import_string(factory)() if factory else None


def personnel_contract_source(person_id):
    from .use_cases.personnel_source import personnel_contract_source as execute

    return execute(person_id)


def personnel_bank_source(actor, person_id):
    from .use_cases.personnel_source import personnel_bank_source as execute

    return execute(actor, person_id)


def personnel_source_attachment(actor, person_id, field_id, key):
    from .use_cases.personnel_source import personnel_source_attachment as execute

    return execute(actor, person_id, field_id, key)


def personnel_source_sensitive_numbers(actor, person_id):
    from .use_cases.personnel_source import personnel_source_sensitive_numbers as execute

    return execute(actor, person_id)


def resolve_feishu_attendance_snapshot(read_obj):
    from .use_cases.personal_attendance import resolve_feishu_attendance_snapshot as execute

    return execute(read_obj)


def get_renewal_contract_provider():
    from .adapters.fadada_renewal import FadadaRenewalProvider

    return FadadaRenewalProvider()


def verify_fadada_signing_entity(
    *,
    corp_open_id: str,
    default_seal_id: str,
    cross_page_seal_id: str = "",
    client=None,
) -> dict:
    from .use_cases.fadada_chain_check import verify_signing_entity_connectivity

    return verify_signing_entity_connectivity(
        corp_open_id=corp_open_id,
        default_seal_id=default_seal_id,
        cross_page_seal_id=cross_page_seal_id,
        client=client,
    )


def send_renewal_notification(**payload):
    from .use_cases.renewal_notifications import send_renewal_notification as execute

    return execute(**payload)


def receive_renewal_card(body, headers):
    from .use_cases.renewal_notifications import receive_renewal_card as execute

    return execute(body, headers)


def validate_direct_contract_pdf(data: bytes) -> bool:
    from django.core.files.base import ContentFile
    from ninja.errors import HttpError

    from .use_cases.file_validation import validate_upload

    try:
        validate_upload(ContentFile(data, name="contract.pdf"))
    except HttpError:
        return False
    return True


def onboarding_directory_app_id(tenant_key):
    from .use_cases.onboarding_activation import onboarding_directory_app

    return onboarding_directory_app(tenant_key).app_id


def read_onboarding_account_activation(**identity):
    from .use_cases.onboarding_activation import read_onboarding_account_activation as execute

    return execute(**identity)


def onboarding_provisioning_directory(source):
    from .use_cases.onboarding_provisioning import provisioning_directory

    return provisioning_directory(source)


def onboarding_provisioning_department(app_id, tenant_key, department_id):
    from .use_cases.onboarding_provisioning import provisioning_department

    return provisioning_department(app_id, tenant_key, department_id)


def find_onboarding_company_account(**identity):
    from .use_cases.onboarding_provisioning import find_onboarding_company_account as execute

    return execute(**identity)


def create_onboarding_company_account(**payload):
    from .use_cases.onboarding_provisioning import create_onboarding_company_account as execute

    return execute(**payload)


def active_candidate_number_scope_digest():
    from .use_cases.candidate_sync_config import current_candidate_sync_config

    try:
        return current_candidate_sync_config().number_scope_digest
    except ValueError:
        return ""


def clear_candidate_schema_cache() -> None:
    from .use_cases.candidate_source import clear_candidate_schema_cache as execute

    execute()


def read_candidate_source(
    source,
    record_id,
    *,
    transport=None,
    timeout=None,
    use_schema_cache=None,
):
    from .use_cases.candidate_source import _LIVE_READ_TIMEOUT_SECONDS
    from .use_cases.candidate_source import read_candidate_source as execute

    return execute(
        source,
        record_id,
        transport=transport,
        timeout=_LIVE_READ_TIMEOUT_SECONDS if timeout is None else timeout,
        use_schema_cache=use_schema_cache,
    )


def read_candidate_attachment(source, record_id, field, key, *, transport=None):
    from .use_cases.candidate_source import read_candidate_attachment as execute

    return execute(source, record_id, field, key, transport=transport)


def candidate_sync_capabilities(actor):
    from .use_cases.candidate_sync import candidate_sync_capabilities as execute

    return execute(actor)


def request_candidate_sync(actor, **kwargs):
    from .use_cases.candidate_sync import request_candidate_sync as execute

    return execute(actor, **kwargs)


def preview_candidate_sync(actor, **kwargs):
    from .use_cases.candidate_sync import preview_candidate_sync as execute

    return execute(actor, **kwargs)


def candidate_sync_jobs(actor, **kwargs):
    from .use_cases.candidate_sync import candidate_sync_jobs as execute

    return execute(actor, **kwargs)


def candidate_sync_job(actor, job_id, **kwargs):
    from .use_cases.candidate_sync import candidate_sync_job as execute

    return execute(actor, job_id, **kwargs)


def retry_candidate_sync(actor, job_id, request_key):
    from .use_cases.candidate_sync import retry_candidate_sync as execute

    return execute(actor, job_id, request_key)


def schedule_candidate_syncs():
    from .use_cases.candidate_sync import schedule_candidate_syncs as execute

    return execute()


def recover_candidate_syncs():
    from .use_cases.candidate_sync import recover_candidate_syncs as execute

    return execute()


def run_candidate_sync(pk):
    from .use_cases.candidate_sync import run_candidate_sync as execute

    return execute(pk)


def check_onboarding_candidate_source():
    from .use_cases.onboarding_candidate_preflight import (
        check_onboarding_candidate_source as execute,
    )

    return execute()


def sync_onboarding_offer_sources(*, check_only=False):
    from .use_cases.onboarding_offer_sync import sync_onboarding_offer_sources as execute

    return execute(check_only=check_only)


__all__ += ["part_time_source_snapshot"]

__all__ += [
    "start_part_time_history_sync",
    "process_part_time_history_sync",
    "recover_part_time_history_sync",
]


from .use_cases.finance_approval_access import (  # noqa: E402
    part_time_settlement_records as part_time_settlement_records,
)
from .use_cases.finance_approval_archive import (  # noqa: E402
    archive_part_time_attachment as archive_part_time_attachment,
)
from .use_cases.finance_approval_archive import (  # noqa: E402
    queue_part_time_attachments as queue_part_time_attachments,
)
from .use_cases.finance_approval_archive import (  # noqa: E402
    read_part_time_attachment as read_part_time_attachment,
)
from .use_cases.finance_approval_archive import (  # noqa: E402
    recover_part_time_attachments as recover_part_time_attachments,
)
from .use_cases.finance_approval_archive import (  # noqa: E402
    retry_part_time_processing as retry_part_time_processing,
)

__all__ += [
    "part_time_settlement_records",
    "archive_part_time_attachment",
    "queue_part_time_attachments",
    "read_part_time_attachment",
    "recover_part_time_attachments",
    "retry_part_time_processing",
]


def part_time_source_projection(actor, records, *, include_jobs=False):
    from .use_cases.finance_approval_records import part_time_source_projection as execute

    return execute(actor, records, include_jobs=include_jobs)


def part_time_settlement_attachment(actor, record_id, attachment_index):
    from .use_cases.finance_approval_downloads import finance_approval_attachment as execute

    return execute(actor, record_id, attachment_index, module=True)


def part_time_settlement_is_finance(actor):
    from .use_cases.finance_approval_access import part_time_settlement_is_finance as execute

    return execute(actor)


def recover_part_time_approval_costs():
    """Let annotation rebuild part-time costs after approval reads were recovered."""
    from modules.annotation import services as annotation_services

    return annotation_services.recover_part_time_approval_costs()


def send_hr_user_notice(user_id, text, *, message_key):
    """Send an HR-bot text to the user's HR-app Feishu identity.

    Returns False when the user has no identity for the HR app; credential and
    delivery errors propagate so the caller can keep its own best-effort policy.
    """
    from modules.iam.models import FeishuIdentity

    from .feishu.apps import business_app
    from .feishu.bot_client import FeishuBotClient

    app = business_app("hr").require_credentials()
    feishu_user_id = (
        FeishuIdentity.objects.filter(app_id=app.app_id, user_id=user_id)
        .values_list("feishu_user_id", flat=True)
        .first()
    )
    if not feishu_user_id:
        return False
    FeishuBotClient("hr").send_text(feishu_user_id, text, message_key=message_key)
    return True


def _personnel_schedule_recipient(person_id):
    """Use only a unique, current employee mapping belonging to the project bot."""
    from django.conf import settings
    from django.db.models import F

    from .feishu.apps import business_app
    from .feishu.oauth_client import FeishuError
    from .models import FeishuPersonMapping

    app = business_app("project").require_credentials()
    query = (
        FeishuPersonMapping.objects.filter(
            app_id=app.app_id,
            tenant__tenant_key__in=settings.FEISHU_ALLOWED_TENANT_KEYS,
            person_id=person_id,
            person__person_type="INTERNAL",
            person__status="ACTIVE",
            employee_no_snapshot=F("person__employee_no"),
        )
        .exclude(employee_no_snapshot="")
        .values_list("user_id", flat=True)
    )
    ids = list(query[:2])
    if not ids and app.app_id == getattr(settings, "FEISHU_CLIENT_ID", ""):
        sync_result = sync_person_mapping_from_sso(person_id)
        if sync_result.mapping_id is not None:
            ids = list(query[:2])
    if len(ids) != 1 or not ids[0]:
        raise FeishuError("bot_recipient_unverified")
    return ids[0]


def send_personnel_schedule_notice(person_id, text, *, message_key):
    from .feishu.bot_client import FeishuBotClient

    user_id = _personnel_schedule_recipient(person_id)
    return FeishuBotClient("project").send_text(user_id, text, message_key=message_key)


class PersonnelDeliveryUnconfirmed(Exception):
    """A timeout or invalid response may follow an accepted card."""


def send_personnel_schedule_digest(person_id, card, *, message_key):
    return send_project_operation_card(person_id, card, message_key=message_key)


def send_project_operation_card(person_id, card, *, message_key):
    from .feishu.bot_client import FeishuBotClient, MessageDeliveryUnconfirmed

    user_id = _personnel_schedule_recipient(person_id)
    try:
        return FeishuBotClient("project").send_card(user_id, card, message_key=message_key)
    except MessageDeliveryUnconfirmed as exc:
        raise PersonnelDeliveryUnconfirmed from exc


def fetch_training_checkout_identity(code, verifier, redirect_uri, *, transport=None):
    from .feishu.oauth_client import FeishuError, FeishuOAuthClient

    try:
        return FeishuOAuthClient(transport=transport).fetch_checkout_subject(
            code, verifier, redirect_uri
        )
    except FeishuError:
        raise ValueError("training_identity_unavailable") from None


def write_candidate_training_source(source, record_id, values, *, transport=None):
    from .use_cases.training_source import write_candidate_training_source as execute

    return execute(source, record_id, values, transport=transport)


def send_training_notification(**payload):
    from .use_cases.training_notifications import send_training_notification as execute

    return execute(**payload)


def request_attendance_event_read(event_id):
    from .use_cases.attendance_approval_reads import request_attendance_event_read as execute

    return execute(event_id)


def request_attendance_approval_history(**payload):
    from .use_cases.attendance_approval_reads import request_attendance_approval_history as execute

    return execute(**payload)


def backfill_attendance_approval_history(actor, *, start_date, through_date, approval_types=None):
    from .use_cases.attendance_approval_reads import (
        backfill_attendance_approval_history as execute,
    )

    return execute(
        actor,
        start_date=start_date,
        through_date=through_date,
        approval_types=approval_types,
    )


def read_attendance_approval(pk):
    from .use_cases.attendance_approval_reads import read_attendance_approval as execute

    return execute(pk)


def read_attendance_approval_history(pk):
    from .use_cases.attendance_approval_reads import read_attendance_approval_history as execute

    return execute(pk)


def recover_attendance_approval_reads():
    from .use_cases.attendance_approval_reads import recover_attendance_approval_reads as execute

    return execute()


def person_attendance_approvals(actor, person_id, *, kind, date_from, date_to, offset=0, limit=20):
    from .use_cases.approval_display import approval_display_page

    return approval_display_page(
        actor,
        person_id=person_id,
        approval_type=kind,
        occurred_from=date_from,
        occurred_to=date_to,
        offset=offset,
        limit=limit,
        _attendance_person=True,
    )


def personnel_approval_attachments(actor, person_id):
    from .use_cases.personnel_source import personnel_approval_attachments as execute

    return execute(actor, person_id)


__all__ += ["personnel_approval_attachments"]


def archive_personnel_attachment(archive_id):
    from .use_cases.personnel_attachment_archive import archive_personnel_attachment as execute

    return execute(archive_id)


def recover_personnel_attachments():
    from .use_cases.personnel_attachment_archive import recover_personnel_attachments as execute

    return execute()


def backfill_personnel_attachment_archives(*, after_id, limit, apply):
    from .use_cases.personnel_source import backfill_personnel_attachment_archives as execute

    return execute(after_id=after_id, limit=limit, apply=apply)


__all__ += [
    "archive_personnel_attachment",
    "recover_personnel_attachments",
    "backfill_personnel_attachment_archives",
]


def capture_december_cost_source(source, *, persist=False):
    from .use_cases.december_cost_import import capture_december_cost_source as execute

    return execute(source, persist=persist)


def apply_december_cost_batch(batch_id):
    from .use_cases.december_cost_import import apply_december_cost_batch as execute

    return execute(batch_id)


def december_cost_batch_issues(batch_id):
    from .use_cases.december_cost_import import december_cost_batch_issues as execute

    return execute(batch_id)


def candidate_resume_source(source, record_id, attachments, fingerprint=""):
    from .use_cases.work_experience_sources import candidate_resume_source as read

    return read(source, record_id, attachments, fingerprint)


def personnel_resume_source(employee_no, fingerprint="", *, transport=None):
    from .use_cases.work_experience_sources import personnel_resume_source as read

    return read(employee_no, fingerprint, transport=transport)


def scan_auto_person_links(*, limit=None, transport=None):
    from .use_cases.person_link_auto import scan_auto_person_links as execute

    return execute(limit=limit, transport=transport)


def auto_link_people(person_ids, *, transport=None):
    from .use_cases.person_link_auto import auto_link_people as execute

    return execute(person_ids, transport=transport)


def request_auto_person_link(person_ids):
    from .use_cases.person_link_auto import request_auto_person_link as execute

    return execute(person_ids)


def cli_operations():
    from .cli import cli_operations as execute

    return execute()


def cli_download(*args, **kwargs):
    from .cli import cli_download as execute

    return execute(*args, **kwargs)


def cli_download_command(*args, **kwargs):
    from .cli import cli_download_command as execute

    return execute(*args, **kwargs)


def cli_read(*args, **kwargs):
    from .cli import cli_read as execute

    return execute(*args, **kwargs)


def cli_write(*args, **kwargs):
    from .cli import cli_write as execute

    return execute(*args, **kwargs)


def cli_write_result(*args, **kwargs):
    from .cli import cli_write_result as execute

    return execute(*args, **kwargs)


def cli_sensitive_preview(*args, **kwargs):
    from .cli import cli_sensitive_preview as execute

    return execute(*args, **kwargs)


def cli_sensitive_authorize_plan(*args, **kwargs):
    from .cli import cli_sensitive_authorize_plan as execute

    return execute(*args, **kwargs)


def cli_sensitive_prepare(*args, **kwargs):
    from .cli import cli_sensitive_prepare as execute

    return execute(*args, **kwargs)


def cli_sensitive_execute(*args, **kwargs):
    from .cli import cli_sensitive_execute as execute

    return execute(*args, **kwargs)


def cli_sensitive_result(*args, **kwargs):
    from .cli import cli_sensitive_result as execute

    return execute(*args, **kwargs)


def request_personnel_source_sync(actor):
    from .use_cases.hr_background_sync import request_personnel_source_sync as execute

    return execute(actor)


def get_personnel_source_sync_status(actor, job_id: int):
    from .use_cases.hr_background_sync import get_personnel_source_sync_status as execute

    return execute(actor, job_id)


def request_onboarding_offer_sync(actor):
    from .use_cases.hr_background_sync import request_onboarding_offer_sync as execute

    return execute(actor)


def get_onboarding_offer_sync_status(actor, job_id: int):
    from .use_cases.hr_background_sync import get_onboarding_offer_sync_status as execute

    return execute(actor, job_id)


def run_hr_background_sync(job_id: int):
    from .use_cases.hr_background_sync import run_hr_background_sync as execute

    return execute(job_id)


from .use_cases.special_subsidy_sync import (  # noqa: E402
    SpecialSubsidyReadError as SpecialSubsidyReadError,
)
from .use_cases.special_subsidy_sync import (  # noqa: E402
    configured_special_subsidy_approval_codes as configured_special_subsidy_approval_codes,
)
from .use_cases.special_subsidy_sync import (  # noqa: E402
    fetch_special_subsidy_approvals as fetch_special_subsidy_approvals,
)


def is_valid_feishu_record_id(value: str) -> bool:
    from .feishu.recruitment_client import identifier

    return identifier(value)


def ensure_project_master_name_option(name: str, *, transport=None):
    from .use_cases.project_master_sync import ensure_project_master_name_option as execute

    return execute(name, transport=transport)


def fetch_project_master_metadata(*, transport=None):
    from .use_cases.project_master_sync import fetch_project_master_metadata as execute

    return execute(transport=transport)


def fetch_project_master_remote_index(*, transport=None):
    from .use_cases.project_master_sync import fetch_project_master_remote_index as execute

    return execute(transport=transport)


def lookup_project_master_remote_match(remote_index, *, project_code: str, project_name: str):
    from .use_cases.project_master_sync import lookup_remote_match as execute

    return execute(remote_index, project_code=project_code, project_name=project_name)


def sync_project_master_record(
    project_data,
    *,
    external_record_id: str = "",
    client_token: str = "",
    last_payload_hash: str = "",
    force: bool = False,
    transport=None,
):
    from .use_cases.project_master_sync import sync_project_master_record as execute

    return execute(
        project_data,
        external_record_id=external_record_id,
        client_token=client_token,
        last_payload_hash=last_payload_hash,
        force=force,
        transport=transport,
    )


def sync_offer_compensation_snapshots(config=None, *, check_only=False, transport=None):
    from .use_cases.onboarding_offer_sync import sync_offer_compensation_snapshots as execute

    return execute(config, check_only=check_only, transport=transport)


def read_offer_compensation_snapshots(config, *, transport=None):
    from .feishu.offer_compensation_reader import read_offer_compensation_snapshots as execute

    return execute(config, transport=transport)


from .feishu.bot_client import (  # noqa: E402
    MessageDeliveryUnconfirmed as MessageDeliveryUnconfirmed,
)
from .use_cases.certificate_delivery import (  # noqa: E402
    deliver_certificate_pdf_via_feishu_bot as deliver_certificate_pdf_via_feishu_bot,
)
from .use_cases.certificate_delivery import (  # noqa: E402
    format_certificate_delivery_filename as format_certificate_delivery_filename,
)
from .use_cases.certificate_delivery import (  # noqa: E402
    format_certificate_delivery_text as format_certificate_delivery_text,
)
from .use_cases.certificate_delivery import (  # noqa: E402
    mask_feishu_receive_id as mask_feishu_receive_id,
)
from .use_cases.certificate_delivery import (  # noqa: E402
    verify_unique_active_hr_feishu_recipient as verify_unique_active_hr_feishu_recipient,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    FadadaWordPdfError as FadadaWordPdfError,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_cancel_sign_task as fadada_cancel_sign_task,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_create_word_pdf_sign_task as fadada_create_word_pdf_sign_task,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_download_signed_pdf as fadada_download_signed_pdf,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_get_signing_url as fadada_get_signing_url,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_get_task_detail as fadada_get_task_detail,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    fadada_upload_and_query_keywords as fadada_upload_and_query_keywords,
)
from .use_cases.fadada_word_pdf import (  # noqa: E402
    notify_contract_needs_review as notify_contract_needs_review,
)

__all__ += [
    "sync_offer_compensation_snapshots",
    "read_offer_compensation_snapshots",
    "FadadaWordPdfError",
    "fadada_upload_and_query_keywords",
    "fadada_create_word_pdf_sign_task",
    "fadada_get_task_detail",
    "fadada_cancel_sign_task",
    "fadada_get_signing_url",
    "fadada_download_signed_pdf",
    "notify_contract_needs_review",
    "FeishuError",
    "MessageDeliveryUnconfirmed",
    "verify_unique_active_hr_feishu_recipient",
    "deliver_certificate_pdf_via_feishu_bot",
    "format_certificate_delivery_filename",
    "format_certificate_delivery_text",
    "mask_feishu_receive_id",
    "upload_social_security_receipt",
    "SpecialSubsidyReadError",
    "configured_special_subsidy_approval_codes",
    "fetch_special_subsidy_approvals",
    "ProjectMasterSyncError",
    "is_valid_feishu_record_id",
    "ensure_project_master_name_option",
    "fetch_project_master_metadata",
    "fetch_project_master_remote_index",
    "lookup_project_master_remote_match",
    "sync_project_master_record",
    "request_personnel_source_sync",
    "get_personnel_source_sync_status",
    "personnel_source_sensitive_numbers",
    "resolve_feishu_attendance_snapshot",
    "request_onboarding_offer_sync",
    "get_onboarding_offer_sync_status",
    "run_hr_background_sync",
    "scan_auto_person_links",
    "auto_link_people",
    "request_auto_person_link",
    "cli_operations",
    "cli_download",
    "cli_download_command",
    "cli_read",
    "cli_write",
    "cli_write_result",
    "cli_sensitive_authorize_plan",
    "cli_sensitive_preview",
    "cli_sensitive_prepare",
    "cli_sensitive_execute",
    "cli_sensitive_result",
    "STORAGE_IO_ERRORS",
]

from .storage import STORAGE_IO_ERRORS  # noqa: E402, F401
