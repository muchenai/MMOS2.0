"""Phase 4 CLI adapter: HR recruitment requests, candidates, training & checkouts."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from typing import Literal
from uuid import UUID

from django.http import FileResponse
from ninja import Schema
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    EmptyInput,
    build_sensitive_preview,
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

from .candidate_sample_schemas import (
    CandidateCopySupplementInput,
    CandidateCopySupplementResult,
    CandidateSampleConfirmationInput,
    CandidateSampleConfirmations,
    LocalRegistrationOption,
    LocalTrainingAction,
    LocalTrainingHistoryCorrection,
    LocalTrainingRow,
    LocalTrainingScopeInput,
    MaterialIntakeLink,
)
from .candidate_schemas import CandidateDetail, CandidatePage, CandidatePageQuery
from .project_training_schemas import (
    ArrivalCandidatePage,
    CheckoutResolveInput,
    ProjectCandidatePage,
    ProjectTrainingAssessment,
    ProjectTrainingDetail,
    ProjectTrainingOut,
    TrainingCheckoutPage,
    TrainingCheckoutRow,
    TrainingPolicy,
    TrainingPolicyInput,
    TrainingPolicyListOut,
)
from .recruitment_schemas import (
    RecruitmentAssign,
    RecruitmentAssignmentBatch,
    RecruitmentOptions,
    RecruitmentReassign,
    RecruitmentRequestOut,
    RecruitmentRequestPage,
    RecruitmentResubmit,
    RecruitmentReview,
    RecruitmentSubmit,
)

_PREFIX = "/api/v1/hr/"


# ---------------------------------------------------------------------------
# Strict Input & Output Schemas
# ---------------------------------------------------------------------------


class OkFlagOut(Schema):
    ok: bool


class OptionalTrainingOut(Schema):
    item: ProjectTrainingOut | None = None


class BinaryDownloadOut(Schema):
    downloaded: bool = True


class RecruitmentOptionsInput(StrictSchema):
    project_id: PositiveId | None = None
    trial_id: PositiveId | None = None


class RecruitmentListInput(StrictSchema):
    project_id: PositiveId | None = None
    status: str = Field(default="", max_length=64)
    delivery_status: str = Field(default="", max_length=64)
    search: str = Field(default="", max_length=200)
    hr_person_id: PositiveId | None = None
    submitted_from: date | None = None
    submitted_to: date | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class RecruitmentDetailInput(StrictSchema):
    request_id: PositiveId
    project_id: PositiveId | None = None


class RecruitmentRetryInput(StrictSchema):
    request_id: PositiveId
    delivery_id: PositiveId | None = None


class CandidateGetInput(StrictSchema):
    candidate_id: PositiveId
    refresh_source: bool = False


class CandidateIdInput(StrictSchema):
    candidate_id: PositiveId


class CandidateAttachmentDownloadInput(StrictSchema):
    candidate_id: PositiveId
    field: Literal["resume_attachment", "minor_certificate", "written_test"]
    key: str = Field(pattern=r"^[0-9a-f]{64}$")


class CandidateArrivalsInput(StrictSchema):
    day: date | None = None
    unsigned: bool = False
    q: str = Field(default="", max_length=128)
    project: str = Field(default="", max_length=240)
    recruiter: str = Field(default="", max_length=240)
    first_day_status: str = Field(default="", max_length=64)


class LocalTrainingListInput(StrictSchema):
    recruitment_number: str | None = Field(default=None, max_length=64)


class LocalTrainingScopeOptionsInput(StrictSchema):
    kind: Literal["project", "department"]
    search: str = Field(default="", max_length=200)


class TrainingPolicyListInput(StrictSchema):
    search: str = Field(default="", max_length=200)


class ProjectIdInput(StrictSchema):
    project_id: PositiveId


class ProjectCandidatesInput(StrictSchema):
    project_id: PositiveId
    q: str = Field(default="", max_length=128)
    status: str = Field(default="", max_length=64)
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)


class TrainingCheckoutListInput(StrictSchema):
    page: int = Field(default=1, ge=1, le=100_000)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str = Field(default="", max_length=128)
    submitted_from: date | None = None
    submitted_to: date | None = None
    intention: str = Field(default="", max_length=32)
    match_state: str = Field(default="", max_length=32)
    project: str = Field(default="", max_length=240)
    training_location: str = Field(default="", max_length=128)


CandidatePageCliInput = strict_input_from("CliCandidatePageQuery", CandidatePageQuery)
RecruitmentSubmitCliInput = strict_input_from("CliRecruitmentSubmit", RecruitmentSubmit)
RecruitmentAssignCliInput = strict_input_from("CliRecruitmentAssign", RecruitmentAssign)
RecruitmentResubmitCliInput = strict_input_from(
    "CliRecruitmentResubmit",
    RecruitmentResubmit,
    extra_fields={"request_id": (PositiveId, ...)},
)
RecruitmentReassignCliInput = strict_input_from(
    "CliRecruitmentReassign",
    RecruitmentReassign,
    extra_fields={"request_id": (PositiveId, ...)},
)
RecruitmentReviewCliInput = strict_input_from(
    "CliRecruitmentReview",
    RecruitmentReview,
    extra_fields={"request_id": (PositiveId, ...)},
)
CandidateConfirmationsCliInput = strict_input_from(
    "CliCandidateSampleConfirmationInput", CandidateSampleConfirmationInput
)
CandidateCopySupplementCliInput = strict_input_from(
    "CliCandidateCopySupplementInput", CandidateCopySupplementInput
)
ProjectTrainingAssessmentCliInput = strict_input_from(
    "CliProjectTrainingAssessment",
    ProjectTrainingAssessment,
    extra_fields={"candidate_id": (PositiveId, ...)},
)
LocalTrainingActionCliInput = strict_input_from(
    "CliLocalTrainingAction",
    LocalTrainingAction,
    extra_fields={"candidate_id": (PositiveId, ...)},
)
LocalTrainingHistoryCorrectionCliInput = strict_input_from(
    "CliLocalTrainingHistoryCorrection",
    LocalTrainingHistoryCorrection,
    extra_fields={"candidate_id": (PositiveId, ...)},
)
LocalTrainingScopeCliInput = strict_input_from(
    "CliLocalTrainingScopeInput",
    LocalTrainingScopeInput,
    extra_fields={"candidate_id": (PositiveId, ...)},
)
TrainingPolicySaveCliInput = strict_input_from(
    "CliTrainingPolicySaveInput",
    TrainingPolicyInput,
    extra_fields={"project_id": (PositiveId, ...)},
)
CheckoutResolveCliInput = strict_input_from(
    "CliCheckoutResolveInput",
    CheckoutResolveInput,
    extra_fields={"checkout_id": (UUID, ...)},
)

CopySupplementListOut = list_output(
    CandidateCopySupplementResult, name="CliCandidateCopySupplementListOut"
)
LocalTrainingListOut = list_output(LocalTrainingRow, name="CliLocalTrainingListOut")
RegistrationOptionListOut = list_output(
    LocalRegistrationOption, name="CliTrainingScopeOptionListOut"
)


# ---------------------------------------------------------------------------
# Operation Specifications (32 commands)
# ---------------------------------------------------------------------------

_READ_SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "hr.recruitment-request.options",
        "hr:recruitment:read",
        RecruitmentOptionsInput,
        RecruitmentOptions,
        f"GET {_PREFIX}recruitment-requests/options",
        domain="hr",
        group="hr",
        title_zh="读取招聘需求表单选项",
    ),
    read_spec(
        "hr.recruitment-request.list",
        "hr:recruitment:read",
        RecruitmentListInput,
        paged_output(RecruitmentRequestPage),
        f"GET {_PREFIX}recruitment-requests",
        domain="hr",
        group="hr",
        title_zh="查询招聘需求列表",
        pagination_mode="offset",
    ),
    read_spec(
        "hr.recruitment-request.get",
        "hr:recruitment:read",
        RecruitmentDetailInput,
        RecruitmentRequestOut,
        f"GET {_PREFIX}recruitment-requests/{{request_id}}",
        domain="hr",
        group="hr",
        title_zh="查看招聘需求详情",
    ),
    read_spec(
        "hr.candidate.list",
        "hr:candidate:read",
        CandidatePageCliInput,
        CandidatePage,
        f"GET {_PREFIX}candidates",
        domain="hr",
        group="hr",
        title_zh="查询候选人列表",
    ),
    read_spec(
        "hr.candidate.get",
        "hr:candidate:read",
        CandidateGetInput,
        CandidateDetail,
        f"GET {_PREFIX}candidates/{{candidate_id}}",
        domain="hr",
        group="hr",
        title_zh="查看候选人详情",
    ),
    read_spec(
        "hr.candidate.project-training.get",
        "hr:training:read",
        CandidateIdInput,
        ProjectTrainingDetail,
        f"GET {_PREFIX}candidates/{{candidate_id}}/project-training",
        domain="hr",
        group="hr",
        title_zh="查看候选人项目培训详情",
    ),
    read_spec(
        "hr.candidate.arrivals",
        "hr:candidate:read",
        CandidateArrivalsInput,
        ArrivalCandidatePage,
        f"GET {_PREFIX}candidate-arrivals",
        domain="hr",
        group="hr",
        title_zh="查询候选人到场名单",
    ),
    read_spec(
        "hr.candidate.training.list",
        "hr:training:read",
        LocalTrainingListInput,
        LocalTrainingListOut,
        f"GET {_PREFIX}candidate-samples/training",
        domain="hr",
        group="hr",
        title_zh="查询新人培训候选人列表",
    ),
    read_spec(
        "hr.candidate.training.scope-options",
        "hr:training:read",
        LocalTrainingScopeOptionsInput,
        RegistrationOptionListOut,
        f"GET {_PREFIX}candidate-samples/training/scope-options",
        domain="hr",
        group="hr",
        title_zh="查询新人培训归属选项",
    ),
    read_spec(
        "hr.training-policy.list",
        "hr:training:read",
        TrainingPolicyListInput,
        TrainingPolicyListOut,
        f"GET {_PREFIX}project-training-policies",
        domain="hr",
        group="hr",
        title_zh="查询项目培训周期策略列表",
    ),
    read_spec(
        "hr.training-policy.get",
        "hr:training:read",
        ProjectIdInput,
        TrainingPolicy,
        f"GET {_PREFIX}project-training-policies/{{project_id}}",
        domain="hr",
        group="hr",
        title_zh="查看项目培训周期策略",
    ),
    read_spec(
        "hr.project.candidates",
        "hr:candidate:read",
        ProjectCandidatesInput,
        ProjectCandidatePage,
        f"GET {_PREFIX}projects/{{project_id}}/candidates",
        domain="hr",
        group="hr",
        title_zh="查询项目候选人列表",
    ),
    read_spec(
        "hr.training-checkout.list",
        "hr:training:read",
        TrainingCheckoutListInput,
        TrainingCheckoutPage,
        f"GET {_PREFIX}training-checkouts",
        domain="hr",
        group="hr",
        title_zh="查询新人培训签退记录",
    ),
)

_DOWNLOAD_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.candidate.attachment.download",
        ("hr", "candidate", "attachment", "download"),
        "hr:candidate:attachment:read",
        CandidateAttachmentDownloadInput,
        BinaryDownloadOut,
        f"GET {_PREFIX}candidates/{{candidate_id}}/attachments/{{field}}/{{key}}",
        domain="hr",
        group="hr",
        title_zh="下载候选人简历或证明附件（敏感）",
        transport="download",
        binary_spec={"max_bytes": 50_000_000},
    ),
)

_WRITE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.recruitment-request.create",
        "hr:recruitment:write",
        RecruitmentSubmitCliInput,
        RecruitmentRequestOut,
        f"POST {_PREFIX}recruitment-requests",
        domain="hr",
        group="hr",
        title_zh="提交招聘需求",
    ),
    write_spec(
        "hr.recruitment-request.assign",
        "hr:recruitment:write",
        RecruitmentAssignCliInput,
        RecruitmentAssignmentBatch,
        f"POST {_PREFIX}recruitment-requests/assign",
        domain="hr",
        group="hr",
        title_zh="分配招聘需求负责人",
    ),
    write_spec(
        "hr.recruitment-request.resubmit",
        "hr:recruitment:write",
        RecruitmentResubmitCliInput,
        RecruitmentRequestOut,
        f"POST {_PREFIX}recruitment-requests/{{request_id}}/resubmit",
        domain="hr",
        group="hr",
        title_zh="重新提交招聘需求",
    ),
    write_spec(
        "hr.recruitment-request.reassign",
        "hr:recruitment:write",
        RecruitmentReassignCliInput,
        RecruitmentRequestOut,
        f"POST {_PREFIX}recruitment-requests/{{request_id}}/reassign",
        domain="hr",
        group="hr",
        title_zh="改派招聘需求负责人",
    ),
    write_spec(
        "hr.recruitment-request.retry",
        "hr:recruitment:write",
        RecruitmentRetryInput,
        RecruitmentRequestOut,
        f"POST {_PREFIX}recruitment-requests/{{request_id}}/retry",
        domain="hr",
        group="hr",
        title_zh="重试招聘需求外部同步投递",
        async_mode="job",
    ),
    write_spec(
        "hr.candidate.training-calendar.retry",
        "hr:training:write",
        CandidateIdInput,
        ProjectTrainingOut,
        f"POST {_PREFIX}candidates/{{candidate_id}}/training-calendar/retry",
        domain="hr",
        group="hr",
        title_zh="重试候选人培训日程修复",
    ),
    write_spec(
        "hr.candidate.training-writeback.retry",
        "hr:training:write",
        CandidateIdInput,
        OptionalTrainingOut,
        f"POST {_PREFIX}candidates/{{candidate_id}}/training-writeback/retry",
        domain="hr",
        group="hr",
        title_zh="重试候选人培训结果回写",
        async_mode="job",
    ),
    write_spec(
        "hr.candidate.training.materials-link",
        "hr:onboarding-material:write",
        CandidateIdInput,
        MaterialIntakeLink,
        f"POST {_PREFIX}candidate-samples/training/{{candidate_id}}/materials-link",
        domain="hr",
        group="hr",
        title_zh="为培训候选人发放材料填报链接",
    ),
    write_spec(
        "hr.candidate.training.scope.assign",
        "hr:candidate:write",
        LocalTrainingScopeCliInput,
        OkFlagOut,
        f"POST {_PREFIX}candidate-samples/training/{{candidate_id}}/scope",
        domain="hr",
        group="hr",
        title_zh="分配新人培训项目或部门范围",
    ),
    write_spec(
        "hr.training-policy.save",
        "hr:training:write",
        TrainingPolicySaveCliInput,
        TrainingPolicy,
        f"PUT {_PREFIX}project-training-policies/{{project_id}}",
        domain="hr",
        group="hr",
        title_zh="保存项目培训周期策略",
    ),
    write_spec(
        "hr.training-checkout.resolve",
        "hr:training:write",
        CheckoutResolveCliInput,
        TrainingCheckoutRow,
        f"POST {_PREFIX}training-checkouts/{{checkout_id}}/resolve",
        domain="hr",
        group="hr",
        title_zh="人工核销新人培训签退记录",
    ),
)

_SENSITIVE_SPECS: tuple[OperationSpec, ...] = (
    write_spec(
        "hr.recruitment-request.review",
        "hr:recruitment:review",
        RecruitmentReviewCliInput,
        RecruitmentRequestOut,
        f"POST {_PREFIX}recruitment-requests/{{request_id}}/review",
        domain="hr",
        group="hr",
        title_zh="审批通过或退回招聘需求",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.candidate.project-assessment.submit",
        "hr:training:write",
        ProjectTrainingAssessmentCliInput,
        ProjectTrainingOut,
        f"POST {_PREFIX}candidates/{{candidate_id}}/project-assessment",
        domain="hr",
        group="hr",
        title_zh="提交候选人项目培训评定",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.candidate.training.action",
        "hr:training:write",
        LocalTrainingActionCliInput,
        OkFlagOut,
        f"POST {_PREFIX}candidate-samples/training/{{candidate_id}}",
        domain="hr",
        group="hr",
        title_zh="记录新人培训动作或核验编号",
        confirmation_mode="session",
    ),
    write_spec(
        "hr.candidate.training.history-correction",
        "hr:training:write",
        LocalTrainingHistoryCorrectionCliInput,
        OkFlagOut,
        f"POST {_PREFIX}candidate-samples/training/{{candidate_id}}/history-corrections",
        domain="hr",
        group="hr",
        title_zh="更正历史新人培训记录",
        confirmation_mode="session",
    ),
)

_DISABLED_SPECS: tuple[OperationSpec, ...] = (
    OperationSpec(
        "hr.candidate.confirmations.list",
        ("hr", "candidate", "confirmations", "list"),
        "hr:candidate:read",
        EmptyInput,
        CandidateSampleConfirmations,
        f"GET {_PREFIX}candidate-samples/confirmations",
        domain="hr",
        group="hr",
        title_zh="查询候选人确认状态列表（仅本地样本调试）",
        risk="read",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason="该命令仅用于本地样本测试环境，生产 CLI 不开放",
    ),
    OperationSpec(
        "hr.candidate.confirmations.confirm",
        ("hr", "candidate", "confirmations", "confirm"),
        "hr:candidate:write",
        CandidateConfirmationsCliInput,
        CandidateSampleConfirmations,
        f"POST {_PREFIX}candidate-samples/confirmations",
        domain="hr",
        group="hr",
        title_zh="确认候选人样本状态（仅本地样本调试）",
        risk="write",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason="该命令仅用于本地样本测试环境，生产 CLI 不开放",
    ),
    OperationSpec(
        "hr.candidate.copy-supplement",
        ("hr", "candidate", "copy-supplement"),
        "hr:candidate:write",
        CandidateCopySupplementCliInput,
        CopySupplementListOut,
        f"POST {_PREFIX}candidate-samples/copy-supplement",
        domain="hr",
        group="hr",
        title_zh="按到场日期补录候选人副本（仅本地样本调试）",
        risk="write",
        availability="not_enabled",
        reason_code="LOCAL_DEBUG_ONLY",
        reason="该命令仅用于本地样本测试环境，生产 CLI 不开放",
    ),
)

SPECS: tuple[OperationSpec, ...] = (
    _READ_SPECS + _DOWNLOAD_SPECS + _WRITE_SPECS + _SENSITIVE_SPECS + _DISABLED_SPECS
)
SPECS_BY_ID = {spec.command_id: spec for spec in SPECS}
COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)

_SENSITIVE_CANDIDATE_TOKENS = (
    "salary",
    "薪",
    "工资",
    "phone",
    "手机",
    "电话",
    "identity",
    "身份证",
    "证件",
    "bank",
    "银行",
    "卡号",
    "address",
    "住址",
)


def _is_sensitive_candidate_key(key: str, label: str = "") -> bool:
    haystack = f"{key} {label}".lower()
    return any(tok in haystack for tok in _SENSITIVE_CANDIDATE_TOKENS)


def _mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    cleaned = str(phone).strip()
    if len(cleaned) >= 7:
        return f"{cleaned[:3]}****{cleaned[-4:]}"
    return "****"


def _sanitize_candidate_detail(detail):
    data = detail.model_dump(mode="python") if hasattr(detail, "model_dump") else dict(detail)
    if isinstance(data.get("source"), dict):
        data["source"] = {
            k: None if _is_sensitive_candidate_key(str(k)) else v for k, v in data["source"].items()
        }
    groups = data.get("detail_groups")
    if isinstance(groups, list):
        sanitized_groups = []
        for group in groups:
            g = dict(group) if isinstance(group, dict) else group.model_dump(mode="python")
            new_fields = []
            for field in g.get("fields", []):
                f = dict(field) if isinstance(field, dict) else field.model_dump(mode="python")
                if _is_sensitive_candidate_key(str(f.get("key", "")), str(f.get("label", ""))):
                    f["value"] = None
                    f["source_value"] = None
                    f["redacted"] = True
                new_fields.append(f)
            g["fields"] = new_fields
            sanitized_groups.append(g)
        data["detail_groups"] = sanitized_groups
    return data


def _sanitize_checkout_row(row):
    item = row.model_dump(mode="python") if hasattr(row, "model_dump") else dict(row)
    item["phone"] = _mask_phone(item.get("phone"))
    return item


def _sanitize_checkout_page(page):
    data = page.model_dump(mode="python") if hasattr(page, "model_dump") else dict(page)
    data["items"] = [_sanitize_checkout_row(row) for row in data.get("items", [])]
    return data


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.recruitment-request.options":
        return services.recruitment_request_options(
            actor, project_id=params.get("project_id"), trial_id=params.get("trial_id")
        )
    if command_id == "hr.recruitment-request.list":
        return with_pagination(services.read_recruitment_requests_page(actor, **params), params)
    if command_id == "hr.recruitment-request.get":
        return services.read_recruitment_request_detail(
            actor, params["request_id"], project_id=params.get("project_id")
        )
    if command_id == "hr.candidate.list":
        return services.candidate_page(actor, query=CandidatePageQuery.model_validate(params))
    if command_id == "hr.candidate.get":
        return _sanitize_candidate_detail(
            services.candidate_detail(
                actor,
                params["candidate_id"],
                refresh_source=bool(params.get("refresh_source", False)),
            )
        )
    if command_id == "hr.candidate.project-training.get":
        return services.project_training_detail(actor, params["candidate_id"])
    if command_id == "hr.candidate.arrivals":
        return services.arrival_candidate_page(actor, **params)
    if command_id == "hr.candidate.confirmations.list":
        return services.candidate_sample_confirmations(actor)
    if command_id == "hr.candidate.training.list":
        items = services.local_training_candidates(
            actor, recruitment_number=params.get("recruitment_number")
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.candidate.training.scope-options":
        items = services.training_scope_options(
            actor, kind=params["kind"], search=params.get("search", "").strip()[:200]
        )
        return {"items": items, "count": len(items)}
    if command_id == "hr.training-policy.list":
        return services.training_policies(actor, search=params.get("search", ""))
    if command_id == "hr.training-policy.get":
        return services.training_policy(actor, params["project_id"])
    if command_id == "hr.project.candidates":
        return services.project_candidates(
            actor,
            params["project_id"],
            q=params.get("q", ""),
            status=params.get("status", ""),
            page=params.get("page", 1),
            page_size=params.get("page_size", 20),
        )
    if command_id == "hr.training-checkout.list":
        return _sanitize_checkout_page(services.training_checkout_page(actor, **params))
    raise ValueError(f"Unknown hr recruiting/training read: {command_id}")


def handle_download(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.candidate.attachment.download":
        file_obj = services.candidate_attachment(
            actor, params["candidate_id"], params["field"], params["key"]
        )
        response = FileResponse(
            BytesIO(file_obj["content"]),
            as_attachment=True,
            filename=file_obj["name"],
            content_type="application/octet-stream",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response
    raise ValueError(f"Unknown hr recruiting/training download: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.recruitment-request.create":
        out = services.submit_recruitment_request(actor, params)
        return {"request_id": out["id"]}, out
    if command_id == "hr.recruitment-request.assign":
        out = services.assign_recruitment_requests(actor, params)
        return {"snapshot": to_json_safe(out)}, out
    if command_id == "hr.recruitment-request.resubmit":
        body = {k: v for k, v in params.items() if k != "request_id"}
        out = services.resubmit_recruitment_request(actor, params["request_id"], body)
        return {"request_id": out["id"]}, out
    if command_id == "hr.recruitment-request.reassign":
        body = {k: v for k, v in params.items() if k != "request_id"}
        out = services.reassign_recruitment_request(actor, params["request_id"], body)
        return {"request_id": out["id"]}, out
    if command_id == "hr.recruitment-request.retry":
        out = services.retry_recruitment_request(
            actor, params["request_id"], delivery_id=params.get("delivery_id")
        )
        return {"request_id": out["id"]}, out
    if command_id == "hr.candidate.training-calendar.retry":
        out = services.repair_training_schedule(actor, params["candidate_id"])
        return {"candidate_id": params["candidate_id"]}, out
    if command_id == "hr.candidate.training-writeback.retry":
        item = services.retry_training_writeback(actor, params["candidate_id"])
        out = {"item": item}
        return {"candidate_id": params["candidate_id"]}, out
    if command_id == "hr.candidate.training.materials-link":
        out = services.issue_material_link(actor, params["candidate_id"])
        expires_at = (
            out.get("expires_at") if isinstance(out, dict) else getattr(out, "expires_at", None)
        )
        # Do not cache raw intake link token in CommandExecution.result_reference
        return {
            "candidate_id": params["candidate_id"],
            "expires_at": to_json_safe(expires_at),
        }, out
    if command_id == "hr.candidate.training.scope.assign":
        body = {k: v for k, v in params.items() if k != "candidate_id"}
        ok = bool(services.assign_training_scope(actor, params["candidate_id"], **body))
        return {"ok": ok, "candidate_id": params["candidate_id"]}, {"ok": ok}
    if command_id == "hr.training-policy.save":
        body = {k: v for k, v in params.items() if k != "project_id"}
        out = services.save_training_policy(actor, params["project_id"], **body)
        return {"project_id": params["project_id"]}, out
    if command_id == "hr.training-checkout.resolve":
        body = {k: v for k, v in params.items() if k != "checkout_id"}
        out = _sanitize_checkout_row(
            services.resolve_training_checkout(actor, params["checkout_id"], **body)
        )
        return {
            "checkout_id": str(params["checkout_id"]),
            "candidate_id": body["candidate_id"],
            "snapshot": to_json_safe(out),
        }, out
    raise ValueError(f"Unknown hr recruiting/training write: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id in {
        "hr.recruitment-request.create",
        "hr.recruitment-request.resubmit",
        "hr.recruitment-request.reassign",
        "hr.recruitment-request.retry",
    }:
        return services.read_recruitment_request_detail(actor, reference["request_id"])
    if command_id == "hr.recruitment-request.assign":
        return services.read_recruitment_assignment_receipt(actor, reference["snapshot"])
    if command_id == "hr.candidate.training-calendar.retry":
        detail = services.project_training_detail(actor, reference["candidate_id"])
        return detail["project_training"]
    if command_id == "hr.candidate.training-writeback.retry":
        detail = services.project_training_detail(actor, reference["candidate_id"])
        return {"item": detail.get("project_training")}
    if command_id == "hr.candidate.training.scope.assign":
        services.local_training_candidates(actor)
        return {"ok": bool(reference.get("ok", True))}
    if command_id == "hr.candidate.training.materials-link":
        services.candidate_detail(actor, reference["candidate_id"])
        return {
            "path": "[redacted-on-replay-reissue-if-needed]",
            "expires_at": reference.get("expires_at"),
        }
    if command_id == "hr.training-policy.save":
        return services.training_policy(actor, reference["project_id"])
    if command_id == "hr.training-checkout.resolve":
        page = _sanitize_checkout_page(
            services.training_checkout_page(actor, page=1, page_size=100)
        )
        services.candidate_detail(actor, reference["candidate_id"])
        for row in page.get("items", []):
            if str(row.get("id")) == reference["checkout_id"]:
                return row
        if "snapshot" in reference:
            return reference["snapshot"]
        raise ValueError("Training checkout record no longer visible")
    raise ValueError(f"Unknown hr recruiting/training write result: {command_id}")


def handle_sensitive_preview(actor, command_id: str, params: dict, *, lock: bool = False):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "hr.recruitment-request.review":
        from django.core.exceptions import PermissionDenied
        from ninja.errors import HttpError

        req = services.read_recruitment_request_detail(actor, params["request_id"])
        if not req["capabilities"]["can_review"]:
            raise PermissionDenied
        if req["version"] != params["version"]:
            raise HttpError(409, "招聘提报版本已更新，请刷新")
        impact = {
            "command_id": command_id,
            "request_id": params["request_id"],
            "decision": params["decision"],
            "version": params["version"],
            "current_status": req["status"],
        }
        return build_sensitive_preview(
            params,
            summary=f"审批招聘需求 #{params['request_id']}（{params['decision']}）",
            impact=impact,
            target_type="recruitment_request",
            target_id=str(params["request_id"]),
            bindings={
                "request_id": params["request_id"],
                "version": req.get("version"),
                "status": req.get("status"),
            },
        )
    if command_id == "hr.candidate.project-assessment.submit":
        detail = services.project_training_detail(actor, params["candidate_id"])
        training = detail.get("project_training") if isinstance(detail, dict) else None
        state = training.get("state") if isinstance(training, dict) else None
        impact = {
            "command_id": command_id,
            "candidate_id": params["candidate_id"],
            "result": params.get("result"),
            "current_state": state,
        }
        return build_sensitive_preview(
            params,
            summary=f"提交候选人 #{params['candidate_id']} 项目培训评定",
            impact=impact,
            target_type="candidate",
            target_id=str(params["candidate_id"]),
            bindings={"candidate_id": params["candidate_id"], "state": state},
        )
    if command_id == "hr.candidate.training.action":
        cand = services.candidate_detail(actor, params["candidate_id"])
        status = (
            cand.get("training_result")
            if isinstance(cand, dict)
            else getattr(cand, "training_result", None)
        )
        impact = {
            "command_id": command_id,
            "candidate_id": params["candidate_id"],
            "action": params["action"],
            "subsidy_days": params.get("subsidy_days"),
        }
        return build_sensitive_preview(
            params,
            summary=f"记录候选人 #{params['candidate_id']} 新人培训动作（{params['action']}）",
            impact=impact,
            target_type="candidate",
            target_id=str(params["candidate_id"]),
            bindings={
                "candidate_id": params["candidate_id"],
                "training_result": status,
            },
        )
    if command_id == "hr.candidate.training.history-correction":
        cand = services.candidate_detail(actor, params["candidate_id"])
        status = (
            cand.get("training_result")
            if isinstance(cand, dict)
            else getattr(cand, "training_result", None)
        )
        impact = {
            "command_id": command_id,
            "candidate_id": params["candidate_id"],
            "action": params["action"],
            "subsidy_days": params.get("subsidy_days"),
        }
        return build_sensitive_preview(
            params,
            summary=f"更正候选人 #{params['candidate_id']} 的历史培训记录（{params['action']}）",
            impact=impact,
            target_type="candidate",
            target_id=str(params["candidate_id"]),
            bindings={
                "candidate_id": params["candidate_id"],
                "training_result": status,
            },
        )
    raise ValueError(f"Unknown hr recruiting/training sensitive preview: {command_id}")


def handle_sensitive_authorize_plan(
    actor, command_id: str, params: dict, bindings: dict, impact: dict
):
    if command_id == "hr.recruitment-request.review":
        from . import services

        return services.read_recruitment_request_detail(actor, params["request_id"])
    return handle_sensitive_preview(actor, command_id, params, lock=False)


def handle_sensitive_execute(actor, command_id: str, params: dict, *, key: str, prepared=None):
    from . import services

    params = rehydrate_params(SPECS_BY_ID[command_id].input_schema, params)
    if command_id == "hr.recruitment-request.review":
        body = {k: v for k, v in params.items() if k != "request_id"}
        out = services.review_recruitment_request(actor, params["request_id"], body)
        return {"request_id": out["id"]}, out
    if command_id == "hr.candidate.project-assessment.submit":
        body = {k: v for k, v in params.items() if k != "candidate_id"}
        out = services.assess_project_training(actor, params["candidate_id"], **body)
        return {"candidate_id": params["candidate_id"]}, out
    if command_id == "hr.candidate.training.action":
        action = params["action"]
        cid = params["candidate_id"]
        if action == "verify":
            services.verify_local_recruitment_number(
                actor, cid, recruitment_number=params.get("recruitment_number")
            )
            ok = True
        elif action == "retry_link":
            ok = bool(services.retry_formal_training_link(actor, cid))
        elif action == "retry_subsidy":
            ok = bool(services.retry_training_subsidy(actor, cid))
        else:
            day, outcome = {
                "day_one": (1, "passed"),
                "day_two": (2, "passed"),
                "day_three": (3, "passed"),
                "day_one_eliminated": (1, "eliminated"),
                "day_two_eliminated": (2, "eliminated"),
                "day_three_eliminated": (3, "eliminated"),
            }[action]
            services.record_local_training_pass(
                actor, cid, day=day, outcome=outcome, subsidy_days=params.get("subsidy_days")
            )
            ok = True
        return {"ok": ok, "candidate_id": cid}, {"ok": ok}
    if command_id == "hr.candidate.training.history-correction":
        day, outcome = {
            "day_one_eliminated": (1, "eliminated"),
            "day_two_eliminated": (2, "eliminated"),
            "day_three_eliminated": (3, "eliminated"),
            "day_two_passed": (2, "passed"),
            "day_three_passed": (3, "passed"),
        }[params["action"]]
        services.record_local_training_pass(
            actor,
            params["candidate_id"],
            day=day,
            outcome=outcome,
            subsidy_days=params.get("subsidy_days"),
            correction_reason=params["correction_reason"],
        )
        return {"ok": True, "candidate_id": params["candidate_id"]}, {"ok": True}
    raise ValueError(f"Unknown hr recruiting/training sensitive execute: {command_id}")


def handle_sensitive_result(actor, command_id: str, reference: dict):
    from . import services

    if command_id == "hr.recruitment-request.review":
        return services.read_recruitment_request_detail(actor, reference["request_id"])
    if command_id == "hr.candidate.project-assessment.submit":
        detail = services.project_training_detail(actor, reference["candidate_id"])
        return detail["project_training"]
    if command_id in {
        "hr.candidate.training.action",
        "hr.candidate.training.history-correction",
    }:
        services.candidate_detail(actor, reference["candidate_id"])
        return {"ok": bool(reference.get("ok", True))}
    raise ValueError(f"Unknown hr recruiting/training sensitive result: {command_id}")
