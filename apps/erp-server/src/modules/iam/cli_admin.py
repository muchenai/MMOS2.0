"""Phase 5 CLI adapter for IAM authorization governance and user-person links."""

from __future__ import annotations

from django.conf import settings
from django.db.models import Q
from django.shortcuts import get_object_or_404
from ninja import Schema
from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    build_sensitive_preview,
    facts_digest,
    list_output,
    paged_output,
    read_spec,
    rehydrate_params,
    strict_input_from,
    to_json_safe,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import OperationSpec
from modules.hr.models import Person
from modules.organization.services import lock_structure_mutation

from .authorization_schemas import (
    AuthorizationBatchChange,
    AuthorizationBatchSave,
    AuthorizationBatchSaved,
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


class AuthorizationStateInput(StrictSchema):
    include_legacy: bool = True
    include_events: bool = True


class SearchPageInput(StrictSchema):
    search: str = Field(default="", max_length=200)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=50, ge=1, le=100)


class AuthorizationEventsInput(SearchPageInput):
    role_id: PositiveId | None = None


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
AuthorizationBatchPreviewCliInput = strict_input_from(
    "CliAuthorizationBatchPreviewInput", AuthorizationBatchChange
)
AuthorizationDeletePreviewCliInput = strict_input_from(
    "CliAuthorizationDeletePreviewInput", AuthorizationDelete
)
AuthorizationSaveCliInput = strict_input_from("CliAuthorizationSaveInput", AuthorizationSave)
AuthorizationBatchSaveCliInput = strict_input_from(
    "CliAuthorizationBatchSaveInput", AuthorizationBatchSave
)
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
        AuthorizationStateInput,
        AuthorizationState,
        f"GET {_PREFIX}authorization/state",
        domain="iam",
        group="iam",
        title_zh="读取当前权限配置状态",
    ),
    read_spec(
        "iam.authorization.preview",
        "iam:authorization:preview",
        AuthorizationPreviewCliInput,
        AuthorizationPreview,
        f"POST {_PREFIX}authorization/preview",
        domain="iam",
        group="iam",
        title_zh="预览权限变更影响",
    ),
    read_spec(
        "iam.authorization.batch-preview",
        "iam:authorization:preview",
        AuthorizationBatchPreviewCliInput,
        AuthorizationPreview,
        f"POST {_PREFIX}authorization/batch-preview",
        domain="iam",
        group="iam",
        title_zh="批量预览权限变更影响",
    ),
    read_spec(
        "iam.authorization.delete-preview",
        "iam:authorization:preview",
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
        AuthorizationEventsInput,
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
        "iam.authorization.batch-save",
        "iam:authorization:write",
        AuthorizationBatchSaveCliInput,
        AuthorizationBatchSaved,
        f"POST {_PREFIX}authorization/batch-save",
        domain="iam",
        group="iam",
        title_zh="批量发布保存权限配置变更",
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
        return services.authorization_state(
            actor,
            include_legacy=params.get("include_legacy", True),
            include_events=params.get("include_events", True),
        )
    if command_id == "iam.authorization.preview":
        return services.authorization_preview(actor, params)
    if command_id == "iam.authorization.batch-preview":
        return services.authorization_batch_preview(actor, params)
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
                role_id=params.get("role_id"),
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


def _describe_authorization_item(item: dict) -> tuple[dict, dict]:
    from .models import RoleProfile
    from .use_cases.authorization_expansion import syncable_role_bindings

    kind = item["kind"]
    target_id = item.get("id")
    role_name = ""
    if kind == "role":
        role_name = item.get("name", "")
        sync_enabled = bool(item.get("sync_existing_bindings"))
        sync_scope_count = len(item.get("sync_scopes") or [])
        sync_binding_ids = list(item.get("sync_binding_ids") or [])
        sync_binding_count = 0
        if sync_enabled and target_id:
            role_obj = RoleProfile.objects.filter(pk=target_id).first()
            if role_obj is not None:
                sync_binding_count = syncable_role_bindings(
                    role_obj, binding_ids=sync_binding_ids or None
                ).count()
        detail = {
            "kind": kind,
            "id": target_id,
            "role_name": role_name,
            "permission_count": len(item.get("permission_codes") or []),
            "sync_existing_bindings": sync_enabled,
            "sync_scope_count": sync_scope_count,
            "sync_binding_count": sync_binding_count,
            **({"sync_binding_ids": sync_binding_ids} if sync_binding_ids else {}),
            "reason": item.get("reason", ""),
        }
        target_label = f"角色 {role_name}" + (f" #{target_id}" if target_id else "")
    elif kind == "binding":
        role_id = item.get("role_id")
        if role_id:
            role_obj = RoleProfile.objects.select_related("group").filter(pk=role_id).first()
            if role_obj is not None:
                role_name = role_obj.group.name
        person_ids = list(item.get("person_ids") or [])
        detail = {
            "kind": kind,
            "id": target_id,
            "role_id": role_id,
            "role_name": role_name,
            "target_type": item.get("target_type", ""),
            "person_id": item.get("person_id"),
            **({"person_ids": person_ids} if person_ids else {}),
            "scope_count": len(item.get("scopes") or []),
            "reason": item.get("reason", ""),
        }
        target_label = f"授权绑定{f' #{target_id}' if target_id else ''}" + (
            f"（{role_name}）" if role_name else ""
        )
    else:
        detail = {
            "kind": kind,
            "id": target_id,
            "person_id": item.get("person_id"),
            "effect": item.get("effect", ""),
            "scope_count": len(item.get("scopes") or []),
            "reason": item.get("reason", ""),
        }
        target_label = f"人员例外{f' #{target_id}' if target_id else ''}"
    detail["target_label"] = target_label
    target_ref = {"kind": kind, "id": target_id}
    return detail, target_ref


def _affected_people_labels(summary_info: dict) -> list[str]:
    names = [str(person.get("name", "")) for person in summary_info.get("affected_people") or []]
    names = [name for name in names if name]
    if summary_info.get("truncated"):
        names.append("等（仅展示前 30 人）")
    return names


def cli_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services
    from .models import FeishuIdentity, LoginGrant, User, UserPersonLink
    from .use_cases.authorization import require as require_authz
    from .use_cases.person_links import require_link_admin

    if command_id == "iam.authorization.save":
        typed = rehydrate_params(AuthorizationSaveCliInput, params)
        rev, normalized, payload = services.verify_authorization_preview_token(
            actor, typed, lock=lock
        )
        detail, target_ref = _describe_authorization_item(normalized)
        summary_info = payload.get("summary") or {}
        affected_count = int(summary_info.get("affected_count", 0))
        affected_people = _affected_people_labels(summary_info)
        kind = normalized["kind"]
        target_id = normalized.get("id")
        impact = {
            "command_id": command_id,
            **detail,
            "current_revision": rev.version,
            "affected_count": affected_count,
            "affected_people": affected_people,
        }
        summary = f"发布保存权限配置变更（{detail['target_label']}"
        if kind == "role" and detail.get("sync_existing_bindings"):
            summary += (
                f"，同步 {detail['sync_scope_count']} 项范围至"
                f" {detail['sync_binding_count']} 条授权"
            )
        summary += f"，预计影响 {affected_count} 人）"
        return build_sensitive_preview(
            params,
            summary=summary,
            impact=impact,
            target_type="iam_authorization",
            target_id=str(target_id or "global"),
            bindings={
                "revision": rev.version,
                "kind": kind,
                "id": target_id,
                "targets": [target_ref],
                "snapshot_digest": facts_digest(payload["snapshot"]),
                "times_digest": facts_digest(payload["times"]),
                "token_digest": facts_digest(typed.get("preview_token", "")),
            },
        )
    if command_id == "iam.authorization.batch-save":
        typed = rehydrate_params(AuthorizationBatchSaveCliInput, params)
        rev, normalized, payload = services.verify_authorization_batch_preview_token(
            actor, typed, lock=lock
        )
        details = []
        targets = []
        for item in normalized["items"]:
            detail, target_ref = _describe_authorization_item(item)
            details.append(detail)
            targets.append(target_ref)
        summary_info = payload.get("summary") or {}
        affected_count = int(summary_info.get("affected_count", 0))
        affected_people = _affected_people_labels(summary_info)
        impact = {
            "command_id": command_id,
            "current_revision": rev.version,
            "item_count": len(details),
            "affected_count": affected_count,
            "affected_people": affected_people,
            "items": details,
            "reason": normalized["reason"],
        }
        summary = f"批量发布保存权限配置变更（共 {len(details)} 项，预计影响 {affected_count} 人）"
        return build_sensitive_preview(
            params,
            summary=summary,
            impact=impact,
            target_type="iam_authorization_batch",
            target_id=f"batch:{len(details)}",
            bindings={
                "revision": rev.version,
                "item_count": len(details),
                "targets": targets,
                "snapshot_digest": facts_digest(payload["snapshot"]),
                "times_digest": facts_digest(payload["times"]),
                "token_digest": facts_digest(typed.get("preview_token", "")),
            },
        )
    if command_id == "iam.authorization.delete":
        require_authz(actor, write=True)
        typed = rehydrate_params(AuthorizationDeleteCliInput, params)
        state = services.authorization_state(actor, include_legacy=False, include_events=False)
        revision = state.get("revision") if isinstance(state, dict) else None
        target_kind = typed["kind"]
        target_id = typed["id"]
        impact = {
            "command_id": command_id,
            "kind": target_kind,
            "id": target_id,
            "current_revision": revision,
            "reason": typed.get("reason", ""),
        }
        return build_sensitive_preview(
            params,
            summary=f"删除权限对象（{target_kind} #{target_id}）",
            impact=impact,
            target_type="iam_authorization_delete",
            target_id=f"{target_kind}:{target_id}",
            bindings={
                "revision": revision,
                "kind": target_kind,
                "id": target_id,
                "token_digest": facts_digest(typed.get("preview_token", "")),
            },
        )
    if command_id == "iam.person-link.create":
        require_link_admin(actor)
        user_id = params["user_id"]
        person_id = params["person_id"]
        if lock:
            lock_structure_mutation()
            grant = get_object_or_404(LoginGrant.objects.select_for_update(), user_id=user_id)
            user = get_object_or_404(User.objects.select_for_update(no_key=True), pk=user_id)
            person = get_object_or_404(Person.objects.select_for_update(), pk=person_id)
        else:
            grant = get_object_or_404(LoginGrant, user_id=user_id)
            user = get_object_or_404(User, pk=user_id)
            person = get_object_or_404(Person, pk=person_id)
        identities = FeishuIdentity.objects.filter(
            user=user, is_active=True, app_id=settings.FEISHU_CLIENT_ID
        )
        if (
            not user.is_active
            or user.is_integration_principal
            or user.integration_authorities.exists()
            or not grant.is_active
            or person.status != "ACTIVE"
            or person.person_type != "INTERNAL"
            or not person.employee_no
            or person.employee_no != grant.employee_no
            or grant.tenant_key not in settings.FEISHU_ALLOWED_TENANT_KEYS
            or not identities.exists()
            or identities.exclude(
                tenant_key=grant.tenant_key, employee_no=person.employee_no
            ).exists()
        ):
            raise HttpError(409, "人员与有效飞书身份及登录授权不一致")
        existing = UserPersonLink.objects.filter(Q(user=user) | Q(person=person)).first()
        if existing and not (existing.user_id == user_id and existing.person_id == person_id):
            raise HttpError(409, "用户或人员已经关联，不允许覆盖")
        impact = {
            "command_id": command_id,
            "user_id": user_id,
            "person_id": person_id,
            "employee_no": person.employee_no,
            "person_name": person.name,
            "display_name": grant.display_name,
            "tenant_key": grant.tenant_key,
        }
        live_facts = {
            "user_id": user_id,
            "person_id": person_id,
            "user_active": user.is_active,
            "grant_active": grant.is_active,
            "employee_no": person.employee_no,
            "tenant_key": grant.tenant_key,
            "person_status": person.status,
            "existing_link_id": existing.pk if existing else None,
            "identity_ids": sorted(identities.values_list("pk", flat=True)),
        }
        summary = (
            f"绑定登录账号 #{user_id}（{grant.display_name}）"
            f"到人员 #{person_id}（{person.name} / {person.employee_no}）"
        )
        return build_sensitive_preview(
            params,
            summary=summary,
            impact=impact,
            target_type="user_person_link",
            target_id=f"{user_id}:{person_id}",
            bindings=live_facts,
        )
    raise ValueError(f"Unknown iam CLI sensitive preview: {command_id}")


def cli_sensitive_authorize_plan(
    actor, command_id: str, canonical_params: dict, bindings: dict, impact: dict
):
    from .use_cases.authorization import require as require_authz
    from .use_cases.person_links import require_link_admin

    if command_id in {
        "iam.authorization.save",
        "iam.authorization.batch-save",
        "iam.authorization.delete",
    }:
        require_authz(actor, write=True)
        return
    if command_id == "iam.person-link.create":
        require_link_admin(actor)
        return
    raise ValueError(f"Unknown iam CLI sensitive plan authorization: {command_id}")


def cli_sensitive_prepare(actor, command_id: str, params: dict):
    return None


def cli_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    if command_id == "iam.authorization.save":
        typed = rehydrate_params(AuthorizationSaveCliInput, params)
        out = services.authorization_save(actor, typed)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "iam.authorization.batch-save":
        typed = rehydrate_params(AuthorizationBatchSaveCliInput, params)
        out = services.authorization_batch_save(actor, typed)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "iam.authorization.delete":
        typed = rehydrate_params(AuthorizationDeleteCliInput, params)
        out = services.authorization_delete(actor, typed)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "iam.person-link.create":
        out = services.link_person(actor, user_id=params["user_id"], person_id=params["person_id"])
        return {"user_id": params["user_id"], "person_id": params["person_id"]}, out
    raise ValueError(f"Unknown iam CLI sensitive execute: {command_id}")


def cli_sensitive_result(actor, command_id: str, reference: dict):
    from .use_cases.authorization import require as require_authz
    from .use_cases.person_links import require_link_admin

    if command_id in {
        "iam.authorization.save",
        "iam.authorization.batch-save",
        "iam.authorization.delete",
    }:
        require_authz(actor, write=True)
        return reference["snapshot"]
    if command_id == "iam.person-link.create":
        require_link_admin(actor)
        return {"user_id": reference["user_id"], "person_id": reference["person_id"]}
    raise ValueError(f"Unknown iam CLI sensitive result: {command_id}")
