"""Whitelist for persisted external identities. Raw upstream responses never persist."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PersonLinkCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str = Field(max_length=128)
    employee_no: str = Field(max_length=64)
    user_id: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    open_id: str = Field(min_length=1, max_length=128, pattern=r"^\S+$")
    union_id: str | None = Field(default=None, max_length=128)
    app_id: str = Field(min_length=1, max_length=64)
    tenant_key: str = Field(min_length=1, max_length=128)
    department_labels: list[str] = Field(default_factory=list, max_length=100)
    status: Literal["ACTIVE", "INACTIVE"]
