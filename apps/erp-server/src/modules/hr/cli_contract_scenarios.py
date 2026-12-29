"""MMOS 2.18.0 闭环 C CLI 适配器（18 条命令）。"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import read_spec, strict_input_from, write_spec
from erp_server.command_contracts import OperationSpec

from .contract_scenarios_schemas import (
    ContractScenarioOptionsOut,
    CrossCompanyResignBatchDispatchIn,
    CrossCompanyResignBatchDispatchOut,
    CrossCompanyResignBatchPreflightIn,
    CrossCompanyResignBatchPreflightOut,
    CrossCompanyResignDispatchIn,
    CrossCompanyResignDispatchOut,
    CrossCompanyResignPreflightIn,
    CrossCompanyResignPreflightOut,
    HistoricalBackfillBatchIn,
    HistoricalBackfillBatchOut,
    InternRetentionDraftCreateIn,
    InternRetentionDraftListOut,
    InternRetentionDraftOut,
    InternRetentionDraftUpdateIn,
    MissingMainContractListOut,
    PartTimeExceptionBatchSubmitIn,
    PartTimeExceptionBatchSubmitOut,
    PartTimeExceptionListOut,
    PartTimeExceptionOut,
    PartTimeExceptionReviewIn,
    PersonScenarioContractListOut,
    ResolveContractCompanyIn,
    ResolveContractCompanyOut,
    SocialSecurityConfirmationBatchCreateIn,
    SocialSecurityConfirmationBatchCreateOut,
    SocialSecurityConfirmationCreateIn,
    SocialSecurityConfirmationListOut,
    SocialSecurityConfirmationOut,
)

_PREFIX = "/api/v1/hr/"


class ContractScenarioOptionsInput(StrictSchema):
    pass


class PersonScenarioContractsInput(StrictSchema):
    person_id: PositiveId


class InternRetentionListInput(StrictSchema):
    status: Literal["DRAFT", "READY", "DISPATCHED", "CANCELLED"] | None = None
    search: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class InternRetentionUpdateCliInput(StrictSchema):
    draft_id: PositiveId
    target_company_id: int | None = None
    source_intern_contract_id: int | None = None
    verified_effective_days: str | None = None
    overtime_hours_excluded: str | None = None
    confirmed_probation_months: str | None = None
    confirmed_regular_salary: str | None = None
    confirmed_probation_salary: str | None = None
    agreed_start_date: str | None = None
    status: Literal["DRAFT", "READY", "CANCELLED"] | None = None
    field_overrides: dict[str, str] | None = None


class PartTimeExceptionListInput(StrictSchema):
    project_id: PositiveId | None = None
    status: Literal["PENDING_HR_REVIEW", "APPROVED", "REJECTED", "DISPATCHED"] | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class PartTimeExceptionReviewCliInput(StrictSchema):
    request_id: PositiveId
    decision: Literal["APPROVE", "REJECT"]
    company_id: int | None = None
    signer_name: str | None = None
    signer_mobile: str | None = None
    signer_id_number: str | None = None
    signer_address: str | None = None
    pay_unit: Literal["DAILY", "HOURLY", "MONTHLY"] | None = None
    salary_amount: str | None = None
    review_note: str = Field(default="", max_length=500)


class MissingMainContractListInput(StrictSchema):
    search: str = ""
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


class SocialSecurityConfirmationListInput(StrictSchema):
    person_id: PositiveId | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)


ResolveContractCompanyCliInput = strict_input_from(
    "ResolveContractCompanyCliInput",
    ResolveContractCompanyIn,
)
CrossCompanyResignPreflightCliInput = strict_input_from(
    "CrossCompanyResignPreflightCliInput",
    CrossCompanyResignPreflightIn,
)
CrossCompanyResignDispatchCliInput = strict_input_from(
    "CrossCompanyResignDispatchCliInput",
    CrossCompanyResignDispatchIn,
)
CrossCompanyResignBatchPreflightCliInput = strict_input_from(
    "CrossCompanyResignBatchPreflightCliInput",
    CrossCompanyResignBatchPreflightIn,
)
CrossCompanyResignBatchDispatchCliInput = strict_input_from(
    "CrossCompanyResignBatchDispatchCliInput",
    CrossCompanyResignBatchDispatchIn,
)
SocialSecurityConfirmationBatchCreateCliInput = strict_input_from(
    "SocialSecurityConfirmationBatchCreateCliInput",
    SocialSecurityConfirmationBatchCreateIn,
)
InternRetentionDraftCreateCliInput = strict_input_from(
    "InternRetentionDraftCreateCliInput",
    InternRetentionDraftCreateIn,
)
PartTimeExceptionBatchSubmitCliInput = strict_input_from(
    "PartTimeExceptionBatchSubmitCliInput",
    PartTimeExceptionBatchSubmitIn,
)
HistoricalBackfillBatchCliInput = strict_input_from(
    "HistoricalBackfillBatchCliInput",
    HistoricalBackfillBatchIn,
)
SocialSecurityConfirmationCreateCliInput = strict_input_from(
    "SocialSecurityConfirmationCreateCliInput",
    SocialSecurityConfirmationCreateIn,
)


SPECS: tuple[OperationSpec, ...] = (
    read_spec(
        "hr.contract-scenarios.options",
        "hr:contract-scenario:read",
        ContractScenarioOptionsInput,
        ContractScenarioOptionsOut,
        f"GET {_PREFIX}contract-scenarios/options",
        domain="hr",
        group="hr",
        title_zh="查询合同专项场景可用签约公司与已发布模板选项",
        pagination_mode="none",
    ),
    read_spec(
        "hr.contract-scenarios.person-contracts.list",
        "hr:contract-scenario:read",
        PersonScenarioContractsInput,
        PersonScenarioContractListOut,
        f"GET {_PREFIX}contract-scenarios/people/{{person_id}}/contracts",
        domain="hr",
        group="hr",
        title_zh="按人员查询其名下有效合同下拉选项",
        pagination_mode="none",
    ),
    read_spec(
        "hr.contract-scenarios.resolve-company",
        "hr:contract-scenario:read",
        ResolveContractCompanyCliInput,
        ResolveContractCompanyOut,
        f"POST {_PREFIX}contract-scenarios/resolve-company",
        domain="hr",
        group="hr",
        title_zh="按事件与期间反查唯一合同签约主体与公章依据",
    ),
    read_spec(
        "hr.contract-scenarios.cross-company-resign.preflight",
        "hr:contract-scenario:read",
        CrossCompanyResignPreflightCliInput,
        CrossCompanyResignPreflightOut,
        f"POST {_PREFIX}contract-scenarios/cross-company-resign/preflight",
        domain="hr",
        group="hr",
        title_zh="预检跨公司换签双文书（A 解除协议 + B 新劳动合同）",
    ),
    write_spec(
        "hr.contract-scenarios.cross-company-resign.dispatch",
        "hr:contract-scenario:write",
        CrossCompanyResignDispatchCliInput,
        CrossCompanyResignDispatchOut,
        f"POST {_PREFIX}contract-scenarios/cross-company-resign/dispatch",
        domain="hr",
        group="hr",
        title_zh="发起跨公司换签双文书（分体独立用章异步发单）",
    ),
    read_spec(
        "hr.contract-scenarios.cross-company-resign.batch-preflight",
        "hr:contract-scenario:read",
        CrossCompanyResignBatchPreflightCliInput,
        CrossCompanyResignBatchPreflightOut,
        f"POST {_PREFIX}contract-scenarios/cross-company-resign/batch-preflight",
        domain="hr",
        group="hr",
        title_zh="批量预检跨公司换签双文书（自动匹配每人原主合同与独立用章）",
    ),
    write_spec(
        "hr.contract-scenarios.cross-company-resign.batch-dispatch",
        "hr:contract-scenario:write",
        CrossCompanyResignBatchDispatchCliInput,
        CrossCompanyResignBatchDispatchOut,
        f"POST {_PREFIX}contract-scenarios/cross-company-resign/batch-dispatch",
        domain="hr",
        group="hr",
        title_zh="批量发起跨公司换签双文书（逐人独立换签组与独立用章）",
    ),
    read_spec(
        "hr.contract-scenarios.intern-retentions.list",
        "hr:contract-scenario:read",
        InternRetentionListInput,
        InternRetentionDraftListOut,
        f"GET {_PREFIX}contract-scenarios/intern-retentions",
        domain="hr",
        group="hr",
        title_zh="分页查询实习留任转正合同草稿与 65.25 天抵扣明细",
        pagination_mode="none",
    ),
    write_spec(
        "hr.contract-scenarios.intern-retentions.create",
        "hr:contract-scenario:write",
        InternRetentionDraftCreateCliInput,
        InternRetentionDraftOut,
        f"POST {_PREFIX}contract-scenarios/intern-retentions",
        domain="hr",
        group="hr",
        title_zh="按留任审批创建或幂等返回实习留任草稿",
    ),
    write_spec(
        "hr.contract-scenarios.intern-retentions.update",
        "hr:contract-scenario:write",
        InternRetentionUpdateCliInput,
        InternRetentionDraftOut,
        f"PATCH {_PREFIX}contract-scenarios/intern-retentions/{{draft_id}}",
        domain="hr",
        group="hr",
        title_zh="人事核定实习留任草稿薪资、试用期与约定开始日期",
    ),
    write_spec(
        "hr.contract-scenarios.part-time-exceptions.submit",
        "hr:contract-scenario:write",
        PartTimeExceptionBatchSubmitCliInput,
        PartTimeExceptionBatchSubmitOut,
        f"POST {_PREFIX}contract-scenarios/part-time-exceptions/submit",
        domain="hr",
        group="hr",
        title_zh="项目经理在所辖项目内提报纯兼职例外签约名单",
    ),
    read_spec(
        "hr.contract-scenarios.part-time-exceptions.list",
        "hr:contract-scenario:read",
        PartTimeExceptionListInput,
        PartTimeExceptionListOut,
        f"GET {_PREFIX}contract-scenarios/part-time-exceptions",
        domain="hr",
        group="hr",
        title_zh="分页查询纯兼职例外签约提报单列表",
        pagination_mode="none",
    ),
    write_spec(
        "hr.contract-scenarios.part-time-exceptions.review",
        "hr:contract-scenario:write",
        PartTimeExceptionReviewCliInput,
        PartTimeExceptionOut,
        f"POST {_PREFIX}contract-scenarios/part-time-exceptions/{{request_id}}/review",
        domain="hr",
        group="hr",
        title_zh="人事审核纯兼职例外签约提报单（批准或驳回）",
    ),
    write_spec(
        "hr.contract-scenarios.historical-backfill",
        "hr:contract-scenario:write",
        HistoricalBackfillBatchCliInput,
        HistoricalBackfillBatchOut,
        f"POST {_PREFIX}contract-scenarios/historical-backfill",
        domain="hr",
        group="hr",
        title_zh="批量补录历史合同、无固定期限合同与纸质解除扫描件",
    ),
    read_spec(
        "hr.contract-scenarios.missing-main-contracts",
        "hr:contract-scenario:read",
        MissingMainContractListInput,
        MissingMainContractListOut,
        f"GET {_PREFIX}contract-scenarios/missing-main-contracts",
        domain="hr",
        group="hr",
        title_zh="查询应签在职人员缺有效主合同提醒名单",
        pagination_mode="none",
    ),
    read_spec(
        "hr.contract-scenarios.social-security-confirmations.list",
        "hr:contract-scenario:read",
        SocialSecurityConfirmationListInput,
        SocialSecurityConfirmationListOut,
        f"GET {_PREFIX}contract-scenarios/social-security-confirmations",
        domain="hr",
        group="hr",
        title_zh="分页查询社保专项确认书台账",
        pagination_mode="none",
    ),
    write_spec(
        "hr.contract-scenarios.social-security-confirmations.create",
        "hr:contract-scenario:write",
        SocialSecurityConfirmationCreateCliInput,
        SocialSecurityConfirmationOut,
        f"POST {_PREFIX}contract-scenarios/social-security-confirmations",
        domain="hr",
        group="hr",
        title_zh="人事手动发起社保专项确认书",
    ),
    write_spec(
        "hr.contract-scenarios.social-security-confirmations.batch-create",
        "hr:contract-scenario:write",
        SocialSecurityConfirmationBatchCreateCliInput,
        SocialSecurityConfirmationBatchCreateOut,
        f"POST {_PREFIX}contract-scenarios/social-security-confirmations/batch-create",
        domain="hr",
        group="hr",
        title_zh="批量登记留档社保专项确认书",
    ),
)

COMMAND_IDS = frozenset(spec.command_id for spec in SPECS)


def handle_read(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-scenarios.options":
        return services.list_contract_scenario_options(actor)
    if command_id == "hr.contract-scenarios.resolve-company":
        return services.resolve_contract_company_api(actor, params)
    if command_id == "hr.contract-scenarios.cross-company-resign.preflight":
        return services.preflight_cross_company_resign(actor, params)
    if command_id == "hr.contract-scenarios.cross-company-resign.batch-preflight":
        return services.preflight_cross_company_resign_batch(actor, params)
    if command_id == "hr.contract-scenarios.intern-retentions.list":
        return services.list_intern_retention_drafts(
            actor,
            status=params.get("status"),
            search=params.get("search") or "",
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.contract-scenarios.part-time-exceptions.list":
        return services.list_part_time_exception_requests(
            actor,
            project_id=params.get("project_id"),
            status=params.get("status"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.contract-scenarios.missing-main-contracts":
        return services.list_missing_main_contracts(
            actor,
            search=params.get("search") or "",
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.contract-scenarios.social-security-confirmations.list":
        return services.list_social_security_confirmations(
            actor,
            person_id=params.get("person_id"),
            offset=params.get("offset", 0),
            limit=params.get("limit", 20),
        )
    if command_id == "hr.contract-scenarios.person-contracts.list":
        return services.list_person_contracts_for_scenarios(actor, params["person_id"])
    raise ValueError(f"Unknown hr contract-scenarios read command: {command_id}")


def handle_write(actor, command_id: str, params: dict):
    from . import services

    if command_id == "hr.contract-scenarios.cross-company-resign.dispatch":
        res = services.dispatch_cross_company_resign(actor, params)
        return {"batch_id": res["batch_id"]}, res
    if command_id == "hr.contract-scenarios.cross-company-resign.batch-dispatch":
        res = services.dispatch_cross_company_resign_batch(actor, params)
        ref = {
            "total_count": res["total_count"],
            "dispatched_count": res["dispatched_count"],
            "skipped_count": res["skipped_count"],
            "failed_count": res["failed_count"],
            "batch_ids": [r["batch_id"] for r in res["results"]],
            "skipped_items": res["skipped_items"],
        }
        return ref, res
    if command_id == "hr.contract-scenarios.intern-retentions.create":
        res = services.create_intern_retention_draft(actor, params)
        return {"draft_id": res["id"]}, res
    if command_id == "hr.contract-scenarios.intern-retentions.update":
        draft_id = int(params["draft_id"])
        body = {k: v for k, v in params.items() if k != "draft_id" and v is not None}
        parsed = InternRetentionDraftUpdateIn.model_validate(body).model_dump(exclude_unset=True)
        res = services.update_intern_retention_draft(actor, draft_id, parsed)
        return {"draft_id": res["id"]}, res
    if command_id == "hr.contract-scenarios.part-time-exceptions.submit":
        res = services.submit_part_time_exception_requests(actor, params)
        ref = {
            "project_id": res["project_id"],
            "created_count": res["created_count"],
            "duplicate_count": res["duplicate_count"],
            "error_count": res["error_count"],
            "request_ids": [r["request"]["id"] for r in res["results"] if r.get("request")],
        }
        return ref, res
    if command_id == "hr.contract-scenarios.part-time-exceptions.review":
        request_id = int(params["request_id"])
        body = {k: v for k, v in params.items() if k != "request_id" and v is not None}
        parsed = PartTimeExceptionReviewIn.model_validate(body).model_dump(exclude_unset=True)
        res = services.review_part_time_exception_request(actor, request_id, parsed)
        return {"request_id": res["id"]}, res
    if command_id == "hr.contract-scenarios.historical-backfill":
        res = services.batch_backfill_historical_contracts(actor, params)
        ref = {
            "bound_count": res["bound_count"],
            "pending_review_count": res["pending_review_count"],
            "duplicate_count": res["duplicate_count"],
            "error_count": res["error_count"],
            "contract_ids": [r["contract_id"] for r in res["results"] if r.get("contract_id")],
        }
        return ref, res
    if command_id == "hr.contract-scenarios.social-security-confirmations.create":
        res = services.create_social_security_confirmation(actor, params)
        return {"contract_id": res["contract_id"]}, res
    if command_id == "hr.contract-scenarios.social-security-confirmations.batch-create":
        res = services.batch_create_social_security_confirmations(actor, params)
        ref = {
            "total_count": res["total_count"],
            "succeeded_count": res["succeeded_count"],
            "failed_count": res["failed_count"],
            "contract_ids": [item["contract_id"] for item in res["succeeded_items"]],
            "failed_items": res["failed_items"],
        }
        return ref, res
    raise ValueError(f"Unknown hr contract-scenarios write command: {command_id}")


def handle_write_result(actor, command_id: str, reference: dict):
    from django.core.exceptions import PermissionDenied

    from modules.iam import services as iam
    from modules.organization.models import Organization

    from .models import (
        ContractDispatchBatch,
        EmploymentContract,
        InternRetentionContractDraft,
        PartTimeContractExceptionRequest,
    )
    from .use_cases.contract_batch_dispatch import (
        _assert_person_visible,
        _is_global_people_scope,
        _require_dispatch,
        _visible_people_scope_and_qs,
    )
    from .use_cases.contract_scenarios import (
        _can_backfill_historical,
        _can_view_retention_salary,
        _require_project_pm_access,
        _serialize_intern_retention_draft,
        _serialize_part_time_exception,
        _serialize_social_security_confirmation,
    )

    if command_id == "hr.contract-scenarios.cross-company-resign.dispatch":
        _require_dispatch(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        batch = ContractDispatchBatch.objects.get(pk=reference["batch_id"])
        summary = batch.confirmed_scope_summary or {}
        _assert_person_visible(visible_people_qs, summary.get("person_id"))
        return {
            "cross_company_resign_group_id": str(summary["cross_company_resign_group_id"]),
            "batch_id": batch.pk,
            "person_id": int(summary["person_id"]),
            "original_contract_id": int(summary["original_contract_id"]),
            "termination_contract_id": int(summary["termination_contract_id"]),
            "termination_company_id": int(summary["termination_company_id"]),
            "termination_batch_item_id": int(summary["termination_batch_item_id"]),
            "new_contract_id": int(summary["new_contract_id"]),
            "new_company_id": int(summary["new_company_id"]),
            "new_contract_batch_item_id": int(summary["new_contract_batch_item_id"]),
            "replayed": True,
        }
    if command_id in {
        "hr.contract-scenarios.intern-retentions.create",
        "hr.contract-scenarios.intern-retentions.update",
    }:
        _require_dispatch(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        draft = InternRetentionContractDraft.objects.select_related("person", "target_company").get(
            pk=reference["draft_id"]
        )
        _assert_person_visible(visible_people_qs, draft.person_id)
        return _serialize_intern_retention_draft(
            draft,
            created=False,
            include_salary=_can_view_retention_salary(actor, draft.person_id),
        )
    if command_id == "hr.contract-scenarios.part-time-exceptions.submit":
        _require_project_pm_access(actor, int(reference["project_id"]))
        reqs = list(
            PartTimeContractExceptionRequest.objects.select_related(
                "project", "external_subject", "company"
            ).filter(pk__in=reference.get("request_ids") or [])
        )
        uids = {r.submitted_by_id for r in reqs if r.submitted_by_id} | {
            r.reviewed_by_id for r in reqs if r.reviewed_by_id
        }
        names = iam.user_display_names(uids)
        return {
            "project_id": int(reference["project_id"]),
            "created_count": int(reference.get("created_count", 0)),
            "duplicate_count": int(reference.get("duplicate_count", 0)),
            "error_count": int(reference.get("error_count", 0)),
            "results": [
                {
                    "index": i,
                    "outcome": "created",
                    "message": "已提报至人事审核",
                    "request": _serialize_part_time_exception(r, names=names),
                }
                for i, r in enumerate(reqs)
            ],
        }
    if command_id == "hr.contract-scenarios.part-time-exceptions.review":
        _require_dispatch(actor)
        _, people_scope = _visible_people_scope_and_qs(actor)
        if not _is_global_people_scope(people_scope):
            raise PermissionDenied("外部纯兼职例外申请需全局人员范围方可查看")
        req = PartTimeContractExceptionRequest.objects.select_related(
            "project", "external_subject", "company"
        ).get(pk=reference["request_id"])
        names = iam.user_display_names(
            [uid for uid in (req.submitted_by_id, req.reviewed_by_id) if uid]
        )
        return _serialize_part_time_exception(req, names=names)
    if command_id == "hr.contract-scenarios.historical-backfill":
        if not _can_backfill_historical(actor):
            raise PermissionDenied
        _visible_people_scope_and_qs(actor)
        return {
            "bound_count": int(reference.get("bound_count", 0)),
            "pending_review_count": int(reference.get("pending_review_count", 0)),
            "duplicate_count": int(reference.get("duplicate_count", 0)),
            "error_count": int(reference.get("error_count", 0)),
            "results": [],
        }
    if command_id == "hr.contract-scenarios.social-security-confirmations.create":
        _require_dispatch(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        contract = EmploymentContract.objects.get(pk=reference["contract_id"])
        pid = contract.details.get("person_id")
        _assert_person_visible(visible_people_qs, pid)
        person = visible_people_qs.filter(pk=pid).first()
        cid = contract.details.get("company_id")
        cname = (
            Organization.objects.filter(pk=cid).values_list("organization_name", flat=True).first()
            or ""
        )
        return _serialize_social_security_confirmation(
            contract,
            people_map={person.pk: person} if person else {},
            company_map={cid: cname} if cid else {},
        )
    if command_id == "hr.contract-scenarios.cross-company-resign.batch-dispatch":
        _require_dispatch(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        batch_ids = [int(bid) for bid in (reference.get("batch_ids") or [])]
        batches = list(ContractDispatchBatch.objects.filter(pk__in=batch_ids).order_by("pk"))
        pids = [
            int((b.confirmed_scope_summary or {}).get("person_id"))
            for b in batches
            if isinstance((b.confirmed_scope_summary or {}).get("person_id"), int)
        ]
        for pid in pids:
            _assert_person_visible(visible_people_qs, pid)
        people_map = visible_people_qs.in_bulk(pids)
        replayed_results = []
        for batch in batches:
            summary = batch.confirmed_scope_summary or {}
            pid = int(summary["person_id"])
            person = people_map.get(pid)
            replayed_results.append(
                {
                    "person_id": pid,
                    "person_name": person.name if person else "",
                    "employee_no": (person.employee_no or "") if person else "",
                    "cross_company_resign_group_id": str(summary["cross_company_resign_group_id"]),
                    "batch_id": batch.pk,
                    "termination_contract_id": int(summary["termination_contract_id"]),
                    "new_contract_id": int(summary["new_contract_id"]),
                    "replayed": True,
                }
            )
        return {
            "total_count": int(reference.get("total_count", len(replayed_results))),
            "dispatched_count": int(reference.get("dispatched_count", len(replayed_results))),
            "skipped_count": int(reference.get("skipped_count", 0)),
            "failed_count": int(reference.get("failed_count", 0)),
            "results": replayed_results,
            "skipped_items": list(reference.get("skipped_items") or []),
        }
    if command_id == "hr.contract-scenarios.social-security-confirmations.batch-create":
        _require_dispatch(actor)
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        cids_ref = [int(cid) for cid in (reference.get("contract_ids") or [])]
        contracts = list(EmploymentContract.objects.filter(pk__in=cids_ref).order_by("pk"))
        pids = [
            int(c.details["person_id"])
            for c in contracts
            if isinstance(c.details, dict) and isinstance(c.details.get("person_id"), int)
        ]
        for pid in pids:
            _assert_person_visible(visible_people_qs, pid)
        people_map = visible_people_qs.in_bulk(pids)
        comp_ids = {
            int(c.details["company_id"])
            for c in contracts
            if isinstance(c.details, dict) and isinstance(c.details.get("company_id"), int)
        }
        company_map = dict(
            Organization.objects.filter(pk__in=comp_ids).values_list(
                "organization_id", "organization_name"
            )
        )
        return {
            "total_count": int(reference.get("total_count", len(contracts))),
            "succeeded_count": int(reference.get("succeeded_count", len(contracts))),
            "failed_count": int(reference.get("failed_count", 0)),
            "succeeded_items": [
                _serialize_social_security_confirmation(
                    c, people_map=people_map, company_map=company_map
                )
                for c in contracts
            ],
            "failed_items": list(reference.get("failed_items") or []),
        }
    raise ValueError(f"Unknown hr contract-scenarios write result: {command_id}")
