"""根据标准化来源记录生成候选人导入和补采预检结果。"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

from modules.hr.candidate_intake_policy import CandidateIntakeOutcome, candidate_intake_outcome


class RecruitmentLinkStatus(StrEnum):
    READY = "ready"
    MISSING = "missing"
    DUPLICATE = "duplicate"
    INCOMPLETE = "incomplete"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class CandidateSourceRow:
    source_record_id: str
    recruitment_number: str | None
    arrival_date: date | None
    first_day_status: str | None
    is_part_time: bool | None
    project_conflict: bool = False
    name: str | None = None


@dataclass(frozen=True)
class CandidatePreviewRow:
    source_record_id: str
    outcome: CandidateIntakeOutcome
    recruitment_link: RecruitmentLinkStatus


@dataclass(frozen=True)
class CandidateSupplementCriteria:
    """保存并校验人事填写的补采条件。"""

    name: str | None = None
    arrival_from: date | None = None
    arrival_through: date | None = None

    def __post_init__(self) -> None:
        if (self.arrival_from is None) != (self.arrival_through is None):
            raise ValueError("Candidate supplement requires both arrival range dates")
        if self.arrival_from is not None and self.arrival_through is not None:
            if self.arrival_from > self.arrival_through:
                raise ValueError("Candidate supplement arrival range is reversed")
        elif not self.name or not self.name.strip():
            raise ValueError("Candidate supplement requires a name or arrival range")

    # 同时填写姓名和日期时，记录须满足两个条件。
    def matches(self, row: CandidateSourceRow) -> bool:
        if self.name and self.name.strip():
            expected_name = self.name.strip().casefold()
            actual_name = (row.name or "").strip().casefold()
            if expected_name not in actual_name:
                return False
        if self.arrival_from is None or self.arrival_through is None:
            return True
        return (
            row.arrival_date is not None
            and self.arrival_from <= row.arrival_date <= self.arrival_through
        )


def candidate_batch_date(started_at: datetime) -> date:
    """在读取第一页前确定北京时间业务日期，供整批记录使用。"""
    if started_at.utcoffset() is None:
        raise ValueError("Candidate batch start must have a time zone")
    return started_at.astimezone(ZoneInfo("Asia/Shanghai")).date()


def preview_candidate_intake(
    rows: Iterable[CandidateSourceRow],
    *,
    business_date: date,
    recruitment_sources: Mapping[str, Iterable[str]] | None,
) -> list[CandidatePreviewRow]:
    """用完整的关联来源范围核验招聘编号。

    来源范围尚未核验完整时传入空值。跨多个表关联时，记录标识须包含来源信息。
    """
    return _preview_candidates(
        rows, business_date=business_date, recruitment_sources=recruitment_sources
    )


def preview_candidate_supplement(
    rows: Iterable[CandidateSourceRow],
    *,
    criteria: CandidateSupplementCriteria,
    recruitment_sources: Mapping[str, Iterable[str]] | None,
) -> list[CandidatePreviewRow]:
    """按人事填写的条件预检记录，允许查询往日到岗人员。"""
    return _preview_candidates(rows, criteria=criteria, recruitment_sources=recruitment_sources)


def summarize_candidate_source(rows, *, started_at):
    """Report proposed intake; a single view cannot prove global number uniqueness."""
    business_date = candidate_batch_date(started_at)
    candidates = [CandidateSourceRow(**row) for row in rows]
    preview = preview_candidate_intake(
        candidates, business_date=business_date, recruitment_sources=None
    )
    eligible = [
        row
        for row in candidates
        if row.arrival_date == business_date and row.first_day_status == "培训中"
    ]
    roles = Counter(row.outcome.value for row in preview)
    numbers = Counter(row.recruitment_number for row in eligible if row.recruitment_number)
    return {
        "business_date": business_date.isoformat(),
        "records": len(candidates),
        "eligible": len(eligible),
        "internal": roles[CandidateIntakeOutcome.INTERNAL],
        "external": roles[CandidateIntakeOutcome.EXTERNAL],
        "needs_review": roles[CandidateIntakeOutcome.REVIEW],
        "missing_numbers": sum(not row.recruitment_number for row in eligible),
        "duplicate_numbers_in_view": sum(count > 1 for count in numbers.values()),
    }


def _preview_candidates(
    rows: Iterable[CandidateSourceRow],
    *,
    recruitment_sources: Mapping[str, Iterable[str]] | None,
    business_date: date | None = None,
    criteria: CandidateSupplementCriteria | None = None,
) -> list[CandidatePreviewRow]:
    rows = tuple(rows)
    # 来源记录标识必须非空且唯一，才能逐条给出预检结果。
    row_ids = Counter(row.source_record_id for row in rows)
    if any(not source_id.strip() or count > 1 for source_id, count in row_ids.items()):
        raise ValueError("Candidate preview requires nonblank, distinct source record IDs")

    # 合并已核实的来源范围和当前批次，检查跨日期的同号记录。
    verified = None
    if recruitment_sources is not None:
        verified = {number: set(ids) for number, ids in recruitment_sources.items()}
        for row in rows:
            if row.recruitment_number:
                verified.setdefault(row.recruitment_number, set()).add(row.source_record_id)

    result = []
    for row in rows:
        # 人事补采使用手动条件，定时导入使用批次日期和首日状态。
        if criteria is not None:
            if not criteria.matches(row):
                continue
            if row.is_part_time is None or row.project_conflict:
                outcome = CandidateIntakeOutcome.REVIEW
            elif row.is_part_time:
                outcome = CandidateIntakeOutcome.EXTERNAL
            else:
                outcome = CandidateIntakeOutcome.INTERNAL
        else:
            assert business_date is not None
            outcome = candidate_intake_outcome(
                business_date=business_date,
                arrival_date=row.arrival_date,
                first_day_status=row.first_day_status,
                is_part_time=row.is_part_time,
                project_conflict=row.project_conflict,
            )
        # 内部候选人需要核对招聘编号，供后续关联入职资料。
        link = RecruitmentLinkStatus.NOT_APPLICABLE
        if outcome == CandidateIntakeOutcome.INTERNAL:
            number = row.recruitment_number
            if not number or not number.strip():
                link = RecruitmentLinkStatus.MISSING
            elif verified is None:
                link = RecruitmentLinkStatus.INCOMPLETE
            elif len(verified[number]) > 1:
                link = RecruitmentLinkStatus.DUPLICATE
            else:
                link = RecruitmentLinkStatus.READY
        result.append(CandidatePreviewRow(row.source_record_id, outcome, link))
    return result
