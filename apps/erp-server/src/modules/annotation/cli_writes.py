"""Approved write inputs. Browser schema additions require an explicit CLI review."""

from copy import deepcopy

from pydantic import create_model, field_validator

from erp_server.business import NonEmpty, StrictSchema

from . import acceptance_schemas as acceptance
from . import quotation_schemas as quotation
from . import schemas
from .schemas import RequirementInput

_REQUIREMENT_CREATE_FIELDS = (
    "name",
    "source_text",
    "customer_id",
    "business_type",
    "pricing_method",
    "confidentiality_level",
    "business_tags",
    "domain_knowledge",
    "languages",
    "tool_capabilities",
    "rule_document_url",
    "claim_deadline",
    "expires_at",
    "personnel_profile",
    "headcount",
    "personnel_level",
    "expected_city",
    "resource_start_date",
    "resource_end_date",
    "target_efficiency",
    "target_accuracy",
    "accepts_part_time",
    "daily_hours",
    "requirement_code",
)


def _deadline(value):
    return RequirementInput.deadline_requires_timezone(value)


def _code(value):
    return RequirementInput.empty_code_uses_generated_value(value)


RequirementCreateInput = create_model(
    "RequirementCreateInput",
    __base__=StrictSchema,
    attachment_file_ids=(list[schemas.PositiveId], []),
    ocr_source_file_ids=(list[schemas.PositiveId], []),
    ocr_receipt=(str, ""),
    __validators__={
        "deadline": field_validator("expires_at")(_deadline),
        "code": field_validator("requirement_code", mode="before")(_code),
    },
    **{
        name: (
            RequirementInput.model_fields[name].annotation,
            deepcopy(RequirementInput.model_fields[name]),
        )
        for name in _REQUIREMENT_CREATE_FIELDS
    },
)


def _strict_money(value):
    if value is not None and not isinstance(value, str):
        raise ValueError("金额必须为十进制字符串")
    return value


def _input(name, source, fields, *, partial=False, key=False):
    from erp_server.business import PositiveId

    validators = {}
    for money in ("amount", "unit_price", "tax_amount"):
        if money in fields:
            validators[money + "_input"] = field_validator(
                money, mode="before", json_schema_input_type=str | None
            )(_strict_money)
    definitions = {}
    for field in fields:
        info = deepcopy(source.model_fields[field])
        if partial and field != "version":
            info.default = None
            info.default_factory = None
        if key and field == "idempotency_key":
            info.default = ...
            info.annotation = NonEmpty
        definitions[field] = (info.annotation, info)
    if "project_id" not in fields:
        definitions["id"] = (PositiveId, ...)
    return create_model(name, __base__=StrictSchema, __validators__=validators, **definitions)


RequirementUpdateInput = _input(
    "RequirementUpdateInput",
    schemas.RequirementUpdate,
    (*_REQUIREMENT_CREATE_FIELDS, "version", "append_attachment_file_ids"),
    partial=True,
)
RequirementSubmitInput = _input("RequirementSubmitInput", schemas.RequirementSubmit, ("version",))
RequirementClaimInput = _input(
    "RequirementClaimInput", schemas.RequirementClaim, ("version", "idempotency_key"), key=True
)
ApplicationUpdateInput = _input(
    "ApplicationUpdateInput",
    schemas.ApplicationUpdate,
    (
        "version",
        "customer_type",
        "company_id",
        "customer_poc_ids",
        "customer_pm_ids",
        "resource_bp_ids",
        "pm_id",
        "project_name",
        "customer_id",
        "task_type",
        "start_date",
        "terminal",
        "security_level",
        "pa_ids",
        "qa_lead_ids",
        "deputy_pm_id",
        "mentor_pm_id",
        "project_tag",
    ),
)
ApplicationSubmitInput = _input("ApplicationSubmitInput", schemas.ApplicationAction, ("version",))
ApplicationWithdrawInput = _input(
    "ApplicationWithdrawInput", schemas.ApplicationWithdraw, ("version", "reason")
)
# REQ-0039 review: quoted_efficiency stays browser-only for now; the CLI reads it through
# CliQuotationOut but cannot write it. Keep the order: QuotationSubmitInput slices [6:].
_QUOTE_FIELDS = (
    "pricing_method",
    "unit_price",
    "project_plan",
    "theoretical_output",
    "profit_file_id",
    "profit_url",
    "aidp_project_id",
    "aidp_subproject_id",
    "signing_confirmation_result",
    "signing_confirmed_at",
    "signing_file_id",
)
QuotationCreateInput = _input(
    "QuotationCreateInput",
    quotation.QuotationCreate,
    ("project_id", "manual_closure_id", "submit", "idempotency_key", *_QUOTE_FIELDS),
    key=True,
)
QuotationUpdateInput = _input(
    "QuotationUpdateInput", quotation.QuotationUpdate, ("version", *_QUOTE_FIELDS)
)
QuotationSubmitInput = _input(
    "QuotationSubmitInput",
    quotation.QuotationSubmit,
    ("version", "idempotency_key", *_QUOTE_FIELDS[6:]),
    key=True,
)
_ACCEPTANCE_FIELDS = (
    "title",
    "delivery_scope",
    "amount",
    "tax_basis",
    "tax_amount",
    "material_url",
    "is_final",
    "period_start",
    "period_end",
    "quantity_description",
    "evidence_file_id",
    "acceptance_file_id",
    "acceptance_url",
    "remarks",
)
AcceptanceCreateInput = _input(
    "AcceptanceCreateInput",
    acceptance.AcceptanceCreate,
    ("project_id", "idempotency_key", *_ACCEPTANCE_FIELDS),
    key=True,
)
AcceptanceUpdateInput = _input(
    "AcceptanceUpdateInput",
    acceptance.AcceptanceUpdate,
    ("version", *_ACCEPTANCE_FIELDS),
    partial=True,
)
AcceptanceActionInput = _input("AcceptanceActionInput", acceptance.AcceptanceAction, ("version",))
ProjectUpdateInput = _input(
    "ProjectUpdateInput",
    schemas.ProjectUpdate,
    (
        "version",
        "project_name",
        "terminal",
        "project_tag",
        "risk_level",
        "remarks",
        "management_document_url",
        "key_progress",
        "business_type",
        "confidentiality_level",
        "started_on",
        "ended_on",
        "pa_ids",
        "qa_lead_ids",
        "deputy_pm_id",
        "mentor_pm_id",
    ),
)


WRITE_INPUTS = {
    "requirement.create": RequirementCreateInput,
    "requirement.update": RequirementUpdateInput,
    "requirement.submit": RequirementSubmitInput,
    "requirement.claim": RequirementClaimInput,
    "application.update": ApplicationUpdateInput,
    "application.submit": ApplicationSubmitInput,
    "application.withdraw": ApplicationWithdrawInput,
    "quotation.create": QuotationCreateInput,
    "quotation.update": QuotationUpdateInput,
    "quotation.submit": QuotationSubmitInput,
    "acceptance.create": AcceptanceCreateInput,
    "acceptance.update": AcceptanceUpdateInput,
    "acceptance.submit": AcceptanceActionInput,
    "acceptance.withdraw": AcceptanceActionInput,
    "project.update": ProjectUpdateInput,
}


def write(actor, command_id, params):
    from django.db import transaction
    from django.shortcuts import get_object_or_404
    from ninja.errors import HttpError

    from modules.organization.services import lock_structure_mutation

    from . import services
    from .models import (
        Customer,
        ProjectRequirement,
    )

    with transaction.atomic():
        lock_structure_mutation()
        data = dict(params)
        object_id = data.pop("id", None)
        kind, action = command_id.split(".")
        if command_id == "requirement.update":
            from .use_cases.catalog import (
                business_permissions_enabled,
                require_business_permission,
                require_pmo,
            )

            if business_permissions_enabled():
                require_business_permission(actor, "annotation.edit_requirement")
                require_business_permission(actor, "annotation.view_all_requirements")
            else:
                require_pmo(actor)
            pointer = get_object_or_404(ProjectRequirement, pk=object_id, is_legacy=False)
            get_object_or_404(Customer.objects.select_for_update(), pk=pointer.customer_id)
            row = get_object_or_404(
                ProjectRequirement.objects.select_for_update(), pk=object_id, is_legacy=False
            )
            current = {field: getattr(row, field) for field in _REQUIREMENT_CREATE_FIELDS}
            result = services.save_requirement(actor, {**current, **data}, requirement_id=object_id)
        elif kind == "requirement":
            service = {
                "create": "save_requirement",
                "submit": "submit_requirement",
                "claim": "claim_requirement",
            }[action]
            result = (
                getattr(services, service)(actor, data)
                if action == "create"
                else getattr(services, service)(actor, object_id, data)
            )
        elif kind == "application":
            from .use_cases.applications import (
                _application_for_actor,
                require_application_operation,
            )

            row = _application_for_actor(actor, object_id, lock=True)
            operation = {
                "update": "edit_application",
                "submit": "submit_application",
                "withdraw": "withdraw_application",
            }[action]
            require_application_operation(actor, row, operation)
            if row.project_type != "ORDINARY":
                raise HttpError(409, "子项目请返回ERP专用流程")
            if action == "submit":
                from .use_cases.applications import (
                    business_permissions_enabled,
                    ordinary_review_required,
                    project_direct_eligibility,
                )

                if (
                    not ordinary_review_required(row)
                    and "initiation_entry" not in row.details
                    and not business_permissions_enabled()
                    and project_direct_eligibility(actor)
                ):
                    raise HttpError(409, "此申请会直接立项，请返回ERP或等待M3")
            service = {
                "update": "save_application",
                "submit": "submit_application",
                "withdraw": "withdraw_application",
            }[action]
            result = getattr(services, service)(actor, object_id, data)
        elif kind == "quotation":
            from .use_cases.quotation_queries import quotation_project
            from .use_cases.quotations import fresh_quote_actor, locked_quote

            actor = fresh_quote_actor(actor)
            if action == "create":
                project = quotation_project(actor, data["project_id"], write=True, lock=True)
            else:
                project, _ = locked_quote(actor, object_id)
            if (
                project.project_type != "ORDINARY" and project.flow_revision < 7
            ) or project.commercial_workflow_version != 2:
                raise HttpError(409, "该项目不支持命令行报价，请返回ERP")
            if data.get("submit"):
                raise HttpError(409, "创建仅保存草稿，请使用quotation.submit")
            service = getattr(services, "quotation_" + action)
            result = service(actor, data) if action == "create" else service(actor, object_id, data)
        elif kind == "acceptance":
            if action == "update":
                from .use_cases import acceptance_v2, acceptances

                acceptances._reject_legacy_v1_batch(actor, object_id)
                actor = acceptance_v2._actor(actor)
                row = acceptance_v2._locked(
                    actor, object_id, data["version"], operation="edit_acceptance"
                )
                if data.get("tax_basis") == "EXCLUSIVE":
                    data.setdefault("tax_amount", None)
                data = {**{field: getattr(row, field) for field in _ACCEPTANCE_FIELDS}, **data}
            service = getattr(
                services,
                "acceptance_withdraw_v2" if action == "withdraw" else "acceptance_" + action,
            )
            result = service(actor, data) if action == "create" else service(actor, object_id, data)
        else:
            result = services.update_project(actor, object_id, data)
        if isinstance(result, dict):
            result_id = (
                result.get("id")
                or result.get("quote_id")
                or result.get("acceptance_id")
                or result.get("project_id")
            )
        else:
            result_id = result.pk
        from .cli import with_effective_actions

        result_kind = "application" if command_id == "requirement.claim" else kind
        return {"id": result_id}, with_effective_actions(result_kind, result)
