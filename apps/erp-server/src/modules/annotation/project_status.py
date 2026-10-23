from django.db import models


class ProjectStatus(models.TextChoices):
    WAITING_TRIAL = "WAITING_TRIAL", "待试标"
    TRIAL = "TRIAL", "试标中"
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
    ProjectStatus.WAITING_TRIAL: frozenset({ProjectStatus.TRIAL, ProjectStatus.VOIDED}),
    ProjectStatus.TRIAL: frozenset(
        {
            ProjectStatus.QUOTING,
            ProjectStatus.WAITING_QUOTE,
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.CANCELLED,
            ProjectStatus.TRIAL_FAILED,
        }
    ),
    ProjectStatus.TRIAL_SUCCEEDED: frozenset(
        {
            ProjectStatus.TRIAL_FAILED,
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.QUOTING,
            ProjectStatus.WAITING_QUOTE,
        }
    ),
    ProjectStatus.RETROSPECTIVE: frozenset(
        {
            ProjectStatus.QUOTING,
            ProjectStatus.WAITING_QUOTE,
            ProjectStatus.ENDED,
            ProjectStatus.TRIAL_FAILED,
        }
    ),
    ProjectStatus.TRIAL_FAILED: frozenset(
        {ProjectStatus.RETROSPECTIVE, ProjectStatus.QUOTING, ProjectStatus.WAITING_QUOTE}
    ),
    ProjectStatus.QUOTING: frozenset(
        {
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.ESTABLISHED,
            ProjectStatus.CANCELLED,
            ProjectStatus.WAITING_QUOTE,
        }
    ),
    ProjectStatus.WAITING_QUOTE: frozenset(
        {
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.ESTABLISHED,
            ProjectStatus.CANCELLED,
            ProjectStatus.QUOTING,
        }
    ),
    ProjectStatus.ESTABLISHED: frozenset({ProjectStatus.OPERATING, ProjectStatus.CANCELLED}),
    ProjectStatus.OPERATING: frozenset(
        {
            ProjectStatus.ACCEPTING,
            ProjectStatus.PAUSED,
            ProjectStatus.DELIVERY_COMPLETED,
            ProjectStatus.CANCELLED,
        }
    ),
    ProjectStatus.PAUSED: frozenset(
        {ProjectStatus.OPERATING, ProjectStatus.DELIVERY_COMPLETED, ProjectStatus.CANCELLED}
    ),
    ProjectStatus.DELIVERY_COMPLETED: frozenset({ProjectStatus.CLOSED}),
    ProjectStatus.ACCEPTING: frozenset(
        {
            ProjectStatus.OPERATING,
            ProjectStatus.SETTLING,
            ProjectStatus.CANCELLED,
        }
    ),
    ProjectStatus.SETTLING: frozenset({ProjectStatus.CLOSED}),
    ProjectStatus.CLOSED: frozenset({ProjectStatus.DELIVERY_COMPLETED}),
    ProjectStatus.ENDED: frozenset(),
    ProjectStatus.VOIDED: frozenset(),
    ProjectStatus.CANCELLED: frozenset(),
}
OPEN_PROJECT_STATUS_TRANSITIONS = {
    ProjectStatus.WAITING_TRIAL: frozenset({ProjectStatus.VOIDED}),
}


def can_transition_project_status(from_status: str, to_status: str) -> bool:
    return to_status in PROJECT_STATUS_TRANSITIONS.get(from_status, frozenset())


def is_open_project_status_transition(from_status: str, to_status: str) -> bool:
    return to_status in OPEN_PROJECT_STATUS_TRANSITIONS.get(from_status, frozenset())
