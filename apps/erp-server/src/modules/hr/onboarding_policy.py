"""根据入职资料和办理结果判断建档条件及清单状态。"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum


@dataclass(frozen=True)
class OnboardingEvidence:
    training_passed: bool
    hiring_confirmed: bool
    account_activated: bool
    personal_data_complete: bool
    identity_verified: bool
    department_confirmed: bool
    position_confirmed: bool
    work_location_confirmed: bool
    manager_confirmed: bool
    abandoned: bool = False
    exited: bool = False


def onboarding_blockers(evidence: OnboardingEvidence) -> tuple[str, ...]:
    """返回暂缓建档或重试建档的全部原因。"""
    checks = (
        ("abandoned", not evidence.abandoned),
        ("exited", not evidence.exited),
        ("training", evidence.training_passed),
        ("hiring_intent", evidence.hiring_confirmed),
        ("account_activation", evidence.account_activated),
        ("personal_data", evidence.personal_data_complete),
        ("identity", evidence.identity_verified),
        ("department", evidence.department_confirmed),
        ("position", evidence.position_confirmed),
        ("work_location", evidence.work_location_confirmed),
        ("manager", evidence.manager_confirmed),
    )
    return tuple(reason for reason, satisfied in checks if not satisfied)


class ActivationTimeout(StrEnum):
    CONTINUE = "continue"
    REVIEW = "review"
    ABANDONED = "abandoned"


def account_activation_timeout(
    *,
    created_at: datetime | None,
    checked_at: datetime,
    account_activated: bool | None,
    already_built: bool,
    already_abandoned: bool,
) -> ActivationTimeout:
    """根据已核实的账号激活情况判断是否超时放弃。"""
    if already_abandoned:
        return ActivationTimeout.ABANDONED
    if already_built or account_activated is True:
        return ActivationTimeout.CONTINUE
    # 激活状态或时间证据不完整时交由人工核对。
    if (
        account_activated is None
        or created_at is None
        or created_at.utcoffset() is None
        or checked_at.utcoffset() is None
    ):
        return ActivationTimeout.REVIEW
    # 转换到同一时区后计算已过时间，超过七十二小时才判定超时。
    elapsed = checked_at.astimezone(UTC) - created_at.astimezone(UTC)
    if elapsed < timedelta(0):
        return ActivationTimeout.REVIEW
    if elapsed > timedelta(hours=72):
        return ActivationTimeout.ABANDONED
    return ActivationTimeout.CONTINUE


class ContractLaunchDecision(StrEnum):
    WAIT = "wait"
    LAUNCH = "launch"
    REUSE = "reuse"
    RECONCILE = "reconcile"
    STOP = "stop"


def decide_contract_launch(
    *,
    current_onboarding: bool,
    account_activated: bool,
    signing_materials_ready: bool,
    signing_configuration_verified: bool,
    has_verified_task: bool = False,
    has_unresolved_attempt: bool = False,
) -> ContractLaunchDecision:
    """Decide whether the current single-contract request can be sent to the provider."""
    if not current_onboarding:
        return ContractLaunchDecision.STOP
    if has_unresolved_attempt:
        return ContractLaunchDecision.RECONCILE
    if has_verified_task:
        return ContractLaunchDecision.REUSE
    if account_activated and signing_materials_ready and signing_configuration_verified:
        return ContractLaunchDecision.LAUNCH
    return ContractLaunchDecision.WAIT


class OnboardingChecklistStatus(StrEnum):
    IN_PROGRESS = "in_progress"
    AWAITING_CONTRACT = "awaiting_contract"
    COMPLETED = "completed"
    TERMINATED = "terminated"


class ContractSigningStatus(StrEnum):
    UNKNOWN = "unknown"
    UNSIGNED = "unsigned"
    SIGNED = "signed"


@dataclass(frozen=True)
class ContractSigningEvidence:
    """签署表回执中用于核对人员、任务和结果的字段。"""

    task_id: str
    flow_status: str
    recruitment_number: str | None = None
    verified_mce: str | None = None


def resolve_contract_signing_status(
    evidence: ContractSigningEvidence | None,
    *,
    expected_task_id: str,
    recruitment_number: str,
    previous: ContractSigningStatus = ContractSigningStatus.UNKNOWN,
    expected_mce: str | None = None,
    exit_completed: bool = False,
) -> ContractSigningStatus:
    """仅按已关联本次入职的有效任务更新合同状态。"""
    if exit_completed or evidence is None:
        return previous
    if not expected_task_id or evidence.task_id != expected_task_id:
        return previous

    # 招聘编号缺失时，才使用已经核实的员工编号作为关联依据。
    if evidence.recruitment_number:
        matched = evidence.recruitment_number == recruitment_number
    else:
        matched = bool(expected_mce and evidence.verified_mce == expected_mce)
    if not matched:
        return previous

    # 只有整个流程完成才确认签署。迟到的进行中回执保留已签结果。
    if evidence.flow_status == "已完成":
        return ContractSigningStatus.SIGNED
    if previous != ContractSigningStatus.SIGNED and evidence.flow_status in {
        "任务已创建",
        "填写中",
        "签署中",
        "待企业审批",
        "审批中",
    }:
        return ContractSigningStatus.UNSIGNED
    return previous


@dataclass(frozen=True)
class OnboardingChecklistState:
    status: OnboardingChecklistStatus
    blockers: tuple[str, ...]
    signing_status: ContractSigningStatus


def onboarding_checklist_state(
    evidence: OnboardingEvidence,
    *,
    personnel_saved: bool,
    exit_completed: bool,
    signing_status: ContractSigningStatus,
    previously_completed: bool = False,
) -> OnboardingChecklistState:
    """根据本次入职的办理结果生成清单状态。"""
    # 已完成的清单保留原结果，建档前已退出的办理转为终止。
    if previously_completed:
        return OnboardingChecklistState(
            OnboardingChecklistStatus.COMPLETED, (), ContractSigningStatus.SIGNED
        )
    if not personnel_saved and exit_completed:
        return OnboardingChecklistState(OnboardingChecklistStatus.TERMINATED, (), signing_status)
    # 建档条件齐全且保存成功后，根据合同签署结果确定清单状态。
    blockers = onboarding_blockers(evidence)
    if blockers or not personnel_saved:
        return OnboardingChecklistState(
            OnboardingChecklistStatus.IN_PROGRESS, blockers, signing_status
        )
    status = (
        OnboardingChecklistStatus.COMPLETED
        if signing_status == ContractSigningStatus.SIGNED
        else OnboardingChecklistStatus.AWAITING_CONTRACT
    )
    return OnboardingChecklistState(status, (), signing_status)
