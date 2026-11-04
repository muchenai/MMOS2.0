from datetime import datetime
from typing import Annotated

from ninja import Schema
from pydantic import Field

TypeName = Annotated[str, Field(min_length=1, max_length=64)]
TypeAlias = Annotated[str, Field(min_length=1, max_length=128)]
Version = Annotated[int, Field(ge=1)]


class OutputPersonTypeOut(Schema):
    id: int
    code: str
    billing_key: str
    name: str
    aliases: list[str]
    enabled: bool
    notes: str
    version: int
    updated_by_name: str
    updated_at: datetime


class OutputPersonTypeListOut(Schema):
    items: list[OutputPersonTypeOut]
    total: int
    revision: int
    can_manage: bool


class OutputPersonTypeCreateIn(Schema):
    name: TypeName
    aliases: list[TypeAlias] = Field(default_factory=list)
    enabled: bool = True
    notes: str = ""
    registry_version: Version


class OutputPersonTypeUpdateIn(OutputPersonTypeCreateIn):
    version: Version
