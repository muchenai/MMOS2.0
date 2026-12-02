"""同步中心结构化状态；不包含飞书 SDK 或业务模块写入。"""

from django.db import models

# Shared contracts for business modules; re-exported objects keep OpenAPI identity.
from .direct_contract_types import (
    DirectContractNonCreationEvidence as DirectContractNonCreationEvidence,
)
from .direct_contract_types import DirectContractResult as DirectContractResult
from .dto.approval_display import ApprovalDisplayPage as ApprovalDisplayPage
from .dto.finance_approval_records import (
    FinanceApprovalAttachmentOut as FinanceApprovalAttachmentOut,
)
from .dto.finance_approval_records import (
    FinanceApprovalConnectionOut as FinanceApprovalConnectionOut,
)
from .dto.finance_approval_records import FinanceApprovalDetailOut as FinanceApprovalDetailOut
from .dto.finance_approval_source import FinanceApprovalSourceError as FinanceApprovalSourceError


class HolidayCalendarError(ValueError):
    """Public failure contract shared with calendar task consumers."""

    def __init__(self, code, message, *, retryable=False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class SyncDirection(models.TextChoices):
    INBOUND = "INBOUND", "导入"
    OUTBOUND = "OUTBOUND", "回写"


class SyncBatchStatus(models.TextChoices):
    PENDING = "PENDING", "等待读取"
    READING = "READING", "读取中"
    PREVIEW = "PREVIEW", "待确认"
    CONFIRMED = "CONFIRMED", "已确认"
    RUNNING = "RUNNING", "处理中"
    SUCCEEDED = "SUCCEEDED", "全部成功"
    PARTIAL_FAILED = "PARTIAL_FAILED", "部分失败"
    FAILED = "FAILED", "失败"
    CANCELLED = "CANCELLED", "已取消"


class SyncItemStatus(models.TextChoices):
    PENDING = "PENDING", "待分类"
    CONFLICT = "CONFLICT", "冲突"
    READY = "READY", "可处理"
    SKIPPED = "SKIPPED", "已跳过"
    PROCESSING = "PROCESSING", "处理中"
    SUCCEEDED = "SUCCEEDED", "成功"
    FAILED = "FAILED", "失败"
    UNKNOWN_RESULT = "UNKNOWN_RESULT", "结果未确定"


class SyncEntityKind(models.TextChoices):
    PERSON = "PERSON", "人员"
    DEPARTMENT = "DEPARTMENT", "部门"
    POSITION = "POSITION", "职位"


class SyncItemAction(models.TextChoices):
    IMPORT = "IMPORT", "导入人员"
    CREATE = "CREATE", "创建"
    UPDATE = "UPDATE", "更新"
    KEEP = "KEEP", "保留"
    SKIP = "SKIP", "跳过"


class SyncClassification(models.TextChoices):
    NEW = "NEW", "新增"
    UNCHANGED = "UNCHANGED", "一致"
    CHANGED = "CHANGED", "有差异"
    CONFLICT = "CONFLICT", "需人工处理"
    NOT_VISIBLE = "NOT_VISIBLE", "本次不可见"


class SyncItemDecision(models.TextChoices):
    APPLY = "APPLY", "接受预览变更"
    KEEP = "KEEP", "保留本地主数据"
    SKIP = "SKIP", "跳过本项"


PREVIEW_ERROR_CODES = frozenset(
    {
        "queue_unavailable",
        "preview_timeout",
        "snapshot_incomplete",
        "upstream_invalid",
        "identity_incomplete",
        "identity_conflict",
        "feishu_unavailable",
        "feishu_rejected",
        "authorization_changed",
        "preview_expired",
        "preview_failed",
        "import_failed",
        "confirmation_expired",
        "employee_no_missing",
        "employee_no_duplicate",
        "person_mapping_required",
        "primary_department_ambiguous",
        "department_mapping_required",
        "position_mapping_required",
        "position_mapping_ambiguous",
        "parent_mapping_required",
        "target_invalid",
        "external_inactive",
    }
)
