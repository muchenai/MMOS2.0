"""判断标准化后的候选人来源记录应如何处理。"""

from datetime import date
from enum import StrEnum


class CandidateIntakeOutcome(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"
    SKIP = "skip"
    REVIEW = "review"


def candidate_intake_outcome(
    *,
    business_date: date,
    arrival_date: date | None,
    first_day_status: str | None,
    is_part_time: bool | None,
    project_conflict: bool = False,
) -> CandidateIntakeOutcome:
    """按本批次的北京时间日期和来源状态判断是否纳入。"""
    # 到岗日期缺失时交由人事核对。
    if arrival_date is None:
        return CandidateIntakeOutcome.REVIEW
    if arrival_date != business_date or first_day_status != "培训中":
        return CandidateIntakeOutcome.SKIP
    # 符合日期和状态要求后，再按岗位及项目情况分流。
    if is_part_time is None or project_conflict:
        return CandidateIntakeOutcome.REVIEW
    if is_part_time:
        return CandidateIntakeOutcome.EXTERNAL
    return CandidateIntakeOutcome.INTERNAL
