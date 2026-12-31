"""MMOS 2.18.0 闭环 B：批量发合同预检、样例预览、两段式静默签、归档、外部认领与催签链接。"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Exists, F, OuterRef, Q
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.iam.models import User
from modules.integration import services as integration_services
from modules.organization.models import Organization, Position

from ..material_intake_form import effective_material_fields
from ..models import (
    Candidate,
    ContractDispatchBatch,
    ContractDispatchBatchItem,
    ContractDispatchRule,
    ContractRenewal,
    ContractSigningEntityConfig,
    ContractTemplate,
    ContractTemplateVersion,
    EmploymentContract,
    InternRetentionContractDraft,
    OfferCompensationSnapshot,
    OnboardingMaterialIntake,
    OnboardingMaterialReceipt,
    PartTimeContractExceptionRequest,
    PendingOnboarding,
    Person,
    Resignation,
)
from .contract_company_resolution import (
    EVENT_SAME_COMPANY_RENEWAL,
    resolve_contract_company_for_event,
    validate_template_fixed_company_consistency,
)
from .contract_dispatch_rules import (
    _canonical_employment_type,
    _department_ancestor_ids,
    _evaluate_rule,
)
from .contract_docx_render import (
    CONTRACT_VARIABLE_REGISTRY,
    ContractRenderError,
    amount_to_rmb_upper,
    compute_contract_term_dates,
    convert_docx_to_pdf,
    format_cn_date,
    format_decimal_compact,
    normalize_sign_anchors,
    render_docx_bytes,
)
from .contract_exit import apply_late_signature_exit, is_main_contract
from .onboarding_access import permits_contract_action, permits_contract_template_action
from .person_contact_identity import resolve_person_contact_identity
from .personnel_summary import confirmed_candidate_dates
from .renewal_policy import record_person_id, record_version, renewal_round

logger = logging.getLogger("modules.hr.contract_batch_dispatch")

MAX_BATCH_SIZE = 100
WORD_PDF_SOURCE = "fadada_word_pdf"
FOLLOWUP_INTERVAL = timedelta(minutes=5)
FOLLOWUP_BATCH_SIZE = 100

IN_FLIGHT_CONTRACT_STATES = frozenset(
    {"launch_pending", "launching", "launched", "signing", "needs_review"}
)
SIGNED_CONTRACT_STATES = frozenset({"signed", "archived"})
ACTIVE_DISPATCH_ITEM_STATUSES = frozenset(
    {
        ContractDispatchBatchItem.ItemStatus.QUEUED,
        ContractDispatchBatchItem.ItemStatus.RENDERING,
        ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA,
        ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW,
    }
)

# 2.18.0 §8.3 受控字段（服务端和前端均禁止人工覆盖）
CONTROLLED_READONLY_FIELDS = frozenset({"员工姓名", "公司名称", "法定代表人", "公司注册地址"})
# 2.18.0 §8.3 个人唯一字段（禁止多人同值填充）
PERSONAL_UNIQUE_FIELDS = frozenset({"手机号", "身份证号", "员工编号"})

_ENTRY_DEFAULT_SCENE = {
    ContractDispatchBatch.EntrySource.ONBOARDING_LIST: ContractDispatchRule.Scene.ONBOARDING,
    ContractDispatchBatch.EntrySource.RENEWAL_LIST: ContractDispatchRule.Scene.RENEWAL,
    ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT: ContractDispatchRule.Scene.ONBOARDING,
}

_CN_DATE_RE = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$")
_ISO_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")


def _require_dispatch(actor) -> None:
    if not permits_contract_template_action(actor, "hr.dispatch_contracts"):
        raise PermissionDenied


def _require_batch_view(actor) -> None:
    if permits_contract_template_action(actor, "hr.dispatch_contracts"):
        return
    if permits_contract_action(actor, "hr.view_employmentcontract"):
        return
    raise PermissionDenied


def _require_template_options_access(actor) -> None:
    if permits_contract_template_action(actor, "hr.dispatch_contracts"):
        return
    if permits_contract_template_action(actor, "hr.view_contract_templates"):
        return
    raise PermissionDenied


def _visible_people_scope_and_qs(actor, *, allow_contract_view_fallback: bool = False):
    """Return (visible ACTIVE Person queryset, OrganizationObjectScope | None).

    - Granular mode: strictly enforces hr.view_people object scope.
    - Legacy mode: requires hr.view_people / hr.manage_people (never hr.dispatch_contracts alone);
      read-only batch views may additionally accept hr.view_employmentcontract.
    """

    qs = Person.objects.select_related(
        "company", "organization", "position", "work_location_ref"
    ).filter(status="ACTIVE")
    if iam.business_permissions_enabled():
        scope = iam.business_object_scope(actor, "hr.view_people")
        return qs.filter(scope.people_filter()), scope
    allowed = actor.has_perm("hr.manage_people") or actor.has_perm("hr.view_people")
    if allow_contract_view_fallback:
        allowed = allowed or actor.has_perm("hr.view_employmentcontract")
    if not allowed:
        raise PermissionDenied
    return qs, None


def _is_global_people_scope(scope) -> bool:
    if scope is None:
        return True
    return bool(scope.allow_all and not scope.deny_departments and not scope.deny_people)


def _visible_people_queryset(actor):
    """Return Person queryset strictly scoped by actor's hr.view_people visibility permissions."""

    qs, _ = _visible_people_scope_and_qs(actor)
    return qs


def _assert_person_visible(visible_people_qs, person_id: int | None) -> None:
    if person_id is None:
        return
    if visible_people_qs.filter(pk=person_id).exists():
        return
    if Person.objects.filter(pk=person_id).exists():
        raise PermissionDenied


def _require_word_pdf_creation_enabled() -> None:
    """Block NEW word_pdf batch preflight/preview/dispatch in legacy_template mode (v1.1 §9.4)."""

    if getattr(settings, "CONTRACT_SIGNING_MODE", "hybrid") == "legacy_template":
        raise HttpError(
            409,
            "当前系统签约模式为 legacy_template（仅旧模板），已禁止新建 Word 模板批量发合同任务",
        )


def list_dispatchable_contract_template_options(actor) -> dict[str, Any]:
    """Read-only list of PUBLISHED + allow_manual_select templates for batch dispatch selectors."""

    _require_template_options_access(actor)
    qs = (
        ContractTemplate.objects.select_related("current_version")
        .filter(
            status=ContractTemplate.Status.PUBLISHED,
            allow_manual_select=True,
            current_version__isnull=False,
        )
        .order_by("name", "id")
    )
    items = [
        {
            "id": tpl.pk,
            "code": tpl.code,
            "name": tpl.name,
            "contract_type": tpl.contract_type,
            "current_version_id": tpl.current_version_id,
            "current_version_no": tpl.current_version.version_no,
            "enable_cross_page_seal": tpl.enable_cross_page_seal,
            "allow_manual_select": tpl.allow_manual_select,
        }
        for tpl in qs
    ]
    return {"total": len(items), "items": items}


def _parse_date_flexible(raw: Any) -> date | None:
    if raw is None:
        return None
    if isinstance(raw, date):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    m = _CN_DATE_RE.fullmatch(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = _ISO_DATE_RE.fullmatch(text)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _parse_decimal_or_none(raw: Any) -> Decimal | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text in {"/", "-", "无", "免试用"}:
        return None
    try:
        dec = Decimal(text)
    except InvalidOperation:
        return None
    return dec if dec.is_finite() else None


def _resolve_training_start_date(
    *,
    onboarding: PendingOnboarding | None,
    person: Person | None,
) -> date | None:
    """Read confirmed training start date only; never fall back to hire/activation/today."""

    candidate: Candidate | None = None
    if onboarding is not None:
        details = onboarding.details if isinstance(onboarding.details, dict) else {}
        explicit = _parse_date_flexible(details.get("training_start_date"))
        if explicit is not None:
            return explicit
        cand_id = details.get("local_training_candidate_id") or getattr(
            onboarding, "candidate_id", None
        )
        if isinstance(cand_id, int):
            candidate = Candidate.objects.filter(pk=cand_id).first()
        if candidate is None and details.get("formal_candidate_source"):
            candidate = Candidate.objects.filter(
                source_key=details["formal_candidate_source"]
            ).first()
        if candidate is not None:
            dt = confirmed_candidate_dates(candidate)
            if dt is not None:
                return dt
    if person is not None and onboarding is None:
        case = (
            PendingOnboarding.objects.filter(person_id=person.pk, status="ACTIVE")
            .order_by("-pk")
            .first()
        )
        if case is not None:
            return _resolve_training_start_date(onboarding=case, person=None)
    return None


@sensitive_variables()
def _resolve_person_contact_identity(
    *,
    person: Person | None,
    onboarding: PendingOnboarding | None,
) -> dict[str, str]:
    """Read authoritative mobile, id_number, and address via unified HR service."""
    return resolve_person_contact_identity(person=person, onboarding=onboarding)


def _coerce_positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed > 0 else None
    return None


def _resolve_pending_onboarding_fallback(onboarding: PendingOnboarding) -> dict[str, Any]:
    """Read-only fallback resolution for unarchived PendingOnboarding (person is None).

    Reads hr_preparation (department/position/employment_type and department.company_id),
    employee_no, and person_name (details.name -> Candidate -> submitted intake) without
    weakening account activation gating or permission checks.
    """
    details = onboarding.details if isinstance(onboarding.details, dict) else {}
    raw_prep = details.get("hr_preparation")
    hr_prep = raw_prep if isinstance(raw_prep, dict) else {}

    raw_dept_id = _coerce_positive_int(
        details.get("department_id")
        or details.get("organization_id")
        or hr_prep.get("department_id")
    )
    department: Organization | None = None
    if raw_dept_id is not None:
        department = Organization.objects.filter(
            pk=raw_dept_id,
            status="ACTIVE",
            deleted_at__isnull=True,
        ).first()
    department_id = department.pk if department is not None else None
    department_name = department.organization_name if department is not None else ""

    company_id = _coerce_positive_int(details.get("company_id"))
    if company_id is None and department is not None and department.company_id:
        company_id = department.company_id

    raw_pos_id = _coerce_positive_int(details.get("position_id") or hr_prep.get("position_id"))
    position: Position | None = None
    if raw_pos_id is not None:
        position = Position.objects.filter(
            pk=raw_pos_id,
            status="ACTIVE",
            deleted_at__isnull=True,
        ).first()
    position_id = position.pk if position is not None else None
    position_name = position.position_name if position is not None else ""

    employment_type = _canonical_employment_type(details.get("employment_type"))
    if not employment_type:
        employment_type = _canonical_employment_type(hr_prep.get("employment_type"))

    employee_no = str(details.get("employee_no") or "").strip()

    person_name = str(details.get("name") or "").strip()
    candidate: Candidate | None = None
    if not person_name:
        cand_id = _coerce_positive_int(
            details.get("local_training_candidate_id") or getattr(onboarding, "candidate_id", None)
        )
        if cand_id is not None:
            candidate = Candidate.objects.select_related("formal_source").filter(pk=cand_id).first()
        if candidate is None and details.get("formal_candidate_source"):
            candidate = (
                Candidate.objects.select_related("formal_source")
                .filter(source_key=str(details["formal_candidate_source"]).strip())
                .first()
            )
        if candidate is not None:
            cand_det = candidate.details if isinstance(candidate.details, dict) else {}
            person_name = str(cand_det.get("name") or "").strip()
            if not person_name and getattr(candidate, "formal_source", None) is not None:
                snap = candidate.formal_source.snapshot
                if isinstance(snap, dict):
                    person_name = str(snap.get("name") or "").strip()

    if not person_name:
        intake: OnboardingMaterialIntake | None = None
        receipt = (
            OnboardingMaterialReceipt.objects.filter(onboarding_id=onboarding.pk)
            .order_by("-pk")
            .first()
        )
        if receipt is not None:
            intake = (
                OnboardingMaterialIntake.objects.filter(
                    receipt_id=receipt.pk, submitted_at__isnull=False
                )
                .order_by("-pk")
                .first()
            )
        if intake is None and candidate is not None:
            intake = (
                OnboardingMaterialIntake.objects.filter(
                    candidate_id=candidate.pk, submitted_at__isnull=False
                )
                .order_by("-pk")
                .first()
            )
        if intake is not None:
            eff = effective_material_fields(intake)
            raw_mat = intake.materials if isinstance(intake.materials, dict) else {}
            person_name = str(eff.get("name") or raw_mat.get("name") or "").strip()

    return {
        "company_id": company_id,
        "department_id": department_id,
        "department_name": department_name,
        "position_id": position_id,
        "position_name": position_name,
        "employment_type": employment_type,
        "employee_no": employee_no,
        "person_name": person_name,
    }


def _resolve_offer_snapshot(
    *,
    onboarding: PendingOnboarding | None,
    person: Person | None,
) -> OfferCompensationSnapshot | None:
    case = onboarding
    if case is None and person is not None:
        case = (
            PendingOnboarding.objects.filter(person_id=person.pk, status="ACTIVE")
            .order_by("-pk")
            .first()
        )
    if case is None:
        return None
    details = case.details if isinstance(case.details, dict) else {}
    rn = str(details.get("recruitment_number") or "").strip()
    if not rn:
        return None
    return OfferCompensationSnapshot.objects.filter(
        recruitment_number=rn, approval_status="通过"
    ).first()


def _format_pam_component(value: Decimal | None, empty_display: str) -> str:
    if value is None or value == Decimal("0"):
        return empty_display if empty_display in {"0", "/"} else "0"
    return format_decimal_compact(value)


def _employment_checkboxes(employment_type: str) -> dict[str, str]:
    et = _canonical_employment_type(employment_type)
    return {
        "全职勾选": "☑" if et == "FULL_TIME" else "☐",
        "实习勾选": "☑" if et in {"STUDENT_INTERN", "FORMER_INTERN"} else "☐",
        "兼职勾选": "☑" if et == "PART_TIME_LABOR" else "☐",
        "劳务勾选": "☑" if et in {"CONTRACTOR", "REEMPLOYED"} else "☐",
    }


def _has_in_flight_or_signed_duplicate(
    *,
    entry_source: str,
    person_id: int | None,
    onboarding_id: int | None,
    renewal_id: int | None,
    contract_type: str,
    part_time_exception_request_id: int | None = None,
    external_signer_identifier: str = "",
    exclude_contract_id: int | None = None,
    exclude_item_id: int | None = None,
) -> str | None:
    """Enforce §9.2 / §9.4 in-flight deduplication redlines across all entries."""

    def _contract_qs(**filters):
        qs = EmploymentContract.objects.filter(status="ACTIVE", **filters)
        if exclude_contract_id is not None:
            qs = qs.exclude(pk=exclude_contract_id)
        return qs.only("id", "details")

    def _item_qs(**filters):
        qs = ContractDispatchBatchItem.objects.filter(**filters)
        if exclude_item_id is not None:
            qs = qs.exclude(pk=exclude_item_id)
        return qs

    if (
        part_time_exception_request_id
        and _item_qs(
            part_time_exception_request_id=part_time_exception_request_id,
            item_status__in=ACTIVE_DISPATCH_ITEM_STATUSES
            | {ContractDispatchBatchItem.ItemStatus.SIGNED},
        ).exists()
    ):
        return "该纯兼职例外提报单已存在在途或已签署发单记录，禁止重复发起"
    if external_signer_identifier:
        for c in _contract_qs(details__external_signer_identifier=external_signer_identifier):
            state = str((c.details or {}).get("state") or "")
            if state in IN_FLIGHT_CONTRACT_STATES:
                return "该外部兼职人员已有在途签署任务，禁止并行重复发起"

    if entry_source == ContractDispatchBatch.EntrySource.ONBOARDING_LIST and onboarding_id:
        for c in _contract_qs(details__onboarding_id=onboarding_id):
            state = str((c.details or {}).get("state") or "")
            if state in IN_FLIGHT_CONTRACT_STATES or state in SIGNED_CONTRACT_STATES:
                return "该入职单已存在在途或已签署主合同，禁止重复发起"
        if _item_qs(
            onboarding_id=onboarding_id,
            item_status__in=ACTIVE_DISPATCH_ITEM_STATUSES
            | {ContractDispatchBatchItem.ItemStatus.SIGNED},
        ).exists():
            return "该入职单已存在在途或已签署批次发单记录，禁止重复发起"

    if entry_source == ContractDispatchBatch.EntrySource.RENEWAL_LIST and renewal_id:
        for c in _contract_qs(details__renewal_id=renewal_id):
            state = str((c.details or {}).get("state") or "")
            if state in IN_FLIGHT_CONTRACT_STATES or state in SIGNED_CONTRACT_STATES:
                return "该续签单已存在在途或已签署续签合同，禁止重复发起"
        if _item_qs(
            renewal_id=renewal_id,
            item_status__in=ACTIVE_DISPATCH_ITEM_STATUSES
            | {ContractDispatchBatchItem.ItemStatus.SIGNED},
        ).exists():
            return "该续签单已存在在途或已签署批次发单记录，禁止重复发起"

    if (
        entry_source == ContractDispatchBatch.EntrySource.CONTRACT_MANAGEMENT
        and person_id
        and contract_type
    ):
        for c in _contract_qs(
            details__person_id=person_id,
            details__contract_type=contract_type,
        ):
            state = str((c.details or {}).get("state") or "")
            if state in IN_FLIGHT_CONTRACT_STATES:
                return f"该员工已有在途的「{contract_type}」签署任务，禁止同类型并行重发"
        if _item_qs(
            person_id=person_id,
            template_version__template__contract_type=contract_type,
            item_status__in=ACTIVE_DISPATCH_ITEM_STATUSES,
        ).exists():
            return f"该员工已有排队或发送中的「{contract_type}」发单任务，禁止同类型并行重发"

    return None


def _compute_preflight_fingerprint(
    *,
    entry_source: str,
    selection_mode: str,
    default_template_id: int | None,
    items: list[dict[str, Any]],
) -> str:
    canonical = {
        "entry_source": entry_source,
        "selection_mode": selection_mode,
        "default_template_id": default_template_id,
        "items": [
            {
                "item_key": row["item_key"],
                "person_id": row["person_id"],
                "onboarding_id": row["onboarding_id"],
                "renewal_id": row["renewal_id"],
                "intern_retention_draft_id": row.get("intern_retention_draft_id"),
                "part_time_exception_request_id": row.get("part_time_exception_request_id"),
                "replaces_contract_id": row.get("replaces_contract_id"),
                "scene": row["scene"],
                "company_id": row["company_id"],
                "signing_entity_config_id": row["signing_entity_config_id"],
                "template_version_id": row["template_version_id"],
                "skip": row["skip"],
                "blocked": row["blocked"],
                "template_switch_reason": row["template_switch_reason"],
                "resolved_fields": row["resolved_fields"],
            }
            for row in items
        ],
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@sensitive_variables()
def preflight_contract_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """Run full preflight validation, rule matching, field resolution, and fingerprint hashing."""

    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)
    is_global_scope = _is_global_people_scope(people_scope)
    return _preflight_contract_batch_core(
        visible_people_qs=visible_people_qs,
        people_scope=people_scope,
        is_global_scope=is_global_scope,
        payload=payload,
    )


@sensitive_variables()
def _preflight_contract_batch_core(
    *,
    visible_people_qs,
    people_scope,
    is_global_scope: bool,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Internal preflight engine shared by human RBAC endpoints and system auto-dispatcher."""

    entry_source = str(payload.get("entry_source") or "").strip().upper()
    if entry_source not in ContractDispatchBatch.EntrySource.values:
        raise HttpError(422, "不支持的批量发合同来源入口")

    selection_mode = (
        str(payload.get("selection_mode") or ContractDispatchBatch.SelectionMode.RULE_MATCHED)
        .strip()
        .upper()
    )
    if selection_mode not in ContractDispatchBatch.SelectionMode.values:
        raise HttpError(422, "不支持的模板选择模式")

    raw_items = payload.get("items") or []
    if not isinstance(raw_items, list) or len(raw_items) == 0:
        raise HttpError(422, "请至少选择 1 名发送人员")
    if len(raw_items) > MAX_BATCH_SIZE:
        raise HttpError(422, f"单批最多 {MAX_BATCH_SIZE} 人，当前 {len(raw_items)} 人，请分批发送")

    default_template_id = payload.get("default_template_id")
    default_template: ContractTemplate | None = None
    if default_template_id is not None:
        default_template = (
            ContractTemplate.objects.select_related("current_version")
            .filter(pk=default_template_id)
            .first()
        )
        if default_template is None:
            raise HttpError(404, "所选默认合同模板不存在")
    if selection_mode == ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE and (
        default_template is None
        or default_template.status != ContractTemplate.Status.PUBLISHED
        or not default_template.current_version_id
    ):
        raise HttpError(422, "统一模板模式必须选择一个已发布且含有效版本的合同模板")

    # Preload active rules & signing entity configs to avoid N+1 queries
    all_rules = list(
        ContractDispatchRule.objects.select_related("template", "template__current_version")
        .filter(
            is_enabled=True,
            template__status=ContractTemplate.Status.PUBLISHED,
            template__current_version__isnull=False,
        )
        .order_by("priority", "id")
    )
    entity_configs_by_company = {
        cfg.company_id: cfg
        for cfg in ContractSigningEntityConfig.objects.select_related("company").all()
    }
    templates_cache: dict[int, ContractTemplate] = {}
    if default_template is not None:
        templates_cache[default_template.pk] = default_template

    def _get_template(tid: int) -> ContractTemplate | None:
        if tid not in templates_cache:
            tpl = ContractTemplate.objects.select_related("current_version").filter(pk=tid).first()
            if tpl is not None:
                templates_cache[tid] = tpl
        return templates_cache.get(tid)

    preflight_rows: list[dict[str, Any]] = []
    all_vars_order: list[str] = []
    all_vars_seen: set[str] = set()

    for idx, raw_item in enumerate(raw_items):
        item_key = str(raw_item.get("item_key") or f"row-{idx}").strip()
        person_id = raw_item.get("person_id")
        onboarding_id = raw_item.get("onboarding_id")
        renewal_id = raw_item.get("renewal_id")
        intern_retention_draft_id = raw_item.get("intern_retention_draft_id")
        part_time_exception_request_id = raw_item.get("part_time_exception_request_id")
        replaces_contract_id = raw_item.get("replaces_contract_id")
        if entry_source == ContractDispatchBatch.EntrySource.RENEWAL_LIST:
            # 续签入口强制锁定 RENEWAL 场景，禁止篡改 scene 读取入职 Offer 薪酬
            scene = ContractDispatchRule.Scene.RENEWAL
        elif intern_retention_draft_id is not None:
            scene = ContractDispatchRule.Scene.CONVERSION
        else:
            scene = str(raw_item.get("scene") or _ENTRY_DEFAULT_SCENE[entry_source]).strip().upper()
            if scene not in ContractDispatchRule.Scene.values:
                scene = _ENTRY_DEFAULT_SCENE[entry_source]
        skip = bool(raw_item.get("skip", False))
        skip_reason = str(raw_item.get("skip_reason") or "").strip()[:255]
        template_switch_reason = str(raw_item.get("template_switch_reason") or "").strip()[:255]
        raw_overrides = (
            dict(raw_item.get("field_overrides"))
            if isinstance(raw_item.get("field_overrides"), dict)
            else {}
        )
        field_overrides = {
            str(k).strip(): str(v)
            for k, v in raw_overrides.items()
            if isinstance(k, str) and k.strip() and v is not None
        }

        blockers: list[str] = []
        missing_fields: list[str] = []

        onboarding: PendingOnboarding | None = None
        if onboarding_id is not None:
            onboarding = (
                PendingOnboarding.objects.select_related(
                    "person",
                    "person__company",
                    "person__organization",
                    "person__position",
                    "person__work_location_ref",
                    "work_location",
                )
                .filter(pk=onboarding_id)
                .first()
            )
            if onboarding is None:
                blockers.append("入职记录不存在")
            elif onboarding.person_id is not None:
                _assert_person_visible(visible_people_qs, onboarding.person_id)
            elif not is_global_scope:
                ob_det_scope = onboarding.details if isinstance(onboarding.details, dict) else {}
                ob_prep_scope = ob_det_scope.get("hr_preparation")
                ob_prep_scope = ob_prep_scope if isinstance(ob_prep_scope, dict) else {}
                ob_dept = _coerce_positive_int(
                    ob_det_scope.get("department_id")
                    or ob_det_scope.get("organization_id")
                    or ob_prep_scope.get("department_id")
                )
                if not (
                    ob_dept is not None
                    and people_scope is not None
                    and people_scope.department_allowed(ob_dept)
                ):
                    raise PermissionDenied

        renewal: ContractRenewal | None = None
        if renewal_id is not None:
            renewal = ContractRenewal.objects.filter(pk=renewal_id).first()
            if renewal is None:
                blockers.append("续签记录不存在")
            else:
                r_pid_check = (renewal.details or {}).get("person_id")
                if isinstance(r_pid_check, int):
                    _assert_person_visible(visible_people_qs, r_pid_check)

        if person_id is not None:
            _assert_person_visible(visible_people_qs, person_id)
            if (
                onboarding is not None
                and onboarding.person_id is not None
                and onboarding.person_id != person_id
            ):
                raise HttpError(422, "入职记录与目标员工不匹配")
            if renewal is not None:
                r_pid_match = (renewal.details or {}).get("person_id")
                if isinstance(r_pid_match, int) and r_pid_match != person_id:
                    raise HttpError(422, "续签记录与目标员工不匹配")

        retention_draft: InternRetentionContractDraft | None = None
        if intern_retention_draft_id is not None:
            retention_draft = (
                InternRetentionContractDraft.objects.select_related(
                    "person",
                    "person__company",
                    "person__organization",
                    "person__position",
                    "person__work_location_ref",
                    "target_company",
                    "source_intern_contract",
                )
                .filter(pk=intern_retention_draft_id)
                .first()
            )
            if retention_draft is None:
                blockers.append("实习留任草稿不存在")
            else:
                _assert_person_visible(visible_people_qs, retention_draft.person_id)
                if person_id is None:
                    person_id = retention_draft.person_id
                elif person_id != retention_draft.person_id:
                    raise HttpError(422, "实习留任草稿与目标员工不匹配")
                if retention_draft.status == InternRetentionContractDraft.Status.CANCELLED:
                    blockers.append("该实习留任草稿已取消，不可发单")
                elif retention_draft.status == InternRetentionContractDraft.Status.DISPATCHED:
                    blockers.append("该实习留任草稿已转批量发单，禁止重复发起")
                elif retention_draft.status != InternRetentionContractDraft.Status.READY:
                    blockers.append(
                        "实习留任草稿尚未完成人事核定（薪资/试用期/开始日），禁止自动发单"
                    )
                if replaces_contract_id is None and retention_draft.source_intern_contract_id:
                    replaces_contract_id = retention_draft.source_intern_contract_id

        pt_exception: PartTimeContractExceptionRequest | None = None
        if part_time_exception_request_id is not None:
            if not is_global_scope:
                raise PermissionDenied("外部纯兼职例外签约需全局人员范围方可预检或发起")
            pt_exception = (
                PartTimeContractExceptionRequest.objects.select_related(
                    "project", "external_subject", "company"
                )
                .filter(pk=part_time_exception_request_id)
                .first()
            )
            if pt_exception is None:
                blockers.append("纯兼职例外提报单不存在")
            elif pt_exception.status == PartTimeContractExceptionRequest.Status.DISPATCHED:
                blockers.append("该纯兼职例外提报单已发起签约，禁止重复发送")
            elif pt_exception.status != PartTimeContractExceptionRequest.Status.APPROVED:
                blockers.append("纯兼职例外提报单尚未经人事批准，禁止发单")

        person: Person | None = None
        if person_id is not None:
            person = visible_people_qs.filter(pk=person_id).first()
        elif onboarding is not None and onboarding.person_id:
            person = visible_people_qs.filter(pk=onboarding.person_id).first()
        elif renewal is not None:
            r_pid = (renewal.details or {}).get("person_id")
            if isinstance(r_pid, int):
                person = visible_people_qs.filter(pk=r_pid).first()

        if person is None and onboarding is None and pt_exception is None:
            blockers.append("未找到目标员工档案")

        # TC-10: 入职首签账号激活校验（默认 fail-closed：未显式标记激活即阻断）
        if onboarding is not None and scene == ContractDispatchRule.Scene.ONBOARDING:
            ob_det = onboarding.details if isinstance(onboarding.details, dict) else {}
            feishu_acc = ob_det.get("feishu_account")
            local_acc = ob_det.get("local_account")
            activated = (
                (
                    isinstance(feishu_acc, dict)
                    and feishu_acc.get("activation_status") == "activated"
                )
                or (isinstance(local_acc, dict) and local_acc.get("status") == "activated")
                or ob_det.get("account_activated") is True
            )
            if not activated:
                blockers.append(
                    "入职账号尚未激活，请等待员工完成飞书/系统账号激活后再发放入职首签合同"
                )

        # TC-14: 续签发单强校验双同意（员工同意续签 + PM 确认同意）
        if renewal is not None and scene == ContractDispatchRule.Scene.RENEWAL:
            r_det = renewal.details if isinstance(renewal.details, dict) else {}
            emp_dec = str(
                r_det.get("employee_decision") or r_det.get("employee_opinion") or ""
            ).strip()
            pm_dec = str(r_det.get("pm_decision") or r_det.get("manager_decision") or "").strip()
            agree_vals = {"同意续签", "同意", "renew", "approve"}
            if emp_dec not in agree_vals:
                blockers.append("续签尚未取得员工「同意续签」确认，禁止发起续签合同")
            if pm_dec not in agree_vals:
                blockers.append("续签尚未取得项目经理/直属主管「同意续签」确认，禁止发起续签合同")
            orig_meta = r_det.get("original_contract")
            if (
                replaces_contract_id is None
                and isinstance(orig_meta, dict)
                and isinstance(orig_meta.get("id"), int)
            ):
                replaces_contract_id = int(orig_meta["id"])

        # 强校验 replaces_contract_id 归属（严禁外部兼职或跨人替换他人内部主合同）
        if replaces_contract_id is not None:
            if person is None:
                blockers.append("外部兼职或无内部员工档案人员禁止关联替换内部原主合同")
            else:
                rep_c = EmploymentContract.objects.filter(
                    pk=replaces_contract_id, status="ACTIVE"
                ).first()
                rep_det = rep_c.details if rep_c and isinstance(rep_c.details, dict) else {}
                rep_pid = rep_det.get("person_id")
                if (
                    rep_c is None
                    or (rep_pid != person.pk and str(rep_pid) != str(person.pk))
                    or is_main_contract(rep_det) is not True
                ):
                    blockers.append("关联的原主合同不存在、非本人归属或非有效主合同，禁止覆盖")

        # Read-only fallback from PendingOnboarding/hr_preparation/Candidate/Intake (person=None)
        ob_fallback = (
            _resolve_pending_onboarding_fallback(onboarding)
            if person is None and onboarding is not None
            else None
        )

        # Determine company, org, position, employment_type
        company_id: int | None = raw_item.get("company_id")
        if company_id is None and pt_exception is not None:
            company_id = pt_exception.company_id
        if company_id is None and retention_draft is not None:
            company_id = retention_draft.target_company_id
        if company_id is None and renewal is not None:
            rc = (renewal.details or {}).get("company_id")
            if isinstance(rc, int):
                company_id = rc
        if company_id is None and person is not None:
            company_id = person.company_id
        if company_id is None and onboarding is not None:
            if ob_fallback is not None:
                company_id = ob_fallback["company_id"]
            else:
                oc = _coerce_positive_int((onboarding.details or {}).get("company_id"))
                if oc is not None:
                    company_id = oc

        # TC-14 / §1.3 同公司续签核对原主合同甲方一致性
        if (
            scene == ContractDispatchRule.Scene.RENEWAL
            and person is not None
            and replaces_contract_id is not None
            and company_id is not None
        ):
            same_co = resolve_contract_company_for_event(
                person.pk,
                event_type=EVENT_SAME_COMPANY_RENEWAL,
                as_of_date=timezone.localdate(),
                explicit_company_id=company_id,
                source_contract_id=replaces_contract_id,
                require_signing_entity=False,
            )
            if not same_co["ok"] and same_co["error_code"] in {
                "COMPANY_MISMATCH",
                "AMBIGUOUS_COMPANY",
                "MISSING_COMPANY",
            }:
                blockers.append(same_co["error_message"])

        company_obj: Organization | None = None
        if company_id is not None:
            if (
                person is not None
                and person.company_id == company_id
                and person.company is not None
            ):
                company_obj = person.company
            else:
                company_obj = Organization.objects.filter(pk=company_id).first()

        # Signing entity config check (NEVER fall back to default parent company seal)
        entity_cfg = entity_configs_by_company.get(company_id) if company_id else None
        if company_id is None or company_obj is None:
            blockers.append("缺少签约主体公司信息，无法确定合同甲方")
        elif (
            entity_cfg is None
            or not entity_cfg.is_enabled
            or not entity_cfg.silent_sign_enabled
            or not (entity_cfg.fadada_corp_open_id or "").strip()
            or not (entity_cfg.default_seal_id or "").strip()
        ):
            blockers.append(
                f"签约公司「{company_obj.organization_name}」尚未开通电子签自动盖章，"
                "请先在「签约主体设置」中完成配置"
            )

        department_id = (
            person.organization_id
            if person
            else (ob_fallback["department_id"] if ob_fallback is not None else None)
        )
        department_name = (
            person.organization.organization_name
            if person and person.organization_id
            else (ob_fallback["department_name"] if ob_fallback is not None else "")
        )
        position_id = (
            person.position_id
            if person
            else (ob_fallback["position_id"] if ob_fallback is not None else None)
        )
        position_name = (
            person.position.position_name
            if person and person.position_id
            else (ob_fallback["position_name"] if ob_fallback is not None else "")
        )
        employment_type = _canonical_employment_type(person.employment_type if person else "")
        if not employment_type and pt_exception is not None:
            employment_type = "PART_TIME_LABOR"
        if not employment_type and onboarding is not None:
            employment_type = (
                ob_fallback["employment_type"]
                if ob_fallback is not None
                else _canonical_employment_type((onboarding.details or {}).get("employment_type"))
            )
        # TC-12: 纯兼职默认免签，无已批准例外提报单禁止进入入职发单流程
        if (
            employment_type == "PART_TIME_LABOR"
            and pt_exception is None
            and scene == ContractDispatchRule.Scene.ONBOARDING
            and entry_source == ContractDispatchBatch.EntrySource.ONBOARDING_LIST
        ):
            blockers.append(
                "纯兼职（PART_TIME_LABOR）默认免签，须由项目经理提报「纯兼职例外签约」并经人事批准后方可发起"
            )
        work_location = ""
        if person is not None:
            work_location = (
                person.work_location_ref.name
                if person.work_location_ref_id
                else (person.work_location or "")
            )
        elif onboarding is not None and onboarding.work_location_id:
            work_location = onboarding.work_location.name

        # Offer compensation vs Renewal salary
        offer_snap: OfferCompensationSnapshot | None = None
        renewal_salary_snap: dict[str, Any] = {}
        pay_unit = ""
        rule_salary_amount: Decimal | None = None

        if scene == ContractDispatchRule.Scene.RENEWAL:
            # STRICT REDLINE: Renewal NEVER reuses initial Offer compensation snapshot
            if renewal is not None and isinstance(renewal.details, dict):
                raw_sal = renewal.details.get("salary_snapshot")
                if isinstance(raw_sal, dict):
                    renewal_salary_snap = raw_sal
                    unit_raw = str(raw_sal.get("unit") or "")
                    if "天" in unit_raw or "日" in unit_raw or unit_raw.upper() == "DAILY":
                        pay_unit = "DAILY"
                    elif "时" in unit_raw or unit_raw.upper() == "HOURLY":
                        pay_unit = "HOURLY"
                    elif unit_raw:
                        pay_unit = "MONTHLY"
                    rule_salary_amount = _parse_decimal_or_none(
                        raw_sal.get("regular_base_salary") or raw_sal.get("amount")
                    )
        elif retention_draft is not None:
            # TC-15: 实习留任严禁沿用实习日薪或 Offer 快照，必须使用人事核定薪资
            pay_unit = "MONTHLY"
            rule_salary_amount = retention_draft.confirmed_regular_salary
        elif pt_exception is not None:
            pay_unit = pt_exception.pay_unit or "DAILY"
            rule_salary_amount = pt_exception.salary_amount
        else:
            offer_snap = _resolve_offer_snapshot(onboarding=onboarding, person=person)
            if offer_snap is not None:
                pay_unit = offer_snap.inferred_pay_unit or ""
                rule_salary_amount = (
                    offer_snap.regular_base_salary
                    if offer_snap.regular_base_salary is not None
                    else offer_snap.probation_base_salary
                )
                if offer_snap.salary_parse_error:
                    blockers.append(f"Offer 薪酬清洗异常：{offer_snap.salary_parse_error}")

        # Template & rule resolution
        matched_rule: ContractDispatchRule | None = None
        chosen_template: ContractTemplate | None = None
        template_switched = False
        row_template_id = raw_item.get("template_id")

        if selection_mode == ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE:
            chosen_template = (
                _get_template(row_template_id) if row_template_id else default_template
            )
            if (
                chosen_template is None
                or chosen_template.status != ContractTemplate.Status.PUBLISHED
                or not chosen_template.current_version_id
            ):
                blockers.append("所选合同模板未发布或无有效版本")
        else:
            dept_ancestors = _department_ancestor_ids(department_id)
            for rule in all_rules:
                if rule.scene != scene:
                    continue
                ok, _ = _evaluate_rule(
                    rule,
                    company_id=company_id,
                    employment_type=employment_type,
                    department_ancestors=dept_ancestors,
                    position_id=position_id,
                    position_name=position_name,
                    pay_unit=pay_unit,
                    salary_amount=rule_salary_amount,
                )
                if ok:
                    matched_rule = rule
                    break
            if row_template_id is not None:
                override_tpl = _get_template(row_template_id)
                if (
                    override_tpl is None
                    or override_tpl.status != ContractTemplate.Status.PUBLISHED
                    or not override_tpl.current_version_id
                ):
                    blockers.append("手动改选的合同模板未发布或无有效版本")
                else:
                    chosen_template = override_tpl
                    if matched_rule is None or matched_rule.template_id != override_tpl.pk:
                        template_switched = True
                        if not template_switch_reason:
                            blockers.append("切换非规则匹配模板必须填写切换原因")
            elif matched_rule is not None:
                chosen_template = matched_rule.template
            else:
                blockers.append(
                    "未自动匹配到合同模板，请点击右侧「切换模板」手动选择，或先在「合同发送规则」中配置"
                )

        template_version: ContractTemplateVersion | None = (
            chosen_template.current_version if chosen_template else None
        )
        contract_type = chosen_template.contract_type if chosen_template else ""

        # TC-16: 模板正文固定公司落款一致性硬校验
        if template_version is not None and company_id is not None and company_obj is not None:
            sig_ok, sig_err = validate_template_fixed_company_consistency(
                template_version,
                expected_company_id=company_id,
                expected_company_name=company_obj.organization_name,
            )
            if not sig_ok:
                blockers.append(sig_err)

        # In-flight deduplication (§9.2 / §9.4)
        dup_err = _has_in_flight_or_signed_duplicate(
            entry_source=entry_source,
            person_id=person.pk if person else None,
            onboarding_id=onboarding.pk if onboarding else None,
            renewal_id=renewal.pk if renewal else None,
            contract_type=contract_type,
            part_time_exception_request_id=pt_exception.pk if pt_exception else None,
            external_signer_identifier=pt_exception.signer_identifier if pt_exception else "",
        )
        if dup_err:
            blockers.append(dup_err)

        # Build base system_fields
        if pt_exception is not None and person is None:
            contact_id = {
                "mobile": (pt_exception.signer_mobile or "").strip(),
                "id_number": (pt_exception.signer_id_number or "").strip(),
                "address": (pt_exception.signer_address or "").strip(),
            }
            person_name = (pt_exception.signer_name or "").strip()
            employee_no = (
                pt_exception.external_subject.subject_code
                if pt_exception.external_subject_id
                else ""
            )
        else:
            contact_id = _resolve_person_contact_identity(person=person, onboarding=onboarding)
            person_name = (
                person.name
                if person
                else ob_fallback["person_name"]
                if ob_fallback is not None
                else str((onboarding.details or {}).get("name") or "")
                if onboarding
                else ""
            )
            employee_no = (
                (person.employee_no or "")
                if person
                else ob_fallback["employee_no"]
                if ob_fallback is not None
                else ""
            )

        mapping_by_var: dict[str, dict[str, Any]] = {}
        declared_vars: list[str] = []
        if template_version is not None:
            declared_vars = list(template_version.declared_variables or [])
            for m in template_version.field_mappings or []:
                if isinstance(m, dict) and isinstance(m.get("var"), str):
                    mapping_by_var[m["var"].strip()] = m

        # Term & start date resolution (§4.2 / §4.4)
        term_cfg = (
            dict(template_version.default_term_config_snapshot or {})
            if template_version is not None
            else {}
        )
        default_term_type = str(term_cfg.get("term_type") or "fixed")
        default_years = term_cfg.get("contract_years", 3)
        default_probation = term_cfg.get("probation_months", 3)

        base_start_date: date | None = None
        if retention_draft is not None:
            base_start_date = retention_draft.agreed_start_date
            if retention_draft.confirmed_probation_months:
                if retention_draft.confirmed_probation_months.strip() in {"/", "0", "0.0", "0.00"}:
                    default_probation = 0
                else:
                    parsed_prob = _parse_decimal_or_none(retention_draft.confirmed_probation_months)
                    if parsed_prob is not None:
                        default_probation = parsed_prob
        elif scene == ContractDispatchRule.Scene.RENEWAL:
            if renewal is not None and isinstance(renewal.details, dict):
                base_start_date = _parse_date_flexible(renewal.details.get("renewal_starts_on"))
                if base_start_date is None:
                    orig = renewal.details.get("original_contract") or {}
                    orig_end = _parse_date_flexible(
                        orig.get("ends_on") if isinstance(orig, dict) else None
                    )
                    if orig_end is not None:
                        base_start_date = orig_end + timedelta(days=1)
        elif pt_exception is not None:
            base_start_date = _parse_date_flexible(field_overrides.get("合同开始日期"))
        else:
            # ONBOARDING: STRICTLY training start date only (never hire_date/activation/today)
            base_start_date = _resolve_training_start_date(onboarding=onboarding, person=person)

        # Compute base system term values
        system_fields: dict[str, str] = {
            "公司名称": company_obj.organization_name if company_obj else "",
            "法定代表人": (entity_cfg.legal_representative or "") if entity_cfg else "",
            "公司注册地址": (entity_cfg.registered_address or "") if entity_cfg else "",
            "公司联系电话": (entity_cfg.contact_phone or "") if entity_cfg else "",
            "员工姓名": person_name,
            "员工编号": employee_no,
            "手机号": contact_id["mobile"],
            "身份证号": contact_id["id_number"],
            "通讯地址": contact_id["address"],
            "岗位名称": position_name,
            "所属部门": department_name,
            "工作地点": work_location,
            "入职日期": format_cn_date(person.hire_date) if person and person.hire_date else "",
            **_employment_checkboxes(employment_type),
        }

        if base_start_date is not None:
            term_res = compute_contract_term_dates(
                start_date=base_start_date,
                contract_years=None if default_term_type == "open_ended" else default_years,
                probation_months=default_probation,
                term_type=default_term_type,
            )
            system_fields["合同开始日期"] = format_cn_date(term_res["contract_start_date"])
            system_fields["合同结束日期"] = format_cn_date(term_res["contract_end_date"])
            system_fields["合同年限"] = (
                ""
                if term_res["term_type"] == "open_ended"
                else format_decimal_compact(default_years)
            )
            system_fields["试用期月数"] = term_res["probation_months_display"]
            system_fields["试用期开始日期"] = (
                format_cn_date(term_res["probation_start_date"])
                if term_res["probation_start_date"]
                else "/"
            )
            system_fields["试用期结束日期"] = (
                format_cn_date(term_res["probation_end_date"])
                if term_res["probation_end_date"]
                else "/"
            )
        else:
            system_fields["合同开始日期"] = ""
            system_fields["合同结束日期"] = ""
            system_fields["合同年限"] = (
                ""
                if default_term_type == "open_ended" or default_years is None
                else format_decimal_compact(default_years)
            )
            system_fields["试用期月数"] = (
                "/"
                if default_probation is None or Decimal(str(default_probation)) <= 0
                else format_decimal_compact(default_probation)
            )
            system_fields["试用期开始日期"] = "/" if system_fields["试用期月数"] == "/" else ""
            system_fields["试用期结束日期"] = "/" if system_fields["试用期月数"] == "/" else ""

        # Compensation population
        p_empty = str(mapping_by_var.get("P基础底薪", {}).get("empty_display", "0") or "0")
        a_empty = str(mapping_by_var.get("A能力补贴", {}).get("empty_display", "0") or "0")
        m_empty = str(mapping_by_var.get("M管理责任补贴", {}).get("empty_display", "0") or "0")

        if retention_draft is not None:
            if (
                retention_draft.confirmed_regular_salary is not None
                and retention_draft.confirmed_regular_salary > 0
            ):
                system_fields["转正基本工资"] = format_decimal_compact(
                    retention_draft.confirmed_regular_salary
                )
                system_fields["转正基本工资大写"] = amount_to_rmb_upper(
                    retention_draft.confirmed_regular_salary
                )
            if (
                retention_draft.confirmed_probation_salary is not None
                and retention_draft.confirmed_probation_salary > 0
            ):
                system_fields["试用期基本工资"] = format_decimal_compact(
                    retention_draft.confirmed_probation_salary
                )
                system_fields["试用期基本工资大写"] = amount_to_rmb_upper(
                    retention_draft.confirmed_probation_salary
                )
            for fk, fv in (retention_draft.field_overrides or {}).items():
                if isinstance(fk, str) and fk not in CONTROLLED_READONLY_FIELDS and fv is not None:
                    system_fields[fk] = str(fv)
            system_fields.setdefault("P基础底薪", p_empty)
            system_fields.setdefault("A能力补贴", a_empty)
            system_fields.setdefault("M管理责任补贴", m_empty)
        elif pt_exception is not None:
            if pt_exception.salary_amount is not None and pt_exception.salary_amount > 0:
                if pt_exception.pay_unit == PartTimeContractExceptionRequest.PayUnit.DAILY:
                    system_fields["日薪"] = format_decimal_compact(pt_exception.salary_amount)
                elif pt_exception.pay_unit == PartTimeContractExceptionRequest.PayUnit.HOURLY:
                    system_fields["时薪"] = format_decimal_compact(pt_exception.salary_amount)
                else:
                    system_fields["转正基本工资"] = format_decimal_compact(
                        pt_exception.salary_amount
                    )
                    system_fields["转正基本工资大写"] = amount_to_rmb_upper(
                        pt_exception.salary_amount
                    )
        elif scene == ContractDispatchRule.Scene.RENEWAL:
            sal_amt = _parse_decimal_or_none(
                renewal_salary_snap.get("regular_base_salary") or renewal_salary_snap.get("amount")
            )
            prob_amt = _parse_decimal_or_none(renewal_salary_snap.get("probation_base_salary"))
            if sal_amt is not None and sal_amt > 0:
                if pay_unit == "DAILY":
                    system_fields["日薪"] = format_decimal_compact(sal_amt)
                elif pay_unit == "HOURLY":
                    system_fields["时薪"] = format_decimal_compact(sal_amt)
                else:
                    system_fields["转正基本工资"] = format_decimal_compact(sal_amt)
                    system_fields["转正基本工资大写"] = amount_to_rmb_upper(sal_amt)
            if prob_amt is not None and prob_amt > 0:
                system_fields["试用期基本工资"] = format_decimal_compact(prob_amt)
                system_fields["试用期基本工资大写"] = amount_to_rmb_upper(prob_amt)
        elif offer_snap is not None and not offer_snap.salary_parse_error:
            if offer_snap.regular_base_salary is not None:
                if offer_snap.regular_base_salary > 0:
                    system_fields["转正基本工资"] = format_decimal_compact(
                        offer_snap.regular_base_salary
                    )
                    system_fields["转正基本工资大写"] = amount_to_rmb_upper(
                        offer_snap.regular_base_salary
                    )
                    if offer_snap.inferred_pay_unit == "DAILY":
                        system_fields["日薪"] = format_decimal_compact(
                            offer_snap.regular_base_salary
                        )
                    elif offer_snap.inferred_pay_unit == "HOURLY":
                        system_fields["时薪"] = format_decimal_compact(
                            offer_snap.regular_base_salary
                        )
                elif "转正基本工资" in declared_vars:
                    blockers.append("Offer 转正基本工资合计必须大于 0")
            if offer_snap.probation_base_salary is not None:
                if offer_snap.probation_base_salary > 0:
                    system_fields["试用期基本工资"] = format_decimal_compact(
                        offer_snap.probation_base_salary
                    )
                    system_fields["试用期基本工资大写"] = amount_to_rmb_upper(
                        offer_snap.probation_base_salary
                    )
                elif "试用期基本工资" in declared_vars:
                    blockers.append("Offer 试用期基本工资合计必须大于 0")
            system_fields["P基础底薪"] = _format_pam_component(offer_snap.regular_p, p_empty)
            system_fields["A能力补贴"] = _format_pam_component(offer_snap.regular_a, a_empty)
            system_fields["M管理责任补贴"] = _format_pam_component(offer_snap.regular_m, m_empty)

        # Fill default_value from field_mappings for manual/custom vars if not yet set
        for var_name in declared_vars:
            if var_name not in system_fields:
                m_cfg = mapping_by_var.get(var_name, {})
                system_fields[var_name] = str(m_cfg.get("default_value") or "")

        # Enforce server-side readonly guard on controlled fields
        for k, v in field_overrides.items():
            if k in CONTROLLED_READONLY_FIELDS and v != system_fields.get(k, ""):
                raise HttpError(
                    422,
                    f"受控字段「{k}」为系统锁定只读字段，禁止人工覆盖",
                )

        # Apply overrides & dynamic recalculations (TC-05 term date联动)
        resolved_fields = dict(system_fields)
        for k, v in field_overrides.items():
            if k not in CONTROLLED_READONLY_FIELDS:
                resolved_fields[k] = v

        # Recompute term dates when any term input was overridden
        term_inputs_changed = any(
            k in field_overrides for k in ("合同开始日期", "合同年限", "试用期月数")
        )
        if term_inputs_changed:
            eff_start = _parse_date_flexible(resolved_fields.get("合同开始日期"))
            eff_years_raw = resolved_fields.get("合同年限", "")
            eff_years = _parse_decimal_or_none(eff_years_raw)
            eff_prob_raw = resolved_fields.get("试用期月数", "")
            eff_prob = _parse_decimal_or_none(eff_prob_raw)
            if eff_start is not None:
                try:
                    recalc = compute_contract_term_dates(
                        start_date=eff_start,
                        contract_years=eff_years,
                        probation_months=eff_prob,
                        term_type="open_ended" if eff_years is None else "fixed",
                    )
                    resolved_fields["合同开始日期"] = format_cn_date(recalc["contract_start_date"])
                    if "合同结束日期" not in field_overrides:
                        resolved_fields["合同结束日期"] = format_cn_date(
                            recalc["contract_end_date"]
                        )
                    resolved_fields["试用期月数"] = recalc["probation_months_display"]
                    if "试用期开始日期" not in field_overrides:
                        resolved_fields["试用期开始日期"] = (
                            format_cn_date(recalc["probation_start_date"])
                            if recalc["probation_start_date"]
                            else "/"
                        )
                    if "试用期结束日期" not in field_overrides:
                        resolved_fields["试用期结束日期"] = (
                            format_cn_date(recalc["probation_end_date"])
                            if recalc["probation_end_date"]
                            else "/"
                        )
                except ValueError as exc:
                    blockers.append(str(exc))

        # Validate manually overridden salaries (> 0 numeric) and recompute RMB uppercase
        for sal_var, upper_var in (
            ("转正基本工资", "转正基本工资大写"),
            ("试用期基本工资", "试用期基本工资大写"),
        ):
            if sal_var in field_overrides:
                raw_sal_val = str(resolved_fields.get(sal_var) or "").strip()
                if raw_sal_val:
                    sal_dec = _parse_decimal_or_none(raw_sal_val)
                    if sal_dec is None or sal_dec <= 0:
                        blockers.append(f"「{sal_var}」必须为大于 0 的合法数字")
                    elif upper_var not in field_overrides:
                        resolved_fields[upper_var] = amount_to_rmb_upper(sal_dec)

        # Restrict resolved_fields & system_fields to declared template variables
        target_vars = declared_vars if declared_vars else list(system_fields.keys())
        field_metas: list[dict[str, Any]] = []
        scoped_system: dict[str, str] = {}
        scoped_resolved: dict[str, str] = {}

        for var_name in target_vars:
            if var_name not in all_vars_seen:
                all_vars_seen.add(var_name)
                all_vars_order.append(var_name)
            m_cfg = mapping_by_var.get(var_name, {})
            spec = CONTRACT_VARIABLE_REGISTRY.get(var_name)
            source_type = str(m_cfg.get("source") or (spec.source_type if spec else "manual"))
            required = bool(m_cfg.get("required", spec.default_required if spec else True))
            empty_display = str(
                m_cfg.get("empty_display")
                if "empty_display" in m_cfg
                else (spec.default_empty_display if spec else "")
            )
            readonly = var_name in CONTROLLED_READONLY_FIELDS
            personal_unique = var_name in PERSONAL_UNIQUE_FIELDS

            sys_val = str(system_fields.get(var_name, ""))
            res_val = str(resolved_fields.get(var_name, ""))
            is_missing = required and not res_val.strip()
            if is_missing:
                missing_fields.append(var_name)
            scoped_system[var_name] = sys_val
            scoped_resolved[var_name] = res_val
            field_metas.append(
                {
                    "var": var_name,
                    "source": source_type,
                    "required": required,
                    "readonly": readonly,
                    "personal_unique": personal_unique,
                    "system_value": sys_val,
                    "resolved_value": res_val,
                    "overridden": var_name in field_overrides and res_val != sys_val,
                    "missing": is_missing,
                    "empty_display": empty_display,
                }
            )

        if missing_fields:
            blockers.append(f"缺少必填字段：{'、'.join(missing_fields)}")

        # Keep signer mobile in resolved_fields for Stage B Fadada call
        if contact_id["mobile"] and "手机号" not in scoped_resolved:
            scoped_resolved["手机号"] = contact_id["mobile"]
        if not (scoped_resolved.get("手机号") or contact_id["mobile"]) and (
            "手机号" not in missing_fields
        ):
            blockers.append("缺少员工手机号，无法通过法大大发送电子签署通知")

        blocked = len(blockers) > 0
        preflight_rows.append(
            {
                "item_key": item_key,
                "person_id": person.pk if person else None,
                "employee_no": employee_no,
                "person_name": person_name,
                "onboarding_id": onboarding.pk if onboarding else None,
                "renewal_id": renewal.pk if renewal else None,
                "intern_retention_draft_id": retention_draft.pk if retention_draft else None,
                "part_time_exception_request_id": pt_exception.pk if pt_exception else None,
                "external_subject_id": pt_exception.external_subject_id if pt_exception else None,
                "external_signer_identifier": pt_exception.signer_identifier
                if pt_exception
                else "",
                "replaces_contract_id": replaces_contract_id,
                "scene": scene,
                "company_id": company_id,
                "company_name": company_obj.organization_name if company_obj else "",
                "signing_entity_config_id": entity_cfg.pk if entity_cfg else None,
                "employment_type": employment_type,
                "department_name": department_name,
                "position_name": position_name,
                "matched_rule_id": matched_rule.pk if matched_rule else None,
                "matched_rule_name": matched_rule.name if matched_rule else "",
                "template_id": chosen_template.pk if chosen_template else None,
                "template_code": chosen_template.code if chosen_template else "",
                "template_name": chosen_template.name if chosen_template else "",
                "contract_type": contract_type,
                "template_version_id": template_version.pk if template_version else None,
                "template_version_no": template_version.version_no if template_version else None,
                "template_switched": template_switched,
                "template_switch_reason": template_switch_reason,
                "skip": skip,
                "skip_reason": skip_reason,
                "blocked": blocked,
                "blockers": blockers,
                "missing_fields": missing_fields,
                "system_fields": scoped_system,
                "field_overrides": field_overrides,
                "resolved_fields": scoped_resolved,
                "field_metas": field_metas,
            }
        )

    # Intra-batch dedup: block duplicate onboarding/renewal/part-time/retention/(person,type)
    seen_onboarding_ids: set[int] = set()
    seen_renewal_ids: set[int] = set()
    seen_person_contract_types: set[tuple[int, str]] = set()
    seen_part_time_request_ids: set[int] = set()
    seen_external_signer_identifiers: set[str] = set()
    seen_intern_retention_draft_ids: set[int] = set()
    for row in preflight_rows:
        if row["skip"]:
            continue
        ob_id = row["onboarding_id"]
        if isinstance(ob_id, int):
            if ob_id in seen_onboarding_ids:
                row["blockers"].append("同批次存在重复入职记录，禁止重复发起")
            else:
                seen_onboarding_ids.add(ob_id)
        rn_id = row["renewal_id"]
        if isinstance(rn_id, int):
            if rn_id in seen_renewal_ids:
                row["blockers"].append("同批次存在重复续签记录，禁止重复发起")
            else:
                seen_renewal_ids.add(rn_id)
        pt_id = row.get("part_time_exception_request_id")
        if isinstance(pt_id, int):
            if pt_id in seen_part_time_request_ids:
                row["blockers"].append("同批次存在重复纯兼职例外提报单，禁止重复发起")
            else:
                seen_part_time_request_ids.add(pt_id)
        ext_ident = str(row.get("external_signer_identifier") or "").strip()
        if ext_ident:
            if ext_ident in seen_external_signer_identifiers:
                row["blockers"].append("同批次中该外部兼职人员存在重复发单，禁止重复发起")
            else:
                seen_external_signer_identifiers.add(ext_ident)
        ret_id = row.get("intern_retention_draft_id")
        if isinstance(ret_id, int):
            if ret_id in seen_intern_retention_draft_ids:
                row["blockers"].append("同批次存在重复实习留任草稿，禁止重复发起")
            else:
                seen_intern_retention_draft_ids.add(ret_id)
        pid = row["person_id"]
        ctype = row["contract_type"]
        if isinstance(pid, int) and ctype:
            pair = (pid, ctype)
            if pair in seen_person_contract_types:
                row["blockers"].append(f"同批次中该员工存在重复的「{ctype}」合同，禁止重复发起")
            else:
                seen_person_contract_types.add(pair)
        row["blocked"] = len(row["blockers"]) > 0

    skipped_count = sum(1 for r in preflight_rows if r["skip"])
    blocked_count = sum(1 for r in preflight_rows if not r["skip"] and r["blocked"])
    sendable_count = sum(1 for r in preflight_rows if not r["skip"] and not r["blocked"])

    fingerprint = _compute_preflight_fingerprint(
        entry_source=entry_source,
        selection_mode=selection_mode,
        default_template_id=default_template_id,
        items=preflight_rows,
    )

    readonly_vars = [v for v in all_vars_order if v in CONTROLLED_READONLY_FIELDS]
    editable_vars = [v for v in all_vars_order if v not in CONTROLLED_READONLY_FIELDS]
    personal_unique_vars = [v for v in all_vars_order if v in PERSONAL_UNIQUE_FIELDS]

    return {
        "entry_source": entry_source,
        "selection_mode": selection_mode,
        "default_template_id": default_template_id,
        "total_count": len(preflight_rows),
        "sendable_count": sendable_count,
        "blocked_count": blocked_count,
        "skipped_count": skipped_count,
        "preflight_fingerprint": fingerprint,
        "all_variables": all_vars_order,
        "editable_variables": editable_vars,
        "readonly_variables": readonly_vars,
        "personal_unique_variables": personal_unique_vars,
        "items": preflight_rows,
    }


@sensitive_variables()
def preview_contract_batch_pdf(
    actor,
    payload: dict[str, Any],
    *,
    converter=None,
) -> tuple[bytes, int, str, int | None, str]:
    """Render first sendable (or sample) person's real DOCX->PDF preview without Fadada."""

    preflight = preflight_contract_batch(actor, payload)
    skip_blocked = bool(payload.get("skip_blocked", False))
    if preflight["blocked_count"] > 0 and not skip_blocked:
        raise HttpError(
            422,
            f"存在 {preflight['blocked_count']} 条未通过预检的异常记录，"
            "请先修正或勾选「跳过异常行」后再预览",
        )
    sendable_rows = [row for row in preflight["items"] if not row["skip"] and not row["blocked"]]
    if not sendable_rows:
        raise HttpError(422, "当前无可预览的可发送人员，请先补齐异常字段")

    sample_item_key = (payload.get("sample_item_key") or "").strip()
    sample_person_id = payload.get("sample_person_id")
    target = None
    if sample_item_key:
        target = next((r for r in sendable_rows if r["item_key"] == sample_item_key), None)
    if target is None and sample_person_id is not None:
        target = next((r for r in sendable_rows if r["person_id"] == sample_person_id), None)
    if target is None:
        target = sendable_rows[0]

    version = ContractTemplateVersion.objects.filter(pk=target["template_version_id"]).first()
    if version is None:
        raise HttpError(404, "样例人员对应的合同模板版本不存在")

    try:
        with default_storage.open(version.source_file_path, "rb") as fh:
            source_bytes = fh.read()
    except integration_services.STORAGE_IO_ERRORS:
        raise HttpError(404, "合同模板 Word 底稿暂不可用，请检查模板配置") from None
    try:
        filled_docx = render_docx_bytes(source_bytes, target["resolved_fields"])
        pdf_bytes, page_count, _ = convert_docx_to_pdf(filled_docx, converter=converter)
    except ContractRenderError as exc:
        raise HttpError(422, exc.message) from None

    return (
        pdf_bytes,
        page_count,
        preflight["preflight_fingerprint"],
        target["person_id"],
        target["item_key"],
    )


def _refresh_batch_counts(batch_id: int) -> None:
    items = list(
        ContractDispatchBatchItem.objects.filter(batch_id=batch_id).values_list(
            "item_status", flat=True
        )
    )
    queued = sum(
        1
        for st in items
        if st
        in {
            ContractDispatchBatchItem.ItemStatus.QUEUED,
            ContractDispatchBatchItem.ItemStatus.RENDERING,
        }
    )
    dispatched = sum(
        1
        for st in items
        if st
        in {
            ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA,
            ContractDispatchBatchItem.ItemStatus.SIGNED,
        }
    )
    failed = sum(1 for st in items if st == ContractDispatchBatchItem.ItemStatus.FAILED)
    needs_review = sum(1 for st in items if st == ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW)
    skipped = sum(1 for st in items if st == ContractDispatchBatchItem.ItemStatus.SKIPPED)
    ContractDispatchBatch.objects.filter(pk=batch_id).update(
        total_count=len(items),
        queued_count=queued,
        dispatched_count=dispatched,
        failed_count=failed,
        needs_review_count=needs_review,
        skipped_count=skipped,
        updated_at=timezone.now(),
    )


def _enqueue_dispatch_items(item_ids: list[int]) -> None:
    from ..tasks import process_contract_dispatch_item_task

    for item_id in item_ids:
        process_contract_dispatch_item_task.delay(item_id)


def _verify_idempotent_replay(
    existing: ContractDispatchBatch,
    *,
    preview_fingerprint: str,
    payload: dict[str, Any],
) -> None:
    req_entry = str(payload.get("entry_source") or "").strip().upper()
    req_mode = (
        str(payload.get("selection_mode") or ContractDispatchBatch.SelectionMode.RULE_MATCHED)
        .strip()
        .upper()
    )
    req_tpl = (
        payload.get("default_template_id")
        if req_mode == ContractDispatchBatch.SelectionMode.UNIFIED_TEMPLATE
        else None
    )
    if (
        existing.preview_fingerprint != preview_fingerprint
        or (req_entry and existing.entry_source != req_entry)
        or (req_mode and existing.selection_mode != req_mode)
        or existing.default_template_id != req_tpl
    ):
        raise HttpError(
            409,
            "幂等键 idempotency_key 已被不同发送范围或不同预览指纹占用，请重新预览后再提交",
        )


def _create_contract_and_batch_item(
    *,
    batch: ContractDispatchBatch,
    row: dict[str, Any],
    linked_renewal: ContractRenewal | None,
    actor,
) -> tuple[EmploymentContract, ContractDispatchBatchItem]:
    starts_on = _parse_date_flexible(row["resolved_fields"].get("合同开始日期"))
    ends_on = _parse_date_flexible(row["resolved_fields"].get("合同结束日期"))
    is_main = is_main_contract({"contract_type": row["contract_type"]})
    resolved_category = (
        "RESIGNATION_CONFIRMATION"
        if "离职确认" in str(row["contract_type"] or "")
        else ("MAIN" if is_main is not False else "AUXILIARY")
    )
    company_name = str(row.get("company_name") or "").strip()
    contract_terms: dict[str, Any] = {
        "term_type": "fixed" if ends_on else "open_ended",
        "starts_on": starts_on.isoformat() if starts_on else None,
        "ends_on": ends_on.isoformat() if ends_on else None,
    }
    if company_name:
        contract_terms["company_name"] = company_name
    contract_details: dict[str, Any] = {
        "source": WORD_PDF_SOURCE,
        "state": "launch_pending",
        "person_id": row["person_id"],
        "onboarding_id": row["onboarding_id"],
        "renewal_id": row["renewal_id"],
        "intern_retention_draft_id": row.get("intern_retention_draft_id"),
        "part_time_exception_request_id": row.get("part_time_exception_request_id"),
        "external_subject_id": row.get("external_subject_id"),
        "external_signer_identifier": row.get("external_signer_identifier") or None,
        "replaces_contract_id": row.get("replaces_contract_id"),
        "scene": row["scene"],
        "company_id": row["company_id"],
        "signing_entity_config_id": row["signing_entity_config_id"],
        "contract_category": resolved_category,
        "contract_type": row["contract_type"],
        "employment_type_snapshot": row.get("employment_type") or "",
        "template_code": row["template_code"],
        "template_version_no": row["template_version_no"],
        "rendered_fields": row["resolved_fields"],
        "manual_override_keys": sorted(row["field_overrides"].keys()),
        "template_switch_reason": row["template_switch_reason"],
        "terms": contract_terms,
    }
    if company_name:
        contract_details["affiliation"] = company_name
        contract_details["signing_company"] = company_name
    if linked_renewal is not None:
        contract_details["renewal_round_no"] = renewal_round(linked_renewal.details or {})
    contract = EmploymentContract.objects.create(
        status="ACTIVE",
        render_mode="word_pdf",
        template_version_id=row["template_version_id"],
        dispatch_rule_id=row["matched_rule_id"],
        dispatch_batch=batch,
        details=contract_details,
    )
    if linked_renewal is not None:
        _advance_renewal_to_signing(
            linked_renewal,
            contract,
            signing_task_status="launch_pending",
            expected_round_no=contract_details.get("renewal_round_no"),
        )
    item = ContractDispatchBatchItem.objects.create(
        batch=batch,
        person_id=row["person_id"],
        onboarding_id=row["onboarding_id"],
        renewal_id=row["renewal_id"],
        part_time_exception_request_id=row.get("part_time_exception_request_id"),
        external_subject_id=row.get("external_subject_id"),
        scene=row["scene"],
        company_id=row["company_id"],
        signing_entity_config_id=row["signing_entity_config_id"],
        template_version_id=row["template_version_id"],
        matched_rule_id=row["matched_rule_id"],
        contract=contract,
        system_fields=row["system_fields"],
        field_overrides=row["field_overrides"],
        resolved_fields=row["resolved_fields"],
        template_switch_reason=row["template_switch_reason"],
        item_status=ContractDispatchBatchItem.ItemStatus.QUEUED,
    )
    if row.get("intern_retention_draft_id"):
        InternRetentionContractDraft.objects.filter(pk=row["intern_retention_draft_id"]).update(
            status=InternRetentionContractDraft.Status.DISPATCHED,
            dispatch_batch=batch,
            dispatched_contract=contract,
            updated_by=actor,
            updated_at=timezone.now(),
        )
    if row.get("part_time_exception_request_id"):
        PartTimeContractExceptionRequest.objects.filter(
            pk=row["part_time_exception_request_id"]
        ).update(
            status=PartTimeContractExceptionRequest.Status.DISPATCHED,
            dispatched_contract=contract,
            updated_at=timezone.now(),
        )
    return contract, item


@sensitive_variables()
def dispatch_contract_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """Confirm and persist a batch dispatch atomically, then enqueue isolated Celery tasks."""

    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    _visible_people_scope_and_qs(actor)

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    preview_fingerprint = str(payload.get("preview_fingerprint") or "").strip()
    skip_blocked = bool(payload.get("skip_blocked", False))
    if not idempotency_key:
        raise HttpError(422, "缺少幂等键 idempotency_key")
    if not preview_fingerprint:
        raise HttpError(422, "必须先完成首人样例 PDF 预览再确认发送")

    # Idempotent replay (TC-18) with strict payload/fingerprint consistency check
    existing = ContractDispatchBatch.objects.filter(idempotency_key=idempotency_key).first()
    if existing is not None:
        _verify_idempotent_replay(
            existing,
            preview_fingerprint=preview_fingerprint,
            payload=payload,
        )
        return get_contract_batch_detail(actor, existing.pk)

    preflight = preflight_contract_batch(actor, payload)
    if preflight["preflight_fingerprint"] != preview_fingerprint:
        raise HttpError(
            409,
            "PREVIEW_STALE：预览后名单、模板或字段已发生变化，请返回重新预览样例 PDF 后再确认发送",
        )

    if preflight["blocked_count"] > 0 and not skip_blocked:
        raise HttpError(
            422,
            f"存在 {preflight['blocked_count']} 条未通过预检的异常记录，"
            "请先修正或勾选「跳过异常行」后再发送",
        )

    sendable_rows = [r for r in preflight["items"] if not r["skip"] and not r["blocked"]]
    if not sendable_rows:
        raise HttpError(422, "当前可发送人数为 0，无法提交发送批次")

    sample_person_id = payload.get("sample_person_id") or sendable_rows[0]["person_id"]
    skipped_summary = [
        {
            "item_key": r["item_key"],
            "person_id": r["person_id"],
            "reason": r["skip_reason"] or "；".join(r["blockers"]) or "人工跳过",
        }
        for r in preflight["items"]
        if r["skip"] or r["blocked"]
    ]

    lock_person_ids = sorted(
        {r["person_id"] for r in sendable_rows if isinstance(r["person_id"], int)}
    )
    lock_onboarding_ids = sorted(
        {r["onboarding_id"] for r in sendable_rows if isinstance(r["onboarding_id"], int)}
    )
    lock_renewal_ids = sorted(
        {r["renewal_id"] for r in sendable_rows if isinstance(r["renewal_id"], int)}
    )
    lock_pt_ids = sorted(
        {
            r["part_time_exception_request_id"]
            for r in sendable_rows
            if isinstance(r.get("part_time_exception_request_id"), int)
        }
    )
    lock_ret_ids = sorted(
        {
            r["intern_retention_draft_id"]
            for r in sendable_rows
            if isinstance(r.get("intern_retention_draft_id"), int)
        }
    )

    queued_item_ids: list[int] = []
    try:
        with transaction.atomic():
            # Re-check idempotency inside transaction
            existing_locked = ContractDispatchBatch.objects.filter(
                idempotency_key=idempotency_key
            ).first()
            if existing_locked is not None:
                _verify_idempotent_replay(
                    existing_locked,
                    preview_fingerprint=preview_fingerprint,
                    payload=payload,
                )
                return get_contract_batch_detail(actor, existing_locked.pk)

            # Lock target subjects in deterministic PK order and re-verify in-flight deduplication
            if lock_person_ids:
                list(
                    Person.objects.select_for_update().filter(pk__in=lock_person_ids).order_by("pk")
                )
            if lock_onboarding_ids:
                list(
                    PendingOnboarding.objects.select_for_update()
                    .filter(pk__in=lock_onboarding_ids)
                    .order_by("pk")
                )
            locked_renewals: dict[int, ContractRenewal] = {}
            if lock_renewal_ids:
                locked_renewals = {
                    rn.pk: rn
                    for rn in ContractRenewal.objects.select_for_update()
                    .filter(pk__in=lock_renewal_ids)
                    .order_by("pk")
                }
            if lock_pt_ids:
                locked_pts = {
                    pt.pk: pt
                    for pt in PartTimeContractExceptionRequest.objects.select_for_update()
                    .filter(pk__in=lock_pt_ids)
                    .order_by("pk")
                }
                for pt_id in lock_pt_ids:
                    pt_obj = locked_pts.get(pt_id)
                    if (
                        pt_obj is None
                        or pt_obj.status != PartTimeContractExceptionRequest.Status.APPROVED
                        or pt_obj.dispatched_contract_id is not None
                    ):
                        raise HttpError(
                            409,
                            f"并发发单防重拦截：纯兼职例外提报单 #{pt_id} 状态已变更或已发起签约",
                        )
            if lock_ret_ids:
                locked_rets = {
                    d.pk: d
                    for d in InternRetentionContractDraft.objects.select_for_update()
                    .filter(pk__in=lock_ret_ids)
                    .order_by("pk")
                }
                for ret_id in lock_ret_ids:
                    ret_obj = locked_rets.get(ret_id)
                    if (
                        ret_obj is None
                        or ret_obj.status != InternRetentionContractDraft.Status.READY
                        or ret_obj.dispatched_contract_id is not None
                    ):
                        raise HttpError(
                            409,
                            f"并发发单防重拦截：实习留任草稿 #{ret_id} 状态已变更或已转批量发单",
                        )
            for row in sendable_rows:
                dup_err = _has_in_flight_or_signed_duplicate(
                    entry_source=preflight["entry_source"],
                    person_id=row["person_id"],
                    onboarding_id=row["onboarding_id"],
                    renewal_id=row["renewal_id"],
                    contract_type=row["contract_type"],
                    part_time_exception_request_id=row.get("part_time_exception_request_id"),
                    external_signer_identifier=row.get("external_signer_identifier", ""),
                )
                if dup_err:
                    raise HttpError(
                        409,
                        f"并发发单防重拦截（{row['person_name'] or row['item_key']}）：{dup_err}",
                    )

            batch = ContractDispatchBatch.objects.create(
                idempotency_key=idempotency_key,
                entry_source=preflight["entry_source"],
                selection_mode=preflight["selection_mode"],
                default_template_id=preflight["default_template_id"],
                sample_person_id=sample_person_id,
                preview_fingerprint=preview_fingerprint,
                confirmed_scope_summary={
                    "sample_person_id": sample_person_id,
                    "sendable_count": len(sendable_rows),
                    "skipped_count": len(skipped_summary),
                    "skipped_items": skipped_summary,
                },
                total_count=len(preflight["items"]),
                queued_count=len(sendable_rows),
                skipped_count=len(skipped_summary),
                created_by=actor,
            )

            for row in preflight["items"]:
                if row["skip"] or row["blocked"]:
                    reason = (
                        row["skip_reason"]
                        if row["skip"] and row["skip_reason"]
                        else ("；".join(row["blockers"]) if row["blocked"] else "人工跳过")
                    )
                    ContractDispatchBatchItem.objects.create(
                        batch=batch,
                        person_id=row["person_id"],
                        onboarding_id=row["onboarding_id"],
                        renewal_id=row["renewal_id"],
                        scene=row["scene"],
                        company_id=row["company_id"],
                        signing_entity_config_id=row["signing_entity_config_id"],
                        template_version_id=row["template_version_id"],
                        matched_rule_id=row["matched_rule_id"],
                        system_fields=row["system_fields"],
                        field_overrides=row["field_overrides"],
                        resolved_fields=row["resolved_fields"],
                        template_switch_reason=row["template_switch_reason"],
                        item_status=ContractDispatchBatchItem.ItemStatus.SKIPPED,
                        error_code="BLOCKED_SKIPPED" if row["blocked"] else "USER_SKIPPED",
                        error_message=reason[:500],
                    )
                    continue

                linked_renewal = (
                    locked_renewals.get(row["renewal_id"]) if row.get("renewal_id") else None
                )
                _, item = _create_contract_and_batch_item(
                    batch=batch,
                    row=row,
                    linked_renewal=linked_renewal,
                    actor=actor,
                )
                queued_item_ids.append(item.pk)

            # Audit without any PII or salary values
            audit_services.record_business_operation(
                actor=actor,
                action="contract_dispatch_batch.created",
                object_type="contract_dispatch_batch",
                object_id=str(batch.pk),
                after={
                    "entry_source": batch.entry_source,
                    "selection_mode": batch.selection_mode,
                    "total_count": batch.total_count,
                    "queued_count": batch.queued_count,
                    "skipped_count": batch.skipped_count,
                    "preview_fingerprint": batch.preview_fingerprint,
                },
            )
            transaction.on_commit(lambda: _enqueue_dispatch_items(list(queued_item_ids)))
    except IntegrityError:
        existing_after = ContractDispatchBatch.objects.filter(
            idempotency_key=idempotency_key
        ).first()
        if existing_after is not None:
            _verify_idempotent_replay(
                existing_after,
                preview_fingerprint=preview_fingerprint,
                payload=payload,
            )
            return get_contract_batch_detail(actor, existing_after.pk)
        raise

    return get_contract_batch_detail(actor, batch.pk)


def _serialize_batch_summary(
    batch: ContractDispatchBatch,
    *,
    names: dict[int, str],
    signed_counts: dict[int, int],
) -> dict[str, Any]:
    scope_summary = batch.confirmed_scope_summary or {}
    if batch.created_by_id:
        created_by_name = names.get(batch.created_by_id, "—")
    elif scope_summary.get("auto_dispatched"):
        created_by_name = "系统自动发送"
    else:
        created_by_name = "—"
    return {
        "id": batch.pk,
        "idempotency_key": batch.idempotency_key,
        "entry_source": batch.entry_source,
        "selection_mode": batch.selection_mode,
        "default_template_id": batch.default_template_id,
        "default_template_name": batch.default_template.name if batch.default_template_id else "",
        "sample_person_id": batch.sample_person_id,
        "preview_fingerprint": batch.preview_fingerprint,
        "confirmed_scope_summary": scope_summary,
        "total_count": batch.total_count,
        "queued_count": batch.queued_count,
        "dispatched_count": batch.dispatched_count,
        "failed_count": batch.failed_count,
        "needs_review_count": batch.needs_review_count,
        "skipped_count": batch.skipped_count,
        "signed_count": signed_counts.get(batch.pk, 0),
        "created_by_name": created_by_name,
        "created_at": batch.created_at,
        "updated_at": batch.updated_at,
    }


def list_contract_batches(
    actor,
    *,
    entry_source: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    _require_batch_view(actor)
    visible_people_qs, people_scope = _visible_people_scope_and_qs(
        actor, allow_contract_view_fallback=True
    )
    is_global_scope = _is_global_people_scope(people_scope)
    qs = ContractDispatchBatch.objects.select_related("default_template").order_by(
        "-created_at", "-id"
    )
    if entry_source:
        qs = qs.filter(entry_source=entry_source.strip().upper())
    if not is_global_scope:
        visible_batch_ids = ContractDispatchBatchItem.objects.filter(
            person_id__in=visible_people_qs.values("pk")
        ).values("batch_id")
        qs = qs.filter(Q(pk__in=visible_batch_ids) | Q(created_by=actor)).distinct()
    total = qs.count()
    rows = list(qs[offset : offset + limit])
    batch_ids = [b.pk for b in rows]
    signed_counts: dict[int, int] = {}
    if batch_ids:
        signed_qs = ContractDispatchBatchItem.objects.filter(
            batch_id__in=batch_ids,
            item_status=ContractDispatchBatchItem.ItemStatus.SIGNED,
        )
        if not is_global_scope:
            signed_qs = signed_qs.filter(
                Q(person_id__in=visible_people_qs.values("pk"))
                | Q(person_id__isnull=True, batch__created_by=actor)
            )
        for bid in signed_qs.values_list("batch_id", flat=True):
            signed_counts[bid] = signed_counts.get(bid, 0) + 1
    names = iam.user_display_names({b.created_by_id for b in rows if b.created_by_id})
    serialized_batches = []
    for b in rows:
        item = _serialize_batch_summary(b, names=names, signed_counts=signed_counts)
        if not is_global_scope:
            scope_summary = dict(item.get("confirmed_scope_summary") or {})
            scope_summary.pop("skipped_items", None)
            item["confirmed_scope_summary"] = scope_summary
        serialized_batches.append(item)
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": serialized_batches,
    }


def get_contract_batch_detail(
    actor,
    batch_id: int,
    *,
    item_status: str | None = None,
) -> dict[str, Any]:
    _require_batch_view(actor)
    visible_people_qs, people_scope = _visible_people_scope_and_qs(
        actor, allow_contract_view_fallback=True
    )
    is_global_scope = _is_global_people_scope(people_scope)
    batch = (
        ContractDispatchBatch.objects.select_related("default_template").filter(pk=batch_id).first()
    )
    if batch is None:
        raise HttpError(404, "合同发送批次不存在")

    items_qs = (
        ContractDispatchBatchItem.objects.select_related(
            "person",
            "company",
            "template_version",
            "template_version__template",
            "contract",
        )
        .filter(batch_id=batch.pk)
        .order_by("id")
    )
    all_items = list(items_qs)
    if not is_global_scope:
        item_person_ids = [it.person_id for it in all_items if it.person_id is not None]
        visible_pids = (
            set(visible_people_qs.filter(pk__in=item_person_ids).values_list("pk", flat=True))
            if item_person_ids
            else set()
        )
        scoped_items = [
            it
            for it in all_items
            if (it.person_id is not None and it.person_id in visible_pids)
            or (it.person_id is None and batch.created_by_id == getattr(actor, "pk", None))
        ]
        if all_items and not scoped_items and batch.created_by_id != getattr(actor, "pk", None):
            raise PermissionDenied
        all_items = scoped_items
    signed_count = sum(
        1 for it in all_items if it.item_status == ContractDispatchBatchItem.ItemStatus.SIGNED
    )
    if item_status:
        st = item_status.strip().upper()
        visible_items = [it for it in all_items if it.item_status == st]
    else:
        visible_items = all_items

    names = iam.user_display_names([batch.created_by_id] if batch.created_by_id else [])
    summary = _serialize_batch_summary(batch, names=names, signed_counts={batch.pk: signed_count})
    if not is_global_scope:
        visible_pid_set = {it.person_id for it in all_items if it.person_id is not None}
        scope_summary = dict(summary.get("confirmed_scope_summary") or {})
        raw_skipped = scope_summary.get("skipped_items")
        if isinstance(raw_skipped, list):
            scope_summary["skipped_items"] = [
                row
                for row in raw_skipped
                if isinstance(row, dict) and row.get("person_id") in visible_pid_set
            ]
        summary["confirmed_scope_summary"] = scope_summary

    can_dispatch = permits_contract_template_action(actor, "hr.dispatch_contracts")
    serialized_items: list[dict[str, Any]] = []
    for it in visible_items:
        c_details = (
            it.contract.details if it.contract_id and isinstance(it.contract.details, dict) else {}
        )
        c_state = str(c_details.get("state") or "")
        task_id = str(c_details.get("task_id") or "")
        can_url = bool(
            it.contract_id
            and task_id
            and it.item_status == ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA
            and c_state in {"launched", "signing"}
            and not _is_terminal_unsigned_contract(c_details)
        )
        can_cancel_signing = bool(
            can_dispatch
            and it.contract_id
            and it.contract.status == "ACTIVE"
            and task_id
            and c_details.get("source") != "local_onboarding_simulation"
            and not c_details.get("signed_at")
            and not c_details.get("terminal_result_conflict")
            and not _is_terminal_unsigned_contract(c_details)
            and it.item_status == ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA
            and c_state in {"launched", "signing", "launch_pending"}
        )
        can_retry = bool(
            can_dispatch
            and it.contract_id
            and it.contract.status == "ACTIVE"
            and not task_id
            and not c_details.get("terminal_result_conflict")
            and it.item_status == ContractDispatchBatchItem.ItemStatus.FAILED
            and c_state == "failed"
        )
        has_linked_source = bool(
            c_details.get("intern_retention_draft_id") or it.part_time_exception_request_id
        )
        can_rollback_source = bool(
            can_dispatch
            and it.contract_id
            and it.contract.status == "ACTIVE"
            and c_state not in SIGNED_CONTRACT_STATES
            and not c_details.get("terminal_result_conflict")
            and has_linked_source
            and it.item_status
            in {
                ContractDispatchBatchItem.ItemStatus.FAILED,
                ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW,
            }
            and (not task_id or bool(c_details.get("provider_terminal")))
        )
        serialized_items.append(
            {
                "id": it.pk,
                "person_id": it.person_id,
                "employee_no": (it.person.employee_no or "") if it.person_id else "",
                "person_name": (
                    it.person.name
                    if it.person_id
                    else str((it.resolved_fields or {}).get("员工姓名") or "")
                ),
                "onboarding_id": it.onboarding_id,
                "renewal_id": it.renewal_id,
                "intern_retention_draft_id": c_details.get("intern_retention_draft_id"),
                "part_time_exception_request_id": it.part_time_exception_request_id,
                "replaces_contract_id": c_details.get("replaces_contract_id"),
                "scene": it.scene,
                "company_id": it.company_id,
                "company_name": it.company.organization_name if it.company_id else "",
                "template_id": it.template_version.template_id if it.template_version_id else None,
                "template_name": (
                    it.template_version.template.name if it.template_version_id else ""
                ),
                "template_version_id": it.template_version_id,
                "template_version_no": (
                    it.template_version.version_no if it.template_version_id else None
                ),
                "contract_id": it.contract_id,
                "contract_state": c_state,
                "task_id": task_id,
                "item_status": it.item_status,
                "error_code": it.error_code,
                "error_message": it.error_message,
                "template_switch_reason": it.template_switch_reason,
                "can_get_signing_url": can_url,
                "can_cancel_signing": can_cancel_signing,
                "can_retry": can_retry,
                "can_rollback_source": can_rollback_source,
                "created_at": it.created_at,
                "updated_at": it.updated_at,
            }
        )

    return {**summary, "items": serialized_items}


@sensitive_variables()
def retry_contract_batch_item(
    actor,
    batch_id: int,
    item_id: int,
    *,
    converter=None,
    fadada_client=None,
    sync_execute: bool = False,
) -> dict[str, Any]:
    """对明确失败且尚未生成法大大签署任务的批量发单明细执行受控单条重试。

    严格遵守全局行锁顺序（业务归属实体 -> Contract -> BatchItem -> Batch），
    复核同人/入职/续签/外部签署人在途或已签去重，清理上一次失败尝试的 launch_attempted_at，
    严禁在事务/行锁内执行任何法大大外部 HTTP 或文件存储操作；事务提交后通过 on_commit 投递 Celery。
    """

    _require_dispatch(actor)
    _require_word_pdf_creation_enabled()
    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)
    is_global_scope = _is_global_people_scope(people_scope)

    # 先无锁读取锁定坐标并做权限校验，确保事务内严格按全局顺序加锁（杜绝 AB-BA 死锁）
    probe = (
        ContractDispatchBatchItem.objects.select_related(
            "batch", "contract", "template_version", "template_version__template"
        )
        .filter(pk=item_id, batch_id=batch_id)
        .first()
    )
    if probe is None:
        raise HttpError(404, "批量发单明细记录不存在")
    if probe.person_id is not None:
        _assert_person_visible(visible_people_qs, probe.person_id)
    elif not is_global_scope and probe.batch.created_by_id != getattr(actor, "pk", None):
        raise PermissionDenied("无权操作该外部签署人的批量发单明细")
    if probe.contract_id is None:
        raise HttpError(409, "该明细未绑定合同记录，无法重试发单")

    probe_details = (
        probe.contract.details
        if probe.contract_id and isinstance(probe.contract.details, dict)
        else {}
    )
    lock_contract_id = probe.contract_id
    lock_person_id = probe.person_id
    lock_onboarding_id = probe.onboarding_id
    lock_renewal_id = probe.renewal_id
    lock_pt_id = probe.part_time_exception_request_id
    lock_ret_id = (
        probe_details.get("intern_retention_draft_id")
        if isinstance(probe_details.get("intern_retention_draft_id"), int)
        else None
    )

    with transaction.atomic():
        # 1. 业务归属实体锁（与 dispatch_contract_batch 保持严格一致）
        if lock_person_id:
            Person.objects.select_for_update().filter(pk=lock_person_id).first()
        if lock_onboarding_id:
            PendingOnboarding.objects.select_for_update().filter(pk=lock_onboarding_id).first()
        if lock_renewal_id:
            ContractRenewal.objects.select_for_update().filter(pk=lock_renewal_id).first()
        if lock_pt_id:
            PartTimeContractExceptionRequest.objects.select_for_update().filter(
                pk=lock_pt_id
            ).first()
        locked_ret: InternRetentionContractDraft | None = None
        if lock_ret_id:
            locked_ret = (
                InternRetentionContractDraft.objects.select_for_update()
                .filter(pk=lock_ret_id)
                .first()
            )

        # 2. 先锁 EmploymentContract，再锁 ContractDispatchBatchItem（与 worker/callback 完全一致）
        contract = (
            EmploymentContract.objects.select_for_update(of=("self",))
            .filter(pk=lock_contract_id)
            .first()
        )
        if contract is None:
            raise HttpError(409, "该明细关联的合同记录不存在，无法重试发单")
        item = (
            ContractDispatchBatchItem.objects.select_for_update(of=("self",))
            .select_related("batch", "template_version", "template_version__template")
            .filter(pk=item_id, batch_id=batch_id)
            .first()
        )
        if item is None:
            raise HttpError(404, "批量发单明细记录不存在")
        if item.contract_id != contract.pk:
            raise HttpError(409, "发单明细与合同关联已变更，请刷新后重试")

        details = dict(contract.details or {})
        task_id = str(details.get("task_id") or "").strip()
        state = str(details.get("state") or "")

        if task_id:
            raise HttpError(409, "该合同已生成法大大签署任务，禁止直接重试，避免重复发单")
        if details.get("terminal_result_conflict"):
            raise HttpError(409, "该合同存在终态回调冲突，禁止直接重试发单")
        if item.item_status == ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW:
            raise HttpError(
                409,
                "该明细处于「人工复核」（可能已在法大大侧创建任务），请先在法大大后台核实，或对关联申请执行「退回原申请」",
            )
        if item.item_status != ContractDispatchBatchItem.ItemStatus.FAILED:
            raise HttpError(
                409,
                f"仅「发送失败」状态的明细允许重试发单（当前：{item.item_status}）",
            )
        if contract.status != "ACTIVE" or state != "failed":
            raise HttpError(409, "该合同当前状态不支持直接重试发单")

        # 复核留任草稿归属未指向其他新合同
        if locked_ret is not None and (
            locked_ret.status != InternRetentionContractDraft.Status.DISPATCHED
            or locked_ret.dispatched_contract_id != contract.pk
        ):
            raise HttpError(409, "关联的实习留任草稿已退回或另行发单，禁止重复重试当前失败记录")

        # 复核在途/已签去重红线（排除自身 contract/item）
        contract_type = str(details.get("contract_type") or "").strip() or (
            item.template_version.template.contract_type
            if item.template_version_id and item.template_version.template_id
            else ""
        )
        dup_err = _has_in_flight_or_signed_duplicate(
            entry_source=item.batch.entry_source,
            person_id=item.person_id,
            onboarding_id=item.onboarding_id,
            renewal_id=item.renewal_id,
            contract_type=contract_type,
            part_time_exception_request_id=item.part_time_exception_request_id,
            external_signer_identifier=str(details.get("external_signer_identifier") or ""),
            exclude_contract_id=contract.pk,
            exclude_item_id=item.pk,
        )
        if dup_err:
            raise HttpError(409, f"并发发单防重拦截：{dup_err}")

        # 彻底清理上一次明确失败尝试的中间发射状态键（含 launch_attempted_at）
        details["state"] = "launch_pending"
        for stale_key in (
            "error_code",
            "launch_reference",
            "launch_attempted_at",
            "fadada_file_id",
            "provider_status",
        ):
            details.pop(stale_key, None)
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])

        item.item_status = ContractDispatchBatchItem.ItemStatus.QUEUED
        item.error_code = ""
        item.error_message = ""
        item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
        _refresh_batch_counts(batch_id)

        audit_services.record_business_operation(
            actor=actor,
            action="contract_dispatch_batch_item.retried",
            object_type="contract_dispatch_batch_item",
            object_id=str(item.pk),
            after={
                "batch_id": batch_id,
                "contract_id": contract.pk,
                "person_id": item.person_id,
                "item_status": item.item_status,
            },
            reason="发单明确失败且无签署任务，人工触发单条重试",
        )
        if not (sync_execute or converter is not None or fadada_client is not None):
            transaction.on_commit(lambda iid=item.pk: _enqueue_dispatch_items([iid]))

    if sync_execute or converter is not None or fadada_client is not None:
        process_contract_dispatch_item(
            item_id,
            converter=converter,
            fadada_client=fadada_client,
        )

    return get_contract_batch_detail(actor, batch_id)


@sensitive_variables()
def rollback_contract_batch_item_source(
    actor,
    batch_id: int,
    item_id: int,
) -> dict[str, Any]:
    """当关联了实习留任草稿或兼职例外审批的发单明细失败/需复核时，安全回退原申请状态以解除卡死并允许重发。

    严格遵守全局行锁顺序（业务归属实体 -> Contract -> BatchItem -> Batch）。
    """

    _require_dispatch(actor)
    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)
    is_global_scope = _is_global_people_scope(people_scope)

    probe = (
        ContractDispatchBatchItem.objects.select_related("batch", "contract")
        .filter(pk=item_id, batch_id=batch_id)
        .first()
    )
    if probe is None:
        raise HttpError(404, "批量发单明细记录不存在")
    if probe.person_id is not None:
        _assert_person_visible(visible_people_qs, probe.person_id)
    elif not is_global_scope and probe.batch.created_by_id != getattr(actor, "pk", None):
        raise PermissionDenied("无权操作该外部签署人的批量发单明细")
    if probe.contract_id is None:
        raise HttpError(409, "该明细未绑定合同记录，无需回退")

    probe_details = (
        probe.contract.details
        if probe.contract_id and isinstance(probe.contract.details, dict)
        else {}
    )
    lock_contract_id = probe.contract_id
    lock_person_id = probe.person_id
    lock_pt_id = probe.part_time_exception_request_id
    lock_ret_id = (
        probe_details.get("intern_retention_draft_id")
        if isinstance(probe_details.get("intern_retention_draft_id"), int)
        else None
    )

    with transaction.atomic():
        # 1. 先按全局确定顺序锁定业务归属实体
        if lock_person_id:
            Person.objects.select_for_update().filter(pk=lock_person_id).first()
        locked_pt: PartTimeContractExceptionRequest | None = None
        if lock_pt_id:
            locked_pt = (
                PartTimeContractExceptionRequest.objects.select_for_update(of=("self",))
                .filter(pk=lock_pt_id)
                .first()
            )
        locked_ret: InternRetentionContractDraft | None = None
        if lock_ret_id:
            locked_ret = (
                InternRetentionContractDraft.objects.select_for_update(of=("self",))
                .filter(pk=lock_ret_id)
                .first()
            )

        # 2. 先锁 EmploymentContract，再锁 ContractDispatchBatchItem（与 worker/callback 完全一致）
        contract = (
            EmploymentContract.objects.select_for_update(of=("self",))
            .filter(pk=lock_contract_id)
            .first()
        )
        if contract is None:
            raise HttpError(409, "该明细关联的合同记录不存在，无需回退")
        item = (
            ContractDispatchBatchItem.objects.select_for_update(of=("self",))
            .select_related("batch")
            .filter(pk=item_id, batch_id=batch_id)
            .first()
        )
        if item is None:
            raise HttpError(404, "批量发单明细记录不存在")
        if item.contract_id != contract.pk:
            raise HttpError(409, "发单明细与合同关联已变更，请刷新后重试")

        details = dict(contract.details or {})
        task_id = str(details.get("task_id") or "").strip()
        state = str(details.get("state") or "")
        is_provider_terminal = bool(details.get("provider_terminal"))

        if contract.status != "ACTIVE":
            raise HttpError(409, "该合同记录已失效，不可重复回退原申请")
        if state in SIGNED_CONTRACT_STATES:
            raise HttpError(409, "该合同已完成签署或归档，严禁回退原申请")
        if details.get("terminal_result_conflict"):
            raise HttpError(
                409,
                "该合同存在迟到签署回调终态冲突，严禁回退原申请，请人工核查法大大后台",
            )
        if item.item_status not in {
            ContractDispatchBatchItem.ItemStatus.FAILED,
            ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW,
        }:
            raise HttpError(409, "仅「发送失败」或「待人工核对」状态的明细允许退回原申请重发")
        if task_id and not is_provider_terminal:
            raise HttpError(409, "该明细已存在在途法大大签署任务，严禁回退原申请")

        retention_draft_id = details.get("intern_retention_draft_id")
        part_time_req_id = item.part_time_exception_request_id
        if not retention_draft_id and not part_time_req_id:
            raise HttpError(422, "该明细未关联实习留任核定或兼职合同审批单，不支持回退原申请")

        rolled_any = False
        if isinstance(retention_draft_id, int):
            draft = (
                locked_ret
                if locked_ret is not None and locked_ret.pk == retention_draft_id
                else InternRetentionContractDraft.objects.select_for_update(of=("self",))
                .filter(pk=retention_draft_id)
                .first()
            )
            if (
                draft is not None
                and draft.status == InternRetentionContractDraft.Status.DISPATCHED
                and draft.dispatched_contract_id == contract.pk
            ):
                draft.status = InternRetentionContractDraft.Status.READY
                draft.dispatch_batch = None
                draft.dispatched_contract = None
                draft.updated_by = actor
                draft.save(
                    update_fields=[
                        "status",
                        "dispatch_batch",
                        "dispatched_contract",
                        "updated_by",
                        "updated_at",
                    ]
                )
                rolled_any = True
                audit_services.record_business_operation(
                    actor=actor,
                    action="intern_retention_draft.rolled_back",
                    object_type="intern_retention_draft",
                    object_id=str(draft.pk),
                    after={
                        "person_id": draft.person_id,
                        "status": draft.status,
                        "attendance_source": draft.attendance_source,
                    },
                    reason="批量发单失败，安全退回为待发单（READY）状态以支持重新发单",
                )

        if part_time_req_id:
            pt_req = (
                locked_pt
                if locked_pt is not None and locked_pt.pk == part_time_req_id
                else PartTimeContractExceptionRequest.objects.select_for_update(of=("self",))
                .filter(pk=part_time_req_id)
                .first()
            )
            if (
                pt_req is not None
                and pt_req.status == PartTimeContractExceptionRequest.Status.DISPATCHED
                and pt_req.dispatched_contract_id == contract.pk
            ):
                pt_req.status = PartTimeContractExceptionRequest.Status.APPROVED
                pt_req.dispatched_contract = None
                pt_req.save(update_fields=["status", "dispatched_contract", "updated_at"])
                rolled_any = True
                audit_services.record_business_operation(
                    actor=actor,
                    action="part_time_exception.rolled_back",
                    object_type="part_time_exception_request",
                    object_id=str(pt_req.pk),
                    after={
                        "project_id": pt_req.project_id,
                        "status": pt_req.status,
                        "company_id": pt_req.company_id,
                        "has_external_subject": bool(pt_req.external_subject_id),
                    },
                    reason="批量发单失败，安全退回为已批准待发单（APPROVED）状态以支持重新发单",
                )

        if not rolled_any:
            raise HttpError(409, "关联的原申请单当前不在「已转批量发单」状态，无需重复退回")

        details["state"] = "cancelled"
        details["cancelled_reason"] = "发单失败退回原申请重发"
        contract.status = "INACTIVE"
        contract.details = details
        contract.save(update_fields=["status", "details", "updated_at"])

        item.item_status = ContractDispatchBatchItem.ItemStatus.SKIPPED
        item.error_code = "SOURCE_ROLLED_BACK"
        item.error_message = "已安全退回原申请单，可重新发起批量发送"
        item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
        _refresh_batch_counts(batch_id)

    return get_contract_batch_detail(actor, batch_id)


# ---------------------------------------------------------------------------
# 两段式执行器（Stage A 纯准备可重试 / Stage B 单次发射绝不重试）
# ---------------------------------------------------------------------------


def _build_fadada_create_payload(
    *,
    contract: EmploymentContract,
    item: ContractDispatchBatchItem,
    entity_cfg: ContractSigningEntityConfig,
    version: ContractTemplateVersion,
    file_id: str,
    anchor_positions: dict[str, list[dict[str, Any]]],
    page_count: int,
    page_size: tuple[float, float],
    launch_reference: str,
) -> tuple[dict[str, Any], bool]:
    anchors = normalize_sign_anchors(version.sign_anchors_snapshot or version.template.sign_anchors)
    resolved = item.resolved_fields if isinstance(item.resolved_fields, dict) else {}
    employee_name = str(
        resolved.get("员工姓名") or (item.person.name if item.person_id else "")
    ).strip()
    employee_mobile = str(resolved.get("手机号") or "").strip()

    doc_fields: list[dict[str, Any]] = []
    employee_fields: list[dict[str, Any]] = []
    corp_fields: list[dict[str, Any]] = []

    for anchor_key in ("person_sign", "person_date", "corp_seal", "corp_date"):
        cfg = anchors[anchor_key]
        kw = cfg["keyword"]
        hits = anchor_positions.get(kw) or []
        match_mode = str(cfg.get("match_mode") or "all").lower()
        selected_hits = (
            hits[:1] if match_mode == "first" else (hits[-1:] if match_mode == "last" else hits)
        )
        offset_x = float(cfg.get("offset_x") or 0)
        offset_y = float(cfg.get("offset_y") or 0)
        field_type = str(cfg.get("field_type") or anchor_key)
        field_label = str(cfg.get("label") or anchor_key).strip() or anchor_key
        order_no = int(cfg.get("order_no") or (1 if anchor_key.startswith("person_") else 2))

        for hit_idx, hit in enumerate(selected_hits, start=1):
            field_id = f"{anchor_key}_{hit_idx}"
            field_name = field_label if len(selected_hits) == 1 else f"{field_label}{hit_idx}"
            doc_fields.append(
                {
                    "fieldId": field_id,
                    "fieldName": field_name,
                    "fieldType": field_type,
                    "position": {
                        "positionMode": "pixel",
                        "positionPageNo": int(hit["pageNo"]),
                        "positionX": round(float(hit["x"]) + offset_x, 2),
                        "positionY": round(float(hit["y"]) + offset_y, 2),
                    },
                }
            )
            sign_field_ref: dict[str, Any] = {
                "fieldDocId": "1",
                "fieldId": field_id,
            }
            if anchor_key == "corp_seal":
                sign_field_ref["sealId"] = entity_cfg.default_seal_id
            if order_no == 1:
                employee_fields.append(sign_field_ref)
            else:
                corp_fields.append(sign_field_ref)

    # Dynamic cross-page seal (TC-07)
    cross_page_seal_applied = False
    if version.enable_cross_page_seal_snapshot:
        if page_count >= 2:
            seal_id = (entity_cfg.cross_page_seal_id or "").strip() or entity_cfg.default_seal_id
            cp_cfg = version.cross_page_seal_config_snapshot or {}
            y_ratio = float(cp_cfg.get("position_y_ratio", 0.5))
            page_w, page_h = page_size
            doc_fields.append(
                {
                    "fieldId": "corp_seal_cross_page_1",
                    "fieldName": "企业骑缝章",
                    "fieldType": "corp_seal_cross_page",
                    "position": {
                        "positionMode": "pixel",
                        "positionPageNo": 1,
                        "positionX": round(max(10.0, page_w - 20.0), 2),
                        "positionY": round(page_h * y_ratio, 2),
                    },
                }
            )
            corp_fields.append(
                {
                    "fieldDocId": "1",
                    "fieldId": "corp_seal_cross_page_1",
                    "sealId": seal_id,
                }
            )
            cross_page_seal_applied = True
        else:
            logger.info(
                "contract_cross_page_seal_skipped contract_id=%s item_id=%s page_count=%s",
                contract.pk,
                item.pk,
                page_count,
            )

    subject = f"{version.template.name}-{employee_name}"[:100]
    payload: dict[str, Any] = {
        "signTaskSubject": subject,
        "initiator": {
            "idType": "corp",
            "openId": entity_cfg.fadada_corp_open_id,
        },
        "signInOrder": True,
        "autoStart": True,
        "autoFinish": True,
        "transReferenceId": launch_reference,
        "docs": [
            {
                "docId": "1",
                "docName": f"{version.template.name}.pdf",
                "docFileId": file_id,
                "docFields": doc_fields,
            }
        ],
        "actors": [
            {
                "actor": {
                    "actorId": "employee",
                    "actorType": "person",
                    "actorName": employee_name,
                    "permissions": ["sign"],
                    "notification": {
                        "sendNotification": True,
                        "notifyWay": "mobile",
                        "notifyAddress": employee_mobile,
                    },
                },
                "signFields": employee_fields,
                "signConfigInfo": {
                    "orderNo": 1,
                },
            },
            {
                "actor": {
                    "actorId": "company",
                    "actorType": "corp",
                    "actorOpenId": entity_cfg.fadada_corp_open_id,
                    "actorName": entity_cfg.company.organization_name,
                    "permissions": ["sign"],
                },
                "signFields": corp_fields,
                "signConfigInfo": {
                    "orderNo": 2,
                    "freeLogin": True,
                },
            },
        ],
    }
    return payload, cross_page_seal_applied


class StageARetryableError(RuntimeError):
    """Raised ONLY in Stage A (before /sign-task/create) so Celery can backoff-retry 10s/30s/90s."""


@sensitive_variables()
def process_contract_dispatch_item(
    item_id: int,
    *,
    converter=None,
    fadada_client=None,
) -> dict[str, Any]:
    """Execute Stage A (idempotent prepare) and Stage B (single-shot create_task, never retry)."""

    item = (
        ContractDispatchBatchItem.objects.select_related(
            "batch",
            "person",
            "company",
            "template_version",
            "template_version__template",
            "contract",
        )
        .filter(pk=item_id)
        .first()
    )
    if item is None or item.contract_id is None or item.template_version_id is None:
        return {"status": "missing"}
    if item.item_status not in {
        ContractDispatchBatchItem.ItemStatus.QUEUED,
        ContractDispatchBatchItem.ItemStatus.RENDERING,
    }:
        return {"status": "ignored", "item_status": item.item_status}

    contract = item.contract
    c_details = contract.details if isinstance(contract.details, dict) else {}
    if c_details.get("task_id"):
        return {"status": "already_launched", "task_id": c_details["task_id"]}
    # Worker 崩溃/OOM 重投防双发：上次已进入 launching 或记录过 launch_attempted_at，绝不再发起
    if c_details.get("state") == "launching" or c_details.get("launch_attempted_at"):
        _mark_item_needs_review(
            item.pk,
            contract.pk,
            item.batch_id,
            item.person_id,
            error_code="FADADA_LAUNCH_REDELIVERED",
            error_message=(
                "上次调用法大大创建签署任务时进程异常中断，已拦截重复发起并转入待核对，"
                "请先在法大大后台核实后再决定认领或重发"
            ),
        )
        return {"status": "needs_review", "error_code": "FADADA_LAUNCH_REDELIVERED"}

    entity_cfg = (
        ContractSigningEntityConfig.objects.select_related("company")
        .filter(pk=item.signing_entity_config_id, is_enabled=True, silent_sign_enabled=True)
        .first()
    )
    if entity_cfg is None:
        _mark_item_failed(
            item.pk,
            contract.pk,
            item.batch_id,
            error_code="ENTITY_CONFIG_INVALID",
            error_message="签约主体电子签配置已失效或未启用静默签",
        )
        return {"status": "failed", "error_code": "ENTITY_CONFIG_INVALID"}

    # Transition to RENDERING
    ContractDispatchBatchItem.objects.filter(
        pk=item.pk, item_status=ContractDispatchBatchItem.ItemStatus.QUEUED
    ).update(item_status=ContractDispatchBatchItem.ItemStatus.RENDERING, updated_at=timezone.now())

    # ---------------- Stage A: Pure idempotent preparation ----------------
    version = item.template_version
    try:
        try:
            try:
                with default_storage.open(version.source_file_path, "rb") as fh:
                    source_bytes = fh.read()
            except integration_services.STORAGE_IO_ERRORS:
                _mark_item_failed(
                    item.pk,
                    contract.pk,
                    item.batch_id,
                    error_code="TEMPLATE_READ_FAILED",
                    error_message=(
                        "合同模板 Word 底稿读取失败，可能为文件不存在或存储暂不可用，请核对后重试"
                    ),
                )
                return {"status": "failed", "error_code": "TEMPLATE_READ_FAILED"}
            sig_ok, sig_err = validate_template_fixed_company_consistency(
                version,
                expected_company_id=entity_cfg.company_id,
                expected_company_name=entity_cfg.company.organization_name,
                docx_bytes=source_bytes,
            )
            if not sig_ok:
                _mark_item_failed(
                    item.pk,
                    contract.pk,
                    item.batch_id,
                    error_code="SIGNATURE_COMPANY_MISMATCH",
                    error_message=sig_err,
                )
                return {"status": "failed", "error_code": "SIGNATURE_COMPANY_MISMATCH"}
            filled_docx = render_docx_bytes(source_bytes, item.resolved_fields or {})
            pdf_bytes, page_count, page_size = convert_docx_to_pdf(filled_docx, converter=converter)
        except ContractRenderError as exc:
            if exc.code in {"PDF_CONVERT_TIMEOUT", "PREVIEW_BUSY"}:
                raise StageARetryableError(exc.message) from None
            _mark_item_failed(
                item.pk,
                contract.pk,
                item.batch_id,
                error_code=exc.code,
                error_message=exc.message,
            )
            return {"status": "failed", "error_code": exc.code}
        except integration_services.STORAGE_IO_ERRORS:
            _mark_item_failed(
                item.pk,
                contract.pk,
                item.batch_id,
                error_code="RENDER_TEMP_IO_FAILED",
                error_message="合同 PDF 渲染临时文件读写失败，请核对渲染服务与临时目录后重试",
            )
            return {"status": "failed", "error_code": "RENDER_TEMP_IO_FAILED"}

        anchors = normalize_sign_anchors(
            version.sign_anchors_snapshot or version.template.sign_anchors
        )
        anchor_keywords = [cfg["keyword"] for cfg in anchors.values()]
        try:
            prep = integration_services.fadada_upload_and_query_keywords(
                pdf_bytes=pdf_bytes,
                file_name=f"{version.template.code}_v{version.version_no}.pdf",
                keywords=anchor_keywords,
                client=fadada_client,
            )
        except integration_services.FadadaWordPdfError as exc:
            if exc.retryable:
                raise StageARetryableError(exc.message) from None
            _mark_item_failed(
                item.pk,
                contract.pk,
                item.batch_id,
                error_code=exc.code,
                error_message=exc.message,
            )
            return {"status": "failed", "error_code": exc.code}
    except StageARetryableError:
        raise
    except Exception as exc:
        logger.warning(
            "contract_stage_a_unexpected_error item_id=%s error_type=%s",
            item.pk,
            type(exc).__name__,
            exc_info=True,
        )
        _mark_item_failed(
            item.pk,
            contract.pk,
            item.batch_id,
            error_code="STAGE_A_UNEXPECTED_ERROR",
            error_message="合同准备阶段发生未预期错误，请核对合同模板和渲染服务后重试",
        )
        return {"status": "failed", "error_code": "STAGE_A_UNEXPECTED_ERROR"}

    file_id = prep["file_id"]
    positions = prep["positions"]
    missing_anchors = [
        f"{cfg.get('label') or key}（{cfg['keyword']}）"
        for key, cfg in anchors.items()
        if len(positions.get(cfg["keyword"]) or []) < 1
    ]
    if missing_anchors:
        # 0 hits -> FAILED immediately; DO NOT call /sign-task/create (0 quota consumed)
        _mark_item_failed(
            item.pk,
            contract.pk,
            item.batch_id,
            error_code="ANCHOR_NOT_FOUND",
            error_message=f"法大大未能在 PDF 中找到必需签章锚点：{'、'.join(missing_anchors)}",
        )
        return {"status": "failed", "error_code": "ANCHOR_NOT_FOUND"}

    # ---------------- Stage B: Single-shot /sign-task/create (NEVER auto-retry) ----------------
    redelivered_during_launch = False
    with transaction.atomic():
        locked_contract = EmploymentContract.objects.select_for_update(of=("self",)).get(
            pk=contract.pk
        )
        locked_item = ContractDispatchBatchItem.objects.select_for_update(of=("self",)).get(
            pk=item.pk
        )
        locked_details = (
            dict(locked_contract.details) if isinstance(locked_contract.details, dict) else {}
        )
        if locked_details.get("task_id"):
            return {"status": "already_launched", "task_id": locked_details["task_id"]}
        locked_state = str(locked_details.get("state") or "")
        if locked_state == "launching" or locked_details.get("launch_attempted_at"):
            redelivered_during_launch = True
        elif locked_state != "launch_pending":
            return {"status": "already_processed", "state": locked_state}
        else:
            launch_reference = str(locked_details.get("launch_reference") or uuid4().hex)
            create_payload, cross_page_seal_applied = _build_fadada_create_payload(
                contract=locked_contract,
                item=locked_item,
                entity_cfg=entity_cfg,
                version=version,
                file_id=file_id,
                anchor_positions=positions,
                page_count=page_count,
                page_size=page_size,
                launch_reference=launch_reference,
            )
            locked_details.update(
                state="launching",
                launch_reference=launch_reference,
                fadada_file_id=file_id,
                page_count=page_count,
                cross_page_seal_applied=cross_page_seal_applied,
                launch_attempted_at=timezone.now().isoformat(),
            )
            locked_contract.details = locked_details
            locked_contract.save(update_fields=["details", "updated_at"])

    if redelivered_during_launch:
        _mark_item_needs_review(
            item.pk,
            contract.pk,
            item.batch_id,
            item.person_id,
            error_code="FADADA_LAUNCH_REDELIVERED",
            error_message=(
                "上次调用法大大创建签署任务时进程异常中断，已拦截重复发起并转入待核对，"
                "请先在法大大后台核实后再决定认领或重发"
            ),
        )
        return {"status": "needs_review", "error_code": "FADADA_LAUNCH_REDELIVERED"}

    # Execute /sign-task/create outside transaction; NEVER auto-retry on any error
    try:
        created = integration_services.fadada_create_word_pdf_sign_task(
            create_payload,
            client=fadada_client,
        )
    except integration_services.FadadaWordPdfError as exc:
        if exc.outcome_unknown:
            _mark_item_needs_review(
                item.pk,
                contract.pk,
                item.batch_id,
                item.person_id,
                error_code=exc.code,
                error_message=exc.message,
            )
            return {"status": "needs_review", "error_code": exc.code}
        _mark_item_failed(
            item.pk,
            contract.pk,
            item.batch_id,
            error_code=exc.code,
            error_message=exc.message,
        )
        return {"status": "failed", "error_code": exc.code}
    except Exception:
        _mark_item_needs_review(
            item.pk,
            contract.pk,
            item.batch_id,
            item.person_id,
            error_code="FADADA_CREATE_UNKNOWN",
            error_message="调用法大大创建签署任务时发生未知异常，已停止自动重发，请人工核对",
        )
        return {"status": "needs_review", "error_code": "FADADA_CREATE_UNKNOWN"}

    sign_task_id = created["sign_task_id"]
    now = timezone.now()
    with transaction.atomic():
        locked_contract = EmploymentContract.objects.select_for_update(of=("self",)).get(
            pk=contract.pk
        )
        locked_item = ContractDispatchBatchItem.objects.select_for_update(of=("self",)).get(
            pk=item.pk
        )
        next_details = dict(locked_contract.details or {})
        next_details.update(
            task_id=sign_task_id,
            state="launched",
            provider_status=created.get("raw_status") or "launched",
            launched_at=now.isoformat(),
        )
        locked_contract.details = next_details
        locked_contract.next_followup_at = now + FOLLOWUP_INTERVAL
        locked_contract.save(update_fields=["details", "next_followup_at", "updated_at"])

        locked_item.item_status = ContractDispatchBatchItem.ItemStatus.SENT_TO_FADADA
        locked_item.error_code = ""
        locked_item.error_message = ""
        locked_item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
        renewal_id = next_details.get("renewal_id")
        if isinstance(renewal_id, int):
            linked_renewal = (
                ContractRenewal.objects.select_for_update(of=("self",))
                .filter(pk=renewal_id)
                .first()
            )
            if linked_renewal is not None:
                _advance_renewal_to_signing(
                    linked_renewal,
                    locked_contract,
                    signing_task_status=str(next_details.get("provider_status") or "launched"),
                    expected_round_no=(
                        next_details.get("renewal_round_no")
                        if isinstance(next_details.get("renewal_round_no"), int)
                        else None
                    ),
                )
        _refresh_batch_counts(item.batch_id)
        audit_services.record_business_operation(
            actor=None,
            action="employment_contract.word_pdf_launched",
            object_type="employment_contract",
            object_id=str(locked_contract.pk),
            after={
                "batch_id": item.batch_id,
                "person_id": item.person_id,
                "has_task": True,
                "cross_page_seal_applied": cross_page_seal_applied,
            },
        )
    return {
        "status": "sent",
        "task_id": sign_task_id,
        "cross_page_seal_applied": cross_page_seal_applied,
    }


def mark_contract_dispatch_item_stage_a_failed(
    item_id: int,
    *,
    error_code: str,
    error_message: str,
) -> None:
    """Cleanup helper called when Stage A exhausts Celery retries so no RENDERING zombie remains."""

    item = ContractDispatchBatchItem.objects.select_related("contract").filter(pk=item_id).first()
    if item is None or item.contract_id is None:
        return
    if item.item_status not in {
        ContractDispatchBatchItem.ItemStatus.QUEUED,
        ContractDispatchBatchItem.ItemStatus.RENDERING,
    }:
        return
    c_details = item.contract.details if isinstance(item.contract.details, dict) else {}
    if c_details.get("task_id") or c_details.get("state") == "launching":
        return
    _mark_item_failed(
        item.pk,
        item.contract_id,
        item.batch_id,
        error_code=error_code,
        error_message=error_message,
    )


def _mark_item_failed(
    item_id: int,
    contract_id: int,
    batch_id: int,
    *,
    error_code: str,
    error_message: str,
) -> None:
    with transaction.atomic():
        contract = EmploymentContract.objects.select_for_update(of=("self",)).get(pk=contract_id)
        item = ContractDispatchBatchItem.objects.select_for_update(of=("self",)).get(pk=item_id)
        details = dict(contract.details or {})
        details.update(state="failed", error_code=error_code)
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])

        item.item_status = ContractDispatchBatchItem.ItemStatus.FAILED
        item.error_code = error_code[:64]
        item.error_message = error_message[:500]
        item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
        _refresh_batch_counts(batch_id)
        audit_services.record_business_operation(
            actor=None,
            action="employment_contract.word_pdf_failed",
            object_type="employment_contract",
            object_id=str(contract.pk),
            after={"batch_id": batch_id, "error_code": error_code},
        )


def _mark_item_needs_review(
    item_id: int,
    contract_id: int,
    batch_id: int,
    person_id: int | None,
    *,
    error_code: str,
    error_message: str,
) -> None:
    with transaction.atomic():
        contract = EmploymentContract.objects.select_for_update(of=("self",)).get(pk=contract_id)
        item = ContractDispatchBatchItem.objects.select_for_update(of=("self",)).get(pk=item_id)
        details = dict(contract.details or {})
        details.update(state="needs_review", error_code=error_code)
        contract.details = details
        contract.save(update_fields=["details", "updated_at"])

        item.item_status = ContractDispatchBatchItem.ItemStatus.NEEDS_REVIEW
        item.error_code = error_code[:64]
        item.error_message = error_message[:500]
        item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
        _refresh_batch_counts(batch_id)
        audit_services.record_business_operation(
            actor=None,
            action="employment_contract.word_pdf_needs_review",
            object_type="employment_contract",
            object_id=str(contract.pk),
            after={"batch_id": batch_id, "person_id": person_id, "error_code": error_code},
        )
    integration_services.notify_contract_needs_review(
        contract_id=contract_id,
        batch_id=batch_id,
        person_id=person_id,
        error_code=error_code,
    )


# ---------------------------------------------------------------------------
# 回调与 5 分钟轮询归档闭环
# ---------------------------------------------------------------------------


SIGNED_TASK_STATUSES = frozenset({"task_finished", "sign_completed", "finished"})
CLAIM_IDENTITY_MISMATCH = "FADADA_CLAIM_IDENTITY_MISMATCH"


def _extract_task_status(detail: dict[str, Any]) -> str:
    return (
        str(detail.get("signTaskStatus") or detail.get("taskStatus") or detail.get("status") or "")
        .strip()
        .lower()
    )


TERMINAL_UNSIGNED_CONFLICT_STATES = frozenset({"revoked", "terminated", "cancelled", "abolished"})


def _is_terminal_unsigned_contract(details: dict[str, Any]) -> bool:
    return (
        details.get("provider_terminal") is True
        or str(details.get("state") or "") in TERMINAL_UNSIGNED_CONFLICT_STATES
    )


def _record_terminal_conflict_locked(
    locked: EmploymentContract,
    *,
    provider_status: str,
    signed_at_iso: str,
    contract_number: str = "",
) -> None:
    details = dict(locked.details or {})
    details["terminal_result_conflict"] = True
    details["conflicting_signed_evidence"] = {
        "signed_at": signed_at_iso,
        "contract_number": contract_number or None,
        "provider_status": provider_status,
        "observed_at": timezone.now().isoformat(),
    }
    locked.details = details
    locked.next_followup_at = None
    locked.save(update_fields=["details", "next_followup_at", "updated_at"])
    audit_services.record_business_operation(
        actor=None,
        action="employment_contract.word_pdf_needs_review",
        object_type="employment_contract",
        object_id=str(locked.pk),
        after={
            "person_id": details.get("person_id"),
            "error_code": "TERMINAL_RESULT_CONFLICT",
        },
    )


def _advance_renewal_to_signing(
    renewal: ContractRenewal,
    contract: EmploymentContract,
    *,
    signing_task_status: str = "launch_pending",
    expected_round_no: int | None = None,
) -> None:
    """Advance renewal stage 待发放合同 -> 签署中 when a 2.18.0 contract enters launch/signing."""

    if renewal.status != "ACTIVE":
        return
    contract_details = contract.details if isinstance(contract.details, dict) else {}
    if is_main_contract(contract_details) is False:
        return
    r_det = dict(renewal.details or {})
    contract_person_id = contract_details.get("person_id")
    renewal_person_id = record_person_id(r_det)
    if (
        not isinstance(contract_person_id, int)
        or renewal_person_id is None
        or renewal_person_id != contract_person_id
    ):
        return
    current_stage = r_det.get("stage")
    if (
        current_stage in {"不续签", "已完成", "已撤销"}
        or r_det.get("non_renewal_request")
        or r_det.get("cancelled_at")
    ):
        return
    if expected_round_no is not None and renewal_round(r_det) != expected_round_no:
        return
    if current_stage == "待发放合同":
        r_det.update(
            {
                "stage": "签署中",
                "stage_entered_at": timezone.now().isoformat(),
                "record_version": record_version(r_det) + 1,
                "new_contract_id": contract.pk,
                "signing_task_status": signing_task_status,
                "file_state": "待归档",
            }
        )
        renewal.details = r_det
        renewal.save(update_fields=["details", "updated_at"])
    elif current_stage == "签署中" and r_det.get("new_contract_id") in (None, contract.pk):
        changed = False
        if r_det.get("new_contract_id") != contract.pk:
            r_det["new_contract_id"] = contract.pk
            changed = True
        if signing_task_status and r_det.get("signing_task_status") != signing_task_status:
            r_det["signing_task_status"] = signing_task_status
            changed = True
        if changed:
            renewal.details = r_det
            renewal.save(update_fields=["details", "updated_at"])


def _renewal_superseded_by_resignation(renewal: ContractRenewal, person: Person) -> bool:
    """Return True if an applied resignation covers/follows this renewal (including post-rehire)."""

    if person.status != "ACTIVE" or person.employment_status == Person.EmploymentStatus.LEFT:
        return True
    renewal_anchor_date = timezone.localtime(renewal.created_at, ZoneInfo("Asia/Shanghai")).date()
    return Resignation.objects.filter(
        person_id=person.pk,
        status="APPLIED",
        last_working_date__gte=renewal_anchor_date,
    ).exists()


def _advance_renewal_on_signed(
    renewal: ContractRenewal,
    contract: EmploymentContract,
    *,
    person: Person | None,
) -> None:
    """Advance renewal stage to 已完成 + 已归档 while respecting terminal/rehire guards."""

    if renewal.status != "ACTIVE":
        return
    details = contract.details if isinstance(contract.details, dict) else {}
    if is_main_contract(details) is False:
        return
    if details.get("terminal_result_conflict") is True or _is_terminal_unsigned_contract(details):
        return
    r_det = dict(renewal.details or {})
    contract_person_id = details.get("person_id")
    renewal_person_id = record_person_id(r_det)
    if (
        not isinstance(contract_person_id, int)
        or renewal_person_id is None
        or renewal_person_id != contract_person_id
    ):
        return
    current_stage = r_det.get("stage")
    if (
        current_stage in {"不续签", "已撤销"}
        or r_det.get("non_renewal_request")
        or r_det.get("cancelled_at")
    ):
        return
    expected_round = details.get("renewal_round_no")
    if isinstance(expected_round, int) and renewal_round(r_det) != expected_round:
        return
    if person is not None and _renewal_superseded_by_resignation(renewal, person):
        return

    file_state = "已归档" if details.get("pdf_path") else "待归档"
    if current_stage in {"待发放合同", "签署中", "待人事办理", "人事办理中"}:
        r_det.update(
            {
                "stage": "已完成",
                "decision": "已完成",
                "record_version": record_version(r_det) + 1,
                "new_contract_id": contract.pk,
                "signed_at": details.get("signed_at"),
                "contract_completed_at": details.get("signed_at"),
                "file_state": file_state,
                "signing_task_status": details.get("provider_status") or "finished",
                "assignee_name": None,
                "assignee_kind": None,
            }
        )
        if details.get("contract_number"):
            r_det["contract_number"] = details["contract_number"]
        signing_co = details.get("signing_company") or details.get("affiliation")
        if signing_co:
            r_det["signing_company"] = signing_co
        renewal.details = r_det
        renewal.save(update_fields=["details", "updated_at"])
    elif (
        current_stage == "已完成"
        and r_det.get("new_contract_id") == contract.pk
        and file_state == "已归档"
        and r_det.get("file_state") != "已归档"
    ):
        r_det["file_state"] = "已归档"
        renewal.details = r_det
        renewal.save(update_fields=["details", "updated_at"])


def _advance_linked_business_state_on_signed(contract: EmploymentContract) -> None:
    """Safely advance onboarding or renewal state on archived signature."""

    details = contract.details if isinstance(contract.details, dict) else {}
    person_id = details.get("person_id")
    person = (
        Person.objects.select_for_update(of=("self",)).filter(pk=person_id).first()
        if isinstance(person_id, int)
        else None
    )

    onboarding_id = details.get("onboarding_id")
    if isinstance(onboarding_id, int):
        case = (
            PendingOnboarding.objects.select_for_update(of=("self",))
            .filter(pk=onboarding_id, status="ACTIVE")
            .first()
        )
        if contract.render_mode == "external_claimed" and (
            case is None or person is None or case.person_id != person.pk
        ):
            return
        if case is not None:
            c_det = dict(case.details or {})
            is_main = is_main_contract(details) is not False
            is_latest_case = (
                person is None
                or not PendingOnboarding.objects.filter(
                    person_id=person.pk, status="ACTIVE", pk__gt=case.pk
                ).exists()
            )
            if (
                is_main
                and is_latest_case
                and not c_det.get("local_exit")
                and not (c_det.get("local_account") or {}).get("abandoned_at")
            ):
                if c_det.get("direct_contract_status") != "signed":
                    c_det["direct_contract_status"] = "signed"
                    case.details = c_det
                    case.save(update_fields=["details", "updated_at"])
                if person is not None:
                    if (
                        person.status == "ACTIVE"
                        and person.employment_status == Person.EmploymentStatus.PENDING_ONBOARDING
                    ):
                        person.employment_status = Person.EmploymentStatus.EMPLOYED
                        person.save(update_fields=["employment_status", "updated_at"])
                        audit_services.record_business_operation(
                            actor=None,
                            action="onboarding.word_pdf_signature_applied",
                            object_type="pending_onboarding",
                            object_id=case.pk,
                            before={
                                "employment_status": Person.EmploymentStatus.PENDING_ONBOARDING
                            },
                            after={
                                "employment_status": Person.EmploymentStatus.EMPLOYED,
                                "contract_id": contract.pk,
                                "person_id": person.pk,
                            },
                        )
                    elif person.employment_status in {
                        Person.EmploymentStatus.LEAVING,
                        Person.EmploymentStatus.LEFT,
                    }:
                        apply_late_signature_exit(
                            contract,
                            person_id=person.pk,
                            reason="合同延迟签署归档，按已生效离职事实联动终止主合同",
                        )
            elif person is not None and person.employment_status in {
                Person.EmploymentStatus.LEAVING,
                Person.EmploymentStatus.LEFT,
            }:
                apply_late_signature_exit(
                    contract,
                    person_id=person.pk,
                    reason="合同延迟签署归档，按已生效离职事实联动终止主合同",
                )

    renewal_id = details.get("renewal_id")
    if isinstance(renewal_id, int):
        renewal = (
            ContractRenewal.objects.select_for_update(of=("self",)).filter(pk=renewal_id).first()
        )
        if renewal is not None:
            _advance_renewal_on_signed(renewal, contract, person=person)
        if person is not None and not isinstance(onboarding_id, int):
            apply_late_signature_exit(
                contract,
                person_id=person.pk,
                reason="离职生效后收到续签迟到签署结果，按对应任职离职生效日结束合同执行",
            )

    # TC-24 (§6.3): 新旧主合同无缝衔接 — 仅更新被关联的原主合同，绝不联动终止保密/竞业等附属协议
    replaces_id = details.get("replaces_contract_id")
    if (
        isinstance(replaces_id, int)
        and replaces_id != contract.pk
        and is_main_contract(details) is True
    ):
        terms = details.get("terms") if isinstance(details.get("terms"), dict) else {}
        new_starts_on = _parse_date_flexible(terms.get("starts_on"))
        if new_starts_on is not None:
            old_contract = (
                EmploymentContract.objects.select_for_update(of=("self",))
                .filter(pk=replaces_id, status="ACTIVE")
                .first()
            )
            if old_contract is not None:
                old_det = dict(old_contract.details or {})
                old_pid = old_det.get("person_id")
                if (
                    isinstance(person_id, int)
                    and (old_pid == person_id or str(old_pid) == str(person_id))
                    and is_main_contract(old_det) is True
                ):
                    old_terms = dict(old_det.get("terms") or {})
                    old_starts = _parse_date_flexible(old_terms.get("starts_on"))
                    old_ends = _parse_date_flexible(old_terms.get("ends_on"))
                    if (old_ends is None or new_starts_on <= old_ends) and (
                        old_starts is None or new_starts_on > old_starts
                    ):
                        old_terms["replacement_effective_on"] = new_starts_on.isoformat()
                        old_terms["revision"] = int(old_terms.get("revision") or 0) + 1
                        old_det["terms"] = old_terms
                        old_det["replaced_by_contract_id"] = contract.pk
                        old_contract.details = old_det
                        old_contract.save(update_fields=["details", "updated_at"])
                        audit_services.record_business_operation(
                            actor=None,
                            action="employment_contract.superseded_by_replacement",
                            object_type="employment_contract",
                            object_id=str(old_contract.pk),
                            after={
                                "person_id": person_id,
                                "effective_on": new_starts_on.isoformat(),
                            },
                        )

    # 跨公司换签/解除协议签完归档：仅更新被解除的那份原主合同终止生效日，绝不触碰保密协议
    terminates_id = details.get("terminates_contract_id")
    if (
        isinstance(terminates_id, int)
        and terminates_id != contract.pk
        and str(details.get("contract_category") or "").upper() == "TERMINATION"
    ):
        term_eff = _parse_date_flexible(details.get("termination_effective_on"))
        if term_eff is not None:
            old_contract = (
                EmploymentContract.objects.select_for_update(of=("self",))
                .filter(pk=terminates_id, status="ACTIVE")
                .first()
            )
            if old_contract is not None:
                old_det = dict(old_contract.details or {})
                old_pid = old_det.get("person_id")
                if (
                    isinstance(person_id, int)
                    and (old_pid == person_id or str(old_pid) == str(person_id))
                    and is_main_contract(old_det) is True
                ):
                    old_terms = dict(old_det.get("terms") or {})
                    old_ends = _parse_date_flexible(old_terms.get("ends_on"))
                    if old_ends is None or term_eff <= old_ends:
                        old_terms["termination_effective_on"] = term_eff.isoformat()
                        old_terms["termination_source"] = "cross_company_termination"
                        old_terms["revision"] = int(old_terms.get("revision") or 0) + 1
                        old_det["terms"] = old_terms
                        old_det["terminated_by_contract_id"] = contract.pk
                        old_contract.details = old_det
                        old_contract.save(update_fields=["details", "updated_at"])
                        audit_services.record_business_operation(
                            actor=None,
                            action="employment_contract.terminated_by_agreement",
                            object_type="employment_contract",
                            object_id=str(old_contract.pk),
                            after={
                                "person_id": person_id,
                                "termination_effective_on": term_eff.isoformat(),
                                "termination_source": "cross_company_termination",
                            },
                        )

    # TC-19: 离职确认单双签完成后，事务提交后自动评估离职证明双条件触发（严禁事务内做 I/O）
    if (
        isinstance(person_id, int)
        and str(details.get("contract_category") or "").upper() == "RESIGNATION_CONFIRMATION"
    ):
        from .certificate_dispatch import evaluate_resignation_certificate_readiness

        pid_for_cert = int(person_id)

        def _safe_eval_resign_cert() -> None:
            try:
                evaluate_resignation_certificate_readiness(pid_for_cert)
            except Exception:
                logger.warning(
                    "resignation_cert_trigger_on_contract_signed_failed person_id=%s",
                    pid_for_cert,
                    exc_info=True,
                )

        transaction.on_commit(_safe_eval_resign_cert)


@dataclass(frozen=True, repr=False)
class _ExternalClaimVerification:
    contract: EmploymentContract
    task: dict[str, Any]
    reviewer: User | None = None
    reason: str = ""

    @sensitive_variables()
    def matches(self, *, lock: bool) -> bool:
        """Recheck the saved binding before download and under lock before archiving."""
        details = self.contract.details
        owner_id = _extract_corp_open_id_from_detail(self.task)
        if not owner_id or _extract_task_status(self.task) not in SIGNED_TASK_STATUSES:
            return False
        if self.reviewer is not None:
            # The employee can leave the reviewer's scope during the vendor round-trip.
            try:
                _require_dispatch(self.reviewer)
                people = _visible_people_queryset(self.reviewer)
            except PermissionDenied:
                return False
        else:
            people = Person.objects.filter(status="ACTIVE")
        cases = PendingOnboarding.objects.filter(pk=details.get("onboarding_id"))
        configs = ContractSigningEntityConfig.objects.filter(
            pk=details.get("signing_entity_config_id"),
            company_id=details.get("company_id"),
            fadada_corp_open_id=owner_id,
            is_enabled=True,
        )
        if lock:
            people = people.select_for_update(of=("self",))
            cases = cases.select_for_update()
            configs = configs.select_for_update()
        person = people.filter(pk=details["person_id"]).first()
        onboarding = None
        if details.get("onboarding_id") is not None:
            onboarding = cases.first()
            if onboarding is None:
                return False
        return bool(
            person
            and configs.exists()
            and details.get("employee_actor_id")
            and _matching_external_signer(self.task, person, onboarding)
            == details["employee_actor_id"]
        )


def _archive_signed_pdf_idempotent(
    contract_id: int,
    *,
    pdf_bytes: bytes,
    provider_status: str,
    signed_at_iso: str,
    contract_number: str = "",
    verification: _ExternalClaimVerification | None = None,
) -> bool:
    """Persist signed PDF to TOS & update contract/batch/business state idempotently."""

    # Pre-check outside storage write to avoid duplicate TOS uploads
    current = EmploymentContract.objects.filter(pk=contract_id).only("id", "details").first()
    if current is None:
        return False
    cur_details = current.details if isinstance(current.details, dict) else {}
    if cur_details.get("state") == "archived" and cur_details.get("pdf_path"):
        return False
    if _is_terminal_unsigned_contract(cur_details):
        with transaction.atomic():
            locked = EmploymentContract.objects.select_for_update(of=("self",)).get(pk=contract_id)
            locked_details = locked.details if isinstance(locked.details, dict) else {}
            if _is_terminal_unsigned_contract(locked_details):
                _record_terminal_conflict_locked(
                    locked,
                    provider_status=provider_status,
                    signed_at_iso=signed_at_iso,
                    contract_number=contract_number,
                )
                return False

    pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    target_path = f"hr/contracts/word-pdf/{contract_id}/{pdf_sha256[:16]}.pdf"
    saved_path = default_storage.save(target_path, ContentFile(pdf_bytes))
    orphan_path = ""

    with transaction.atomic():
        # Lock the person and linked case before the contract, after external I/O.
        verified = verification is not None and verification.matches(lock=True)
        locked = EmploymentContract.objects.select_for_update(of=("self",)).get(pk=contract_id)
        details = dict(locked.details or {})
        reviewing = verification is not None and verification.reviewer is not None
        if details.get("error_code") == CLAIM_IDENTITY_MISMATCH and not reviewing:
            # Another follow-up may have suspended this claim during the download.
            orphan_path = saved_path
        elif details.get("state") == "archived" and details.get("pdf_path"):
            orphan_path = saved_path
        elif _is_terminal_unsigned_contract(details):
            _record_terminal_conflict_locked(
                locked,
                provider_status=provider_status,
                signed_at_iso=signed_at_iso,
                contract_number=contract_number,
            )
            orphan_path = saved_path
        elif verification is not None and (
            locked.render_mode != "external_claimed" or locked.status != "ACTIVE"
        ):
            orphan_path = saved_path
        elif locked.render_mode == "external_claimed" and (
            verification is None
            or not verified
            or verification.contract.pk != locked.pk
            or verification.contract.details != details
        ):
            _flag_external_claim_for_review(locked.pk)
            orphan_path = saved_path
        else:
            if verification is not None and verification.reviewer is not None:
                details.pop("error_code")
                audit_services.record_business_operation(
                    actor=verification.reviewer,
                    action="employment_contract.external_fadada_claimed",
                    object_type="employment_contract",
                    object_id=locked.pk,
                    before={"status": "needs_review", "error_code": CLAIM_IDENTITY_MISMATCH},
                    after={"status": "archived", "person_id": details["person_id"]},
                    reason=verification.reason,
                )
            details.update(
                state="archived",
                signing_status="signed",
                provider_status=provider_status,
                signed_at=signed_at_iso,
                pdf_path=saved_path,
                pdf_sha256=pdf_sha256,
                archived_at=timezone.now().isoformat(),
            )
            if contract_number:
                details["contract_number"] = contract_number
            locked.details = details
            locked.next_followup_at = None
            locked.save(update_fields=["details", "next_followup_at", "updated_at"])

            item = (
                ContractDispatchBatchItem.objects.select_for_update(of=("self",))
                .filter(contract_id=locked.pk)
                .first()
            )
            if item is not None:
                item.item_status = ContractDispatchBatchItem.ItemStatus.SIGNED
                item.error_code = ""
                item.error_message = ""
                item.save(
                    update_fields=["item_status", "error_code", "error_message", "updated_at"]
                )
                _refresh_batch_counts(item.batch_id)

            _advance_linked_business_state_on_signed(locked)
            audit_services.record_business_operation(
                actor=None,
                action="employment_contract.word_pdf_archived",
                object_type="employment_contract",
                object_id=str(locked.pk),
                after={
                    "person_id": details.get("person_id"),
                    "pdf_sha256": pdf_sha256,
                },
            )
    if orphan_path:
        with suppress(Exception):
            default_storage.delete(orphan_path)
        return False
    return True


@sensitive_variables()
def process_word_pdf_contract_followup(
    contract_id: int,
    *,
    fadada_client=None,
) -> dict[str, Any]:
    """Read authoritative Fadada status for a word_pdf/external_claimed contract."""

    contract = EmploymentContract.objects.filter(pk=contract_id, status="ACTIVE").first()
    if contract is None:
        return {"status": "missing"}
    details = contract.details if isinstance(contract.details, dict) else {}
    if details.get("state") == "archived" and details.get("pdf_path"):
        return {"status": "already_archived"}
    task_id = str(details.get("task_id") or "").strip()
    if not task_id:
        return {"status": "no_task_id"}

    external = contract.render_mode == "external_claimed"
    if external and details.get("error_code") == CLAIM_IDENTITY_MISMATCH:
        return {"status": "needs_review"}
    detail = integration_services.fadada_get_task_detail(
        task_id, client=fadada_client, include_actors=external
    )
    provider_status = _extract_task_status(detail)
    signed_at_iso = str(
        detail.get("finishTime") or detail.get("signedAt") or timezone.now().isoformat()
    )
    contract_number = str(detail.get("businessId") or detail.get("contractNo") or "").strip()

    if provider_status in SIGNED_TASK_STATUSES:
        owner_corp_open_id = ""
        cfg_id = details.get("signing_entity_config_id")
        verification = None
        if external:
            verification = _ExternalClaimVerification(contract, detail)
            if not verification.matches(lock=False):
                return _flag_external_claim_for_review(contract.pk)
            owner_corp_open_id = _extract_corp_open_id_from_detail(detail)
        elif isinstance(cfg_id, int):
            owner_corp_open_id = (
                ContractSigningEntityConfig.objects.filter(pk=cfg_id)
                .values_list("fadada_corp_open_id", flat=True)
                .first()
                or ""
            )
        pdf_bytes = integration_services.fadada_download_signed_pdf(
            sign_task_id=task_id,
            owner_corp_open_id=owner_corp_open_id,
            client=fadada_client,
        )
        archived_now = _archive_signed_pdf_idempotent(
            contract.pk,
            pdf_bytes=pdf_bytes,
            provider_status=provider_status,
            signed_at_iso=signed_at_iso,
            contract_number=contract_number,
            verification=verification,
        )
        if external and not archived_now:
            contract.refresh_from_db(fields=["details"])
            if contract.details.get("error_code") == CLAIM_IDENTITY_MISMATCH:
                return {"status": "needs_review"}
        return {"status": "archived" if archived_now else "already_archived"}

    if provider_status in {"task_terminated", "expired", "revoked", "abolished"}:
        with transaction.atomic():
            locked = EmploymentContract.objects.select_for_update(of=("self",)).get(pk=contract.pk)
            next_det = dict(locked.details or {})
            next_det.update(
                state="failed",
                provider_status=provider_status,
                provider_terminal=True,
            )
            locked.details = next_det
            locked.next_followup_at = None
            locked.save(update_fields=["details", "next_followup_at", "updated_at"])
            item = (
                ContractDispatchBatchItem.objects.select_for_update(of=("self",))
                .filter(contract_id=locked.pk)
                .first()
            )
            if item is not None:
                item.item_status = ContractDispatchBatchItem.ItemStatus.FAILED
                item.error_code = f"FADADA_{provider_status.upper()}"[:64]
                item.error_message = f"法大大签署任务已终止（{provider_status}）"
                item.save(
                    update_fields=["item_status", "error_code", "error_message", "updated_at"]
                )
                _refresh_batch_counts(item.batch_id)
        return {"status": "terminal_unsigned", "provider_status": provider_status}

    # Still in progress -> schedule next 5-minute followup
    EmploymentContract.objects.filter(pk=contract.pk).update(
        next_followup_at=timezone.now() + FOLLOWUP_INTERVAL,
        updated_at=timezone.now(),
    )
    return {"status": "pending", "provider_status": provider_status}


def request_word_pdf_contract_followup(contract_id: int) -> bool:
    from ..tasks import process_word_pdf_contract_followup_task

    process_word_pdf_contract_followup_task.delay(contract_id)
    return True


@transaction.atomic
def queue_word_pdf_contract_followups() -> int:
    """5-minute sweep for in-flight word_pdf and external_claimed contracts.

    Always runs regardless of CONTRACT_SIGNING_MODE so switching to legacy_template
    never strands existing in-flight word_pdf tasks (v1.1 §9.4).
    """

    now = timezone.now()
    contracts = list(
        EmploymentContract.objects.filter(
            status="ACTIVE",
            render_mode__in=["word_pdf", "external_claimed"],
            details__state__in=["launched", "signing", "signed"],
        )
        .filter(Q(details__has_key="task_id") & ~Q(details__task_id__in=[None, ""]))
        .filter(Q(next_followup_at__isnull=True) | Q(next_followup_at__lte=now))
        .order_by(F("next_followup_at").asc(nulls_first=True), "pk")
        .select_for_update(of=("self",), skip_locked=True)[:FOLLOWUP_BATCH_SIZE]
    )
    if not contracts:
        return 0
    ids = [c.pk for c in contracts]
    EmploymentContract.objects.filter(pk__in=ids).update(next_followup_at=now + FOLLOWUP_INTERVAL)
    transaction.on_commit(lambda: [request_word_pdf_contract_followup(cid) for cid in ids])
    return len(ids)


def _onboarding_is_auto_dispatch_eligible(ob: PendingOnboarding) -> bool:
    if ob.status != "ACTIVE":
        return False
    det = ob.details if isinstance(ob.details, dict) else {}
    if det.get("local_exit") or det.get("training_terminated_at"):
        return False
    local_acc = det.get("local_account")
    if isinstance(local_acc, dict) and local_acc.get("abandoned_at"):
        return False
    feishu_acc = det.get("feishu_account")
    if isinstance(feishu_acc, dict) and (
        feishu_acc.get("activation_timeout") == "abandoned"
        or feishu_acc.get("abandonment_evidence")
    ):
        return False
    hr_prep = det.get("hr_preparation")
    if isinstance(hr_prep, dict) and hr_prep.get("hiring_intent") == "DECLINED":
        return False
    activated = (
        (isinstance(feishu_acc, dict) and feishu_acc.get("activation_status") == "activated")
        or (isinstance(local_acc, dict) and local_acc.get("status") == "activated")
        or det.get("account_activated") is True
    )
    if not activated:
        return False
    if ob.person_id is not None:
        person = (
            ob.person
            if "person" in ob._state.fields_cache
            else Person.objects.filter(pk=ob.person_id).only("status", "employment_status").first()
        )
        if (
            person is None
            or person.status != "ACTIVE"
            or person.employment_status != Person.EmploymentStatus.PENDING_ONBOARDING
        ):
            return False
    return True


_RENEWAL_AGREE_VALUES = ("同意续签", "同意", "renew", "approve")
_RENEWAL_NON_DISPATCH_STAGES = frozenset({"已完成", "已终止", "不续签", "已离职", "签署中"})


def _renewal_is_auto_dispatch_eligible(rn: ContractRenewal) -> bool:
    if rn.status != "ACTIVE":
        return False
    det = rn.details if isinstance(rn.details, dict) else {}
    if str(det.get("stage") or "").strip() in _RENEWAL_NON_DISPATCH_STAGES:
        return False
    emp_dec = str(det.get("employee_decision") or det.get("employee_opinion") or "").strip()
    pm_dec = str(det.get("pm_decision") or det.get("manager_decision") or "").strip()
    if emp_dec not in _RENEWAL_AGREE_VALUES or pm_dec not in _RENEWAL_AGREE_VALUES:
        return False
    rn_pid = record_person_id(det)
    if isinstance(rn_pid, int):
        person = Person.objects.filter(pk=rn_pid).only("status", "employment_status").first()
        if person is None or (
            person.status != "ACTIVE"
            or person.employment_status
            in {Person.EmploymentStatus.LEFT, Person.EmploymentStatus.LEAVING}
        ):
            return False
    return True


@sensitive_variables()
def _try_auto_dispatch_candidate(
    *,
    entry_source: str,
    auto_rule_ids: set[int],
    onboarding_id: int | None = None,
    renewal_id: int | None = None,
    hint_person_id: int | None = None,
) -> bool:
    """Atomically lock one candidate and enqueue if all 4 auto-dispatch gates pass."""
    try:
        with transaction.atomic():
            if hint_person_id is not None:
                locked_hint_person = (
                    Person.objects.select_for_update(skip_locked=True)
                    .filter(pk=hint_person_id)
                    .first()
                )
                if locked_hint_person is None:
                    return False

            locked_ob: PendingOnboarding | None = None
            locked_rn: ContractRenewal | None = None

            if onboarding_id is not None:
                locked_ob = (
                    PendingOnboarding.objects.select_for_update(skip_locked=True)
                    .filter(pk=onboarding_id, status="ACTIVE")
                    .first()
                )
                if locked_ob is None or not _onboarding_is_auto_dispatch_eligible(locked_ob):
                    return False
                if (
                    locked_ob.person_id is not None
                    and locked_ob.person_id != hint_person_id
                    and Person.objects.select_for_update(skip_locked=True)
                    .filter(pk=locked_ob.person_id)
                    .first()
                    is None
                ):
                    return False
                if (
                    ContractDispatchBatchItem.objects.filter(onboarding_id=locked_ob.pk)
                    .exclude(item_status=ContractDispatchBatchItem.ItemStatus.SKIPPED)
                    .exists()
                ):
                    return False
                item_spec: dict[str, Any] = {
                    "item_key": f"auto-ob-{locked_ob.pk}",
                    "onboarding_id": locked_ob.pk,
                    "scene": ContractDispatchRule.Scene.ONBOARDING,
                }
                idem_key = f"auto-dispatch:onboarding:{locked_ob.pk}"
            elif renewal_id is not None:
                locked_rn = (
                    ContractRenewal.objects.select_for_update(skip_locked=True)
                    .filter(pk=renewal_id, status="ACTIVE")
                    .first()
                )
                if locked_rn is None or not _renewal_is_auto_dispatch_eligible(locked_rn):
                    return False
                rn_pid = record_person_id(locked_rn.details or {})
                if (
                    isinstance(rn_pid, int)
                    and rn_pid != hint_person_id
                    and Person.objects.select_for_update(skip_locked=True).filter(pk=rn_pid).first()
                    is None
                ):
                    return False
                if (
                    ContractDispatchBatchItem.objects.filter(renewal_id=locked_rn.pk)
                    .exclude(item_status=ContractDispatchBatchItem.ItemStatus.SKIPPED)
                    .exists()
                ):
                    return False
                item_spec = {
                    "item_key": f"auto-rn-{locked_rn.pk}",
                    "renewal_id": locked_rn.pk,
                    "scene": ContractDispatchRule.Scene.RENEWAL,
                }
                rn_round = renewal_round(locked_rn.details or {})
                idem_key = f"auto-dispatch:renewal:{locked_rn.pk}:r{rn_round}"
            else:
                return False

            if ContractDispatchBatch.objects.filter(idempotency_key=idem_key).exists():
                return False

            preflight = _preflight_contract_batch_core(
                visible_people_qs=Person.objects.select_related(
                    "company", "organization", "position", "work_location_ref"
                ),
                people_scope=None,
                is_global_scope=True,
                payload={
                    "entry_source": entry_source,
                    "selection_mode": ContractDispatchBatch.SelectionMode.RULE_MATCHED,
                    "items": [item_spec],
                },
            )
            if not preflight["items"]:
                return False
            row = preflight["items"][0]

            # 4 strict auto-dispatch release gates (fail-closed)
            if (
                row["matched_rule_id"] not in auto_rule_ids
                or row["blocked"]
                or row["blockers"]
                or row["missing_fields"]
                or not row["template_version_id"]
                or not row["signing_entity_config_id"]
                or not row["company_id"]
            ):
                return False

            dup_err = _has_in_flight_or_signed_duplicate(
                entry_source=entry_source,
                person_id=row["person_id"],
                onboarding_id=row["onboarding_id"],
                renewal_id=row["renewal_id"],
                contract_type=row["contract_type"],
            )
            if dup_err:
                return False

            batch = ContractDispatchBatch.objects.create(
                idempotency_key=idem_key,
                entry_source=entry_source,
                selection_mode=ContractDispatchBatch.SelectionMode.RULE_MATCHED,
                default_template_id=None,
                sample_person_id=row["person_id"],
                preview_fingerprint=preflight["preflight_fingerprint"],
                confirmed_scope_summary={
                    "auto_dispatched": True,
                    "matched_rule_id": row["matched_rule_id"],
                    "sample_person_id": row["person_id"],
                    "sendable_count": 1,
                    "skipped_count": 0,
                    "skipped_items": [],
                },
                total_count=1,
                queued_count=1,
                skipped_count=0,
                created_by=None,
            )
            _, item = _create_contract_and_batch_item(
                batch=batch,
                row=row,
                linked_renewal=locked_rn,
                actor=None,
            )
            audit_services.record_business_operation(
                actor=None,
                action="contract_batch.auto_dispatched",
                object_type="contract_dispatch_batch",
                object_id=str(batch.pk),
                after={
                    "entry_source": batch.entry_source,
                    "selection_mode": batch.selection_mode,
                    "total_count": batch.total_count,
                    "queued_count": batch.queued_count,
                    "skipped_count": batch.skipped_count,
                    "preview_fingerprint": batch.preview_fingerprint,
                },
            )
            item_pk = item.pk
            transaction.on_commit(lambda item_id=item_pk: _enqueue_dispatch_items([item_id]))
            return True
    except IntegrityError:
        return False
    except Exception:
        logger.exception(
            "auto_dispatch_word_pdf_candidate_failed onboarding_id=%s renewal_id=%s",
            onboarding_id,
            renewal_id,
        )
        return False


def queue_auto_dispatch_word_pdf_contracts() -> int:
    """5-minute scheduler for AUTO_DISPATCH word_pdf onboarding & renewal contracts.

    Fail-closed & strictly idempotent:
    - Runs only in hybrid/word_pdf mode when at least one enabled AUTO_DISPATCH rule exists.
    - Never re-dispatches an onboarding/renewal that already has any non-SKIPPED batch item
      (including FAILED / NEEDS_REVIEW), preventing infinite 5-minute retry loops.
    - Requires enabled AUTO_DISPATCH rule match, zero blockers, zero missing required fields,
      and valid template version + signing entity config before creating a batch.
    """
    if getattr(settings, "CONTRACT_SIGNING_MODE", "hybrid") not in {"hybrid", "word_pdf"}:
        return 0

    auto_rules = list(
        ContractDispatchRule.objects.filter(
            is_enabled=True,
            trigger_mode=ContractDispatchRule.TriggerMode.AUTO_DISPATCH,
            scene__in=[
                ContractDispatchRule.Scene.ONBOARDING,
                ContractDispatchRule.Scene.RENEWAL,
            ],
            template__status=ContractTemplate.Status.PUBLISHED,
            template__current_version__isnull=False,
        ).values_list("id", "scene")
    )
    if not auto_rules:
        return 0

    auto_rule_ids = {rid for rid, _ in auto_rules}
    has_onboarding_auto = any(sc == ContractDispatchRule.Scene.ONBOARDING for _, sc in auto_rules)
    has_renewal_auto = any(sc == ContractDispatchRule.Scene.RENEWAL for _, sc in auto_rules)

    queued = 0

    if has_onboarding_auto and queued < FOLLOWUP_BATCH_SIZE:
        prior_ob_items = ContractDispatchBatchItem.objects.filter(
            onboarding_id=OuterRef("pk"),
        ).exclude(item_status=ContractDispatchBatchItem.ItemStatus.SKIPPED)
        # Note: Avoid negative JSONB `.exclude(details__nested=...)` predicates here because
        # PostgreSQL 3-valued logic evaluates `NOT (NULL = ...)` to UNKNOWN and silently drops
        # valid rows missing optional JSON keys. Filter positive predicates in SQL and enforce
        # all negative JSON guards in Python via `_onboarding_is_auto_dispatch_eligible`.
        ob_qs = (
            PendingOnboarding.objects.filter(status="ACTIVE")
            .filter(
                Q(details__feishu_account__activation_status="activated")
                | Q(details__local_account__status="activated")
                | Q(details__account_activated=True)
            )
            .filter(
                Q(person__isnull=True)
                | Q(
                    person__status="ACTIVE",
                    person__employment_status=Person.EmploymentStatus.PENDING_ONBOARDING,
                )
            )
            .filter(~Exists(prior_ob_items))
            .select_related("person")
            .order_by("pk")
        )
        ob_candidates = list(ob_qs[: FOLLOWUP_BATCH_SIZE * 4])
        for ob in ob_candidates:
            if queued >= FOLLOWUP_BATCH_SIZE:
                break
            if not _onboarding_is_auto_dispatch_eligible(ob):
                continue
            if _try_auto_dispatch_candidate(
                entry_source=ContractDispatchBatch.EntrySource.ONBOARDING_LIST,
                auto_rule_ids=auto_rule_ids,
                onboarding_id=ob.pk,
                hint_person_id=ob.person_id,
            ):
                queued += 1

    if has_renewal_auto and queued < FOLLOWUP_BATCH_SIZE:
        prior_rn_items = ContractDispatchBatchItem.objects.filter(
            renewal_id=OuterRef("pk"),
        ).exclude(item_status=ContractDispatchBatchItem.ItemStatus.SKIPPED)
        rn_qs = (
            ContractRenewal.objects.filter(status="ACTIVE")
            .filter(
                (
                    Q(details__employee_decision__in=_RENEWAL_AGREE_VALUES)
                    | Q(details__employee_opinion__in=_RENEWAL_AGREE_VALUES)
                )
                & (
                    Q(details__pm_decision__in=_RENEWAL_AGREE_VALUES)
                    | Q(details__manager_decision__in=_RENEWAL_AGREE_VALUES)
                )
            )
            .filter(~Exists(prior_rn_items))
            .order_by("pk")
        )
        rn_candidates = list(rn_qs[: FOLLOWUP_BATCH_SIZE * 4])
        for rn in rn_candidates:
            if queued >= FOLLOWUP_BATCH_SIZE:
                break
            if not _renewal_is_auto_dispatch_eligible(rn):
                continue
            hint_pid = record_person_id(rn.details or {})
            if _try_auto_dispatch_candidate(
                entry_source=ContractDispatchBatch.EntrySource.RENEWAL_LIST,
                auto_rule_ids=auto_rule_ids,
                renewal_id=rn.pk,
                hint_person_id=hint_pid if isinstance(hint_pid, int) else None,
            ):
                queued += 1

    return queued


# ---------------------------------------------------------------------------
# 外部法大大合同认领（三要素强校验）与催签链接（TC-08）
# ---------------------------------------------------------------------------


def _extract_corp_open_id_from_detail(detail: dict[str, Any]) -> str:
    for container_key in ("ownerId", "initiator"):
        obj = detail.get(container_key)
        if isinstance(obj, dict) and obj.get("openId"):
            return str(obj["openId"]).strip()
    if detail.get("corpOpenId"):
        return str(detail["corpOpenId"]).strip()
    for actor in detail.get("actors") or []:
        if not isinstance(actor, dict):
            continue
        inner = actor.get("actor") if isinstance(actor.get("actor"), dict) else actor
        if str(inner.get("actorType") or "").lower() == "corp" and inner.get("actorOpenId"):
            return str(inner["actorOpenId"]).strip()
    return ""


@sensitive_variables()
def _matching_external_signer(
    detail: dict[str, Any], person: Person, onboarding: PendingOnboarding | None
) -> str | None:
    """Match one signing participant, never a fill-only recipient or a guessed actor."""
    if onboarding is not None and (
        onboarding.status != "ACTIVE" or onboarding.person_id != person.pk
    ):
        return None
    expected_mobile = _resolve_person_contact_identity(person=person, onboarding=onboarding)[
        "mobile"
    ]
    if not expected_mobile or not person.name:
        return None
    completed = _extract_task_status(detail) in SIGNED_TASK_STATUSES
    match = None
    for actor in detail.get("actors") or []:
        if not isinstance(actor, dict):
            continue
        inner = actor.get("actor") if isinstance(actor.get("actor"), dict) else actor
        permissions = inner.get("permissions", actor.get("permissions"))
        if (
            inner.get("actorType") != "person"
            or not isinstance(permissions, list)
            or "sign" not in permissions
        ):
            continue
        name = str(
            inner.get("actorName") or inner.get("signName") or actor.get("actorName") or ""
        ).strip()
        notification = inner.get("notification") or actor.get("notification")
        notif = notification if isinstance(notification, dict) else {}
        mobile = str(
            inner.get("accountName")
            or inner.get("mobile")
            or notif.get("notifyAddress")
            or notif.get("sendTarget")
            or actor.get("mobile")
            or ""
        ).strip()
        if name != person.name or mobile != expected_mobile:
            continue
        actor_id = str(inner.get("actorId") or actor.get("actorId") or "").strip()
        joined_name = str(inner.get("joinName") or actor.get("joinName") or "").strip()
        if match or not actor_id or (joined_name and joined_name != person.name):
            return None
        if completed and inner.get("signStatus", actor.get("signStatus")) != "signed":
            return None
        match = actor_id
    return match


@transaction.atomic
def _flag_external_claim_for_review(contract_id: int) -> dict[str, str]:
    contract = EmploymentContract.objects.select_for_update().get(pk=contract_id)
    details = contract.details
    if details.get("state") == "archived":
        return {"status": "already_archived"}
    if _is_terminal_unsigned_contract(details):
        return {"status": "terminal_unsigned"}
    if details.get("state") != "needs_review":
        contract.details = {
            **details,
            "state": "needs_review",
            "error_code": CLAIM_IDENTITY_MISMATCH,
        }
        contract.next_followup_at = None
        contract.save(update_fields=["details", "next_followup_at", "updated_at"])
        audit_services.record_business_operation(
            actor=None,
            action="employment_contract.word_pdf_needs_review",
            object_type="employment_contract",
            object_id=str(contract.pk),
            after={"person_id": details["person_id"], "error_code": CLAIM_IDENTITY_MISMATCH},
        )
    return {"status": "needs_review"}


@sensitive_variables()
def claim_external_fadada_contract(
    actor,
    payload: dict[str, Any],
    *,
    fadada_client=None,
) -> dict[str, Any]:
    """Claim an externally created Fadada sign task after strict 3-factor verification."""

    _require_dispatch(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    person_id = int(payload["person_id"])
    sign_task_id = str(payload.get("sign_task_id") or "").strip()
    reason = str(payload.get("reason") or "").strip()
    if not sign_task_id or not reason:
        raise HttpError(422, "请填写法大大任务编号和认领原因")

    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        if Person.objects.filter(pk=person_id, status="ACTIVE").exists():
            raise PermissionDenied
        raise HttpError(404, "目标员工不存在")

    # Only an explicit review may resume a suspended claim. Never change its binding.
    matches = list(EmploymentContract.objects.filter(details__task_id=sign_task_id)[:2])
    review = matches[0] if matches else None
    links = review.details if review is not None else payload
    if review is not None and (
        len(matches) != 1
        or review.status != "ACTIVE"
        or review.render_mode != "external_claimed"
        or links.get("state") != "needs_review"
        or links.get("error_code") != CLAIM_IDENTITY_MISMATCH
        or _is_terminal_unsigned_contract(links)
        or links.get("person_id") != person.pk
        or any(
            payload.get(key) is not None and payload[key] != links.get(key)
            for key in ("company_id", "onboarding_id", "renewal_id")
        )
    ):
        raise HttpError(409, "该法大大任务编号已绑定系统合同，禁止重复认领")

    # Query authoritative Fadada task detail
    try:
        detail = integration_services.fadada_get_task_detail(
            sign_task_id, include_actors=True, client=fadada_client
        )
    except integration_services.FadadaWordPdfError as exc:
        raise HttpError(502, exc.message) from None

    # Check #1: corp_open_id matches an enabled ContractSigningEntityConfig
    corp_open_id = _extract_corp_open_id_from_detail(detail)
    cfg_qs = ContractSigningEntityConfig.objects.select_related("company").filter(
        fadada_corp_open_id=corp_open_id,
        is_enabled=True,
    )
    requested_company_id = payload.get("company_id")
    if requested_company_id is not None:
        cfg_qs = cfg_qs.filter(company_id=requested_company_id)
    if review is not None:
        cfg_qs = cfg_qs.filter(
            pk=links.get("signing_entity_config_id"), company_id=links.get("company_id")
        )
    entity_cfg = cfg_qs.first() if corp_open_id else None
    if entity_cfg is None:
        raise HttpError(
            422,
            "三要素核验失败：该法大大任务的归属企业与系统已启用签约主体配置不一致",
        )

    # Check #3: signer name & mobile match target Person
    onboarding_id = links.get("onboarding_id")
    onboarding = None
    if onboarding_id is not None:
        onboarding = PendingOnboarding.objects.filter(pk=onboarding_id).first()
        if onboarding is None:
            raise HttpError(422, "入职记录与目标员工不匹配")
    claimed_renewal_id = links.get("renewal_id")
    if claimed_renewal_id is not None:
        early_renewal = ContractRenewal.objects.filter(pk=claimed_renewal_id).first()
        if early_renewal is None or record_person_id(early_renewal.details or {}) != person.pk:
            raise HttpError(422, "续签记录与目标员工不匹配")
    employee_actor_id = _matching_external_signer(detail, person, onboarding)
    if employee_actor_id is None:
        raise HttpError(
            422,
            "三要素核验失败：无法确认唯一的员工签署人，请核对签署角色、姓名、手机号及签署状态",
        )

    provider_status = _extract_task_status(detail)
    is_signed = provider_status in SIGNED_TASK_STATUSES
    if review is not None and (
        not is_signed or employee_actor_id != review.details.get("employee_actor_id")
    ):
        raise HttpError(422, "无法核实原签署人已完成签署，请继续核对")
    signed_at_iso = str(
        detail.get("finishTime") or detail.get("signedAt") or timezone.now().isoformat()
    )
    contract_number = str(detail.get("businessId") or detail.get("contractNo") or "").strip()

    pdf_bytes: bytes | None = None
    if is_signed:
        try:
            pdf_bytes = integration_services.fadada_download_signed_pdf(
                sign_task_id=sign_task_id,
                owner_corp_open_id=entity_cfg.fadada_corp_open_id,
                client=fadada_client,
            )
        except integration_services.FadadaWordPdfError as exc:
            raise HttpError(502, exc.message) from None

        if review is not None:
            archived = _archive_signed_pdf_idempotent(
                review.pk,
                pdf_bytes=pdf_bytes,
                provider_status=provider_status,
                signed_at_iso=signed_at_iso,
                contract_number=contract_number,
                verification=_ExternalClaimVerification(review, detail, actor, reason),
            )
            if not archived:
                raise HttpError(409, "合同状态或签署信息已变化，请重新核对")
            return {
                "contract_id": review.pk,
                "person_id": person.pk,
                "sign_task_id": sign_task_id,
                "company_id": entity_cfg.company_id,
                "state": "archived",
                "archived": True,
                "render_mode": review.render_mode,
            }

    starts_on = payload.get("starts_on")
    ends_on = payload.get("ends_on")
    contract_type = str(payload.get("contract_type") or "劳动合同").strip()
    claimed_company_name = (
        str(entity_cfg.company.organization_name or "").strip() if entity_cfg.company_id else ""
    )
    claimed_terms: dict[str, Any] = {
        "term_type": "fixed" if ends_on else "open_ended",
        "starts_on": starts_on.isoformat() if starts_on else None,
        "ends_on": ends_on.isoformat() if ends_on else None,
    }
    if claimed_company_name:
        claimed_terms["company_name"] = claimed_company_name

    with transaction.atomic():
        if (
            onboarding_id is not None
            and not PendingOnboarding.objects.select_for_update()
            .filter(pk=onboarding_id, person_id=person.pk, status="ACTIVE")
            .exists()
        ):
            raise HttpError(422, "入职记录与目标员工不匹配")
        if (
            EmploymentContract.objects.select_for_update()
            .filter(details__task_id=sign_task_id)
            .exists()
        ):
            raise HttpError(409, "该法大大任务编号已绑定系统合同，禁止重复认领")

        claimed_renewal: ContractRenewal | None = None
        if claimed_renewal_id is not None:
            claimed_renewal = (
                ContractRenewal.objects.select_for_update(of=("self",))
                .filter(pk=claimed_renewal_id)
                .first()
            )
            if (
                claimed_renewal is None
                or record_person_id(claimed_renewal.details or {}) != person.pk
            ):
                raise HttpError(422, "续签记录与目标员工不匹配")

        claimed_details: dict[str, Any] = {
            "source": WORD_PDF_SOURCE,
            "state": "launched",
            "task_id": sign_task_id,
            "person_id": person.pk,
            "company_id": entity_cfg.company_id,
            "signing_entity_config_id": entity_cfg.pk,
            "onboarding_id": onboarding_id,
            "renewal_id": claimed_renewal_id,
            "contract_category": (
                "RESIGNATION_CONFIRMATION"
                if "离职确认" in str(contract_type or "")
                else (
                    "MAIN"
                    if is_main_contract({"contract_type": contract_type}) is not False
                    else "AUXILIARY"
                )
            ),
            "contract_type": contract_type,
            "provider_status": provider_status,
            "employee_actor_id": employee_actor_id,
            "claim_reason": reason,
            "claimed_by_id": getattr(actor, "pk", None),
            "claimed_at": timezone.now().isoformat(),
            "terms": claimed_terms,
        }
        if claimed_company_name:
            claimed_details["affiliation"] = claimed_company_name
            claimed_details["signing_company"] = claimed_company_name
        if claimed_renewal is not None:
            claimed_details["renewal_round_no"] = renewal_round(claimed_renewal.details or {})

        contract = EmploymentContract.objects.create(
            status="ACTIVE",
            render_mode="external_claimed",
            next_followup_at=None if is_signed else timezone.now() + FOLLOWUP_INTERVAL,
            details=claimed_details,
        )
        if claimed_renewal is not None:
            _advance_renewal_to_signing(
                claimed_renewal,
                contract,
                signing_task_status=provider_status or "launched",
                expected_round_no=claimed_details.get("renewal_round_no"),
            )
        audit_services.record_business_operation(
            actor=actor,
            action="employment_contract.external_fadada_claimed",
            object_type="employment_contract",
            object_id=str(contract.pk),
            after={
                "person_id": person.pk,
                "company_id": entity_cfg.company_id,
                "has_task": True,
                "already_signed": is_signed,
            },
            reason=reason,
        )

    archived = False
    if is_signed and pdf_bytes is not None:
        archived = _archive_signed_pdf_idempotent(
            contract.pk,
            pdf_bytes=pdf_bytes,
            provider_status=provider_status,
            signed_at_iso=signed_at_iso,
            contract_number=contract_number,
            verification=_ExternalClaimVerification(contract, detail),
        )

    contract.refresh_from_db()
    return {
        "contract_id": contract.pk,
        "person_id": person.pk,
        "sign_task_id": sign_task_id,
        "company_id": entity_cfg.company_id,
        "state": str((contract.details or {}).get("state") or "launched"),
        "archived": archived,
        "render_mode": contract.render_mode,
    }


@sensitive_variables()
def get_contract_signing_url(
    actor,
    contract_id: int,
    *,
    fadada_client=None,
) -> dict[str, Any]:
    """Fetch employee H5 signing URL for an active in-flight contract and audit the call."""

    _require_dispatch(actor)
    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)

    contract = EmploymentContract.objects.filter(pk=contract_id, status="ACTIVE").first()
    if contract is None:
        raise HttpError(404, "合同记录不存在")
    details = contract.details if isinstance(contract.details, dict) else {}
    target_pid = details.get("person_id")
    if isinstance(target_pid, int):
        if not visible_people_qs.filter(pk=target_pid).exists():
            raise PermissionDenied
    elif not _is_global_people_scope(people_scope):
        raise PermissionDenied
    task_id = str(details.get("task_id") or "").strip()
    state = str(details.get("state") or "")
    if not task_id:
        raise HttpError(409, "该合同尚未生成法大大签署任务，无法获取催签链接")
    if state in {
        "archived",
        "signed",
        "failed",
        "revoked",
        "cancelled",
        "terminated",
        "expired",
        "abolished",
    } or _is_terminal_unsigned_contract(details):
        raise HttpError(409, "该合同已归档或已终止，无需获取催签链接")

    employee_actor_id = str(details.get("employee_actor_id") or "").strip()
    if contract.render_mode == "external_claimed" and (
        state == "needs_review" or not employee_actor_id
    ):
        raise HttpError(409, "外部合同签署人待核对，无法获取催签链接")
    try:
        signing_url = integration_services.fadada_get_signing_url(
            sign_task_id=task_id,
            actor_id=employee_actor_id or "employee",
            client=fadada_client,
        )
    except integration_services.FadadaWordPdfError as exc:
        raise HttpError(502, exc.message) from None

    audit_services.record_business_operation(
        actor=actor,
        action="employment_contract.signing_url_fetched",
        object_type="employment_contract",
        object_id=str(contract.pk),
        after={"person_id": details.get("person_id"), "has_task": True},
    )
    return {
        "contract_id": contract.pk,
        "task_id": task_id,
        "signing_url": signing_url,
    }


REMOTE_TERMINAL_UNSIGNED_STATUSES = frozenset(
    {"revoked", "task_terminated", "terminated", "cancelled", "expired", "abolished"}
)
_PROVIDER_TERMINAL_STATUS_LABELS: dict[str, str] = {
    "revoked": "已撤销",
    "expired": "已过期",
    "terminated": "已终止",
    "task_terminated": "已终止",
    "abolished": "已作废",
    "cancelled": "已取消",
}


@sensitive_variables()
def cancel_fadada_contract(
    actor,
    contract_id: int,
    *,
    reason: str,
    fadada_client=None,
) -> dict[str, Any]:
    """Cancel an in-progress Fadada signing task safely (zero external HTTP inside DB locks)."""

    _require_dispatch(actor)
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise HttpError(422, "请填写撤销原因")
    if len(clean_reason) > 500:
        raise HttpError(422, "撤销原因不能超过 500 字")

    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)
    contract = EmploymentContract.objects.filter(pk=contract_id).first()
    if contract is None:
        raise HttpError(404, "合同记录不存在")

    details = contract.details if isinstance(contract.details, dict) else {}
    target_pid = details.get("person_id")
    if isinstance(target_pid, int):
        if not visible_people_qs.filter(pk=target_pid).exists():
            raise PermissionDenied
    elif not _is_global_people_scope(people_scope):
        batch_item_creator = (
            ContractDispatchBatchItem.objects.filter(contract_id=contract.pk)
            .values_list("batch__created_by_id", flat=True)
            .first()
        )
        if batch_item_creator != getattr(actor, "pk", None):
            raise PermissionDenied

    if contract.status != "ACTIVE":
        raise HttpError(409, "该合同已失效或已终止，无法撤销")

    task_id = str(details.get("task_id") or "").strip()
    if not task_id or details.get("source") == "local_onboarding_simulation":
        raise HttpError(409, "该合同尚未生成真实法大大签署任务，无法发起撤销")

    state = str(details.get("state") or "").strip().lower()
    if (
        details.get("signed_at")
        or state in {"signed", "archived"}
        or str(details.get("signing_status") or "").strip().lower() == "signed"
    ):
        raise HttpError(409, "该合同已完成签署或归档，无法撤销")
    if details.get("terminal_result_conflict"):
        raise HttpError(409, "该合同存在签署状态冲突，请人工核对后再处理")
    if _is_terminal_unsigned_contract(details) or state in {
        "failed",
        "revoked",
        "cancelled",
        "terminated",
        "expired",
        "abolished",
    }:
        raise HttpError(409, "该合同已撤销或已终止，无需重复撤销")

    linked_item_status = (
        ContractDispatchBatchItem.objects.filter(contract_id=contract.pk)
        .values_list("item_status", flat=True)
        .first()
    )
    if linked_item_status == ContractDispatchBatchItem.ItemStatus.SIGNED:
        raise HttpError(409, "该合同已完成签署或归档，无法撤销")
    if linked_item_status in {
        ContractDispatchBatchItem.ItemStatus.FAILED,
        ContractDispatchBatchItem.ItemStatus.SKIPPED,
    }:
        raise HttpError(409, "该合同当前不在可撤销的待签署或签署中状态")

    # Step (b): Strictly OUTSIDE any DB transaction/row lock, verify live Fadada status first.
    try:
        remote_detail = integration_services.fadada_get_task_detail(
            task_id,
            client=fadada_client,
        )
    except integration_services.FadadaWordPdfError as exc:
        raise HttpError(502, exc.message) from None

    remote_status = _extract_task_status(remote_detail)
    if remote_status in SIGNED_TASK_STATUSES:
        raise HttpError(409, "法大大侧已完成签署，无法撤销，请刷新同步")

    already_revoked_remotely = remote_status in REMOTE_TERMINAL_UNSIGNED_STATUSES
    if already_revoked_remotely:
        final_provider_status = remote_status
    else:
        try:
            cancel_res = integration_services.fadada_cancel_sign_task(
                sign_task_id=task_id,
                reason=clean_reason[:200],
                client=fadada_client,
            )
        except integration_services.FadadaWordPdfError as exc:
            raise HttpError(502, exc.message) from None
        raw_cancelled = str(cancel_res.get("raw_status") or "revoked").strip().lower()
        final_provider_status = (
            raw_cancelled if raw_cancelled in REMOTE_TERMINAL_UNSIGNED_STATUSES else "revoked"
        )

    # Step (c): Remote cancellation succeeded (or already terminal); lock and update local state.
    now_iso = timezone.now().isoformat()
    with transaction.atomic():
        locked = (
            EmploymentContract.objects.select_for_update(of=("self",))
            .filter(pk=contract_id)
            .first()
        )
        if locked is None:
            raise HttpError(404, "合同记录不存在")
        if locked.status != "ACTIVE":
            raise HttpError(409, "该合同已失效或已终止，无法撤销")
        locked_details = dict(locked.details or {})
        locked_state = str(locked_details.get("state") or "").strip().lower()
        if (
            locked_details.get("signed_at")
            or locked_state in {"signed", "archived"}
            or str(locked_details.get("signing_status") or "").strip().lower() == "signed"
        ):
            raise HttpError(409, "法大大侧已完成签署，无法撤销，请刷新同步")
        if _is_terminal_unsigned_contract(locked_details) or locked_state in {
            "failed",
            "revoked",
            "cancelled",
            "terminated",
            "expired",
            "abolished",
        }:
            raise HttpError(409, "该合同已撤销或已终止，无需重复撤销")

        prev_state = locked_state or "unknown"
        prev_provider_status = str(locked_details.get("provider_status") or "")

        locked_details["state"] = "revoked"
        locked_details["provider_status"] = final_provider_status
        locked_details["provider_terminal"] = True
        locked_details["revoked_at"] = now_iso
        locked_details["revoked_reason"] = clean_reason
        locked_details["revoked_by_id"] = getattr(actor, "pk", None)
        locked.details = locked_details
        locked.next_followup_at = None
        locked.save(update_fields=["details", "next_followup_at", "updated_at"])

        item = (
            ContractDispatchBatchItem.objects.select_for_update(of=("self",))
            .filter(contract_id=locked.pk)
            .first()
        )
        batch_id: int | None = None
        if item is not None:
            batch_id = item.batch_id
            status_label = _PROVIDER_TERMINAL_STATUS_LABELS.get(final_provider_status, "已终止")
            item.item_status = ContractDispatchBatchItem.ItemStatus.FAILED
            item.error_code = (
                f"FADADA_{final_provider_status.upper()}"[:64]
                if final_provider_status
                else "FADADA_REVOKED"
            )
            item.error_message = (
                f"法大大侧{status_label}，已同步终态"
                if already_revoked_remotely
                else f"已撤销签署：{clean_reason}"
            )
            item.save(update_fields=["item_status", "error_code", "error_message", "updated_at"])
            _refresh_batch_counts(item.batch_id)

        renewal_id = locked_details.get("renewal_id")
        if isinstance(renewal_id, int):
            renewal = (
                ContractRenewal.objects.select_for_update(of=("self",))
                .filter(pk=renewal_id, status="ACTIVE")
                .first()
            )
            if renewal is not None and isinstance(renewal.details, dict):
                r_det = dict(renewal.details)
                if r_det.get("new_contract_id") == locked.pk and r_det.get("stage") == "签署中":
                    r_det["signing_task_status"] = final_provider_status
                    renewal.details = r_det
                    renewal.save(update_fields=["details", "updated_at"])

        audit_services.record_business_operation(
            actor=actor,
            action="employment_contract.signing_task_cancelled",
            object_type="employment_contract",
            object_id=str(locked.pk),
            before={"state": prev_state, "provider_status": prev_provider_status},
            after={
                "state": "revoked",
                "provider_status": final_provider_status,
                "provider_task_id": task_id,
                "person_id": locked_details.get("person_id"),
                "batch_id": batch_id,
                "already_revoked_remotely": already_revoked_remotely,
            },
            reason=clean_reason,
        )

    return {
        "contract_id": contract_id,
        "task_id": task_id,
        "state": "revoked",
        "provider_status": final_provider_status,
        "already_revoked_remotely": already_revoked_remotely,
    }


# ---------------------------------------------------------------------------
# 人员搜索与粘贴名单解析（去重 / 同名工号消歧 / 未匹配单列）
# ---------------------------------------------------------------------------


def _serialize_resolved_person(p: Person) -> dict[str, Any]:
    return {
        "person_id": p.pk,
        "employee_no": p.employee_no or "",
        "name": p.name,
        "company_id": p.company_id,
        "company_name": p.company.organization_name if p.company_id else "",
        "department_name": p.organization.organization_name if p.organization_id else "",
        "position_name": p.position.position_name if p.position_id else "",
        "employment_type": p.employment_type or "",
        "employment_status": p.employment_status or "",
    }


def resolve_contract_batch_people(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """Search or resolve pasted employee names/numbers with deduplication & disambiguation."""

    if not (
        permits_contract_template_action(actor, "hr.dispatch_contracts")
        or permits_contract_template_action(actor, "hr.issue_certificates")
        or permits_contract_template_action(actor, "hr.manage_school_documents")
    ):
        raise PermissionDenied
    qs = _visible_people_queryset(actor)

    query = str(payload.get("query") or "").strip()
    raw_lines = payload.get("raw_lines") or []
    limit = min(max(int(payload.get("limit") or 50), 1), 200)
    page = max(int(payload.get("page") or 1), 1)
    raw_page_size = payload.get("page_size")
    page_size = min(max(int(raw_page_size), 1), 100) if raw_page_size is not None else None

    if not raw_lines:
        if query:
            qs = qs.filter(Q(name__icontains=query) | Q(employee_no__icontains=query))
        total = qs.count()
        if page_size is not None:
            offset = (page - 1) * page_size
            people = list(qs.order_by("person_id")[offset : offset + page_size])
            eff_page_size = page_size
        else:
            people = list(qs.order_by("person_id")[:limit])
            eff_page_size = limit
        return {
            "matched": [_serialize_resolved_person(p) for p in people],
            "ambiguous": [],
            "unmatched": [],
            "duplicate_count": 0,
            "total": total,
            "page": page,
            "page_size": eff_page_size,
        }

    # Parse pasted lines: each line can be "张三", "MCE00001", or "张三 MCE00001" / "张三,MCE00001"
    cleaned_lines = [str(line).strip() for line in raw_lines if str(line).strip()]
    if not cleaned_lines:
        return {
            "matched": [],
            "ambiguous": [],
            "unmatched": [],
            "duplicate_count": 0,
            "total": 0,
            "page": 1,
            "page_size": limit,
        }

    all_visible = list(qs.order_by("person_id"))
    by_emp_no: dict[str, Person] = {
        (p.employee_no or "").strip().upper(): p
        for p in all_visible
        if (p.employee_no or "").strip()
    }
    by_name: dict[str, list[Person]] = {}
    for p in all_visible:
        by_name.setdefault(p.name.strip(), []).append(p)

    matched_map: dict[int, Person] = {}
    matched_order: list[int] = []
    ambiguous: list[dict[str, Any]] = []
    unmatched: list[str] = []
    duplicate_count = 0

    for line in cleaned_lines:
        parts = [tok.strip() for tok in re.split(r"[\s,，\t/]+", line) if tok.strip()]
        found: Person | None = None
        # 1. Try exact employee_no match on any token (disambiguates same-name lines!)
        for tok in parts:
            cand = by_emp_no.get(tok.upper())
            if cand is not None:
                found = cand
                break

        if found is not None:
            if found.pk in matched_map:
                duplicate_count += 1
            else:
                matched_map[found.pk] = found
                matched_order.append(found.pk)
            continue

        # 2. Try exact name match
        name_candidates = by_name.get(line) or (by_name.get(parts[0]) if parts else None) or []
        if len(name_candidates) == 1:
            p = name_candidates[0]
            if p.pk in matched_map:
                duplicate_count += 1
            else:
                matched_map[p.pk] = p
                matched_order.append(p.pk)
        elif len(name_candidates) > 1:
            ambiguous.append(
                {
                    "token": line,
                    "candidates": [_serialize_resolved_person(p) for p in name_candidates],
                }
            )
        else:
            unmatched.append(line)

    return {
        "matched": [_serialize_resolved_person(matched_map[pid]) for pid in matched_order],
        "ambiguous": ambiguous,
        "unmatched": unmatched,
        "duplicate_count": duplicate_count,
        "total": len(matched_order),
        "page": 1,
        "page_size": max(len(matched_order), 1),
    }
