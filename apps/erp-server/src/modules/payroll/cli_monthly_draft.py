"""月薪草稿与财务导入的 CLI 契约，普通执行回执仅保存领域主键。"""

from typing import Literal

from ninja.errors import HttpError
from pydantic import Field

from erp_server.business import PositiveId, StrictSchema
from erp_server.cli_helpers import (
    UUID_IDEMPOTENCY_KEY_SCHEMA,
    EmptyInput,
    facts_digest,
    paged_output,
    read_spec,
    upload_spec,
    with_pagination,
    write_spec,
)
from erp_server.command_contracts import SensitivePreview

from .schemas_monthly_trial import (
    DraftEntityList,
    MonthText,
    RateApprovalIn,
    RateApprovalOut,
    SalaryAdjustmentIn,
    SalaryAdjustmentOut,
    SalaryReconciliationOut,
)
from .schemas_statutory_batches import (
    StatutoryBatchListOut,
    StatutoryBatchListQuery,
    StatutoryBatchOut,
    StatutoryRowReviewIn,
)
from .use_cases.payroll_access import (
    PERM_CONFIRM_STATUTORY,
    PERM_MANAGE_STATUTORY,
    require_payroll_permission,
)

ROOT = "/api/v1/payroll/"
ADJUST = "payroll.monthly-trial.adjust"
RATE_APPROVE = "payroll.monthly-trial.rate-approve"
RECONCILE = "payroll.monthly-trial.reconcile"
ENTITIES = "payroll.statutory.entities"
BATCHES = "payroll.statutory.list"
DETAIL = "payroll.statutory.detail"
STAGE = "payroll.statutory.stage"
REVIEW = "payroll.statutory.review"
CONFIRM = "payroll.statutory.confirm"
READS = {RECONCILE, ENTITIES, BATCHES, DETAIL}
WRITES = {ADJUST, RATE_APPROVE, REVIEW}


class MonthIn(StrictSchema):
    month: MonthText


class BatchIn(StrictSchema):
    batch_id: PositiveId


class ConfirmIn(BatchIn):
    expected_version: int = Field(gt=0)
    corrects_version: int | None = Field(default=None, ge=0)
    expected_draft_revision: int | None = Field(default=None, ge=0)


class AdjustmentCommandIn(SalaryAdjustmentIn):
    person_id: PositiveId


class RateApprovalCommandIn(RateApprovalIn):
    person_id: PositiveId


class ReviewCommandIn(StatutoryRowReviewIn):
    batch_id: PositiveId


class StageIn(StrictSchema):
    salary_month: MonthText
    fee_month: MonthText
    entity_id: PositiveId
    corrects_version: int | None = Field(default=None, ge=0)
    fund_contribution_type: Literal["NORMAL", "BACKPAY"] | None = None
    files: str = Field(min_length=1, max_length=500)


def _spec(factory, command, scope, inputs, output, method_path, title, **options):
    return factory(
        command,
        scope,
        inputs,
        output,
        method_path.replace("@", ROOT),
        domain="payroll",
        group="payroll",
        title_zh=title,
        **options,
    )


DRAFT_SPECS = (
    _spec(
        read_spec,
        RECONCILE,
        "payroll:monthly-trial:read",
        MonthIn,
        SalaryReconciliationOut,
        "GET @monthly-trial/reconciliation",
        "整月工资草稿分主体对账",
    ),
    _spec(
        read_spec,
        ENTITIES,
        "payroll:statutory:read",
        EmptyInput,
        DraftEntityList,
        "GET @statutory-batches/entities",
        "列出可选薪税导入主体",
    ),
    _spec(
        read_spec,
        BATCHES,
        "payroll:statutory:read",
        StatutoryBatchListQuery,
        paged_output(StatutoryBatchListOut),
        "GET @statutory-batches",
        "列出财务导入批次",
    ),
    _spec(
        read_spec,
        DETAIL,
        "payroll:statutory:read",
        BatchIn,
        StatutoryBatchOut,
        "GET @statutory-batches/{batch_id}",
        "财务核对批次与明细",
    ),
    _spec(
        write_spec,
        ADJUST,
        "payroll:monthly-adjustment:write",
        AdjustmentCommandIn,
        SalaryAdjustmentOut,
        "POST @monthly-trial/adjustments/{person_id}",
        "登记月薪草稿手工调整",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    _spec(
        write_spec,
        RATE_APPROVE,
        "payroll:monthly-adjustment:write",
        RateApprovalCommandIn,
        RateApprovalOut,
        "POST @monthly-trial/rate-approvals/{person_id}",
        "核定月中变动分段计薪天数",
        idempotency_key_schema=UUID_IDEMPOTENCY_KEY_SCHEMA,
    ),
    _spec(
        upload_spec,
        STAGE,
        "payroll:statutory:review",
        StageIn,
        StatutoryBatchOut,
        "POST @statutory-batches/stage",
        "核验薪税文件并暂存财务批次",
        file_field="files",
        max_bytes=5 * 1024 * 1024,
    ),
    _spec(
        write_spec,
        REVIEW,
        "payroll:statutory:review",
        ReviewCommandIn,
        StatutoryBatchOut,
        "POST @statutory-batches/{batch_id}/review",
        "记录薪税导入行复核决定",
    ),
    _spec(
        write_spec,
        CONFIRM,
        "payroll:statutory:confirm",
        ConfirmIn,
        StatutoryBatchOut,
        "POST @statutory-batches/{batch_id}/confirm",
        "确认薪税批次并发布代扣事实",
        confirmation_mode="session",
        domain_idempotency_parameter="idempotency_key",
        domain_idempotency_mapping="uuid5-command-actor-key-v1",
    ),
)


def draft_read(actor, command, params):
    from . import services

    if command == RECONCILE:
        return services.monthly_salary_reconciliation(actor, **params)
    if command == ENTITIES:
        return services.statutory_entity_options(actor)
    if command == BATCHES:
        return with_pagination(services.list_statutory_batches(actor, **params), params)
    if command == DETAIL:
        return services.get_statutory_batch(actor, params["batch_id"])
    raise ValueError("未知试算查询")


def draft_write(actor, command, params):
    from . import services

    if command == ADJUST:
        out = services.save_monthly_adjustment(actor, **params)
        return {"revision_id": out["id"]}, out
    if command == RATE_APPROVE:
        out = services.save_monthly_rate_approval(actor, **params)
        return {"approval_id": out["id"]}, out
    if command == REVIEW:
        out = services.review_statutory_row(actor, **params)
        return {"batch_id": out["id"]}, out
    raise ValueError("未知草稿操作")


def draft_result(actor, command, reference):
    from . import services

    if command == ADJUST:
        return services.adjustment_receipt(actor, reference["revision_id"])
    if command == RATE_APPROVE:
        return services.rate_approval_receipt(actor, reference["approval_id"])
    require_payroll_permission(
        actor, PERM_CONFIRM_STATUTORY if command == CONFIRM else PERM_MANAGE_STATUTORY
    )
    out = services.get_statutory_batch(actor, reference["batch_id"])
    if command == CONFIRM and out.get("corrects_version") is not None:
        require_payroll_permission(actor, "payroll.correct_statutory_tax")
    return out


def confirm_preview(actor, params):
    from . import services

    require_payroll_permission(actor, PERM_CONFIRM_STATUTORY)
    canonical = ConfirmIn.model_validate(params).model_dump(mode="json", exclude_none=True)
    out = services.get_statutory_batch(actor, canonical["batch_id"])
    if (
        out["version"] != canonical["expected_version"]
        or out["status"] != "REVIEW"
        or out.get("corrects_version") != canonical.get("corrects_version")
        or (out.get("corrects_version") is not None)
        != (canonical.get("expected_draft_revision") is not None)
        or not out["can_confirm"]
    ):
        raise HttpError(409, "批次未通过核对、已更新或已确认")
    # 不把工资、候选信息或原始文件写入通用计划、回执或安全事件。
    return SensitivePreview(
        canonical,
        {"batch_id": out["id"], "version": out["version"], "facts_digest": facts_digest(out)},
        {
            "action": CONFIRM,
            "batch_id": out["id"],
            "salary_month": out["salary_month"],
            "row_count": out["row_count"],
        },
    )
