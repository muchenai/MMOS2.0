"""标准补发表 DTO：不把源表明细或证件放进命令参数与普通回执。"""

from ninja import Schema
from pydantic import Field

from erp_server.business import StrictSchema

from .schemas_monthly_trial import MonthText


class ArrearsFileIn(StrictSchema):
    month: MonthText
    file: str = Field(min_length=1, max_length=500)


class ArrearsImportOut(Schema):
    batch_id: int
    month: str
    row_count: int
    source_sha256: str


class ArrearsTemplateMeta(Schema):
    path: str
    size: int
    content_type: str | None = None
