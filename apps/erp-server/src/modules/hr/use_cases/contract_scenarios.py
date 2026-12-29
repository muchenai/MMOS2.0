"""MMOS 2.18.0 闭环 C 用例实现：
1. 跨公司换签双文书（TC-16）
2. 实习留任草稿与 65.25 天有效出勤抵扣试用期（TC-15）
3. 纯兼职例外项目经理提报与人事审核（TC-13）
4. 纸质扫描/历史合同批量补录与缺主合同提醒（TC-17 / TC-23）
5. 社保专项确认书（TC-22）
6. 合同期间主体反查公开服务入口（§1.3）
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
from contextlib import suppress
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.annotation.models import ExternalWorkSubject, Project, ProjectMember
from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration.services import validate_direct_contract_pdf
from modules.organization.models import Organization
from modules.payroll.models import PayrollAttendanceFusionRow, PayrollRetentionTenure

from ..models import (
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractSigningEntityConfig,
    ContractTemplate,
    EmploymentContract,
    InternRetentionContractDraft,
    PartTimeContractExceptionRequest,
    Person,
)
from .contract_batch_dispatch import (
    ACTIVE_DISPATCH_ITEM_STATUSES,
    CONTROLLED_READONLY_FIELDS,
    IN_FLIGHT_CONTRACT_STATES,
    WORD_PDF_SOURCE,
    _assert_person_visible,
    _employment_checkboxes,
    _enqueue_dispatch_items,
    _is_global_people_scope,
    _parse_date_flexible,
    _require_batch_view,
    _require_dispatch,
    _require_word_pdf_creation_enabled,
    _resolve_person_contact_identity,
    _visible_people_scope_and_qs,
)
from .contract_company_resolution import (
    EVENT_CROSS_COMPANY_RESIGN,
    EVENT_FIRST_SIGN,
    EVENT_IN_SERVICE,
    _load_person_signed_main_contracts,
    _period_covers_date,
    resolve_contract_company_for_event,
    validate_template_fixed_company_consistency,
)
from .contract_docx_render import (
    CONTRACT_VARIABLE_REGISTRY,
    compute_contract_term_dates,
    format_cn_date,
    format_decimal_compact,
)
from .contract_exit import apply_historical_contract_exit, is_main_contract
from .employment_types import normalize_onboarding_employment_type
from .onboarding_access import permits_contract_action, permits_contract_template_action

logger = logging.getLogger("modules.hr.contract_scenarios")
BJ = ZoneInfo("Asia/Shanghai")
HISTORICAL_SOURCE = "hr_historical_material"
MAX_ORIGINAL_BYTES = 10 * 1024 * 1024

PROBATION_BASE_MONTHS = Decimal("3")
WORKDAYS_PER_MONTH = Decimal("21.75")
FULL_DEDUCTION_DAYS = Decimal("65.25")

SOCIAL_SECURITY_REASON_LABELS: dict[str, str] = {
    "PRIOR_EMPLOYER_NOT_STOPPED": "原单位未停保",
    "FLEXIBLE_EMPLOYMENT_TRANSITION": "灵活就业停保衔接中",
    "CROSS_REGION_TRANSFER": "跨地区转移办理中",
    "OTHER": "其他原因",
}


def _mask_mobile(raw: str) -> str:
    val = (raw or "").strip()
    if len(val) >= 7:
        return f"{val[:3]}****{val[-4:]}"
    return "****" if val else ""


def _mask_id_number(raw: str) -> str:
    val = (raw or "").strip()
    if len(val) >= 8:
        return f"{val[:4]}**********{val[-4:]}"
    return "****" if val else ""


def _to_decimal_or_none(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    try:
        dec = Decimal(str(val).strip())
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


# ---------------------------------------------------------------------------
# 0. 合同期间主体反查 API + 下拉选项
# ---------------------------------------------------------------------------


def resolve_contract_company_api(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_batch_view(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor, allow_contract_view_fallback=True)
    person_id = payload.get("person_id")
    if isinstance(person_id, int):
        _assert_person_visible(visible_people_qs, person_id)
    return resolve_contract_company_for_event(
        person_id,
        event_type=payload["event_type"],
        as_of_date=payload["as_of_date"],
        period_start=payload.get("period_start"),
        period_end=payload.get("period_end"),
        explicit_company_id=payload.get("explicit_company_id"),
        source_contract_id=payload.get("source_contract_id"),
        require_signing_entity=bool(payload.get("require_signing_entity", False)),
    )


def list_contract_scenario_options(actor) -> dict[str, Any]:
    """Return active companies and published templates for Loop C forms."""
    _require_batch_view(actor)
    companies = [
        {
            "id": row["organization_id"],
            "name": row["organization_name"],
            "code": row["organization_code"],
        }
        for row in Organization.objects.filter(organization_type="COMPANY", status="ACTIVE")
        .order_by("organization_id")
        .values("organization_id", "organization_name", "organization_code")
    ]
    templates = [
        {
            "id": tpl.pk,
            "code": tpl.code,
            "name": tpl.name,
            "contract_type": tpl.contract_type,
            "current_version_id": tpl.current_version_id,
            "current_version_no": tpl.current_version.version_no
            if tpl.current_version_id
            else None,
        }
        for tpl in ContractTemplate.objects.select_related("current_version")
        .filter(status=ContractTemplate.Status.PUBLISHED, current_version__isnull=False)
        .order_by("name", "id")
    ]
    return {"companies": companies, "templates": templates}


_CONTRACT_CATEGORY_LABELS: dict[str, str] = {
    "MAIN": "主合同",
    "AUXILIARY": "附属协议",
    "TERMINATION": "解除协议",
    "SPECIAL_CONFIRMATION": "专项确认书",
    "RESIGNATION_CONFIRMATION": "离职确认单",
}

_CONTRACT_STATE_LABELS: dict[str, str] = {
    "archived": "已归档",
    "signed": "已签署",
    "launched": "已发送待签",
    "signing": "签署中",
    "launch_pending": "排队发送中",
    "launching": "发送中",
    "failed": "发送失败",
    "needs_review": "待人工核对",
    "superseded": "已替换",
    "terminated": "已解除",
    "cancelled": "已作废",
    "draft": "草稿",
}


def _dedupe_person_ids(raw_ids: list[int], *, max_count: int = 100) -> list[int]:
    seen: set[int] = set()
    ordered: list[int] = []
    for raw in raw_ids:
        pid = int(raw)
        if pid <= 0:
            raise HttpError(422, "员工 ID 必须为正整数")
        if pid not in seen:
            seen.add(pid)
            ordered.append(pid)
    if not ordered:
        raise HttpError(422, "请至少选择 1 名员工")
    if len(ordered) > max_count:
        raise HttpError(422, f"单次批量操作最多支持 {max_count} 人")
    return ordered


def _serialize_scenario_contract_item(
    c: EmploymentContract,
    *,
    company_names: dict[int, str],
) -> dict[str, Any]:
    det = c.details if isinstance(c.details, dict) else {}
    terms = det.get("terms") if isinstance(det.get("terms"), dict) else {}
    cid = det.get("company_id") if isinstance(det.get("company_id"), int) else None
    company_name = (
        (company_names.get(cid) if cid is not None else "")
        or str(
            det.get("signing_company") or det.get("affiliation") or terms.get("company_name") or ""
        )
    ).strip()
    ctype = str(det.get("contract_type") or "合同").strip()
    category = (
        str(det.get("contract_category") or ("MAIN" if is_main_contract(det) else "AUXILIARY"))
        .strip()
        .upper()
    )
    category_label = _CONTRACT_CATEGORY_LABELS.get(category, category)
    starts_on = str(det.get("starts_on") or terms.get("starts_on") or "").strip()
    ends_on = str(det.get("ends_on") or terms.get("ends_on") or "").strip()
    term_type = str(det.get("term_type") or terms.get("term_type") or "").strip()
    state = str(det.get("state") or det.get("signing_status") or "").strip()
    state_label = _CONTRACT_STATE_LABELS.get(state, state or "有效")
    if starts_on and ends_on:
        date_span = f"{starts_on} ~ {ends_on}"
    elif starts_on and term_type == "open_ended":
        date_span = f"{starts_on} ~ 无固定期限"
    else:
        date_span = starts_on or ends_on or "未填期限"
    label_parts = [p for p in (ctype, category_label, company_name, date_span, state_label) if p]
    return {
        "id": c.pk,
        "contract_type": ctype,
        "contract_category": category,
        "contract_category_label": category_label,
        "company_id": cid,
        "company_name": company_name,
        "starts_on": starts_on,
        "ends_on": ends_on,
        "state": state,
        "state_label": state_label,
        "is_main": bool(is_main_contract(det)),
        "label": "｜".join(label_parts),
    }


def list_person_contracts_for_scenarios(actor, person_id: int) -> dict[str, Any]:
    """按人员返回其名下有效合同下拉选项（杜绝前端手填主键 ID）。"""

    if not (
        permits_contract_template_action(actor, "hr.dispatch_contracts")
        or permits_contract_action(actor, "hr.view_employmentcontract")
        or permits_contract_action(actor, "hr.add_employmentcontract")
        or permits_contract_action(actor, "hr.change_employmentcontract")
    ):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor, allow_contract_view_fallback=True)
    _assert_person_visible(visible_people_qs, person_id)

    rows = list(
        EmploymentContract.objects.filter(
            status="ACTIVE",
            details__person_id=person_id,
        ).order_by("-pk")
    )
    company_ids: set[int] = set()
    for c in rows:
        det = c.details if isinstance(c.details, dict) else {}
        cid = det.get("company_id")
        if isinstance(cid, int):
            company_ids.add(cid)
    company_names = (
        dict(
            Organization.objects.filter(pk__in=company_ids).values_list(
                "organization_id", "organization_name"
            )
        )
        if company_ids
        else {}
    )

    items = [_serialize_scenario_contract_item(c, company_names=company_names) for c in rows]

    return {
        "person_id": person_id,
        "total": len(items),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 1. 跨公司换签双文书（TC-16，§1.2/1.3/6.3）
# ---------------------------------------------------------------------------


def _build_cross_company_doc_plan(
    *,
    doc_role: str,
    contract_category: str,
    person: Person,
    company: Organization | None,
    entity_cfg: ContractSigningEntityConfig | None,
    template: ContractTemplate | None,
    new_starts_on: date,
    contact: dict[str, str],
    overrides: dict[str, str],
) -> dict[str, Any]:
    blockers: list[str] = []
    missing_fields: list[str] = []

    if company is None:
        blockers.append("缺少签约主体公司")
    elif (
        entity_cfg is None
        or not entity_cfg.is_enabled
        or not entity_cfg.silent_sign_enabled
        or not (entity_cfg.fadada_corp_open_id or "").strip()
        or not (entity_cfg.default_seal_id or "").strip()
    ):
        blockers.append(
            f"签约主体「{company.organization_name}」未启用法大大电子签或未授权静默盖章（严禁借用他司公章）"
        )

    version = template.current_version if template else None
    if template is None or template.status != ContractTemplate.Status.PUBLISHED or version is None:
        blockers.append("所选合同模板未发布或无有效版本")
    elif company is not None:
        sig_ok, sig_err = validate_template_fixed_company_consistency(
            version,
            expected_company_id=company.pk,
            expected_company_name=company.organization_name,
        )
        if not sig_ok:
            blockers.append(sig_err)

    emp_type = normalize_onboarding_employment_type(person.employment_type or "") or "FULL_TIME"
    dept_name = person.organization.organization_name if person.organization_id else ""
    pos_name = person.position.position_name if person.position_id else ""
    work_loc = (
        person.work_location_ref.name
        if person.work_location_ref_id
        else (person.work_location or "")
    )
    term_cfg = dict(version.default_term_config_snapshot or {}) if version else {}
    term_type = str(term_cfg.get("term_type") or "fixed")
    years = term_cfg.get("contract_years", 3)
    probation = 0 if doc_role == "TERMINATION" else term_cfg.get("probation_months", 0)
    term_res = compute_contract_term_dates(
        start_date=new_starts_on,
        contract_years=None if term_type == "open_ended" else years,
        probation_months=probation,
        term_type=term_type,
    )

    system_fields: dict[str, str] = {
        "公司名称": company.organization_name if company else "",
        "法定代表人": (entity_cfg.legal_representative or "") if entity_cfg else "",
        "公司注册地址": (entity_cfg.registered_address or "") if entity_cfg else "",
        "公司联系电话": (entity_cfg.contact_phone or "") if entity_cfg else "",
        "员工姓名": person.name,
        "员工编号": person.employee_no or "",
        "手机号": contact["mobile"],
        "身份证号": contact["id_number"],
        "通讯地址": contact["address"],
        "岗位名称": pos_name,
        "所属部门": dept_name,
        "工作地点": work_loc,
        "入职日期": format_cn_date(person.hire_date) if person.hire_date else "",
        "合同开始日期": format_cn_date(term_res["contract_start_date"]),
        "合同结束日期": format_cn_date(term_res["contract_end_date"]),
        "合同年限": "" if term_res["term_type"] == "open_ended" else format_decimal_compact(years),
        "试用期月数": term_res["probation_months_display"],
        "试用期开始日期": format_cn_date(term_res["probation_start_date"])
        if term_res["probation_start_date"]
        else "/",
        "试用期结束日期": format_cn_date(term_res["probation_end_date"])
        if term_res["probation_end_date"]
        else "/",
        **_employment_checkboxes(emp_type),
    }

    for k, v in overrides.items():
        if k in CONTROLLED_READONLY_FIELDS and v != system_fields.get(k, ""):
            raise HttpError(422, f"受控字段「{k}」为系统锁定只读字段，禁止人工覆盖")

    resolved = dict(system_fields)
    for k, v in overrides.items():
        if k not in CONTROLLED_READONLY_FIELDS:
            resolved[k] = str(v)

    declared_vars = list(version.declared_variables or []) if version else []
    mapping_by_var = {
        m["var"].strip(): m
        for m in ((version.field_mappings if version else None) or [])
        if isinstance(m, dict) and isinstance(m.get("var"), str)
    }
    scoped_resolved: dict[str, str] = {}
    for var_name in declared_vars:
        spec = CONTRACT_VARIABLE_REGISTRY.get(var_name)
        m_cfg = mapping_by_var.get(var_name, {})
        required = bool(m_cfg.get("required", spec.default_required if spec else True))
        val = str(resolved.get(var_name, m_cfg.get("default_value") or ""))
        if required and not val.strip():
            missing_fields.append(var_name)
        scoped_resolved[var_name] = val

    if contact["mobile"] and "手机号" not in scoped_resolved:
        scoped_resolved["手机号"] = contact["mobile"]
    if not scoped_resolved.get("手机号"):
        blockers.append("缺少员工手机号，无法发起法大大签署")
    if missing_fields:
        blockers.append(f"缺少必填字段：{'、'.join(missing_fields)}")

    return {
        "doc_role": doc_role,
        "contract_category": contract_category,
        "company_id": company.pk if company else None,
        "company_name": company.organization_name if company else "",
        "signing_entity_config_id": entity_cfg.pk if entity_cfg else None,
        "template_id": template.pk if template else None,
        "template_name": template.name if template else "",
        "template_version_id": version.pk if version else None,
        "template_version_no": version.version_no if version else None,
        "contract_type": template.contract_type if template else "",
        "blocked": len(blockers) > 0,
        "blockers": blockers,
        "missing_fields": missing_fields,
        "resolved_fields": scoped_resolved,
    }


@sensitive_variables()
def preflight_cross_company_resign(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)
    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        raise HttpError(404, "目标员工不存在")

    original_contract_id = int(payload["original_contract_id"])
    orig_contract = EmploymentContract.objects.filter(
        pk=original_contract_id, status="ACTIVE"
    ).first()
    if orig_contract is None:
        raise HttpError(404, "原主合同不存在")
    orig_det = orig_contract.details if isinstance(orig_contract.details, dict) else {}
    orig_pid = orig_det.get("person_id", orig_det.get("personId"))
    if orig_pid != person.pk and str(orig_pid) != str(person.pk):
        raise HttpError(422, "原主合同与目标员工不匹配")
    if is_main_contract(orig_det) is not True:
        raise HttpError(422, "仅允许对有效主合同发起跨公司换签，附属协议不可作为换签原主合同")

    new_company_id = int(payload["new_company_id"])
    new_starts_on: date = payload["new_starts_on"]
    comp_res = resolve_contract_company_for_event(
        person.pk,
        event_type=EVENT_CROSS_COMPANY_RESIGN,
        as_of_date=new_starts_on,
        explicit_company_id=new_company_id,
        source_contract_id=original_contract_id,
        require_signing_entity=True,
    )

    top_blockers: list[str] = []
    if not comp_res["ok"]:
        top_blockers.append(comp_res["error_message"])

    term_company = (
        Organization.objects.filter(pk=comp_res.get("termination_company_id")).first()
        if comp_res.get("termination_company_id")
        else None
    )
    term_cfg = (
        ContractSigningEntityConfig.objects.filter(
            pk=comp_res.get("termination_entity_config_id")
        ).first()
        if comp_res.get("termination_entity_config_id")
        else None
    )
    new_company = Organization.objects.filter(pk=new_company_id).first()
    new_cfg = (
        ContractSigningEntityConfig.objects.filter(company_id=new_company_id).first()
        if new_company
        else None
    )

    term_tpl = (
        ContractTemplate.objects.select_related("current_version")
        .filter(pk=payload["termination_template_id"])
        .first()
    )
    new_tpl = (
        ContractTemplate.objects.select_related("current_version")
        .filter(pk=payload["new_contract_template_id"])
        .first()
    )

    contact = _resolve_person_contact_identity(person=person, onboarding=None)
    shared_overrides = dict(payload.get("field_overrides") or {})
    term_overrides = {**shared_overrides, **dict(payload.get("termination_field_overrides") or {})}
    new_overrides = {**shared_overrides, **dict(payload.get("new_contract_field_overrides") or {})}

    term_doc = _build_cross_company_doc_plan(
        doc_role="TERMINATION",
        contract_category="TERMINATION",
        person=person,
        company=term_company,
        entity_cfg=term_cfg,
        template=term_tpl,
        new_starts_on=new_starts_on,
        contact=contact,
        overrides=term_overrides,
    )
    new_doc = _build_cross_company_doc_plan(
        doc_role="NEW_CONTRACT",
        contract_category="MAIN",
        person=person,
        company=new_company,
        entity_cfg=new_cfg,
        template=new_tpl,
        new_starts_on=new_starts_on,
        contact=contact,
        overrides=new_overrides,
    )

    all_ok = (not top_blockers) and (not term_doc["blocked"]) and (not new_doc["blocked"])
    return {
        "ok": all_ok,
        "person_id": person.pk,
        "person_name": person.name,
        "employee_no": person.employee_no or "",
        "original_contract_id": original_contract_id,
        "new_starts_on": new_starts_on,
        "termination_company_id": term_doc["company_id"],
        "termination_company_name": term_doc["company_name"],
        "new_company_id": new_doc["company_id"],
        "new_company_name": new_doc["company_name"],
        "blockers": top_blockers + term_doc["blockers"] + new_doc["blockers"],
        "termination_document": term_doc,
        "new_contract_document": new_doc,
    }


@sensitive_variables()
def dispatch_cross_company_resign(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if not idempotency_key:
        raise HttpError(422, "缺少幂等键 idempotency_key")

    def _replay_existing(batch: ContractDispatchBatch) -> dict[str, Any]:
        summary = (
            batch.confirmed_scope_summary if isinstance(batch.confirmed_scope_summary, dict) else {}
        )
        if (
            summary.get("scenario") != "CROSS_COMPANY_RESIGN"
            or summary.get("person_id") != person_id
        ):
            raise HttpError(409, "该幂等键已被其他换签或发单批次占用")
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

    existing_batch = ContractDispatchBatch.objects.filter(idempotency_key=idempotency_key).first()
    if existing_batch is not None:
        return _replay_existing(existing_batch)

    plan = preflight_cross_company_resign(actor, payload)
    if not plan["ok"]:
        raise HttpError(422, "；".join(plan["blockers"]))

    term_doc = plan["termination_document"]
    new_doc = plan["new_contract_document"]
    if term_doc["company_id"] == new_doc["company_id"]:
        raise HttpError(422, "跨公司换签两份文书的签约主体必须分属不同公司，严禁共用公章")

    group_id = uuid4().hex
    new_starts_on: date = payload["new_starts_on"]
    original_contract_id = int(payload["original_contract_id"])
    new_ends_on = _parse_date_flexible(new_doc["resolved_fields"].get("合同结束日期"))

    queued_item_ids: list[int] = []
    try:
        with transaction.atomic():
            existing_locked = ContractDispatchBatch.objects.filter(
                idempotency_key=idempotency_key
            ).first()
            if existing_locked is not None:
                return _replay_existing(existing_locked)

            Person.objects.select_for_update().filter(pk=person_id).first()
            EmploymentContract.objects.select_for_update().filter(pk=original_contract_id).first()

            # 并发防重：同一原主合同不得已有在途换签任务
            if EmploymentContract.objects.filter(
                status="ACTIVE",
                details__terminates_contract_id=original_contract_id,
                details__state__in=list(IN_FLIGHT_CONTRACT_STATES),
            ).exists():
                raise HttpError(409, "该原主合同已存在在途的跨公司解除协议，禁止重复发起")

            batch = ContractDispatchBatch.objects.create(
                idempotency_key=idempotency_key,
                entry_source=ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT,
                selection_mode=ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE,
                sample_person_id=person_id,
                preview_fingerprint=hashlib.sha256(
                    json.dumps(
                        {
                            "group": group_id,
                            "person_id": person_id,
                            "orig": original_contract_id,
                            "term_co": term_doc["company_id"],
                            "new_co": new_doc["company_id"],
                        },
                        sort_keys=True,
                    ).encode()
                ).hexdigest(),
                total_count=2,
                queued_count=2,
                created_by=actor,
            )

            # 文书 1：原公司 A 解除协议（盖 A 公章）
            term_company_name = str(term_doc.get("company_name") or "").strip()
            term_terms: dict[str, Any] = {
                "term_type": "fixed",
                "starts_on": new_starts_on.isoformat(),
                "ends_on": new_starts_on.isoformat(),
            }
            if term_company_name:
                term_terms["company_name"] = term_company_name
            term_details: dict[str, Any] = {
                "source": WORD_PDF_SOURCE,
                "state": "launch_pending",
                "person_id": person_id,
                "scene": "RENEWAL",
                "company_id": term_doc["company_id"],
                "signing_entity_config_id": term_doc["signing_entity_config_id"],
                "contract_category": "TERMINATION",
                "contract_type": term_doc["contract_type"] or "解除劳动合同协议",
                "cross_company_resign_group_id": group_id,
                "terminates_contract_id": original_contract_id,
                "termination_effective_on": new_starts_on.isoformat(),
                "rendered_fields": term_doc["resolved_fields"],
                "terms": term_terms,
            }
            if term_company_name:
                term_details["affiliation"] = term_company_name
                term_details["signing_company"] = term_company_name
            term_contract = EmploymentContract.objects.create(
                status="ACTIVE",
                render_mode="word_pdf",
                template_version_id=term_doc["template_version_id"],
                dispatch_batch=batch,
                details=term_details,
            )
            term_item = ContractDispatchBatchItem.objects.create(
                batch=batch,
                person_id=person_id,
                scene="RENEWAL",
                company_id=term_doc["company_id"],
                signing_entity_config_id=term_doc["signing_entity_config_id"],
                template_version_id=term_doc["template_version_id"],
                contract=term_contract,
                resolved_fields=term_doc["resolved_fields"],
                item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
            )

            # 文书 2：新公司 B 劳动合同（盖 B 公章）
            new_company_name = str(new_doc.get("company_name") or "").strip()
            new_terms: dict[str, Any] = {
                "term_type": "fixed" if new_ends_on else "open_ended",
                "starts_on": new_starts_on.isoformat(),
                "ends_on": new_ends_on.isoformat() if new_ends_on else None,
            }
            if new_company_name:
                new_terms["company_name"] = new_company_name
            new_details: dict[str, Any] = {
                "source": WORD_PDF_SOURCE,
                "state": "launch_pending",
                "person_id": person_id,
                "scene": "RENEWAL",
                "company_id": new_doc["company_id"],
                "signing_entity_config_id": new_doc["signing_entity_config_id"],
                "contract_category": "MAIN",
                "contract_type": new_doc["contract_type"] or "劳动合同",
                "cross_company_resign_group_id": group_id,
                "replaces_contract_id": original_contract_id,
                "paired_termination_contract_id": term_contract.pk,
                "rendered_fields": new_doc["resolved_fields"],
                "terms": new_terms,
            }
            if new_company_name:
                new_details["affiliation"] = new_company_name
                new_details["signing_company"] = new_company_name
            new_contract = EmploymentContract.objects.create(
                status="ACTIVE",
                render_mode="word_pdf",
                template_version_id=new_doc["template_version_id"],
                dispatch_batch=batch,
                details=new_details,
            )
            new_item = ContractDispatchBatchItem.objects.create(
                batch=batch,
                person_id=person_id,
                scene="RENEWAL",
                company_id=new_doc["company_id"],
                signing_entity_config_id=new_doc["signing_entity_config_id"],
                template_version_id=new_doc["template_version_id"],
                contract=new_contract,
                resolved_fields=new_doc["resolved_fields"],
                item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
            )

            # 互相关联两份文书
            term_contract.details = {
                **term_contract.details,
                "paired_new_contract_id": new_contract.pk,
            }
            term_contract.save(update_fields=["details", "updated_at"])

            batch.confirmed_scope_summary = {
                "scenario": "CROSS_COMPANY_RESIGN",
                "cross_company_resign_group_id": group_id,
                "person_id": person_id,
                "original_contract_id": original_contract_id,
                "termination_contract_id": term_contract.pk,
                "termination_company_id": term_doc["company_id"],
                "termination_batch_item_id": term_item.pk,
                "new_contract_id": new_contract.pk,
                "new_company_id": new_doc["company_id"],
                "new_contract_batch_item_id": new_item.pk,
            }
            batch.save(update_fields=["confirmed_scope_summary", "updated_at"])
            queued_item_ids.extend([term_item.pk, new_item.pk])

            audit_services.record_business_operation(
                actor=actor,
                action="contract_scenario.cross_company_resign_dispatched",
                object_type="contract_dispatch_batch",
                object_id=str(batch.pk),
                after={
                    "entry_source": batch.entry_source,
                    "selection_mode": batch.selection_mode,
                    "total_count": 2,
                    "queued_count": 2,
                    "skipped_count": 0,
                    "preview_fingerprint": batch.preview_fingerprint,
                },
            )
            transaction.on_commit(lambda: _enqueue_dispatch_items(list(queued_item_ids)))
    except IntegrityError:
        existing_after = ContractDispatchBatch.objects.filter(
            idempotency_key=idempotency_key
        ).first()
        if existing_after is not None:
            return _replay_existing(existing_after)
        raise

    return {
        "cross_company_resign_group_id": group_id,
        "batch_id": batch.pk,
        "person_id": person_id,
        "original_contract_id": original_contract_id,
        "termination_contract_id": term_contract.pk,
        "termination_company_id": term_doc["company_id"],
        "termination_batch_item_id": term_item.pk,
        "new_contract_id": new_contract.pk,
        "new_company_id": new_doc["company_id"],
        "new_contract_batch_item_id": new_item.pk,
        "replayed": False,
    }


# ---------------------------------------------------------------------------
# 2. 实习留任草稿与 65.25 天有效出勤抵扣试用期（TC-15）
# ---------------------------------------------------------------------------


def compute_intern_probation_deduction(
    verified_effective_days: Decimal | None,
) -> tuple[Decimal | None, str]:
    """根据有效出勤天数计算抵扣月数与建议试用期；缺失返回 (None, '')，绝不按 0 计算。"""

    if verified_effective_days is None:
        return None, ""
    if verified_effective_days < 0:
        raise HttpError(422, "有效出勤天数不能为负数")
    deducted = (verified_effective_days / WORKDAYS_PER_MONTH).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )
    if verified_effective_days >= FULL_DEDUCTION_DAYS:
        return deducted, "/"
    remaining = PROBATION_BASE_MONTHS - (verified_effective_days / WORKDAYS_PER_MONTH)
    if remaining <= Decimal("0"):
        return deducted, "/"
    # 精确整数月输出整数（如 43.5 天 -> 抵扣 2 月 -> "1"）；零碎月保留两位小数，不写死强制取整
    rem_2dp = remaining.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rem_2dp == rem_2dp.to_integral_value():
        return deducted, str(int(rem_2dp))
    return deducted, f"{rem_2dp:.2f}"


def _can_view_retention_salary(actor, person_id: int) -> bool:
    if iam.business_permissions_enabled():
        from ..services import can_access_person_sensitive_field

        return can_access_person_sensitive_field(actor, person_id, "hr.view_person_salary")
    return bool(getattr(actor, "is_superuser", False) or actor.has_perm("hr.view_person_salary"))


def _serialize_intern_retention_draft(
    draft: InternRetentionContractDraft,
    *,
    created: bool = False,
    include_salary: bool = False,
) -> dict[str, Any]:
    return {
        "id": draft.pk,
        "person_id": draft.person_id,
        "person_name": draft.person.name if draft.person_id else "",
        "employee_no": (draft.person.employee_no or "") if draft.person_id else "",
        "approval_instance_key": draft.approval_instance_key,
        "source_intern_contract_id": draft.source_intern_contract_id,
        "target_company_id": draft.target_company_id,
        "target_company_name": (
            draft.target_company.organization_name if draft.target_company_id else ""
        ),
        "attendance_source": draft.attendance_source,
        "attendance_period_start": draft.attendance_period_start,
        "attendance_period_end": draft.attendance_period_end,
        "attendance_period_key": draft.attendance_period_key or "",
        "verified_effective_days": (
            f"{draft.verified_effective_days:.2f}"
            if draft.verified_effective_days is not None
            else None
        ),
        "overtime_hours_excluded": f"{draft.overtime_hours_excluded:.2f}",
        "deducted_months": (
            f"{draft.deducted_months:.4f}" if draft.deducted_months is not None else None
        ),
        "suggested_probation_display": draft.suggested_probation_display or "",
        "confirmed_probation_months": draft.confirmed_probation_months or "",
        "confirmed_regular_salary": (
            f"{draft.confirmed_regular_salary:.2f}"
            if include_salary and draft.confirmed_regular_salary is not None
            else None
        ),
        "confirmed_probation_salary": (
            f"{draft.confirmed_probation_salary:.2f}"
            if include_salary and draft.confirmed_probation_salary is not None
            else None
        ),
        "agreed_start_date": draft.agreed_start_date,
        "status": draft.status,
        "dispatch_batch_id": draft.dispatch_batch_id,
        "dispatched_contract_id": draft.dispatched_contract_id,
        "field_overrides": dict(draft.field_overrides or {}),
        "created": created,
        "created_at": draft.created_at,
        "updated_at": draft.updated_at,
    }


def _aggregate_intern_attendance(
    *,
    person_id: int,
    attendance_source: str,
    period_start: date | None,
    period_end: date | None,
    explicit_days: Decimal | None,
    explicit_overtime_hours: Decimal,
    period_entries: list[dict[str, Any]],
    explicit_period_key: str,
) -> tuple[Decimal | None, Decimal, str]:
    """汇总有效出勤天数：严格不含加班时长、同一期间不重复计入、缺失返回 None。"""

    if period_entries:
        seen_keys: set[str] = set()
        total_days = Decimal("0.00")
        total_ot = Decimal("0.00")
        for entry in period_entries:
            pkey = str(entry.get("period_key") or "").strip()
            if not pkey:
                raise HttpError(422, "出勤区间明细缺少 period_key")
            if pkey in seen_keys:
                raise HttpError(422, f"检测到重复计入同一出勤期间（{pkey}），已拦截防重复累计")
            seen_keys.add(pkey)
            total_days += Decimal(str(entry["effective_days"]))
            total_ot += Decimal(str(entry.get("overtime_hours") or 0))
        return (
            total_days.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            (total_ot + explicit_overtime_hours).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            ",".join(sorted(seen_keys))[:128],
        )

    if explicit_days is not None:
        return (
            explicit_days.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            explicit_overtime_hours.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            explicit_period_key[:128],
        )

    if attendance_source == InternRetentionContractDraft.AttendanceSource.PAYROLL_FUSION:
        qs = PayrollAttendanceFusionRow.objects.select_related("cycle").filter(person_id=person_id)
        if period_start is not None:
            qs = qs.filter(cycle__month__gte=period_start.replace(day=1))
        if period_end is not None:
            qs = qs.filter(cycle__month__lte=period_end.replace(day=1))
        rows = list(qs.order_by("cycle__month", "pk"))
        if not rows:
            return None, Decimal("0.00"), explicit_period_key[:128]
        # 按 cycle.month 去重，绝不重复计入同一月份；严格只累加正常出勤天数，显式剔除加班
        by_month: dict[date, PayrollAttendanceFusionRow] = {}
        for row in rows:
            by_month[row.cycle.month] = row
        total_days = Decimal("0.00")
        total_ot = Decimal("0.00")
        for m in sorted(by_month.keys()):
            r = by_month[m]
            total_days += (r.project_attendance_days or Decimal("0")) + (
                r.feishu_workday_days or Decimal("0")
            )
            total_ot += r.feishu_overtime_hours or Decimal("0")
        key = ",".join(m.strftime("%Y-%m") for m in sorted(by_month.keys()))[:128]
        return (
            total_days.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            total_ot.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            key,
        )

    if attendance_source == InternRetentionContractDraft.AttendanceSource.RETENTION_LEDGER:
        tenure = (
            PayrollRetentionTenure.objects.filter(person_id=person_id, is_current=True)
            .order_by("-tenure_seq")
            .first()
        )
        if tenure is None:
            return None, Decimal("0.00"), explicit_period_key[:128]
        return (
            tenure.cumulative_days.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            explicit_overtime_hours.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            f"retention-tenure-{tenure.pk}",
        )

    # 缺失有效出勤记录：返回 None，严禁按 0 出勤自动计算
    return (
        None,
        explicit_overtime_hours.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        explicit_period_key[:128],
    )


def list_intern_retention_drafts(
    actor,
    *,
    status: str | None = None,
    search: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    _require_batch_view(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    qs = InternRetentionContractDraft.objects.select_related("person", "target_company").filter(
        person_id__in=visible_people_qs.values("pk")
    )
    if status:
        qs = qs.filter(status=status.strip().upper())
    term = search.strip()
    if term:
        qs = qs.filter(
            Q(person__name__icontains=term)
            | Q(person__employee_no__icontains=term)
            | Q(approval_instance_key__icontains=term)
        )
    total = qs.count()
    rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [
            _serialize_intern_retention_draft(
                r, include_salary=_can_view_retention_salary(actor, r.person_id)
            )
            for r in rows
        ],
    }


@sensitive_variables()
def create_intern_retention_draft(actor, payload: dict[str, Any]) -> dict[str, Any]:
    _require_dispatch(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)
    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        raise HttpError(404, "目标员工不存在")

    approval_key = str(payload["approval_instance_key"]).strip()
    if not approval_key:
        raise HttpError(422, "缺少留任审批单号 approval_instance_key")

    source_contract_id = payload.get("source_intern_contract_id")
    src_c: EmploymentContract | None = None
    if source_contract_id is not None:
        src_c = EmploymentContract.objects.filter(pk=source_contract_id, status="ACTIVE").first()
        if src_c is None:
            raise HttpError(404, "关联的原实习主合同不存在")
        src_det = src_c.details or {}
        src_pid = src_det.get("person_id")
        if (src_pid != person.pk and str(src_pid) != str(person.pk)) or is_main_contract(
            src_det
        ) is not True:
            raise HttpError(422, "原实习主合同必须归属目标员工且为有效主合同")

    # §1.3 多公司主体零兜底：仅取显式指定或原实习主合同甲方，严禁回退 person.company_id
    target_company_id = payload.get("target_company_id")
    if target_company_id is None and src_c is not None:
        src_cid = (src_c.details or {}).get("company_id")
        if isinstance(src_cid, int):
            target_company_id = src_cid
    if (
        target_company_id is not None
        and not Organization.objects.filter(pk=target_company_id).exists()
    ):
        raise HttpError(422, "目标签约主体公司不存在")

    eff_days, ot_excluded, period_key = _aggregate_intern_attendance(
        person_id=person.pk,
        attendance_source=payload.get("attendance_source") or "MANUAL_IMPORT",
        period_start=payload.get("attendance_period_start"),
        period_end=payload.get("attendance_period_end"),
        explicit_days=_to_decimal_or_none(payload.get("verified_effective_days")),
        explicit_overtime_hours=_to_decimal_or_none(payload.get("overtime_hours_excluded"))
        or Decimal("0.00"),
        period_entries=list(payload.get("period_entries") or []),
        explicit_period_key=str(payload.get("attendance_period_key") or "").strip(),
    )
    deducted_months, suggested = compute_intern_probation_deduction(eff_days)

    try:
        with transaction.atomic():
            Person.objects.select_for_update().filter(pk=person.pk).first()
            existing = (
                InternRetentionContractDraft.objects.select_related("person", "target_company")
                .filter(person_id=person.pk, approval_instance_key=approval_key)
                .first()
            )
            if existing is not None:
                return _serialize_intern_retention_draft(
                    existing,
                    created=False,
                    include_salary=_can_view_retention_salary(actor, existing.person_id),
                )

            draft = InternRetentionContractDraft.objects.create(
                person=person,
                approval_instance_key=approval_key,
                source_intern_contract_id=source_contract_id,
                target_company_id=target_company_id,
                attendance_source=payload.get("attendance_source") or "MANUAL_IMPORT",
                attendance_period_start=payload.get("attendance_period_start"),
                attendance_period_end=payload.get("attendance_period_end"),
                attendance_period_key=period_key,
                verified_effective_days=eff_days,
                overtime_hours_excluded=ot_excluded,
                deducted_months=deducted_months,
                suggested_probation_display=suggested,
                confirmed_probation_months="",
                agreed_start_date=payload.get("agreed_start_date"),
                status=InternRetentionContractDraft.Status.DRAFT,
                field_overrides=dict(payload.get("field_overrides") or {}),
                created_by=actor,
                updated_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="intern_retention_draft.created",
                object_type="intern_retention_draft",
                object_id=str(draft.pk),
                after={
                    "person_id": person.pk,
                    "status": draft.status,
                    "attendance_source": draft.attendance_source,
                    "suggested_probation_display": draft.suggested_probation_display,
                },
            )
    except IntegrityError:
        existing_after = (
            InternRetentionContractDraft.objects.select_related("person", "target_company")
            .filter(person_id=person.pk, approval_instance_key=approval_key)
            .first()
        )
        if existing_after is not None:
            return _serialize_intern_retention_draft(
                existing_after,
                created=False,
                include_salary=_can_view_retention_salary(actor, existing_after.person_id),
            )
        raise

    draft = InternRetentionContractDraft.objects.select_related("person", "target_company").get(
        pk=draft.pk
    )
    return _serialize_intern_retention_draft(
        draft,
        created=True,
        include_salary=_can_view_retention_salary(actor, draft.person_id),
    )


@sensitive_variables()
def update_intern_retention_draft(actor, draft_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    _require_dispatch(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    with transaction.atomic():
        draft = (
            InternRetentionContractDraft.objects.select_for_update(of=("self",))
            .select_related("person", "target_company")
            .filter(pk=draft_id)
            .first()
        )
        if draft is None:
            raise HttpError(404, "实习留任草稿不存在")
        _assert_person_visible(visible_people_qs, draft.person_id)
        if draft.status == InternRetentionContractDraft.Status.DISPATCHED:
            raise HttpError(409, "该实习留任草稿已转批量发单，不可再修改")

        if "target_company_id" in payload and payload["target_company_id"] is not None:
            if not Organization.objects.filter(pk=payload["target_company_id"]).exists():
                raise HttpError(422, "目标签约主体公司不存在")
            draft.target_company_id = int(payload["target_company_id"])

        if (
            "source_intern_contract_id" in payload
            and payload["source_intern_contract_id"] is not None
        ):
            src_c = EmploymentContract.objects.filter(
                pk=payload["source_intern_contract_id"], status="ACTIVE"
            ).first()
            if src_c is None:
                raise HttpError(404, "关联的原实习主合同不存在")
            src_det = src_c.details or {}
            src_pid = src_det.get("person_id")
            if (
                src_pid != draft.person_id and str(src_pid) != str(draft.person_id)
            ) or is_main_contract(src_det) is not True:
                raise HttpError(422, "关联的原实习主合同必须归属当前员工且为有效主合同")
            draft.source_intern_contract_id = src_c.pk

        if "verified_effective_days" in payload and payload["verified_effective_days"] is not None:
            eff_days = _to_decimal_or_none(payload["verified_effective_days"])
            if eff_days is None or eff_days < 0:
                raise HttpError(422, "有效出勤天数必须为非负数字")
            draft.verified_effective_days = eff_days.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            deducted, suggested = compute_intern_probation_deduction(draft.verified_effective_days)
            draft.deducted_months = deducted
            draft.suggested_probation_display = suggested

        if "overtime_hours_excluded" in payload and payload["overtime_hours_excluded"] is not None:
            ot = _to_decimal_or_none(payload["overtime_hours_excluded"])
            if ot is None or ot < 0:
                raise HttpError(422, "剔除加班时长不能为负数")
            draft.overtime_hours_excluded = ot.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        if (
            "confirmed_probation_months" in payload
            and payload["confirmed_probation_months"] is not None
        ):
            draft.confirmed_probation_months = str(payload["confirmed_probation_months"]).strip()[
                :32
            ]

        if (
            "confirmed_regular_salary" in payload
            and payload["confirmed_regular_salary"] is not None
        ):
            sal = _to_decimal_or_none(payload["confirmed_regular_salary"])
            if sal is None or sal <= 0:
                raise HttpError(422, "核定转正基本工资必须大于 0")
            draft.confirmed_regular_salary = sal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        if (
            "confirmed_probation_salary" in payload
            and payload["confirmed_probation_salary"] is not None
        ):
            psal = _to_decimal_or_none(payload["confirmed_probation_salary"])
            if psal is None or psal <= 0:
                raise HttpError(422, "核定试用期基本工资必须大于 0")
            draft.confirmed_probation_salary = psal.quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        if "agreed_start_date" in payload and payload["agreed_start_date"] is not None:
            draft.agreed_start_date = payload["agreed_start_date"]

        if "field_overrides" in payload and payload["field_overrides"] is not None:
            cleaned = {
                str(k).strip(): str(v)
                for k, v in dict(payload["field_overrides"]).items()
                if isinstance(k, str) and k.strip() and k not in CONTROLLED_READONLY_FIELDS
            }
            draft.field_overrides = cleaned

        target_status = payload.get("status")
        if target_status == InternRetentionContractDraft.Status.READY:
            missing_ready: list[str] = []
            if not draft.target_company_id:
                missing_ready.append("目标签约主体公司")
            if draft.confirmed_regular_salary is None or draft.confirmed_regular_salary <= 0:
                missing_ready.append("人事核定转正基本工资")
            if not draft.agreed_start_date:
                missing_ready.append("留任合同约定开始日期")
            if not (draft.confirmed_probation_months or "").strip():
                missing_ready.append("人事核定试用期（免试用填 /）")
            if missing_ready:
                raise HttpError(
                    422,
                    f"标记为「已核定待发单」前必须补齐：{'、'.join(missing_ready)}",
                )
            draft.status = InternRetentionContractDraft.Status.READY
        elif target_status in {
            InternRetentionContractDraft.Status.DRAFT,
            InternRetentionContractDraft.Status.CANCELLED,
        }:
            draft.status = target_status

        draft.updated_by = actor
        draft.save()
        audit_services.record_business_operation(
            actor=actor,
            action="intern_retention_draft.updated",
            object_type="intern_retention_draft",
            object_id=str(draft.pk),
            after={
                "person_id": draft.person_id,
                "status": draft.status,
                "confirmed_probation_months": draft.confirmed_probation_months,
            },
        )

    draft = InternRetentionContractDraft.objects.select_related("person", "target_company").get(
        pk=draft.pk
    )
    return _serialize_intern_retention_draft(
        draft,
        created=False,
        include_salary=_can_view_retention_salary(actor, draft.person_id),
    )


# ---------------------------------------------------------------------------
# 3. 纯兼职例外项目经理提报与人事审核（TC-13）
# ---------------------------------------------------------------------------


def _compute_signer_identifier(
    *,
    external_subject: ExternalWorkSubject | None,
    signer_id_number: str,
    signer_mobile: str,
    signer_name: str,
) -> str:
    if external_subject is not None:
        return f"ext:{external_subject.subject_code}"
    id_clean = (signer_id_number or "").strip().upper()
    if id_clean:
        return f"id:{hashlib.sha256(id_clean.encode()).hexdigest()[:24]}"
    mob_clean = (signer_mobile or "").strip()
    if mob_clean:
        return f"mob:{hashlib.sha256(mob_clean.encode()).hexdigest()[:24]}"
    return f"name:{hashlib.sha256((signer_name or '').strip().encode()).hexdigest()[:24]}"


def _serialize_part_time_exception(
    req: PartTimeContractExceptionRequest,
    *,
    names: dict[int, str],
) -> dict[str, Any]:
    has_identity = bool(
        (req.signer_name or "").strip()
        and (req.signer_mobile or "").strip()
        and (req.signer_id_number or "").strip()
    )
    return {
        "id": req.pk,
        "project_id": req.project_id,
        "project_name": req.project.project_name if req.project_id else "",
        "external_subject_id": req.external_subject_id,
        "external_subject_code": (
            req.external_subject.subject_code if req.external_subject_id else ""
        ),
        "signer_name": req.signer_name,
        "signer_identifier": req.signer_identifier,
        "signer_mobile_masked": _mask_mobile(req.signer_mobile),
        "signer_id_masked": _mask_id_number(req.signer_id_number),
        "has_verified_identity": has_identity,
        "signer_address": req.signer_address or "",
        "company_id": req.company_id,
        "company_name": req.company.organization_name if req.company_id else "",
        "pay_unit": req.pay_unit,
        "salary_amount": f"{req.salary_amount:.2f}" if req.salary_amount is not None else None,
        "reason": req.reason or "",
        "status": req.status,
        "submitted_by_name": names.get(req.submitted_by_id, "—") if req.submitted_by_id else "—",
        "reviewed_by_name": names.get(req.reviewed_by_id, "—") if req.reviewed_by_id else "—",
        "review_note": req.review_note or "",
        "dispatched_contract_id": req.dispatched_contract_id,
        "created_at": req.created_at,
        "updated_at": req.updated_at,
    }


def _require_project_pm_access(actor, project_id: int) -> Project:
    """Iron Rule 2: 经由 project_for_actor 校验项目可见性，并校验操作人是该项目 PM。"""
    from modules.annotation import services as annotation_services

    project = annotation_services.project_for_actor(actor, project_id)
    actor_pid = iam.active_person_id(actor)
    if actor_pid is None or project.pm_id != actor_pid:
        raise PermissionDenied("仅本项目的项目经理可提报纯兼职例外签约名单")
    return project


@sensitive_variables()
def submit_part_time_exception_requests(actor, payload: dict[str, Any]) -> dict[str, Any]:
    project_id = int(payload["project_id"])
    project = _require_project_pm_access(actor, project_id)
    raw_items = list(payload.get("items") or [])
    if not raw_items:
        raise HttpError(422, "请至少填写 1 条纯兼职例外签约提报记录")

    user_names = iam.user_display_names([getattr(actor, "pk", None)])
    results: list[dict[str, Any]] = []
    created_count = 0
    duplicate_count = 0
    error_count = 0

    for idx, row in enumerate(raw_items):
        ext_subject: ExternalWorkSubject | None = None
        ext_id = row.get("external_subject_id")
        if ext_id is not None:
            ext_subject = ExternalWorkSubject.objects.filter(pk=ext_id, is_active=True).first()
            if ext_subject is None:
                error_count += 1
                results.append(
                    {
                        "index": idx,
                        "outcome": "error",
                        "message": "所选外部人员不存在或已停用",
                        "request": None,
                    }
                )
                continue
            belongs_to_project = ProjectMember.objects.filter(
                project_id=project.pk,
                external_subject_id=ext_subject.pk,
            ).exists()
            if not belongs_to_project:
                raise PermissionDenied("所选外部人员不属于当前项目，禁止跨项目提报")

        signer_name = str(
            row.get("signer_name") or (ext_subject.display_name if ext_subject else "")
        ).strip()
        signer_mobile = str(row.get("signer_mobile") or "").strip()
        signer_id_number = str(row.get("signer_id_number") or "").strip()
        signer_address = str(row.get("signer_address") or "").strip()
        reason = str(row.get("reason") or "").strip()
        company_id = row.get("company_id")
        salary_amount = _to_decimal_or_none(row.get("salary_amount"))

        if not signer_name:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "message": "缺少签署人姓名",
                    "request": None,
                }
            )
            continue
        if not reason:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "message": "必须填写申请纯兼职例外签约原因",
                    "request": None,
                }
            )
            continue
        if company_id is not None and not Organization.objects.filter(pk=company_id).exists():
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "message": "指定的拟签甲方公司不存在",
                    "request": None,
                }
            )
            continue
        if salary_amount is not None and salary_amount <= 0:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "message": "薪资金额必须大于 0",
                    "request": None,
                }
            )
            continue

        signer_identifier = _compute_signer_identifier(
            external_subject=ext_subject,
            signer_id_number=signer_id_number,
            signer_mobile=signer_mobile,
            signer_name=signer_name,
        )

        with transaction.atomic():
            Project.objects.select_for_update().filter(pk=project.pk).first()
            existing = (
                PartTimeContractExceptionRequest.objects.select_related(
                    "project", "external_subject", "company"
                )
                .filter(
                    project_id=project.pk,
                    signer_identifier=signer_identifier,
                    status__in=[
                        PartTimeContractExceptionRequest.Status.PENDING_HR_REVIEW,
                        PartTimeContractExceptionRequest.Status.APPROVED,
                    ],
                )
                .first()
            )
            if existing is not None:
                duplicate_count += 1
                results.append(
                    {
                        "index": idx,
                        "outcome": "duplicate",
                        "message": "该项目已存在同一外部人员待审或已批准的例外提报单",
                        "request": _serialize_part_time_exception(existing, names=user_names),
                    }
                )
                continue

            req = PartTimeContractExceptionRequest.objects.create(
                project=project,
                external_subject=ext_subject,
                signer_name=signer_name,
                signer_identifier=signer_identifier,
                signer_mobile=signer_mobile,
                signer_id_number=signer_id_number,
                signer_address=signer_address,
                company_id=company_id,
                pay_unit=row.get("pay_unit") or PartTimeContractExceptionRequest.PayUnit.DAILY,
                salary_amount=salary_amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                if salary_amount is not None
                else None,
                reason=reason,
                status=PartTimeContractExceptionRequest.Status.PENDING_HR_REVIEW,
                submitted_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="part_time_exception.submitted",
                object_type="part_time_exception_request",
                object_id=str(req.pk),
                after={
                    "project_id": project.pk,
                    "status": req.status,
                    "has_external_subject": bool(ext_subject),
                },
            )
            created_count += 1
            req = PartTimeContractExceptionRequest.objects.select_related(
                "project", "external_subject", "company"
            ).get(pk=req.pk)
            results.append(
                {
                    "index": idx,
                    "outcome": "created",
                    "message": "已提报至人事审核",
                    "request": _serialize_part_time_exception(req, names=user_names),
                }
            )

    return {
        "project_id": project.pk,
        "created_count": created_count,
        "duplicate_count": duplicate_count,
        "error_count": error_count,
        "results": results,
    }


def list_part_time_exception_requests(
    actor,
    *,
    project_id: int | None = None,
    status: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    can_dispatch = permits_contract_template_action(actor, "hr.dispatch_contracts")
    can_hr_view = can_dispatch or permits_contract_action(actor, "hr.view_employmentcontract")

    qs = PartTimeContractExceptionRequest.objects.select_related(
        "project", "external_subject", "company"
    )
    if can_hr_view:
        _, people_scope = _visible_people_scope_and_qs(actor)
        if not _is_global_people_scope(people_scope):
            raise PermissionDenied("外部纯兼职例外申请需全局人员范围方可查看")
        if project_id is not None:
            qs = qs.filter(project_id=project_id)
    else:
        from modules.annotation import services as annotation_services

        actor_pid = iam.active_person_id(actor)
        if actor_pid is None:
            raise PermissionDenied
        if project_id is not None:
            _require_project_pm_access(actor, project_id)
            qs = qs.filter(project_id=project_id)
        else:
            vis_projects = annotation_services.visible_projects(actor)
            pm_project_ids = list(vis_projects.filter(pm_id=actor_pid).values_list("pk", flat=True))
            if not pm_project_ids:
                raise PermissionDenied
            qs = qs.filter(project_id__in=pm_project_ids)

    if status:
        qs = qs.filter(status=status.strip().upper())

    total = qs.count()
    rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
    user_ids = {r.submitted_by_id for r in rows if r.submitted_by_id} | {
        r.reviewed_by_id for r in rows if r.reviewed_by_id
    }
    names = iam.user_display_names(user_ids)
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "can_review": can_dispatch,
        "items": [_serialize_part_time_exception(r, names=names) for r in rows],
    }


@sensitive_variables()
def review_part_time_exception_request(
    actor, request_id: int, payload: dict[str, Any]
) -> dict[str, Any]:
    _require_dispatch(actor)
    _, people_scope = _visible_people_scope_and_qs(actor)
    if not _is_global_people_scope(people_scope):
        raise PermissionDenied("外部纯兼职例外申请需全局人员范围方可审核")
    decision = str(payload["decision"]).strip().upper()
    review_note = str(payload.get("review_note") or "").strip()[:500]

    with transaction.atomic():
        req = (
            PartTimeContractExceptionRequest.objects.select_for_update(of=("self",))
            .select_related("project", "external_subject", "company")
            .filter(pk=request_id)
            .first()
        )
        if req is None:
            raise HttpError(404, "纯兼职例外提报单不存在")
        if req.status == PartTimeContractExceptionRequest.Status.DISPATCHED:
            raise HttpError(409, "该纯兼职例外提报单已发起签约，不可再审核")

        if payload.get("company_id") is not None:
            if not Organization.objects.filter(pk=payload["company_id"]).exists():
                raise HttpError(422, "指定的首签甲方公司不存在")
            req.company_id = int(payload["company_id"])
        if payload.get("signer_name") is not None:
            req.signer_name = str(payload["signer_name"]).strip()
        if payload.get("signer_mobile") is not None:
            req.signer_mobile = str(payload["signer_mobile"]).strip()
        if payload.get("signer_id_number") is not None:
            req.signer_id_number = str(payload["signer_id_number"]).strip()
        if payload.get("signer_address") is not None:
            req.signer_address = str(payload["signer_address"]).strip()
        if payload.get("pay_unit") is not None:
            req.pay_unit = str(payload["pay_unit"]).strip().upper()
        if payload.get("salary_amount") is not None:
            sal = _to_decimal_or_none(payload["salary_amount"])
            if sal is None or sal <= 0:
                raise HttpError(422, "薪资金额必须大于 0")
            req.salary_amount = sal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        req.signer_identifier = _compute_signer_identifier(
            external_subject=req.external_subject,
            signer_id_number=req.signer_id_number,
            signer_mobile=req.signer_mobile,
            signer_name=req.signer_name,
        )

        if decision == "APPROVE":
            missing: list[str] = []
            if not req.company_id:
                missing.append("首签甲方公司")
            if not (req.signer_name or "").strip():
                missing.append("签署人姓名")
            if not (req.signer_mobile or "").strip():
                missing.append("签署人手机号")
            if not (req.signer_id_number or "").strip():
                missing.append("签署人身份证号")
            if missing:
                raise HttpError(
                    422,
                    f"批准纯兼职例外签约前必须核实并补齐：{'、'.join(missing)}（严禁缺少甲方或身份不清发单）",
                )
            # 在途防重（§9.4）
            if ContractDispatchBatchItem.objects.filter(
                part_time_exception_request__signer_identifier=req.signer_identifier,
                item_status__in=ACTIVE_DISPATCH_ITEM_STATUSES,
            ).exists():
                raise HttpError(409, "该外部人员已有在途的兼职协议发单任务，禁止重复批准发单")
            req.status = PartTimeContractExceptionRequest.Status.APPROVED
        elif decision == "REJECT":
            if not review_note:
                raise HttpError(422, "驳回纯兼职例外提报单必须填写驳回原因")
            req.status = PartTimeContractExceptionRequest.Status.REJECTED
        else:
            raise HttpError(422, "不支持的审核决定")

        req.reviewed_by = actor
        req.review_note = review_note
        req.save()
        audit_services.record_business_operation(
            actor=actor,
            action="part_time_exception.reviewed",
            object_type="part_time_exception_request",
            object_id=str(req.pk),
            after={
                "project_id": req.project_id,
                "status": req.status,
                "company_id": req.company_id,
            },
            reason=review_note or "人事审核纯兼职例外提报",
        )

    req = PartTimeContractExceptionRequest.objects.select_related(
        "project", "external_subject", "company"
    ).get(pk=req.pk)
    names = iam.user_display_names(
        [uid for uid in (req.submitted_by_id, req.reviewed_by_id) if uid]
    )
    return _serialize_part_time_exception(req, names=names)


# ---------------------------------------------------------------------------
# 4. 纸质扫描/历史合同批量补录 + 应签缺主合同提醒（TC-17 / TC-23）
# ---------------------------------------------------------------------------


def _can_backfill_historical(actor) -> bool:
    return permits_contract_action(
        actor, "hr.add_employmentcontract"
    ) or permits_contract_template_action(actor, "hr.dispatch_contracts")


@sensitive_variables()
def _normalize_backfill_signed_at(raw_value: Any) -> tuple[datetime | None, str | None]:
    """规范化历史补录签署时间（在事务与 pending_reasons 校验前执行）。"""
    tz_cn = ZoneInfo("Asia/Shanghai")
    if raw_value is None:
        return None, None
    if isinstance(raw_value, datetime):
        return (raw_value if raw_value.tzinfo else raw_value.replace(tzinfo=tz_cn)), None
    if isinstance(raw_value, date):
        return datetime.combine(raw_value, time.min, tzinfo=tz_cn), None
    if isinstance(raw_value, str):
        text = raw_value.strip()
        if not text:
            return None, None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None, "实际签署日期格式无效，请填写合法日期（YYYY-MM-DD 或 ISO 时间）"
        return (parsed if parsed.tzinfo else parsed.replace(tzinfo=tz_cn)), None
    return None, "实际签署日期格式无效，请填写合法日期（YYYY-MM-DD 或 ISO 时间）"


def batch_backfill_historical_contracts(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """批量补录历史主合同、无固定期限合同与纸质解除扫描件。

    铁律 1：所有 TOS 文件上传严格放在 transaction.atomic() 之外，DB 异常时 suppress 清理已存文件。
    """
    if not _can_backfill_historical(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    raw_items = list(payload.get("items") or [])
    if not raw_items:
        raise HttpError(422, "请至少提供 1 条待补录合同记录")

    results: list[dict[str, Any]] = []
    bound_count = 0
    pending_review_count = 0
    duplicate_count = 0
    error_count = 0

    for idx, row in enumerate(raw_items):
        person: Person | None = None
        if row.get("person_id") is not None:
            pid = int(row["person_id"])
            _assert_person_visible(visible_people_qs, pid)
            person = visible_people_qs.filter(pk=pid).first()
        elif (row.get("employee_no") or "").strip():
            emp_no = str(row["employee_no"]).strip()
            person = visible_people_qs.filter(employee_no=emp_no).first()

        if person is None:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "contract_id": None,
                    "person_id": row.get("person_id"),
                    "employee_no": str(row.get("employee_no") or ""),
                    "pending_review": False,
                    "message": "未在可见范围内匹配到对应员工（按 person_id 或 employee_no）",
                }
            )
            continue

        term_type = row.get("term_type")
        starts_on = row.get("starts_on")
        ends_on = row.get("ends_on")
        if term_type == "open_ended" and ends_on is not None:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "contract_id": None,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": False,
                    "message": "无固定期限合同禁止填写截止日期（严禁强造到期日）",
                }
            )
            continue
        if starts_on and ends_on and ends_on < starts_on:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "contract_id": None,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": False,
                    "message": "合同截止日期不能早于开始日期",
                }
            )
            continue

        # 事务外解码、校验并准备 PDF 二进制（铁律 1）
        pdf_bytes: bytes | None = None
        pdf_sha256: str | None = None
        raw_b64 = row.get("pdf_base64")
        if raw_b64:
            try:
                pdf_bytes = base64.b64decode(raw_b64, validate=True)
            except (binascii.Error, ValueError):
                error_count += 1
                results.append(
                    {
                        "index": idx,
                        "outcome": "error",
                        "contract_id": None,
                        "person_id": person.pk,
                        "employee_no": person.employee_no or "",
                        "pending_review": False,
                        "message": "PDF Base64 内容格式无效",
                    }
                )
                continue
            if (
                not pdf_bytes
                or len(pdf_bytes) > MAX_ORIGINAL_BYTES
                or not validate_direct_contract_pdf(pdf_bytes)
            ):
                error_count += 1
                results.append(
                    {
                        "index": idx,
                        "outcome": "error",
                        "contract_id": None,
                        "person_id": person.pk,
                        "employee_no": person.employee_no or "",
                        "pending_review": False,
                        "message": "请上传有效的合同 PDF 扫描件（不超过 10 MB）",
                    }
                )
                continue
            pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()

        req_key = str(row.get("request_key") or "").strip()
        contract_number = str(row.get("contract_number") or "").strip() or None
        contract_category = str(row.get("contract_category") or "MAIN").strip().upper()
        contract_type = str(row.get("contract_type") or "").strip()
        company_id = row.get("company_id")
        affiliation = str(row.get("affiliation") or "").strip()
        if company_id is not None:
            org = Organization.objects.filter(pk=company_id).first()
            if org is None:
                company_id = None
            elif not affiliation:
                affiliation = org.organization_name

        # 先于 pending_reasons 与事务外完成 signed_at 规范化与格式校验
        normalized_signed_at, signed_at_error = _normalize_backfill_signed_at(row.get("signed_at"))
        if signed_at_error:
            error_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "error",
                    "contract_id": None,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": False,
                    "message": signed_at_error,
                }
            )
            continue

        # 评估是否缺失关键依据 -> 落库为 pending_review=True
        pending_reasons: list[str] = []
        replaces_id = row.get("replaces_contract_id")
        if contract_category == "MAIN" and normalized_signed_at is None:
            pending_reasons.append("缺少实际签署日期")
        if replaces_id is not None:
            rep_orig = EmploymentContract.objects.filter(pk=replaces_id, status="ACTIVE").first()
            if (
                rep_orig is None
                or str((rep_orig.details or {}).get("person_id")) != str(person.pk)
                or is_main_contract(rep_orig.details or {}) is not True
            ):
                error_count += 1
                results.append(
                    {
                        "index": idx,
                        "outcome": "error",
                        "contract_id": None,
                        "person_id": person.pk,
                        "employee_no": person.employee_no or "",
                        "pending_review": False,
                        "message": "指定的被替换原主合同不存在、非本人归属或非主合同",
                    }
                )
                continue

        terminates_id = row.get("terminates_contract_id")
        term_eff_on = row.get("termination_effective_on")
        if contract_category == "MAIN" and company_id is None:
            pending_reasons.append("缺少明确签约主体公司")
        if contract_category == "TERMINATION":
            if terminates_id is None:
                pending_reasons.append("纸质解除协议未指定关联的原主合同")
            else:
                target_orig = EmploymentContract.objects.filter(
                    pk=terminates_id, status="ACTIVE"
                ).first()
                if (
                    target_orig is None
                    or str((target_orig.details or {}).get("person_id")) != str(person.pk)
                    or is_main_contract(target_orig.details or {}) is not True
                ):
                    pending_reasons.append("指定的原主合同不存在、非本人或非主合同")
                    terminates_id = None
                elif term_eff_on is not None:
                    orig_terms = (target_orig.details or {}).get("terms") or {}
                    orig_starts = _parse_date_flexible(
                        orig_terms.get("starts_on") if isinstance(orig_terms, dict) else None
                    )
                    if orig_starts is not None and term_eff_on < orig_starts:
                        error_count += 1
                        results.append(
                            {
                                "index": idx,
                                "outcome": "error",
                                "contract_id": None,
                                "person_id": person.pk,
                                "employee_no": person.employee_no or "",
                                "pending_review": False,
                                "message": "纸质解除协议终止生效日不能早于原主合同开始日期",
                            }
                        )
                        continue
            if term_eff_on is None:
                pending_reasons.append("缺少纸质解除协议实际终止生效日")

        pending_review = len(pending_reasons) > 0
        pending_reason_str = "；".join(pending_reasons)

        # 事务外检查幂等去重，避免重复写 TOS
        dup_contract = _find_backfill_duplicate(
            person_id=person.pk,
            request_key=req_key,
            contract_number=contract_number,
            pdf_sha256=pdf_sha256,
            contract_type=contract_type,
        )
        if dup_contract is not None:
            duplicate_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "duplicate",
                    "contract_id": dup_contract.pk,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": bool((dup_contract.details or {}).get("pending_review")),
                    "message": "命中幂等去重（相同请求键/合同编号/原件摘要），未重复归档",
                }
            )
            continue

        # 铁律 1：先在事务外上传 PDF 到 TOS（使用独立唯一 key，提交前失败则 suppress 删除）
        saved_path: str | None = None
        if pdf_bytes is not None and pdf_sha256 is not None:
            target_path = f"hr/historical-backfill/{person.pk}/{uuid4().hex}_{pdf_sha256[:16]}.pdf"
            saved_path = default_storage.save(target_path, ContentFile(pdf_bytes))

        dup_locked_hit: EmploymentContract | None = None
        contract: EmploymentContract | None = None
        try:
            with transaction.atomic():
                Person.objects.select_for_update().filter(pk=person.pk).first()
                dup_locked = _find_backfill_duplicate(
                    person_id=person.pk,
                    request_key=req_key,
                    contract_number=contract_number,
                    pdf_sha256=pdf_sha256,
                    contract_type=contract_type,
                )
                if dup_locked is not None:
                    dup_locked_hit = dup_locked
                else:
                    signing_status = "signed" if normalized_signed_at else "unknown"
                    backfill_terms: dict[str, Any] = {
                        "term_type": term_type,
                        "starts_on": starts_on.isoformat() if starts_on else None,
                        "ends_on": None
                        if term_type == "open_ended"
                        else (ends_on.isoformat() if ends_on else None),
                    }
                    if affiliation:
                        backfill_terms["company_name"] = affiliation
                    details: dict[str, Any] = {
                        "source": HISTORICAL_SOURCE,
                        "person_id": person.pk,
                        "employee_no": person.employee_no,
                        "request_key": req_key or uuid4().hex,
                        "company_id": company_id,
                        "affiliation": affiliation,
                        "contract_category": contract_category,
                        "contract_type": contract_type,
                        "contract_number": contract_number,
                        "contract_form": str(row.get("contract_form") or "纸质扫描件").strip(),
                        "signed_at": normalized_signed_at.isoformat()
                        if normalized_signed_at
                        else None,
                        "signing_status": signing_status,
                        "replaces_contract_id": replaces_id,
                        "terminates_contract_id": terminates_id,
                        "termination_effective_on": term_eff_on.isoformat()
                        if term_eff_on
                        else None,
                        "pending_review": pending_review,
                        "pending_review_reason": pending_reason_str,
                        "terms": backfill_terms,
                    }
                    if affiliation:
                        details["signing_company"] = affiliation
                    if saved_path and pdf_sha256:
                        details["pdf_path"] = saved_path
                        details["pdf_sha256"] = pdf_sha256

                    contract = EmploymentContract.objects.create(status="ACTIVE", details=details)
                    apply_historical_contract_exit(contract, contract.details)

                    # 有效纸质解除扫描件联动写入原主合同终止生效日（绝不触碰保密协议）
                    if (
                        contract_category == "TERMINATION"
                        and not pending_review
                        and terminates_id is not None
                        and term_eff_on is not None
                    ):
                        orig = (
                            EmploymentContract.objects.select_for_update(of=("self",))
                            .filter(pk=terminates_id, status="ACTIVE")
                            .first()
                        )
                        if orig is not None and is_main_contract(orig.details or {}) is True:
                            o_det = dict(orig.details or {})
                            o_terms = dict(o_det.get("terms") or {})
                            o_terms["termination_effective_on"] = term_eff_on.isoformat()
                            o_terms["termination_source"] = "paper_termination_backfill"
                            o_terms["revision"] = int(o_terms.get("revision") or 0) + 1
                            o_det["terms"] = o_terms
                            o_det["terminated_by_contract_id"] = contract.pk
                            orig.details = o_det
                            orig.save(update_fields=["details", "updated_at"])

                    from modules.payroll import services as payroll_services

                    payroll_services.withdraw_person_calculated_drafts(person.pk)

                    audit_services.record_business_operation(
                        actor=actor,
                        action="employment_contract.historical_added",
                        object_type="employment_contract",
                        object_id=contract.pk,
                        after={
                            "person_id": person.pk,
                            "company_id": company_id,
                            "contract_category": contract_category,
                            "has_original": bool(saved_path),
                        },
                        reason=str(row["reason"]).strip()[:200],
                    )
        except Exception:
            if saved_path:
                with suppress(Exception):
                    default_storage.delete(saved_path)
            raise

        if dup_locked_hit is not None:
            if saved_path:
                with suppress(Exception):
                    default_storage.delete(saved_path)
            duplicate_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "duplicate",
                    "contract_id": dup_locked_hit.pk,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": bool((dup_locked_hit.details or {}).get("pending_review")),
                    "message": "命中并发幂等去重，未重复归档",
                }
            )
            continue

        assert contract is not None

        if pending_review:
            pending_review_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "pending_review",
                    "contract_id": contract.pk,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": True,
                    "message": f"已落库待核对：{pending_reason_str}",
                }
            )
        else:
            bound_count += 1
            results.append(
                {
                    "index": idx,
                    "outcome": "bound",
                    "contract_id": contract.pk,
                    "person_id": person.pk,
                    "employee_no": person.employee_no or "",
                    "pending_review": False,
                    "message": "已成功补录并归档",
                }
            )

    return {
        "bound_count": bound_count,
        "pending_review_count": pending_review_count,
        "duplicate_count": duplicate_count,
        "error_count": error_count,
        "results": results,
    }


def _find_backfill_duplicate(
    *,
    person_id: int,
    request_key: str,
    contract_number: str | None,
    pdf_sha256: str | None,
    contract_type: str,
) -> EmploymentContract | None:
    base = EmploymentContract.objects.filter(status="ACTIVE", details__person_id=person_id)
    if request_key:
        hit = base.filter(
            details__source=HISTORICAL_SOURCE, details__request_key=request_key
        ).first()
        if hit is not None:
            return hit
    if contract_number:
        hit = base.filter(
            Q(details__contract_number=contract_number)
            | Q(details__ledger_correction__contract_number=contract_number)
        ).first()
        if hit is not None:
            return hit
    if pdf_sha256:
        hit = base.filter(
            details__pdf_sha256=pdf_sha256,
            details__contract_type=contract_type,
        ).first()
        if hit is not None:
            return hit
    return None


def list_missing_main_contracts(
    actor,
    *,
    search: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    """查询应签在职人员中缺有效主合同的提醒名单；自动排除默认免签的纯兼职。"""

    _require_batch_view(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    qs = visible_people_qs.filter(employment_status=Person.EmploymentStatus.EMPLOYED)
    term = search.strip()
    if term:
        qs = qs.filter(Q(name__icontains=term) | Q(employee_no__icontains=term))

    candidates = list(qs.order_by("pk"))
    if not candidates:
        return {"total": 0, "offset": offset, "limit": limit, "items": []}

    from .historical_contracts import effective_signed_main_contract_types

    today = timezone.localdate(timezone=BJ)
    effective_by_person = effective_signed_main_contract_types(
        [p.pk for p in candidates], as_of=today
    )
    # 已批准/已发单的纯兼职例外提报：按员工编号/外部主库编码/合同 person_id 精确匹配（禁同名）
    approved_pt_person_ids: set[int] = set()
    approved_pt_codes: set[str] = set()
    for pt_req in PartTimeContractExceptionRequest.objects.select_related(
        "external_subject", "dispatched_contract"
    ).filter(
        status__in=[
            PartTimeContractExceptionRequest.Status.APPROVED,
            PartTimeContractExceptionRequest.Status.DISPATCHED,
        ]
    ):
        if pt_req.dispatched_contract_id and isinstance(pt_req.dispatched_contract.details, dict):
            dc_pid = pt_req.dispatched_contract.details.get("person_id")
            if isinstance(dc_pid, int):
                approved_pt_person_ids.add(dc_pid)
        if pt_req.external_subject_id and pt_req.external_subject.subject_code:
            approved_pt_codes.add(pt_req.external_subject.subject_code.strip())

    missing_items: list[dict[str, Any]] = []
    for p in candidates:
        if effective_by_person.get(p.pk):
            continue
        norm_type = normalize_onboarding_employment_type(p.employment_type or "")
        # 纯兼职默认免签，除非已存在精确关联的已批准纯兼职例外提报
        emp_no_clean = (p.employee_no or "").strip()
        is_approved_pt = p.pk in approved_pt_person_ids or (
            bool(emp_no_clean) and emp_no_clean in approved_pt_codes
        )
        if norm_type == "PART_TIME_LABOR" and not is_approved_pt:
            continue
        missing_items.append(
            {
                "person_id": p.pk,
                "employee_no": p.employee_no or "",
                "name": p.name,
                "employment_type": norm_type or (p.employment_type or ""),
                "employment_status": p.employment_status or "",
                "company_id": p.company_id,
                "company_name": p.company.organization_name if p.company_id else "",
                "department_name": p.organization.organization_name if p.organization_id else "",
                "hire_date": p.hire_date,
                "reason": "在职状态但当前无有效已签主合同，请核查补录或发起签约",
            }
        )

    total = len(missing_items)
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": missing_items[offset : offset + limit],
    }


# ---------------------------------------------------------------------------
# 5. 社保专项确认书（TC-22，§1.1/5.4）
# ---------------------------------------------------------------------------


def _serialize_social_security_confirmation(
    contract: EmploymentContract,
    *,
    people_map: dict[int, Person],
    company_map: dict[int, str],
) -> dict[str, Any]:
    det = contract.details if isinstance(contract.details, dict) else {}
    meta = (
        det.get("special_confirmation_meta")
        if isinstance(det.get("special_confirmation_meta"), dict)
        else {}
    )
    pid = int(det.get("person_id") or 0)
    person = people_map.get(pid)
    cid = int(det.get("company_id") or 0)
    reason_code = str(meta.get("reason_code") or "")
    deadline_str = str(meta.get("material_deadline") or "")
    deadline = _parse_date_flexible(deadline_str) or timezone.localdate(timezone=BJ)
    return {
        "contract_id": contract.pk,
        "person_id": pid,
        "person_name": person.name if person else "",
        "employee_no": (person.employee_no or "") if person else "",
        "company_id": cid,
        "company_name": company_map.get(cid, str(det.get("affiliation") or "")),
        "contract_category": "SPECIAL_CONFIRMATION",
        "contract_type": str(det.get("contract_type") or "社保专项确认书"),
        "labor_relation_stage": str(meta.get("labor_relation_stage") or ""),
        "reason_code": reason_code,
        "reason_label": SOCIAL_SECURITY_REASON_LABELS.get(reason_code, reason_code),
        "other_reason_detail": str(meta.get("other_reason_detail") or ""),
        "material_deadline": deadline,
        "template_id": meta.get("template_id"),
        "created_at": contract.created_at,
    }


@sensitive_variables()
def create_social_security_confirmation(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """仅人事手动发起社保专项确认书；绝不自动随入职签发、绝不走单方证明通道、绝不标为放弃参保。"""

    _require_dispatch(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)
    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        raise HttpError(404, "目标员工不存在")

    stage = str(payload["labor_relation_stage"]).strip().upper()
    reason_code = str(payload["reason_code"]).strip().upper()
    other_detail = str(payload.get("other_reason_detail") or "").strip()
    if reason_code == "OTHER" and not other_detail:
        raise HttpError(422, "选择「其他原因」时必须填写具体原因说明")

    material_deadline: date = payload["material_deadline"]
    explicit_company_id = payload.get("company_id")
    today = timezone.localdate(timezone=BJ)

    # §1.3 主体核对：已建立劳动关系按当前有效主合同反查；拟建立按已确认拟签甲方核对
    if stage == "ESTABLISHED":
        comp_res = resolve_contract_company_for_event(
            person.pk,
            event_type=EVENT_IN_SERVICE,
            as_of_date=today,
            require_signing_entity=False,
        )
        if comp_res["ok"]:
            if explicit_company_id is not None and explicit_company_id != comp_res["company_id"]:
                raise HttpError(
                    422,
                    f"社保专项确认书甲方与当前有效主合同主体「{comp_res['company_name']}」不一致，已拦截",
                )
            resolved_company_id = comp_res["company_id"]
            resolved_company_name = comp_res["company_name"]
        elif comp_res["error_code"] == "AMBIGUOUS_COMPANY":
            raise HttpError(409, comp_res["error_message"])
        elif explicit_company_id is not None:
            org = Organization.objects.filter(pk=explicit_company_id).first()
            if org is None:
                raise HttpError(422, "指定的签约主体公司不存在")
            resolved_company_id = org.pk
            resolved_company_name = org.organization_name
        else:
            raise HttpError(422, comp_res["error_message"])
    else:
        comp_res = resolve_contract_company_for_event(
            person.pk,
            event_type=EVENT_FIRST_SIGN,
            as_of_date=today,
            explicit_company_id=explicit_company_id,
            require_signing_entity=False,
        )
        if not comp_res["ok"]:
            raise HttpError(422, comp_res["error_message"])
        resolved_company_id = comp_res["company_id"]
        resolved_company_name = comp_res["company_name"]

    template_id = payload.get("template_id")
    template: ContractTemplate | None = None
    if template_id is not None:
        template = (
            ContractTemplate.objects.select_related("current_version")
            .filter(pk=template_id)
            .first()
        )
        if (
            template is None
            or template.status != ContractTemplate.Status.PUBLISHED
            or not template.current_version_id
        ):
            raise HttpError(422, "所选专项确认书模板未发布或无有效版本")
        sig_ok, sig_err = validate_template_fixed_company_consistency(
            template.current_version,
            expected_company_id=resolved_company_id,
            expected_company_name=resolved_company_name,
        )
        if not sig_ok:
            raise HttpError(422, sig_err)

    ss_company_name = str(resolved_company_name or "").strip()
    ss_terms: dict[str, Any] = {
        "term_type": "fixed",
        "starts_on": today.isoformat(),
        "ends_on": material_deadline.isoformat(),
    }
    if ss_company_name:
        ss_terms["company_name"] = ss_company_name
    ss_details: dict[str, Any] = {
        "source": HISTORICAL_SOURCE,
        "person_id": person.pk,
        "employee_no": person.employee_no,
        "company_id": resolved_company_id,
        "affiliation": ss_company_name,
        "contract_category": "SPECIAL_CONFIRMATION",
        "contract_type": "社保专项确认书",
        "contract_form": "专项确认书",
        "request_key": f"ss-confirm-{uuid4().hex}",
        "signing_status": "unsigned",
        "is_waiver_of_social_security": False,
        "channel": "hr_manual_special_confirmation",
        "special_confirmation_meta": {
            "labor_relation_stage": stage,
            "reason_code": reason_code,
            "other_reason_detail": other_detail,
            "material_deadline": material_deadline.isoformat(),
            "template_id": template.pk if template else None,
            "note": str(payload.get("note") or "").strip()[:500],
            "created_by_id": getattr(actor, "pk", None),
        },
        "terms": ss_terms,
    }
    if ss_company_name:
        ss_details["signing_company"] = ss_company_name
    with transaction.atomic():
        contract = EmploymentContract.objects.create(
            status="ACTIVE",
            render_mode="word_pdf" if template else "legacy_template",
            template_version_id=template.current_version_id if template else None,
            details=ss_details,
        )
        audit_services.record_business_operation(
            actor=actor,
            action="employment_contract.social_security_confirmation_created",
            object_type="employment_contract",
            object_id=str(contract.pk),
            after={
                "person_id": person.pk,
                "company_id": resolved_company_id,
                "contract_category": "SPECIAL_CONFIRMATION",
            },
            reason="人事手动发起社保专项确认书",
        )

    return _serialize_social_security_confirmation(
        contract,
        people_map={person.pk: person},
        company_map={resolved_company_id: resolved_company_name},
    )


def list_social_security_confirmations(
    actor,
    *,
    person_id: int | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    _require_batch_view(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    if person_id is not None:
        _assert_person_visible(visible_people_qs, person_id)
    visible_ids = list(visible_people_qs.values_list("pk", flat=True))
    qs = EmploymentContract.objects.filter(
        status="ACTIVE",
        details__contract_category="SPECIAL_CONFIRMATION",
        details__person_id__in=visible_ids,
    ).order_by("-pk")
    if person_id is not None:
        qs = qs.filter(details__person_id=person_id)
    total = qs.count()
    rows = list(qs[offset : offset + limit])
    pids = {
        int(c.details["person_id"]) for c in rows if isinstance(c.details.get("person_id"), int)
    }
    cids = {
        int(c.details["company_id"]) for c in rows if isinstance(c.details.get("company_id"), int)
    }
    people_map = visible_people_qs.filter(pk__in=pids).in_bulk()
    company_map = dict(
        Organization.objects.filter(pk__in=cids).values_list("organization_id", "organization_name")
    )
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [
            _serialize_social_security_confirmation(
                c, people_map=people_map, company_map=company_map
            )
            for c in rows
        ],
    }


# ---------------------------------------------------------------------------
# 6. 跨公司换签双文书（批量）与社保专项确认书（批量）
# ---------------------------------------------------------------------------


def _derive_batch_sub_idempotency_key(batch_key: str, person_id: int) -> str:
    candidate = f"{batch_key}:p:{person_id}"
    if len(candidate) <= 128:
        return candidate
    digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:48]
    return f"ccb:{digest}"


def _active_main_contracts_for_cross_company(
    person_id: int,
    *,
    new_starts_on: date,
) -> list[dict[str, Any]]:
    """Return signed active main contracts covering the day before new_starts_on (or today)."""
    main_rows = _load_person_signed_main_contracts(person_id)
    if not main_rows:
        return []
    prev_day = new_starts_on - timedelta(days=1)
    covering_prev = [
        r for r in main_rows if _period_covers_date(r["starts_on"], r["effective_end"], prev_day)
    ]
    if covering_prev:
        return covering_prev
    today = timezone.localdate(timezone=BJ)
    return [r for r in main_rows if _period_covers_date(r["starts_on"], r["effective_end"], today)]


@sensitive_variables()
def preflight_cross_company_resign_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """跨公司换签双文书批量预检（自动反查每人有效原主合同并复用 TC-16 独立印章硬校验）。"""
    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_ids = _dedupe_person_ids(list(payload.get("person_ids") or []), max_count=100)
    for pid in person_ids:
        _assert_person_visible(visible_people_qs, pid)

    people_map = visible_people_qs.select_related(
        "company", "organization", "position", "work_location_ref"
    ).in_bulk(person_ids)

    source_company_id = payload.get("source_company_id")
    source_company_obj = (
        Organization.objects.filter(pk=source_company_id).first()
        if isinstance(source_company_id, int)
        else None
    )
    new_company_id = int(payload["new_company_id"])
    new_company = Organization.objects.filter(pk=new_company_id).first()
    new_cfg = (
        ContractSigningEntityConfig.objects.filter(company_id=new_company_id).first()
        if new_company
        else None
    )
    new_starts_on: date = payload["new_starts_on"]
    term_tpl = (
        ContractTemplate.objects.select_related("current_version")
        .filter(pk=payload["termination_template_id"])
        .first()
    )
    new_tpl = (
        ContractTemplate.objects.select_related("current_version")
        .filter(pk=payload["new_contract_template_id"])
        .first()
    )
    shared_term_overrides = dict(payload.get("shared_termination_overrides") or {})
    shared_new_overrides = dict(payload.get("shared_new_contract_overrides") or {})
    raw_per_person = payload.get("per_person_overrides") or {}

    all_company_names = dict(
        Organization.objects.values_list("organization_id", "organization_name")
    )
    entity_cfg_by_id = {c.pk: c for c in ContractSigningEntityConfig.objects.all()}

    items: list[dict[str, Any]] = []
    sendable_count = 0
    blocked_count = 0

    for pid in person_ids:
        person = people_map.get(pid)
        if person is None:
            blocked_count += 1
            items.append(
                {
                    "person_id": pid,
                    "person_name": "",
                    "employee_no": "",
                    "ok": False,
                    "original_contract_id": None,
                    "original_contract_label": "",
                    "available_main_contracts": [],
                    "termination_company_id": None,
                    "termination_company_name": "",
                    "new_company_id": new_company.pk if new_company else new_company_id,
                    "new_company_name": new_company.organization_name if new_company else "",
                    "blockers": ["目标员工不存在"],
                    "termination_document": None,
                    "new_contract_document": None,
                }
            )
            continue

        person_ov_raw = raw_per_person.get(str(pid)) or raw_per_person.get(pid) or {}
        person_ov = person_ov_raw if isinstance(person_ov_raw, dict) else {}
        explicit_orig_id = person_ov.get("original_contract_id")
        if explicit_orig_id is not None:
            explicit_orig_id = int(explicit_orig_id)

        effective_rows = _active_main_contracts_for_cross_company(pid, new_starts_on=new_starts_on)
        available_contracts = [
            _serialize_scenario_contract_item(r["contract"], company_names=all_company_names)
            for r in effective_rows
        ]
        avail_by_id = {c["id"]: c for c in available_contracts}

        chosen_orig_id: int | None = None
        chosen_orig_label = ""
        pre_blockers: list[str] = []

        if explicit_orig_id is not None:
            orig_contract = EmploymentContract.objects.filter(
                pk=explicit_orig_id, status="ACTIVE"
            ).first()
            if orig_contract is None:
                pre_blockers.append("指定的原主合同不存在")
            else:
                orig_det = orig_contract.details if isinstance(orig_contract.details, dict) else {}
                orig_pid = orig_det.get("person_id", orig_det.get("personId"))
                if orig_pid != person.pk and str(orig_pid) != str(person.pk):
                    pre_blockers.append("指定的原主合同与目标员工不匹配")
                elif is_main_contract(orig_det) is not True:
                    pre_blockers.append(
                        "仅允许对有效主合同发起跨公司换签，附属协议不可作为换签原主合同"
                    )
                else:
                    chosen_orig_id = orig_contract.pk
                    serialized_chosen = avail_by_id.get(
                        orig_contract.pk
                    ) or _serialize_scenario_contract_item(
                        orig_contract, company_names=all_company_names
                    )
                    chosen_orig_label = serialized_chosen["label"]
                    if orig_contract.pk not in avail_by_id:
                        available_contracts = [serialized_chosen, *available_contracts]
        elif len(effective_rows) == 0:
            pre_blockers.append("未找到有效原主合同")
        elif len(effective_rows) > 1:
            pre_blockers.append("存在多份有效主合同，请在行内指定原主合同")
        else:
            only_row = effective_rows[0]
            chosen_orig_id = only_row["contract_id"]
            chosen_orig_label = avail_by_id[chosen_orig_id]["label"]

        if pre_blockers or chosen_orig_id is None:
            blocked_count += 1
            items.append(
                {
                    "person_id": person.pk,
                    "person_name": person.name,
                    "employee_no": person.employee_no or "",
                    "ok": False,
                    "original_contract_id": chosen_orig_id,
                    "original_contract_label": chosen_orig_label,
                    "available_main_contracts": available_contracts,
                    "termination_company_id": None,
                    "termination_company_name": "",
                    "new_company_id": new_company.pk if new_company else new_company_id,
                    "new_company_name": new_company.organization_name if new_company else "",
                    "blockers": pre_blockers,
                    "termination_document": None,
                    "new_contract_document": None,
                }
            )
            continue

        comp_res = resolve_contract_company_for_event(
            person.pk,
            event_type=EVENT_CROSS_COMPANY_RESIGN,
            as_of_date=new_starts_on,
            explicit_company_id=new_company_id,
            source_contract_id=chosen_orig_id,
            require_signing_entity=True,
        )
        top_blockers: list[str] = []
        if not comp_res["ok"]:
            top_blockers.append(comp_res["error_message"])

        term_company_id = comp_res.get("termination_company_id")
        term_company_name = comp_res.get("termination_company_name") or ""
        if isinstance(source_company_id, int):
            if source_company_obj is None:
                top_blockers.append("指定的原签约公司不存在")
            elif term_company_id != source_company_id:
                actual_label = term_company_name or (
                    all_company_names.get(term_company_id, "未知主体")
                    if term_company_id is not None
                    else "未知主体"
                )
                top_blockers.append(
                    f"原主合同甲方「{actual_label}」与所选原签约公司"
                    f"「{source_company_obj.organization_name}」不一致，已拦截"
                )

        if EmploymentContract.objects.filter(
            status="ACTIVE",
            details__terminates_contract_id=chosen_orig_id,
            details__state__in=list(IN_FLIGHT_CONTRACT_STATES),
        ).exists():
            top_blockers.append("该原主合同已存在在途的跨公司解除协议，禁止重复发起")

        term_company = (
            Organization.objects.filter(pk=term_company_id).first()
            if isinstance(term_company_id, int)
            else None
        )
        term_cfg_id = comp_res.get("termination_entity_config_id")
        term_cfg = entity_cfg_by_id.get(term_cfg_id) if isinstance(term_cfg_id, int) else None

        contact = _resolve_person_contact_identity(person=person, onboarding=None)
        term_overrides = {
            **shared_term_overrides,
            **dict(person_ov.get("termination_field_overrides") or {}),
        }
        new_overrides = {
            **shared_new_overrides,
            **dict(person_ov.get("new_contract_field_overrides") or {}),
        }
        term_doc = _build_cross_company_doc_plan(
            doc_role="TERMINATION",
            contract_category="TERMINATION",
            person=person,
            company=term_company,
            entity_cfg=term_cfg,
            template=term_tpl,
            new_starts_on=new_starts_on,
            contact=contact,
            overrides=term_overrides,
        )
        new_doc = _build_cross_company_doc_plan(
            doc_role="NEW_CONTRACT",
            contract_category="MAIN",
            person=person,
            company=new_company,
            entity_cfg=new_cfg,
            template=new_tpl,
            new_starts_on=new_starts_on,
            contact=contact,
            overrides=new_overrides,
        )

        row_blockers = list(
            dict.fromkeys(top_blockers + term_doc["blockers"] + new_doc["blockers"])
        )
        row_ok = len(row_blockers) == 0
        if row_ok:
            sendable_count += 1
        else:
            blocked_count += 1

        items.append(
            {
                "person_id": person.pk,
                "person_name": person.name,
                "employee_no": person.employee_no or "",
                "ok": row_ok,
                "original_contract_id": chosen_orig_id,
                "original_contract_label": chosen_orig_label,
                "available_main_contracts": available_contracts,
                "termination_company_id": term_doc["company_id"],
                "termination_company_name": term_doc["company_name"],
                "new_company_id": new_doc["company_id"],
                "new_company_name": new_doc["company_name"],
                "blockers": row_blockers,
                "termination_document": term_doc,
                "new_contract_document": new_doc,
            }
        )

    return {
        "total_count": len(items),
        "sendable_count": sendable_count,
        "blocked_count": blocked_count,
        "items": items,
    }


@sensitive_variables()
def dispatch_cross_company_resign_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """跨公司换签双文书批量发起（派生确定性子幂等键逐人复用单人分体换签，天然幂等重放）。"""
    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    if not idempotency_key:
        raise HttpError(422, "缺少幂等键 idempotency_key")

    person_ids = _dedupe_person_ids(list(payload.get("person_ids") or []), max_count=100)
    for pid in person_ids:
        _assert_person_visible(visible_people_qs, pid)

    skip_blocked = bool(payload.get("skip_blocked", False))
    people_map = visible_people_qs.in_bulk(person_ids)

    # 先识别已落库可重放的子幂等键，避免整批重试时被首次发起产生的在途解除协议误拦
    sub_keys = {pid: _derive_batch_sub_idempotency_key(idempotency_key, pid) for pid in person_ids}
    existing_batches = {
        b.idempotency_key: b
        for b in ContractDispatchBatch.objects.filter(idempotency_key__in=list(sub_keys.values()))
    }
    replay_pids = [pid for pid in person_ids if sub_keys[pid] in existing_batches]
    fresh_pids = [pid for pid in person_ids if sub_keys[pid] not in existing_batches]

    preflight_by_pid: dict[int, dict[str, Any]] = {}
    if fresh_pids:
        pf = preflight_cross_company_resign_batch(
            actor,
            {**payload, "person_ids": fresh_pids},
        )
        for row in pf["items"]:
            preflight_by_pid[int(row["person_id"])] = row
        blocked_fresh = [row for row in pf["items"] if not row["ok"]]
        if not skip_blocked and blocked_fresh:
            first_err = "；".join(blocked_fresh[0]["blockers"])
            first_name = blocked_fresh[0]["person_name"]
            raise HttpError(
                422,
                f"批量预检存在 {len(blocked_fresh)} 人暂不可发起"
                f"（如 {first_name}：{first_err}），请修正后重试或勾选跳过异常人员",
            )
        if pf["sendable_count"] == 0 and not replay_pids:
            raise HttpError(422, "无可发起的跨公司换签人员，请核对预检阻断原因")
    elif not replay_pids:
        raise HttpError(422, "请至少选择 1 名员工")

    shared_term_overrides = dict(payload.get("shared_termination_overrides") or {})
    shared_new_overrides = dict(payload.get("shared_new_contract_overrides") or {})
    raw_per_person = payload.get("per_person_overrides") or {}

    results: list[dict[str, Any]] = []
    skipped_items: list[dict[str, Any]] = []
    failed_count = 0

    for pid in person_ids:
        person = people_map.get(pid)
        p_name = person.name if person else ""
        p_emp_no = (person.employee_no or "") if person else ""
        sub_key = sub_keys[pid]

        if sub_key in existing_batches:
            res = dispatch_cross_company_resign(
                actor,
                {
                    "idempotency_key": sub_key,
                    "person_id": pid,
                    "original_contract_id": 1,
                    "new_company_id": int(payload["new_company_id"]),
                    "new_starts_on": payload["new_starts_on"],
                    "termination_template_id": int(payload["termination_template_id"]),
                    "new_contract_template_id": int(payload["new_contract_template_id"]),
                },
            )
            results.append(
                {
                    "person_id": pid,
                    "person_name": p_name,
                    "employee_no": p_emp_no,
                    "cross_company_resign_group_id": res["cross_company_resign_group_id"],
                    "batch_id": res["batch_id"],
                    "termination_contract_id": res["termination_contract_id"],
                    "new_contract_id": res["new_contract_id"],
                    "replayed": bool(res.get("replayed", True)),
                }
            )
            continue

        row = preflight_by_pid[pid]
        if not row["ok"]:
            skipped_items.append(
                {
                    "person_id": pid,
                    "person_name": row["person_name"] or p_name,
                    "employee_no": row["employee_no"] or p_emp_no,
                    "reason": "；".join(row["blockers"]) or "预检未通过",
                }
            )
            continue

        person_ov_raw = raw_per_person.get(str(pid)) or raw_per_person.get(pid) or {}
        person_ov = person_ov_raw if isinstance(person_ov_raw, dict) else {}
        term_ov = {
            **shared_term_overrides,
            **dict(person_ov.get("termination_field_overrides") or {}),
        }
        new_ov = {
            **shared_new_overrides,
            **dict(person_ov.get("new_contract_field_overrides") or {}),
        }
        try:
            res = dispatch_cross_company_resign(
                actor,
                {
                    "idempotency_key": sub_key,
                    "person_id": pid,
                    "original_contract_id": int(row["original_contract_id"]),
                    "new_company_id": int(payload["new_company_id"]),
                    "new_starts_on": payload["new_starts_on"],
                    "termination_template_id": int(payload["termination_template_id"]),
                    "new_contract_template_id": int(payload["new_contract_template_id"]),
                    "termination_field_overrides": term_ov,
                    "new_contract_field_overrides": new_ov,
                },
            )
        except HttpError as exc:
            failed_count += 1
            skipped_items.append(
                {
                    "person_id": pid,
                    "person_name": row["person_name"] or p_name,
                    "employee_no": row["employee_no"] or p_emp_no,
                    "reason": str(exc.message),
                }
            )
            continue

        results.append(
            {
                "person_id": pid,
                "person_name": row["person_name"] or p_name,
                "employee_no": row["employee_no"] or p_emp_no,
                "cross_company_resign_group_id": res["cross_company_resign_group_id"],
                "batch_id": res["batch_id"],
                "termination_contract_id": res["termination_contract_id"],
                "new_contract_id": res["new_contract_id"],
                "replayed": bool(res.get("replayed", False)),
            }
        )

    return {
        "total_count": len(person_ids),
        "dispatched_count": len(results),
        "skipped_count": len(skipped_items) - failed_count,
        "failed_count": failed_count,
        "results": results,
        "skipped_items": skipped_items,
    }


@sensitive_variables()
def batch_create_social_security_confirmations(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """批量登记留档社保专项确认书（逐人独立校验与落库，互不阻断）。"""
    _require_dispatch(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_ids = _dedupe_person_ids(list(payload.get("person_ids") or []), max_count=100)
    for pid in person_ids:
        _assert_person_visible(visible_people_qs, pid)

    reason_code = str(payload["reason_code"]).strip().upper()
    other_detail = str(payload.get("other_reason_detail") or "").strip()
    if reason_code == "OTHER" and not other_detail:
        raise HttpError(422, "选择「其他原因」时必须填写具体原因说明")

    people_map = visible_people_qs.in_bulk(person_ids)
    succeeded_items: list[dict[str, Any]] = []
    failed_items: list[dict[str, Any]] = []

    for pid in person_ids:
        person = people_map.get(pid)
        try:
            created = create_social_security_confirmation(
                actor,
                {
                    "person_id": pid,
                    "company_id": payload.get("company_id"),
                    "labor_relation_stage": payload["labor_relation_stage"],
                    "reason_code": reason_code,
                    "other_reason_detail": other_detail,
                    "material_deadline": payload["material_deadline"],
                    "template_id": payload.get("template_id"),
                    "note": payload.get("note") or "",
                },
            )
            succeeded_items.append(created)
        except HttpError as exc:
            failed_items.append(
                {
                    "person_id": pid,
                    "person_name": person.name if person else "",
                    "employee_no": (person.employee_no or "") if person else "",
                    "error_message": str(exc.message),
                }
            )

    return {
        "total_count": len(person_ids),
        "succeeded_count": len(succeeded_items),
        "failed_count": len(failed_items),
        "succeeded_items": succeeded_items,
        "failed_items": failed_items,
    }
