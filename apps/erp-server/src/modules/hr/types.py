"""HR 公开命令及只读投影类型；任职只接受明确 ID、版本与请求键。"""

from dataclasses import dataclass

# Stable schema of the people_projection service for cross-module consumers.
from .schemas import PersonnelDirectoryEntry as PersonnelDirectoryEntry


@dataclass(frozen=True)
class AssignmentCommand:
    company_id: int
    department_id: int
    position_id: int | None
    manager_id: int | None
    expected_version: int
    idempotency_key: str
    reason: str


@dataclass(frozen=True)
class DirectoryPersonCommand:
    """Worker 传入明确本地 ID 和旧值证据；不接受外部 ID、账号或就业状态。"""

    company_id: int
    employee_no: str
    name: str
    department_id: int
    position_id: int | None
    idempotency_key: str
    person_id: int | None = None
    expected_version: int | None = None
    before_name: str | None = None
    before_department_id: int | None = None
    before_position_id: int | None = None


@dataclass(frozen=True)
class DirectoryPersonResult:
    person_id: int
    assignment_id: int
    result_version: int
    changed: bool


# Shared approval-todo DTOs and the external presence decision vocabulary.
from .external_presence_policy import InactivityAction as InactivityAction  # noqa: E402
from .project_training_schemas import (  # noqa: E402
    TrainingReminderDetail as TrainingReminderDetail,
)
from .recruitment_schemas import RecruitmentRequestOut as RecruitmentRequestOut  # noqa: E402
from .schemas import ContractRenewalDetail as ContractRenewalDetail  # noqa: E402
