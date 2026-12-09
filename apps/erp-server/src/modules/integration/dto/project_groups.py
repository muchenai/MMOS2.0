from typing import Annotated, Literal

from ninja import Schema
from pydantic import Field, field_validator

from erp_server.business import StrictSchema


class GroupConfigurationInput(StrictSchema):
    version: int = Field(ge=0)
    idempotency_key: str = Field(min_length=1, max_length=128)
    enabled: bool
    person_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=50)
    department_ids: list[Annotated[int, Field(gt=0, strict=True)]] = Field(max_length=50)

    @field_validator("person_ids", "department_ids")
    @classmethod
    def unique_ids(cls, value):
        return sorted(set(value))


class GroupOption(Schema):
    id: int
    label: str


class GroupAutomaticMemberRule(Schema):
    code: str
    label: str
    description: str
    group_role: Literal["OWNER", "MEMBER", "BOT"]
    required: bool


AUTOMATIC_GROUP_MEMBER_RULES: tuple[dict[str, object], ...] = (
    {
        "code": "pm",
        "label": "责任 PM",
        "description": "立项申请指定的项目经理（子项目为子项目责任 PM）；自动入群并设为群主",
        "group_role": "OWNER",
        "required": True,
    },
    {
        "code": "pa",
        "label": "PA",
        "description": "立项申请填写的 PA（支持多人），未填时不拉入",
        "group_role": "MEMBER",
        "required": False,
    },
    {
        "code": "qa_lead",
        "label": "QA 负责人",
        "description": "立项申请填写的 QA 负责人（支持多人），未填时不拉入",
        "group_role": "MEMBER",
        "required": False,
    },
    {
        "code": "deputy_pm",
        "label": "代理 PM",
        "description": "立项申请填写的代理 PM，未填时不拉入",
        "group_role": "MEMBER",
        "required": False,
    },
    {
        "code": "mentor_pm",
        "label": "带教 PM",
        "description": "立项申请填写的带教 PM，未填时不拉入",
        "group_role": "MEMBER",
        "required": False,
    },
    {
        "code": "initiator",
        "label": "立项发起人",
        "description": "提交该次立项申请的操作人，与项目角色重复时自动去重",
        "group_role": "MEMBER",
        "required": True,
    },
    {
        "code": "bot",
        "label": "项目应用机器人",
        "description": "负责创建并核验项目群的应用机器人，自动入群",
        "group_role": "BOT",
        "required": True,
    },
)


def default_automatic_member_rules() -> list[dict[str, object]]:
    return [dict(item) for item in AUTOMATIC_GROUP_MEMBER_RULES]


class GroupConfigurationOut(Schema):
    sync_config_id: int
    company_id: int
    company_name: str
    app_id: str
    tenant_name: str
    enabled: bool
    version: int
    person_ids: list[int]
    department_ids: list[int]
    people: list[GroupOption]
    departments: list[GroupOption]
    automatic_members: list[GroupAutomaticMemberRule] = Field(
        default_factory=default_automatic_member_rules
    )
    execution_enabled: bool


class GroupConfigurationOptions(Schema):
    people: list[GroupOption]
    departments: list[GroupOption]


class ProjectGroupResult(Schema):
    excluded_member_count: int = 0
    owner_name: str = ""
    request_id: str | None
    state: Literal["PENDING", "RUNNING", "SUCCEEDED", "FAILED", "UNKNOWN"] | None
    group_name: str
    chat_id: str
    reason: str
    member_count: int
    verified_member_count: int
