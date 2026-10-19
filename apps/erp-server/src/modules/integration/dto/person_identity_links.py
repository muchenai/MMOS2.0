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


class PersonLinkReadProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    app_id: str = Field(min_length=1, max_length=64)
    tenant_key: str = Field(min_length=1, max_length=128)
    source: Literal["DIRECTORY", "USER_ID"]
    scope_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    pagination_complete: bool
    scope_rechecked: bool
    pages_read: int = Field(ge=0, le=1024)
    requests_made: int = Field(ge=1, le=1024)
    read_at: str = Field(min_length=1, max_length=64)
