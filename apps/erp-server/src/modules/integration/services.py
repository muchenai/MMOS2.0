"""外部集成公开入口；既有 OAuth 适配契约显式导出。"""

from .adapters import trial_resource_capabilities
from .feishu.oauth_client import AUTHORIZE_URL, FeishuError, FeishuOAuthClient
from .use_cases.approval_instances import (
    apply_feishu_approval_instance,
    normalize_approval_instance,
)
from .use_cases.controlled_files import download_file, upload_file, validate_file_reference
from .use_cases.directory_review import (
    build_directory_preview,
    confirm_directory_accounts,
    confirm_directory_batch,
    directory_batch,
    recent_directory_batches,
    request_directory_sync,
    resolve_directory_department,
    resolve_directory_item,
)
from .use_cases.events import ingest_feishu_approval_event, mark_approval_event_processing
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

__all__ = [
    "download_file",
    "upload_file",
    "validate_file_reference",
    "build_directory_preview",
    "confirm_directory_batch",
    "confirm_directory_accounts",
    "directory_batch",
    "recent_directory_batches",
    "request_directory_sync",
    "resolve_directory_department",
    "resolve_directory_item",
    "AUTHORIZE_URL",
    "FeishuError",
    "FeishuOAuthClient",
    "apply_feishu_approval_instance",
    "normalize_approval_instance",
    "ingest_feishu_approval_event",
    "mark_approval_event_processing",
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
