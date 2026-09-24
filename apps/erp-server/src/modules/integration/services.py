"""外部集成公开入口；既有 OAuth 适配契约显式导出。"""

from .adapters import trial_resource_capabilities
from .feishu.oauth_client import AUTHORIZE_URL, FeishuError, FeishuOAuthClient
from .use_cases.approval_instances import (
    apply_feishu_approval_instance,
    normalize_approval_instance,
)
from .use_cases.events import ingest_feishu_approval_event, mark_approval_event_processing
from .use_cases.organization_bot import (
    handle_organization_bot_event,
    ingest_organization_bot_event,
    recover_organization_bot_events,
)
from .use_cases.organization_import import (
    execute_organization_import,
    preview_organization_import,
)
from .use_cases.organization_sync import (
    activate_erp_source,
    confirm_organization_push,
    link_existing_feishu_job_title,
    organization_batch_detail,
    preview_organization_push,
    preview_organization_repush,
    reconcile_organization,
    recover_organization_pushes,
    retry_organization_push,
    run_organization_push,
)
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
    "AUTHORIZE_URL",
    "FeishuError",
    "FeishuOAuthClient",
    "apply_feishu_approval_instance",
    "normalize_approval_instance",
    "ingest_feishu_approval_event",
    "mark_approval_event_processing",
    "preview_organization_import",
    "execute_organization_import",
    "activate_erp_source",
    "preview_organization_push",
    "preview_organization_repush",
    "confirm_organization_push",
    "link_existing_feishu_job_title",
    "organization_batch_detail",
    "run_organization_push",
    "reconcile_organization",
    "retry_organization_push",
    "handle_organization_bot_event",
    "ingest_organization_bot_event",
    "recover_organization_bot_events",
    "recover_organization_pushes",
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
