"""有归属的核定成本发布件：固定私有路径、内容寻址、逐条来源与范围校验。"""

import hashlib
import json
from datetime import date
from typing import Annotated, Literal

from django.core.files.storage import default_storage
from ninja.errors import HttpError
from pydantic import Field, ValidationError

from erp_server.business import PositiveId, StrictSchema

from ..schemas_commissions import Basis, Number
from ..schemas_monthly_trial import MonthText

CostKey = Literal["part_time", "employee_theory", "overage", "subsidy", "performance", "other"]
MAX_BYTES = 4 * 1024 * 1024


class CostEvidenceItem(StrictSchema):
    subject: Annotated[str, Field(pattern=r"^(acceptance|trial):[1-9][0-9]{0,18}$")]
    project_id: PositiveId
    period_start: date
    period_end: date
    costs: dict[CostKey, Number] = Field(min_length=1)
    basis: Basis


class CostEvidence(StrictSchema):
    schema_version: Literal[1]
    state: Literal["CONFIRMED"]
    salary_month: MonthText
    source_ref: Basis
    rows: list[CostEvidenceItem] = Field(min_length=1, max_length=20000)


def _unique(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError
        out[k] = v
    return out


def parse_cost_evidence(raw, month, digest):
    try:
        if len(raw) > MAX_BYTES or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError
        doc = CostEvidence.model_validate(
            json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        )
        if doc.salary_month != month:
            raise ValueError
        rows = {r.subject: r.model_dump(mode="json") for r in doc.rows}
        if len(rows) != len(doc.rows) or any(r.period_start > r.period_end for r in doc.rows):
            raise ValueError
        return {
            key: {**row, "source_ref": doc.source_ref, "digest": digest}
            for key, row in rows.items()
        }
    except (ValueError, ValidationError, RecursionError, UnicodeError):
        raise HttpError(422, "核定成本发布件的内容、归属月、唯一行或指纹不符") from None


def load_cost_evidence(month, digest):
    if digest is None:
        return {}
    path = f"payroll/commission-costs/{month}/{digest}.json"
    try:
        if not 0 < default_storage.size(path) <= MAX_BYTES:
            raise HttpError(422, "核定成本发布件超出允许大小")
        with default_storage.open(path, "rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except HttpError:
        raise
    except Exception:
        # 私有存储异常可能含签名或对象名，不向普通日志/调用方回显。
        raise HttpError(409, "核定成本发布件不可读取，请核对私有存储及文件指纹") from None
    return parse_cost_evidence(raw, month, digest)
