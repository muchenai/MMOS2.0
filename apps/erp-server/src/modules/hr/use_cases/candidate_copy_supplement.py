"""用飞书副本字段映射预检并补采脱敏候选人样本。"""

from collections import Counter
from collections.abc import Mapping
from datetime import UTC, datetime

from django.db import transaction

from ..candidate_intake_policy import CandidateIntakeOutcome
from .candidate_intake import CandidateSourceRow, candidate_batch_date, preview_candidate_supplement
from .candidate_sample_supplement import (
    _authorize,
    lock_local_candidate_updates,
    save_sample_candidate,
)

# 副本字段仅用于本地验证，正式来源须单独核对映射。
COPY_FIELDS = {
    "recruitment_number": "fldhDTv78Z",
    "role": "fld2txCfob",
    "project": "fldxUVnt3y",
    "arrival_date": "fldPd4UkQ3",
    "first_day_status": "fldVDAEfgP",
}
COPY_SOURCE_PREFIX = "local-feishu-copy:tblsIL8VdEDP5xVA:"


def _text(value):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("文本或单选字段格式无效")
    return value.strip() or None


def _map_record(record):
    if not isinstance(record, Mapping) or not isinstance(record.get("fields"), Mapping):
        raise ValueError("来源记录须包含字段对象")
    record_id = _text(record.get("record_id"))
    if not record_id or len(record_id) > 128:
        raise ValueError("来源记录标识无效")
    fields = record["fields"]
    if len(fields) > 100:
        raise ValueError("来源记录的字段数量超出限制")
    values = {key: fields.get(field_id) for key, field_id in COPY_FIELDS.items()}
    timestamp = values.pop("arrival_date")
    if timestamp is not None and type(timestamp) is not int:
        raise ValueError("到岗日期须为毫秒时间戳")
    try:
        arrival = (
            candidate_batch_date(datetime.fromtimestamp(timestamp / 1000, tz=UTC))
            if timestamp is not None
            else None
        )
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError("到岗日期超出有效范围") from exc

    details = {key: _text(value) for key, value in values.items()}
    role = details["role"]
    row = CandidateSourceRow(
        source_record_id=record_id,
        recruitment_number=details["recruitment_number"],
        arrival_date=arrival,
        first_day_status=details["first_day_status"],
        is_part_time=None if role is None else role == "兼职",
    )
    return row, {**details, "arrival_date": arrival.isoformat() if arrival else None}


@transaction.atomic
def supplement_candidate_copy(actor, records, *, criteria, apply=False):
    _authorize(actor, "hr.view_candidate")
    if apply:
        _authorize(actor, "hr.add_candidate")
        lock_local_candidate_updates()

    source_ids = Counter(
        record["record_id"].strip()
        for record in records
        if isinstance(record, Mapping) and isinstance(record.get("record_id"), str)
    )
    mapped = {}
    rows = []
    results = []
    for index, record in enumerate(records, start=1):
        source_id = record.get("record_id") if isinstance(record, Mapping) else None
        try:
            row, details = _map_record(record)
            if source_ids[row.source_record_id] > 1:
                raise ValueError("来源记录在文件中重复，请核对后重试")
        except ValueError as exc:
            results.append(
                {
                    "source_record_id": source_id[:128] if isinstance(source_id, str) else "",
                    "source_row": index,
                    "outcome": "review",
                    "recruitment_link": "not_applicable",
                    "created": False,
                    "issue": str(exc),
                }
            )
            continue
        rows.append(row)
        mapped[row.source_record_id] = (index, details)

    # 样本范围可能不完整。已发现的重复编号仍应提示，单条匹配保留待核验。
    preview = preview_candidate_supplement(rows, criteria=criteria, recruitment_sources={})
    for item in preview:
        index, details = mapped[item.source_record_id]
        link = item.recruitment_link.value
        if link == "ready":
            link = "incomplete"
        created = False
        if apply and item.outcome == CandidateIntakeOutcome.INTERNAL:
            created = save_sample_candidate(
                actor,
                item.source_record_id,
                source_prefix=COPY_SOURCE_PREFIX,
                details={
                    **details,
                    "source_record_id": item.source_record_id,
                    "source": "local_feishu_copy",
                    "recruitment_link": link,
                },
            )
        results.append(
            {
                "source_record_id": item.source_record_id,
                "source_row": index,
                "outcome": item.outcome.value,
                "recruitment_link": link,
                "created": created,
            }
        )
    return sorted(results, key=lambda result: result["source_row"])
