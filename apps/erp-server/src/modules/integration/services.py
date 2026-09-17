"""外部集成公开入口；既有 OAuth 适配契约显式导出。"""

from .feishu.oauth_client import AUTHORIZE_URL, FeishuError, FeishuOAuthClient
from .use_cases.approval_instances import (
    apply_feishu_approval_instance,
    normalize_approval_instance,
)
from .use_cases.events import ingest_feishu_approval_event, mark_approval_event_processing

__all__ = [
    "AUTHORIZE_URL",
    "FeishuError",
    "FeishuOAuthClient",
    "apply_feishu_approval_instance",
    "normalize_approval_instance",
    "ingest_feishu_approval_event",
    "mark_approval_event_processing",
]
