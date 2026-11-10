"""MMOS-12：2.8.1第17项的外部名单无产出判定，不修改身份或项目历史。"""

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo


class InactivityAction(StrEnum):
    KEEP = "KEEP"
    END_CURRENT_RELATION = "END_CURRENT_RELATION"
    PRESERVE_PREVIOUS = "PRESERVE_PREVIOUS"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


@dataclass(frozen=True)
class InactivityDecision:
    action: InactivityAction
    reason: str
    elapsed_days: int | None = None


def evaluate_external_inactivity(
    *,
    latest_business_date: date | None,
    observed_at: datetime,
    source_read_complete: bool,
) -> InactivityDecision:
    """调用方须先核验人员、项目和来源映射；本函数只判断15天规则。

    latest_business_date是可靠匹配记录的最新业务日期，不是同步时间。
    返回结束建议不代表已执行；名单服务仍须校验权限、幂等并保存依据。
    项目最终验收结束是独立规则，不受本函数的读取失败分支阻止。
    """
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        raise ValueError("判定时间必须带时区")
    if type(source_read_complete) is not bool:
        raise ValueError("来源完整读取结果必须明确为布尔值")
    # 分页未读完和读取失败均不能触发自动退出，保留最近成功名单。
    if not source_read_complete:
        return InactivityDecision(InactivityAction.PRESERVE_PREVIOUS, "来源未完整读取")
    if latest_business_date is None:
        return InactivityDecision(InactivityAction.REVIEW_REQUIRED, "缺少可靠产出业务日期")
    if type(latest_business_date) is not date:
        raise ValueError("产出业务日期必须是日期，不能使用同步时间")
    today = observed_at.astimezone(ZoneInfo("Asia/Shanghai")).date()
    elapsed_days = (today - latest_business_date).days
    if elapsed_days < 0:
        return InactivityDecision(InactivityAction.REVIEW_REQUIRED, "产出业务日期晚于当前日期")
    if elapsed_days > 15:
        return InactivityDecision(
            InactivityAction.END_CURRENT_RELATION, "连续超过15天无产出", elapsed_days
        )
    return InactivityDecision(InactivityAction.KEEP, "尚未超过15天", elapsed_days)
