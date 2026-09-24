from django.db import models


class ProjectStatus(models.TextChoices):
    WAITING_TRIAL = "WAITING_TRIAL", "待试标"
    TRIAL = "TRIAL", "试标中"
    TRIAL_SUCCEEDED = "TRIAL_SUCCEEDED", "试标成功"
    RETROSPECTIVE = "RETROSPECTIVE", "复盘中"
    TRIAL_FAILED = "TRIAL_FAILED", "试标失败"
    QUOTING = "QUOTING", "报价中"
    ESTABLISHED = "ESTABLISHED", "已立项"
    OPERATING = "OPERATING", "执行中"
    ACCEPTING = "ACCEPTING", "验收中"
    SETTLING = "SETTLING", "结算中"
    CLOSED = "CLOSED", "已结项"
    VOIDED = "VOIDED", "已作废"
    CANCELLED = "CANCELLED", "已取消"


PROJECT_STATUS_VALUES = tuple(status.value for status in ProjectStatus)
PROJECT_STATUS_LABELS = dict(ProjectStatus.choices)
TRIAL_PROJECT_STATUSES = frozenset(
    {
        ProjectStatus.WAITING_TRIAL,
        ProjectStatus.TRIAL,
        ProjectStatus.TRIAL_SUCCEEDED,
        ProjectStatus.RETROSPECTIVE,
        ProjectStatus.TRIAL_FAILED,
    }
)
TERMINAL_PROJECT_STATUSES = frozenset(
    {
        ProjectStatus.CLOSED,
        ProjectStatus.TRIAL_FAILED,
        ProjectStatus.VOIDED,
        ProjectStatus.CANCELLED,
    }
)
PROJECT_STATUS_TRANSITIONS = {
    ProjectStatus.WAITING_TRIAL: frozenset({ProjectStatus.TRIAL, ProjectStatus.VOIDED}),
    ProjectStatus.TRIAL: frozenset(
        {
            ProjectStatus.TRIAL_SUCCEEDED,
            ProjectStatus.RETROSPECTIVE,
            ProjectStatus.CANCELLED,
        }
    ),
    ProjectStatus.TRIAL_SUCCEEDED: frozenset({ProjectStatus.RETROSPECTIVE}),
    ProjectStatus.RETROSPECTIVE: frozenset(
        {ProjectStatus.TRIAL_SUCCEEDED, ProjectStatus.TRIAL_FAILED}
    ),
    ProjectStatus.TRIAL_FAILED: frozenset(),
    ProjectStatus.QUOTING: frozenset({ProjectStatus.ESTABLISHED, ProjectStatus.CANCELLED}),
    ProjectStatus.ESTABLISHED: frozenset({ProjectStatus.OPERATING, ProjectStatus.CANCELLED}),
    ProjectStatus.OPERATING: frozenset({ProjectStatus.ACCEPTING, ProjectStatus.CANCELLED}),
    ProjectStatus.ACCEPTING: frozenset(
        {
            ProjectStatus.OPERATING,
            ProjectStatus.SETTLING,
            ProjectStatus.CANCELLED,
        }
    ),
    ProjectStatus.SETTLING: frozenset({ProjectStatus.CLOSED}),
    ProjectStatus.CLOSED: frozenset(),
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
