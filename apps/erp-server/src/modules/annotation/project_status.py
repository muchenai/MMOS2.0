from typing import Literal

from django.db import models


class ProjectStatus(models.TextChoices):
    WAITING_TRIAL = "WAITING_TRIAL", "待试标"
    TRIAL = "TRIAL", "试标中"
    TRIAL_FAILURE_REVIEW = "TRIAL_FAILURE_REVIEW", "外因待确认"
    TRIAL_SUCCEEDED = "TRIAL_SUCCEEDED", "试标成功"
    RETROSPECTIVE = "RETROSPECTIVE", "项目复盘"
    TRIAL_FAILED = "TRIAL_FAILED", "试标失败"
    ENDED = "ENDED", "试标结束"
    WAITING_QUOTE = "WAITING_QUOTE", "待报价"
    QUOTING = "QUOTING", "报价中"
    ESTABLISHED = "ESTABLISHED", "已立项"
    WAITING_START = "WAITING_START", "待启动"
    OPERATING = "OPERATING", "进行中"
    PAUSED = "PAUSED", "已暂停"
    DELIVERY_COMPLETED = "DELIVERY_COMPLETED", "交付完成"
    STAGE_DELIVERED = "STAGE_DELIVERED", "阶段交付"
    FINAL_DELIVERED = "FINAL_DELIVERED", "最终交付"
    ACCEPTING = "ACCEPTING", "最终验收中"
    SETTLING = "SETTLING", "结算中"
    CLOSED = "CLOSED", "项目结束"
    VOIDED = "VOIDED", "已作废"
    CANCELLED = "CANCELLED", "已取消"


PROJECT_STATUS_VALUES = tuple(status.value for status in ProjectStatus)
PROJECT_STATUS_LABELS = dict(ProjectStatus.choices)
CURRENT_PROJECT_STATUS_VALUES = (
    ProjectStatus.TRIAL,
    ProjectStatus.TRIAL_FAILURE_REVIEW,
    ProjectStatus.RETROSPECTIVE,
    ProjectStatus.ENDED,
    ProjectStatus.WAITING_QUOTE,
    ProjectStatus.QUOTING,
    ProjectStatus.WAITING_START,
    ProjectStatus.OPERATING,
    ProjectStatus.PAUSED,
    ProjectStatus.STAGE_DELIVERED,
    ProjectStatus.FINAL_DELIVERED,
    ProjectStatus.CLOSED,
)
_PROJECT_STATUS_LITERALS = [
    "WAITING_TRIAL",
    "TRIAL",
    "TRIAL_FAILURE_REVIEW",
    "TRIAL_SUCCEEDED",
    "RETROSPECTIVE",
    "TRIAL_FAILED",
    "ENDED",
    "WAITING_QUOTE",
    "QUOTING",
    "ESTABLISHED",
    "WAITING_START",
    "OPERATING",
    "PAUSED",
    "DELIVERY_COMPLETED",
    "STAGE_DELIVERED",
    "FINAL_DELIVERED",
    "ACCEPTING",
    "SETTLING",
    "CLOSED",
    "VOIDED",
    "CANCELLED",
]
assert tuple(_PROJECT_STATUS_LITERALS) == PROJECT_STATUS_VALUES, "筛选类型须与状态枚举同步"
# 列表筛选按全量状态查询：作废、取消、交付完成等终态也要能查回。
ProjectStatusFilter = Literal[
    "WAITING_TRIAL",
    "TRIAL",
    "TRIAL_FAILURE_REVIEW",
    "TRIAL_SUCCEEDED",
    "RETROSPECTIVE",
    "TRIAL_FAILED",
    "ENDED",
    "WAITING_QUOTE",
    "QUOTING",
    "ESTABLISHED",
    "WAITING_START",
    "OPERATING",
    "PAUSED",
    "DELIVERY_COMPLETED",
    "STAGE_DELIVERED",
    "FINAL_DELIVERED",
    "ACCEPTING",
    "SETTLING",
    "CLOSED",
    "VOIDED",
    "CANCELLED",
]
LEGACY_PROJECT_STATUS_VALUES = tuple(
    status for status in ProjectStatus if status not in CURRENT_PROJECT_STATUS_VALUES
)
TERMINAL_PROJECT_STATUSES = frozenset(
    {
        ProjectStatus.CLOSED,
        ProjectStatus.DELIVERY_COMPLETED,
        ProjectStatus.ENDED,
        ProjectStatus.VOIDED,
        ProjectStatus.CANCELLED,
    }
)
PROJECT_STATUS_TRANSITIONS = {
    ProjectStatus.TRIAL_FAILURE_REVIEW: frozenset(
        {ProjectStatus.TRIAL, ProjectStatus.RETROSPECTIVE, ProjectStatus.ENDED}
    ),
    ProjectStatus.TRIAL: frozenset(
        {
            ProjectStatus.TRIAL_FAILURE_REVIEW,
            ProjectStatus.ENDED,
            ProjectStatus.WAITING_START,
            ProjectStatus.WAITING_QUOTE,
            ProjectStatus.RETROSPECTIVE,
        }
    ),
    ProjectStatus.RETROSPECTIVE: frozenset(
        {
            ProjectStatus.TRIAL_FAILURE_REVIEW,
            ProjectStatus.WAITING_START,
            ProjectStatus.WAITING_QUOTE,
            ProjectStatus.ENDED,
        }
    ),
    ProjectStatus.QUOTING: frozenset(
        {
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.WAITING_QUOTE,
            ProjectStatus.WAITING_START,
            ProjectStatus.OPERATING,
        }
    ),
    ProjectStatus.WAITING_QUOTE: frozenset(
        {
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.QUOTING,
        }
    ),
    ProjectStatus.WAITING_START: frozenset({ProjectStatus.OPERATING}),
    ProjectStatus.OPERATING: frozenset(
        {
            ProjectStatus.PAUSED,
            ProjectStatus.STAGE_DELIVERED,
            ProjectStatus.CLOSED,
        }
    ),
    ProjectStatus.STAGE_DELIVERED: frozenset(
        {
            ProjectStatus.OPERATING,
            ProjectStatus.PAUSED,
            ProjectStatus.CLOSED,
        }
    ),
    ProjectStatus.PAUSED: frozenset(
        {
            ProjectStatus.OPERATING,
            ProjectStatus.STAGE_DELIVERED,
            ProjectStatus.CLOSED,
        }
    ),
    ProjectStatus.DELIVERY_COMPLETED: frozenset({ProjectStatus.CLOSED}),
    ProjectStatus.CLOSED: frozenset(),
    ProjectStatus.ENDED: frozenset(),
    ProjectStatus.VOIDED: frozenset(),
    ProjectStatus.CANCELLED: frozenset(),
}
OPEN_PROJECT_STATUS_TRANSITIONS = {}


def can_transition_project_status(from_status: str, to_status: str) -> bool:
    return to_status in PROJECT_STATUS_TRANSITIONS.get(from_status, frozenset())


def is_open_project_status_transition(from_status: str, to_status: str) -> bool:
    return to_status in OPEN_PROJECT_STATUS_TRANSITIONS.get(from_status, frozenset())
