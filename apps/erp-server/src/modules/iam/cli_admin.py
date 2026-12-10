"""Phase 5 CLI adapter for IAM authorization governance and user-person links."""

from __future__ import annotations

from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    build_sensitive_preview,
    list_output,
    paged_output,
    read_spec,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec

from .authorization_schemas import (
    AuthorizationChange,
    AuthorizationDelete,
    AuthorizationDeleteSave,
    AuthorizationEventPage,
    AuthorizationExplanation,
    AuthorizationLegacyPage,
    AuthorizationOption,
    AuthorizationPreview,
    AuthorizationSave,
    AuthorizationSaved,
    AuthorizationState,
)
from .diagnosis_schemas import (
    DiagnosisObjectType,
    PermissionDiagnosisInput,
    PermissionDiagnosisOptions,
    PermissionDiagnosisOut,
)

_PREFIX = "/api/v1/iam/"


class PersonLinkInput(StrictSchema):
    user_id: PositiveId
    person_id: PositiveId


class UserOption(Schema):
    user_id: int
    employee_no: str
    display_name: str
    person_id: int | None


class UserOptions(Schema):
    count: int
    items: list[UserOption]


class PersonLinkOption(Schema):
    id: int
    label: str


class PersonLinkOptions(Schema):
    count: int
    items: list[PersonLinkOption]


class SearchPageInput(StrictSchema):
    search: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class PersonIdInput(StrictSchema):
    person_id: PositiveId


class DiagnosisOptionsInput(StrictSchema):
    object_type: DiagnosisObjectType
    search: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


AuthorizationPreviewCliInput = strict_input_from(
    "CliAuthorizationPreviewInput", AuthorizationChange
)
AuthorizationDeletePreviewCliInput = strict_input_from(
    "CliAuthorizationDeletePreviewInput", AuthorizationDelete
)
AuthorizationSaveCliInput = strict_input_from("CliAuthorizationSaveInput", AuthorizationSave)
AuthorizationDeleteCliInput = strict_input_from(
    "CliAuthorizationDeleteSaveInput", AuthorizationDeleteSave
)
PermissionDiagnosisCliInput = strict_input_from(
    "CliPermissionDiagnosisInput", PermissionDiagnosisInput
)
AuthorizationPeopleOptionsOut = list_output(
    AuthorizationOption, name="CliAuthorizationPeopleOptionsOut"
)

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "iam.authorization.state",
        "iam:authorization:read",
        EmptyInput,
        AuthorizationState,
        f"GET {_PREFIX}authorization/state",
        domain="iam",
        group="iam",
        title_zh="读取当前权限配置状态",
    ),
    read_spec(
        "iam.authorization.preview",
        "iam:authorization:read",
        AuthorizationPreviewCliInput,
        AuthorizationPreview,
        f"POST {_PREFIX}authorization/preview",
        domain="iam",
        group="iam",
        title_zh="预览权限变更影响",
    ),
    read_spec(
        "iam.authorization.delete-preview",
        "iam:authorization:read",
        AuthorizationDeletePreviewCliInput,
        AuthorizationPreview,
        f"POST {_PREFIX}authorization/delete-preview",
        domain="iam",
        group="iam",
        title_zh="预览权限角色/绑定删除影响",
    ),
    read_spec(
        "iam.authorization.archives",
        "iam:authorization:read",
        SearchPageInput,
        paged_output(AuthorizationEventPage),
        f"GET {_PREFIX}authorization/archives",
        domain="iam",
        group="iam",
        title_zh="查询权限归档历史记录",
        pagination_mode="offset",
    ),
    read_spec(
        "iam.authorization.events",
        "iam:authorization:read",
        SearchPageInput,
        paged_output(AuthorizationEventPage),
        f"GET {_PREFIX}authorization/events",
        domain="iam",
        group="iam",
        title_zh="查询权限发布与变更事件",
        pagination_mode="offset",
    ),
    read_spec(
        "iam.authorization.legacy",
        "iam:authorization:read",
        SearchPageInput,
        paged_output(AuthorizationLegacyPage),
        f"GET {_PREFIX}authorization/legacy",
        domain="iam",
        group="iam",
        title_zh="查询旧版遗留权限清单",
        pagination_mode="offset",
    ),
    read_spec(
        "iam.authorization.people-options",
        "iam:authorization:read",
        SearchPageInput,
        AuthorizationPeopleOptionsOut,
        f"GET {_PREFIX}authorization/people-options",
        domain="iam",
        group="iam",
        title_zh="查询权限配置可选人员",
        pagination_mode="none",
    ),
    read_spec(
        "iam.authorization.person.explain",
        "iam:authorization:read",
        PersonIdInput,
        AuthorizationExplanation,
        f"GET {_PREFIX}authorization/people/{{person_id}}",
        domain="iam",
        group="iam",
        title_zh="查看指定人员有效权限解释",
    ),
    read_spec(
        "iam.authorization.diagnosis",
        "iam:authorization:read",
        PermissionDiagnosisCliInput,
        PermissionDiagnosisOut,
        f"POST {_PREFIX}authorization/diagnosis",
        domain="iam",
        group="iam",
        title_zh="执行对象级权限归因诊断",
    ),
    read_spec(
        "iam.authorization.diagnosis.options",
        "iam:authorization:read",
        DiagnosisOptionsInput,
        PermissionDiagnosisOptions,
        f"GET {_PREFIX}authorization/diagnosis/options",
        domain="iam",
        group="iam",
        title_zh="查询权限诊断可选业务对象",
        pagination_mode="none",
    ),
    read_spec(
        "iam.person-link.options",
        "iam:person-link:read",
        SearchPageInput,
        paged_output(PersonLinkOptions),
        f"GET {_PREFIX}person-link-options",
        domain="iam",
        group="iam",
        title_zh="查询账号人员关联可选人员",
        pagination_mode="offset",
    ),
    read_spec(
        "iam.user.options",
        "iam:person-link:read",
        SearchPageInput,
        paged_output(UserOptions),
        f"GET {_PREFIX}user-options",
        domain="iam",
        group="iam",
        title_zh="查询系统登录账号选项",
        pagination_mode="offset",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "iam.authorization.save",
        "iam:authorization:write",
        AuthorizationSaveCliInput,
        AuthorizationSaved,
        f"POST {_PREFIX}authorization/save",
        domain="iam",
        group="iam",
        title_zh="发布保存权限配置变更",
        confirmation_mode="session",
    ),
    write_spec(
        "iam.authorization.delete",
        "iam:authorization:write",
        AuthorizationDeleteCliInput,
        AuthorizationSaved,
        f"POST {_PREFIX}authorization/delete",
        domain="iam",
        group="iam",
        title_zh="确认删除权限角色或绑定",
        confirmation_mode="session",
    ),
    write_spec(
        "iam.person-link.create",
        "iam:person-link:write",
        PersonLinkInput,
        PersonLinkInput,
        f"POST {_PREFIX}person-links",
        domain="iam",
        group="iam",
        title_zh="绑定系统登录账号与人员主档",
        confirmation_mode="session",
    ),
)

ALL_SPECS: tuple[OperationSpec, ...] = _READ_SPECS + _SENSITIVE_SPECS


def cli_operations() -> tuple[OperationSpec, ...]:
    return ALL_SPECS


def cli_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "iam.authorization.state":
        return services.authorization_state(actor)
    if command_id == "iam.authorization.preview":
        return services.authorization_preview(actor, params)
    if command_id == "iam.authorization.delete-preview":
        return services.authorization_delete_preview(actor, params)
    if command_id == "iam.authorization.archives":
        return with_pagination(
            services.authorization_archives(
                actor,
                params.get("search", ""),
                params.get("offset", 0),
                params.get("limit", 50),
            ),
            params,
        )
    if command_id == "iam.authorization.events":
        return with_pagination(
            services.authorization_events(
                actor,
                params.get("search", ""),
                params.get("offset", 0),
                params.get("limit", 50),
            ),
            params,
        )
    if command_id == "iam.authorization.legacy":
        return with_pagination(
            services.authorization_legacy(
                actor,
                params.get("search", ""),
                params.get("offset", 0),
                params.get("limit", 50),
            ),
            params,
        )
    if command_id == "iam.authorization.people-options":
        items = services.authorization_people_options(
            actor,
            params.get("search", ""),
            params.get("offset", 0),
            params.get("limit", 50),
        )
        return {"items": items}
    if command_id == "iam.authorization.person.explain":
        return services.authorization_explain(actor, params["person_id"])
    if command_id == "iam.authorization.diagnosis":
        return services.permission_diagnosis(actor, params)
    if command_id == "iam.authorization.diagnosis.options":
        return services.permission_diagnosis_options(
            actor,
            object_type=params["object_type"],
            search=params.get("search", ""),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "iam.person-link.options":
        return with_pagination(
            services.person_link_options(
                actor,
                search=params.get("search", ""),
                offset=params.get("offset", 0),
                limit=params.get("limit", 50),
            ),
            params,
        )
    if command_id == "iam.user.options":
        return with_pagination(
            services.user_options(
                actor,
                search=params.get("search", ""),
                offset=params.get("offset", 0),
                limit=params.get("limit", 50),
            ),
            params,
        )
    raise ValueError(f"Unknown iam CLI read: {command_id}")


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services

    if command_id == "iam.authorization.save":
        state = services.authorization_state(actor)
        impact = {
            "command_id": command_id,
            "current_revision": state.get("revision") if isinstance(state, dict) else None,
            "expected_revision": params.get("expected_revision"),
        }
        return build_sensitive_preview(
            params,
            summary="发布保存权限配置变更",
            impact=impact,
            target_type="iam_authorization",
            target_id="global",
        )
    if command_id == "iam.authorization.delete":
        state = services.authorization_state(actor)
        impact = {
            "command_id": command_id,
            "current_revision": state.get("revision") if isinstance(state, dict) else None,
            "expected_revision": params.get("expected_revision"),
            "target_kind": params.get("target_kind"),
            "target_id": params.get("target_id"),
        }
        target_kind = params.get("target_kind", "")
        target_id = params.get("target_id", "")
        return build_sensitive_preview(
            params,
            summary=f"删除权限对象（{target_kind} #{target_id}）",
            impact=impact,
            target_type="iam_authorization_delete",
            target_id=str(target_id),
        )
    if command_id == "iam.person-link.create":
        services.user_options(actor, limit=1)
        impact = {
            "command_id": command_id,
            "user_id": params["user_id"],
            "person_id": params["person_id"],
        }
        return build_sensitive_preview(
            params,
            summary=f"绑定登录账号 #{params['user_id']} 到人员 #{params['person_id']}",
            impact=impact,
            target_type="user_person_link",
            target_id=f"{params['user_id']}:{params['person_id']}",
            bindings={"user_id": params["user_id"], "person_id": params["person_id"]},
        )
    raise ValueError(f"Unknown iam CLI sensitive preview: {command_id}")


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    if command_id == "iam.authorization.save":
        out = services.authorization_save(actor, params)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "iam.authorization.delete":
        out = services.authorization_delete(actor, params)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "iam.person-link.create":
        out = services.link_person(actor, user_id=params["user_id"], person_id=params["person_id"])
        return {"user_id": params["user_id"], "person_id": params["person_id"]}, out
    raise ValueError(f"Unknown iam CLI sensitive execute: {command_id}")


def cli_sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {"iam.authorization.save", "iam.authorization.delete"}:
        services.authorization_state(actor)
        return reference["snapshot"]
    if command_id == "iam.person-link.create":
        services.user_options(actor, limit=1)
        return {"user_id": reference["user_id"], "person_id": reference["person_id"]}
    raise ValueError(f"Unknown iam CLI sensitive result: {command_id}")
