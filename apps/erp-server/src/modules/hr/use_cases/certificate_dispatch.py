"""MMOS 2.18.0 闭环 D：证明 5 步批量办理、飞书机器人单聊推送、结果核查/单条重试与离职双条件触发。"""

from __future__ import annotations

import hashlib
import json
import logging
from contextlib import suppress
from datetime import date
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.http import FileResponse
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.audit import services as audit_services
from modules.iam import services as iam
from modules.integration import services as integration_services
from modules.organization.models import Organization

from ..models import (
    CertificateApplication,
    CertificateBaseplate,
    CertificateDeliveryAttempt,
    CertificateDispatchBatch,
    CertificateRecord,
    CertificateTemplate,
    CertificateTemplateVersion,
    EmploymentContract,
    Person,
    PersonnelChange,
    Resignation,
)
from .contract_batch_dispatch import (
    _assert_person_visible,
    _parse_date_flexible,
    _resolve_person_contact_identity,
    _visible_people_scope_and_qs,
)
from .contract_company_resolution import (
    EVENT_IN_SERVICE,
    EVENT_RESIGNATION_CERT,
    resolve_contract_company_for_event,
)
from .contract_docx_render import (
    CERTIFICATE_VARIABLE_REGISTRY,
    ContractRenderError,
    compose_certificate_pdf_with_baseplate,
    convert_docx_to_pdf,
    format_cn_date,
    render_docx_bytes,
)
from .onboarding_access import permits_contract_action, permits_contract_template_action

logger = logging.getLogger("modules.hr.certificate_dispatch")
BJ = ZoneInfo("Asia/Shanghai")
MAX_CERT_BATCH_SIZE = 100

RESIGNATION_CERT_TYPES = frozenset({"全职离职证明", "离职证明"})

# 受控只读字段（严禁在发前手填改写公司、落款、接收人等）
CERT_CONTROLLED_READONLY_FIELDS = frozenset(
    {
        "公司名称",
        "法定代表人",
        "公司注册地址",
        "公司联系电话",
        "员工姓名",
        "员工编号",
        "飞书接收人",
    }
)

# 个人专属字段（严禁批量填相同内容）
CERT_PERSONAL_UNIQUE_FIELDS = frozenset(
    {
        "员工姓名",
        "员工编号",
        "手机号",
        "身份证号",
        "通讯地址",
        "申请编号",
        "实发月薪",
        "离职日期",
        "最后工作日",
    }
)


def _require_issue_certificates(actor) -> None:
    if not permits_contract_template_action(actor, "hr.issue_certificates"):
        raise PermissionDenied


def _can_hr_view_certificates(actor) -> bool:
    return permits_contract_template_action(
        actor, "hr.issue_certificates"
    ) or permits_contract_action(actor, "hr.view_employmentcontract")


def _is_resignation_cert_type(cert_type: str) -> bool:
    clean = str(cert_type or "").strip()
    return clean in RESIGNATION_CERT_TYPES or "离职证明" in clean


def _has_approved_resignation(person_id: int) -> tuple[Resignation | None, PersonnelChange | None]:
    res = (
        Resignation.objects.select_related("change")
        .filter(person_id=person_id, status="APPLIED")
        .order_by("-last_working_date", "-pk")
        .first()
    )
    if res is not None:
        return res, res.change
    chg = (
        PersonnelChange.objects.filter(
            person_id=person_id,
            change_type="RESIGNATION",
            status="APPLIED",
        )
        .order_by("-effective_at", "-pk")
        .first()
    )
    return None, chg


def _has_signed_resignation_confirmation(person_id: int) -> EmploymentContract | None:
    for contract in EmploymentContract.objects.filter(
        status="ACTIVE",
        details__person_id=person_id,
        details__contract_category="RESIGNATION_CONFIRMATION",
    ).order_by("-pk"):
        det = contract.details if isinstance(contract.details, dict) else {}
        if det.get("state") in {"signed", "archived"} or det.get("signing_status") == "signed":
            return contract
    return None


def _compute_cert_preflight_fingerprint(
    *,
    template_id: int,
    template_version_id: int,
    items: list[dict[str, Any]],
) -> str:
    canonical = {
        "template_id": template_id,
        "template_version_id": template_version_id,
        "items": [
            {
                "item_key": r["item_key"],
                "person_id": r["person_id"],
                "application_id": r["application_id"],
                "company_id": r["company_id"],
                "baseplate_id": r["baseplate_id"],
                "issue_date": r["issue_date"].isoformat()
                if isinstance(r["issue_date"], date)
                else str(r["issue_date"] or ""),
                "skip": r["skip"],
                "blocked": r["blocked"],
                "recipient_app_id": r["recipient_app_id"],
                "recipient_receive_id_type": r["recipient_receive_id_type"],
                "recipient_receive_id_hash": r["recipient_receive_id_hash"],
                "resolved_fields": r["resolved_fields"],
            }
            for r in items
        ],
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _serialize_application(app: CertificateApplication, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": app.pk,
        "person_id": app.person_id,
        "person_name": app.person.name if app.person_id else "",
        "employee_no": (app.person.employee_no or "") if app.person_id else "",
        "certificate_type": app.certificate_type,
        "application_no": app.application_no or "",
        "source_channel": app.source_channel,
        "approval_status": app.approval_status,
        "evidence_note": app.evidence_note or "",
        "applicable_period_start": app.applicable_period_start,
        "applicable_period_end": app.applicable_period_end,
        "is_approval_readonly": bool(app.is_approval_readonly),
        "application_fields": dict(app.application_fields or {}),
        "created_by_name": names.get(app.created_by_id, "—") if app.created_by_id else "—",
        "created_at": app.created_at,
    }


def _serialize_attempt(att: CertificateDeliveryAttempt, names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": att.pk,
        "record_id": att.record_id,
        "attempt_no": att.attempt_no,
        "retry_of_attempt_id": att.retry_of_attempt_id,
        "recipient_person_id": att.recipient_person_id,
        "verified_feishu_app_id": att.verified_feishu_app_id,
        "verified_receive_id_type": att.verified_receive_id_type,
        "verified_receive_id_masked": att.verified_receive_id_masked,
        "pdf_sha256": att.pdf_sha256,
        "delivery_key": att.delivery_key,
        "feishu_file_key": att.feishu_file_key,
        "feishu_text_message_id": att.feishu_text_message_id,
        "feishu_message_id": att.feishu_message_id,
        "status": att.status,
        "error_code": att.error_code,
        "error_message": att.error_message,
        "sent_at": att.sent_at,
        "created_by_name": names.get(att.created_by_id, "—") if att.created_by_id else "—",
        "created_at": att.created_at,
    }


def _serialize_record(
    rec: CertificateRecord,
    *,
    names: dict[int, str],
    latest_attempt: CertificateDeliveryAttempt | None = None,
    attempts: list[CertificateDeliveryAttempt] | None = None,
    can_manage: bool = False,
) -> dict[str, Any]:
    att_list = attempts if attempts is not None else ([latest_attempt] if latest_attempt else [])
    latest = latest_attempt or (att_list[0] if att_list else None)
    return {
        "id": rec.pk,
        "batch_id": rec.batch_id,
        "person_id": rec.person_id,
        "person_name": rec.person.name if rec.person_id else "",
        "employee_no": (rec.person.employee_no or "") if rec.person_id else "",
        "application_id": rec.application_id,
        "application_no": rec.application.application_no if rec.application_id else "",
        "application_source": rec.application.source_channel if rec.application_id else "",
        "certificate_type": rec.certificate_type,
        "company_id": rec.company_id,
        "company_name": rec.company.organization_name if rec.company_id else "",
        "source_contract_id": rec.source_contract_id,
        "template_id": rec.template_version.template_id if rec.template_version_id else None,
        "template_name": (rec.template_version.template.name if rec.template_version_id else ""),
        "template_version_id": rec.template_version_id,
        "template_version_no": (
            rec.template_version.version_no if rec.template_version_id else None
        ),
        "baseplate_id": rec.baseplate_id,
        "baseplate_name": rec.baseplate.name if rec.baseplate_id else "",
        "issue_date": rec.issue_date,
        "has_pdf": bool(rec.pdf_file_path),
        "pdf_sha256": rec.pdf_sha256 or "",
        "delivery_channel": rec.delivery_channel or "FEISHU_BOT",
        "status": rec.status,
        "skip_or_block_reason": rec.skip_or_block_reason or "",
        "latest_message_id": rec.latest_message_id or (latest.feishu_message_id if latest else ""),
        "latest_sent_at": rec.latest_sent_at or (latest.sent_at if latest else None),
        "verified_receive_id_masked": latest.verified_receive_id_masked if latest else "",
        "latest_error_code": latest.error_code if latest else "",
        "latest_error_message": latest.error_message if latest else "",
        "attempt_count": len(att_list),
        "can_retry": bool(can_manage and rec.status == CertificateRecord.Status.FAILED),
        "can_query_delivery": bool(
            can_manage and rec.status == CertificateRecord.Status.RESULT_PENDING
        ),
        "created_by_name": names.get(rec.created_by_id, "—") if rec.created_by_id else "—",
        "created_at": rec.created_at,
        "updated_at": rec.updated_at,
        "attempts": [_serialize_attempt(a, names) for a in att_list]
        if attempts is not None
        else [],
    }


# ---------------------------------------------------------------------------
# 1. 证明申请登记与查询（TC-32）
# ---------------------------------------------------------------------------


def list_certificate_applications(
    actor,
    *,
    person_id: int | None = None,
    certificate_type: str = "",
    approval_status: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    if not _can_hr_view_certificates(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    if person_id is not None:
        _assert_person_visible(visible_people_qs, person_id)
    qs = CertificateApplication.objects.select_related("person").filter(
        person_id__in=visible_people_qs.values("pk")
    )
    if person_id is not None:
        qs = qs.filter(person_id=person_id)
    if certificate_type.strip():
        qs = qs.filter(certificate_type=certificate_type.strip())
    if approval_status:
        qs = qs.filter(approval_status=approval_status.strip().upper())
    total = qs.count()
    rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
    names = iam.user_display_names({r.created_by_id for r in rows if r.created_by_id})
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [_serialize_application(r, names) for r in rows],
    }


@sensitive_variables()
def create_certificate_application(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """登记证明申请或审批凭据；硬红线：离职证明严禁通过 HR_MANUAL_EVIDENCE 绕过双前置条件。"""

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)
    person = visible_people_qs.filter(pk=person_id).first()
    if person is None:
        raise HttpError(404, "目标员工不存在")

    cert_type = str(payload["certificate_type"]).strip()
    if not cert_type:
        raise HttpError(422, "请填写证明类型")
    source_channel = (
        str(
            payload.get("source_channel") or CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE
        )
        .strip()
        .upper()
    )
    if source_channel not in CertificateApplication.SourceChannel.values:
        raise HttpError(422, "不支持的证明申请来源")

    # §6.4 红线：离职证明禁止通过手工登记凭据绕过「离职审批通过 + 离职确认单双签完成」
    if (
        _is_resignation_cert_type(cert_type)
        and source_channel == CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE
    ):
        raise HttpError(
            422,
            "全职离职证明严禁通过手工凭据登记绕过双前置条件（须同时满足离职审批通过与离职确认单双签完成）",
        )

    app_no = str(payload.get("application_no") or "").strip()[:128]
    evidence_note = str(payload.get("evidence_note") or "").strip()[:500]
    if source_channel == CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE and not (
        app_no or evidence_note
    ):
        raise HttpError(422, "按实际审批凭据登记时必须填写审批编号或凭据说明（不能代替审批）")

    approval_status = (
        str(payload.get("approval_status") or CertificateApplication.ApprovalStatus.APPROVED)
        .strip()
        .upper()
    )
    if approval_status not in CertificateApplication.ApprovalStatus.values:
        raise HttpError(422, "不支持的审批状态")
    is_readonly = source_channel == CertificateApplication.SourceChannel.APPROVAL_SYNC

    app_fields = {
        str(k).strip(): str(v)
        for k, v in dict(payload.get("application_fields") or {}).items()
        if isinstance(k, str) and k.strip() and v is not None
    }

    try:
        with transaction.atomic():
            app = CertificateApplication.objects.create(
                person=person,
                certificate_type=cert_type[:64],
                application_no=app_no,
                source_channel=source_channel,
                approval_status=approval_status,
                evidence_note=evidence_note,
                applicable_period_start=payload.get("applicable_period_start"),
                applicable_period_end=payload.get("applicable_period_end"),
                is_approval_readonly=is_readonly,
                application_fields=app_fields,
                created_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="certificate_application.created",
                object_type="certificate_application",
                object_id=str(app.pk),
                after={
                    "person_id": person.pk,
                    "certificate_type": app.certificate_type,
                    "source_channel": app.source_channel,
                    "approval_status": app.approval_status,
                },
            )
    except IntegrityError:
        raise HttpError(409, f"申请编号「{app_no}」已存在，禁止重复登记或重复开具") from None

    app = CertificateApplication.objects.select_related("person").get(pk=app.pk)
    names = iam.user_display_names([getattr(actor, "pk", None)])
    return _serialize_application(app, names)


# ---------------------------------------------------------------------------
# 2. 证明 5 步批量预检、样例预览与确认发送（TC-21 / TC-27 ~ TC-35）
# ---------------------------------------------------------------------------


def _build_certificate_system_fields(
    *,
    person: Person,
    company: Organization | None,
    issue_date: date,
    application: CertificateApplication | None,
    resignation: Resignation | None,
) -> dict[str, str]:
    contact = _resolve_person_contact_identity(person=person, onboarding=None)
    app_fields = (
        dict(application.application_fields or {})
        if application and isinstance(application.application_fields, dict)
        else {}
    )
    dept_name = person.organization.organization_name if person.organization_id else ""
    pos_name = person.position.position_name if person.position_id else ""
    work_loc = (
        person.work_location_ref.name
        if person.work_location_ref_id
        else (person.work_location or "")
    )
    last_work = resignation.last_working_date if resignation else None
    p_start = application.applicable_period_start if application else person.hire_date
    p_end = application.applicable_period_end if application else last_work

    fields: dict[str, str] = {
        "公司名称": company.organization_name if company else "",
        "员工姓名": person.name or "",
        "员工编号": person.employee_no or "",
        "手机号": contact["mobile"],
        "身份证号": contact["id_number"],
        "通讯地址": contact["address"],
        "所属部门": dept_name,
        "岗位名称": pos_name,
        "实习岗位": pos_name,
        "工作地点": work_loc,
        "入职日期": format_cn_date(person.hire_date) if person.hire_date else "",
        "离职日期": format_cn_date(last_work) if last_work else "",
        "最后工作日": format_cn_date(last_work) if last_work else "",
        "开具日期": format_cn_date(issue_date),
        "实习开始日期": format_cn_date(p_start) if p_start else "",
        "实习结束日期": format_cn_date(p_end) if p_end else "",
        "申请编号": (application.application_no or "") if application else "",
    }
    # 合并申请单带出字段（严禁覆盖受控只读公司/身份字段）
    for k, v in app_fields.items():
        if k not in CERT_CONTROLLED_READONLY_FIELDS and str(v).strip():
            fields[k] = str(v).strip()
    return fields


@sensitive_variables()
def preflight_certificate_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """证明 5 步批量预检：逐人核对权限、对应主体、同公司底板、申请依据、飞书账号与字段缺项。"""

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    template_id = int(payload["template_id"])
    tpl = (
        CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
        .filter(pk=template_id)
        .first()
    )
    if tpl is None:
        raise HttpError(404, "证明模板不存在")
    if tpl.status != CertificateTemplate.Status.PUBLISHED or not tpl.current_version_id:
        raise HttpError(422, "该证明模板尚未发布可用版本，请先在证明模板库发布后再办理")
    bp = tpl.current_version.baseplate or tpl.baseplate
    if (
        bp is None
        or bp.status != CertificateBaseplate.Status.APPROVED
        or bp.company_id != tpl.company_id
    ):
        raise HttpError(422, "该证明模板缺少同公司已核准的预盖章底板，禁止办理发送")

    raw_items = payload.get("items") or []
    if not isinstance(raw_items, list) or not raw_items:
        raise HttpError(422, "请至少选择 1 名办理人员")
    if len(raw_items) > MAX_CERT_BATCH_SIZE:
        raise HttpError(
            422, f"单批最多 {MAX_CERT_BATCH_SIZE} 人，当前 {len(raw_items)} 人，请分批办理"
        )

    ver = tpl.current_version
    declared_vars = list(ver.declared_variables or [])
    mapping_by_var: dict[str, dict[str, Any]] = {}
    for m in ver.field_mappings or []:
        if isinstance(m, dict) and isinstance(m.get("var"), str):
            mapping_by_var[m["var"].strip()] = m

    is_resign_cert = _is_resignation_cert_type(tpl.certificate_type)
    today = timezone.localdate(timezone=BJ)

    # Pre-check application_no uniqueness across existing DB & within batch
    seen_person_ids: set[int] = set()
    seen_app_nos: set[str] = set()
    preflight_rows: list[dict[str, Any]] = []

    for idx, raw_item in enumerate(raw_items):
        item_key = str(raw_item.get("item_key") or f"cert-row-{idx}").strip()
        person_id = int(raw_item["person_id"])
        skip = bool(raw_item.get("skip", False))
        skip_reason = str(raw_item.get("skip_reason") or "").strip()[:255]
        issue_date = _parse_date_flexible(raw_item.get("issue_date")) or today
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

        _assert_person_visible(visible_people_qs, person_id)
        person = visible_people_qs.filter(pk=person_id).first()
        if person is None:
            raise HttpError(404, f"人员 #{person_id} 不存在")

        if person.pk in seen_person_ids:
            blockers.append("同批次存在重复人员，已自动拦截防重")
        else:
            seen_person_ids.add(person.pk)

        # 受控只读字段拦截
        illegal_override_keys = [k for k in field_overrides if k in CERT_CONTROLLED_READONLY_FIELDS]
        if illegal_override_keys:
            blockers.append(f"受控只读字段禁止手动改填：{'、'.join(sorted(illegal_override_keys))}")

        # 1. 按 §1.3 反查对应期间主合同确定签发主体公司（零回退！）
        event_type = EVENT_RESIGNATION_CERT if is_resign_cert else EVENT_IN_SERVICE
        comp_res = resolve_contract_company_for_event(
            person.pk,
            event_type=event_type,
            as_of_date=issue_date,
            require_signing_entity=False,
        )
        resolved_company_id = comp_res["company_id"] if comp_res["ok"] else None
        resolved_company_name = comp_res["company_name"] if comp_res["ok"] else ""
        source_contract_id = comp_res["source_contract_id"] if comp_res["ok"] else None

        if not comp_res["ok"]:
            blockers.append(
                f"主体核对未通过（{comp_res['error_code']}）：{comp_res['error_message']}"
            )
        elif resolved_company_id != tpl.company_id:
            blockers.append(
                f"员工对应主合同主体为「{resolved_company_name}」，与所选证明模板签发公司"
                f"「{tpl.company.organization_name}」不一致，禁止跨公司使用预盖章底板"
            )

        # 2. 核对证明申请依据（离职证明强制双条件；常规证明查待办申请/多条选择/手工凭据）
        resignation_obj: Resignation | None = None
        selected_app: CertificateApplication | None = None
        candidate_apps_payload: list[dict[str, Any]] = []
        manual_app_no = str(raw_item.get("manual_application_no") or "").strip()
        manual_evidence_note = str(raw_item.get("manual_evidence_note") or "").strip()
        requested_app_id = raw_item.get("application_id")

        if is_resign_cert:
            resignation_obj, chg_obj = _has_approved_resignation(person.pk)
            confirm_contract = _has_signed_resignation_confirmation(person.pk)
            if resignation_obj is None and chg_obj is None:
                blockers.append("缺少已审批通过的离职记录，禁止开具离职证明（严禁手工凭据绕过）")
            if confirm_contract is None:
                blockers.append("离职确认单尚未完成双方签署，禁止开具离职证明（严禁手工凭据绕过）")
        else:
            all_apps = list(
                CertificateApplication.objects.select_related("person")
                .filter(person_id=person.pk, certificate_type=tpl.certificate_type)
                .order_by("-created_at", "-id")
            )
            approved_apps = [
                a
                for a in all_apps
                if a.approval_status == CertificateApplication.ApprovalStatus.APPROVED
            ]
            names_map = iam.user_display_names(
                {a.created_by_id for a in all_apps if a.created_by_id}
            )
            candidate_apps_payload = [_serialize_application(a, names_map) for a in all_apps]

            if requested_app_id is not None:
                selected_app = next((a for a in all_apps if a.pk == int(requested_app_id)), None)
                if selected_app is None:
                    blockers.append("指定的证明申请单不存在或不属于当前员工/证明类型")
                elif selected_app.approval_status != CertificateApplication.ApprovalStatus.APPROVED:
                    blockers.append("所选证明申请单审批尚未通过，禁止开具推送")
            elif len(approved_apps) == 1:
                selected_app = approved_apps[0]
            elif len(approved_apps) > 1:
                blockers.append(
                    f"该员工存在 {len(approved_apps)} 条已通过「{tpl.certificate_type}」申请，"
                    "请明确选定对应申请单"
                )
            elif manual_app_no or manual_evidence_note:
                if manual_app_no:
                    if manual_app_no in seen_app_nos:
                        blockers.append(f"同批次申请编号「{manual_app_no}」重复，禁止重复开具")
                    else:
                        seen_app_nos.add(manual_app_no)
                        if CertificateApplication.objects.filter(
                            application_no=manual_app_no
                        ).exists():
                            blockers.append(
                                f"申请编号「{manual_app_no}」已被登记或使用，禁止重复开具"
                            )
            elif any(
                a.approval_status == CertificateApplication.ApprovalStatus.PENDING for a in all_apps
            ):
                blockers.append("该员工的证明申请仍在审批中，审批通过前禁止发送")
            else:
                blockers.append(
                    "未找到已通过的证明申请单，请先同步审批通过单据或填写实际审批凭据编号/说明"
                )

        # 3. 严格核验本人唯一有效 HR 企业飞书账号（§6.4 / TC-33 / TC-34）
        recipient = integration_services.verify_unique_active_hr_feishu_recipient(
            person.pk,
            allow_left_person=is_resign_cert,
        )
        if not recipient["ok"]:
            blockers.append(f"飞书接收账号核验未通过：{recipient['error_message']}")

        # 4. 计算逐人字段与缺项
        system_fields = _build_certificate_system_fields(
            person=person,
            company=tpl.company if resolved_company_id == tpl.company_id else None,
            issue_date=issue_date,
            application=selected_app,
            resignation=resignation_obj,
        )
        if manual_app_no and not system_fields.get("申请编号"):
            system_fields["申请编号"] = manual_app_no

        resolved_fields: dict[str, str] = {}
        scoped_system: dict[str, str] = {}
        field_metas: list[dict[str, Any]] = []

        for var_name in declared_vars:
            m = mapping_by_var.get(var_name) or {}
            spec = CERTIFICATE_VARIABLE_REGISTRY.get(var_name)
            source_type = str(m.get("source") or (spec.source_type if spec else "manual"))
            required = bool(m.get("required", spec.default_required if spec else True))
            default_val = str(m.get("default_value") or "")
            empty_display = str(m.get("empty_display") or "")
            readonly = var_name in CERT_CONTROLLED_READONLY_FIELDS
            personal_unique = var_name in CERT_PERSONAL_UNIQUE_FIELDS

            sys_val = system_fields.get(var_name, "")
            scoped_system[var_name] = sys_val
            if readonly:
                final_val = sys_val
            elif var_name in field_overrides and str(field_overrides[var_name]).strip() != "":
                final_val = str(field_overrides[var_name]).strip()
            elif sys_val != "":
                final_val = sys_val
            elif default_val != "":
                final_val = default_val
            elif not required and empty_display != "":
                final_val = empty_display
            else:
                final_val = ""

            resolved_fields[var_name] = final_val
            if required and not final_val.strip():
                missing_fields.append(var_name)
            field_metas.append(
                {
                    "var": var_name,
                    "source": source_type,
                    "required": required,
                    "readonly": readonly,
                    "personal_unique": personal_unique,
                    "format": str(m.get("format") or (spec.format_rule if spec else "")),
                }
            )

        if missing_fields:
            blockers.append(f"缺少必填证明字段：{'、'.join(missing_fields)}")

        receive_hash = (
            hashlib.sha256(
                f"{recipient['app_id']}:{recipient['receive_id_type']}:{recipient['receive_id']}".encode()
            ).hexdigest()[:24]
            if recipient["ok"]
            else ""
        )

        preflight_rows.append(
            {
                "item_key": item_key,
                "person_id": person.pk,
                "employee_no": person.employee_no or "",
                "person_name": person.name or "",
                "department_name": person.organization.organization_name
                if person.organization_id
                else "",
                "position_name": person.position.position_name if person.position_id else "",
                "company_id": resolved_company_id,
                "company_name": resolved_company_name,
                "source_contract_id": source_contract_id,
                "baseplate_id": bp.pk,
                "baseplate_name": bp.name,
                "issue_date": issue_date,
                "application_id": selected_app.pk if selected_app else None,
                "application_no": (selected_app.application_no if selected_app else manual_app_no),
                "manual_application_no": manual_app_no,
                "manual_evidence_note": manual_evidence_note,
                "candidate_applications": candidate_apps_payload,
                "recipient_ok": bool(recipient["ok"]),
                "recipient_error_code": recipient["error_code"],
                "recipient_error_message": recipient["error_message"],
                "recipient_app_id": recipient["app_id"],
                "recipient_receive_id_type": recipient["receive_id_type"],
                "recipient_receive_id_masked": recipient["receive_id_masked"],
                "recipient_receive_id_hash": receive_hash,
                "skip": skip,
                "skip_reason": skip_reason,
                "blocked": len(blockers) > 0,
                "blockers": blockers,
                "missing_fields": missing_fields,
                "system_fields": scoped_system,
                "field_overrides": {
                    k: v
                    for k, v in field_overrides.items()
                    if k not in CERT_CONTROLLED_READONLY_FIELDS
                },
                "resolved_fields": resolved_fields,
                "field_metas": field_metas,
            }
        )

    skipped_count = sum(1 for r in preflight_rows if r["skip"])
    blocked_count = sum(1 for r in preflight_rows if not r["skip"] and r["blocked"])
    sendable_count = sum(1 for r in preflight_rows if not r["skip"] and not r["blocked"])
    fingerprint = _compute_cert_preflight_fingerprint(
        template_id=tpl.pk,
        template_version_id=ver.pk,
        items=preflight_rows,
    )

    readonly_vars = [v for v in declared_vars if v in CERT_CONTROLLED_READONLY_FIELDS]
    editable_vars = [v for v in declared_vars if v not in CERT_CONTROLLED_READONLY_FIELDS]
    personal_unique_vars = [v for v in declared_vars if v in CERT_PERSONAL_UNIQUE_FIELDS]

    return {
        "template_id": tpl.pk,
        "template_name": tpl.name,
        "template_version_id": ver.pk,
        "template_version_no": ver.version_no,
        "certificate_type": tpl.certificate_type,
        "company_id": tpl.company_id,
        "company_name": tpl.company.organization_name,
        "baseplate_id": bp.pk,
        "baseplate_name": bp.name,
        "delivery_channel": "FEISHU_BOT",
        "total_count": len(preflight_rows),
        "sendable_count": sendable_count,
        "blocked_count": blocked_count,
        "skipped_count": skipped_count,
        "preflight_fingerprint": fingerprint,
        "all_variables": declared_vars,
        "editable_variables": editable_vars,
        "readonly_variables": readonly_vars,
        "personal_unique_variables": personal_unique_vars,
        "items": preflight_rows,
    }


@sensitive_variables()
def preview_certificate_batch_pdf(
    actor,
    payload: dict[str, Any],
    *,
    converter=None,
) -> tuple[bytes, int, str, int, str]:
    """证明样例预览 PDF（默认首位可发送人员，可切人；叠加预盖章底板；绝不触发飞书推送）。"""

    preflight = preflight_certificate_batch(actor, payload)
    skip_blocked = bool(payload.get("skip_blocked", False))
    if preflight["blocked_count"] > 0 and not skip_blocked:
        raise HttpError(
            422,
            f"存在 {preflight['blocked_count']} 条未通过预检的异常记录，"
            "请先修正或勾选「跳过异常行」后再预览",
        )
    sendable_rows = [r for r in preflight["items"] if not r["skip"] and not r["blocked"]]
    if not sendable_rows:
        raise HttpError(422, "当前无可发送人员，无法进入样例预览")

    sample_item_key = str(payload.get("sample_item_key") or "").strip()
    sample_person_id = payload.get("sample_person_id")
    target = None
    if sample_item_key:
        target = next((r for r in sendable_rows if r["item_key"] == sample_item_key), None)
    if target is None and sample_person_id is not None:
        target = next((r for r in sendable_rows if r["person_id"] == int(sample_person_id)), None)
    if target is None:
        target = sendable_rows[0]

    ver = CertificateTemplateVersion.objects.filter(pk=preflight["template_version_id"]).first()
    bp = CertificateBaseplate.objects.filter(pk=preflight["baseplate_id"]).first()
    if ver is None or bp is None:
        raise HttpError(404, "证明模板版本或预盖章底板不存在")

    try:
        with default_storage.open(ver.source_file_path, "rb") as fh:
            source_bytes = fh.read()
        with default_storage.open(bp.file_path, "rb") as fh:
            bp_bytes = fh.read()
        filled_docx = render_docx_bytes(source_bytes, target["resolved_fields"])
        content_pdf, _, _ = convert_docx_to_pdf(filled_docx, converter=converter)
        merged_pdf, page_count = compose_certificate_pdf_with_baseplate(
            content_pdf, bp_bytes, bp.file_type
        )
    except ContractRenderError as exc:
        raise HttpError(422, exc.message) from None
    except OSError:
        raise HttpError(422, "证明模板或预盖章底板读取失败") from None

    return (
        merged_pdf,
        page_count,
        preflight["preflight_fingerprint"],
        int(target["person_id"]),
        target["item_key"],
    )


def _refresh_cert_batch_counts(batch_id: int) -> None:
    statuses = list(
        CertificateRecord.objects.filter(batch_id=batch_id).values_list("status", flat=True)
    )
    CertificateDispatchBatch.objects.filter(pk=batch_id).update(
        total_count=len(statuses),
        queued_count=sum(1 for s in statuses if s == CertificateRecord.Status.QUEUED),
        sent_count=sum(1 for s in statuses if s == CertificateRecord.Status.SENT),
        failed_count=sum(1 for s in statuses if s == CertificateRecord.Status.FAILED),
        result_pending_count=sum(
            1 for s in statuses if s == CertificateRecord.Status.RESULT_PENDING
        ),
        needs_review_count=sum(1 for s in statuses if s == CertificateRecord.Status.NEEDS_REVIEW),
        skipped_count=sum(1 for s in statuses if s == CertificateRecord.Status.SKIPPED),
        updated_at=timezone.now(),
    )


def _enqueue_certificate_deliveries(record_ids: list[int]) -> None:
    from ..tasks import process_certificate_record_delivery_task

    for rid in record_ids:
        process_certificate_record_delivery_task.delay(rid)


@sensitive_variables()
def dispatch_certificate_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """确认提交证明批量办理：复核指纹/账号防换绑/有序锁建档，事务提交后异步入队飞书单聊推送。"""

    _require_issue_certificates(actor)
    _visible_people_scope_and_qs(actor)

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    preview_fingerprint = str(payload.get("preview_fingerprint") or "").strip()
    skip_blocked = bool(payload.get("skip_blocked", False))
    if not idempotency_key:
        raise HttpError(422, "缺少幂等键 idempotency_key")
    if not preview_fingerprint:
        raise HttpError(422, "必须先完成首人样例 PDF 预览后再确认发送")

    existing = CertificateDispatchBatch.objects.filter(idempotency_key=idempotency_key).first()
    if existing is not None:
        if existing.preview_fingerprint != preview_fingerprint:
            raise HttpError(
                409, "幂等键 idempotency_key 已被不同发送范围或不同预览指纹占用，请重新预览"
            )
        return get_certificate_batch_detail(actor, existing.pk)

    # 重跑全量预检并比对指纹：若预览后字段、模板或员工飞书账号变化，直接 409 拦截！
    preflight = preflight_certificate_batch(actor, payload)
    if preflight["preflight_fingerprint"] != preview_fingerprint:
        raise HttpError(
            409,
            "PREVIEW_STALE：预览后名单、字段、模板或员工飞书账号已发生变化，请重新预检并预览后再发送",
        )
    if preflight["blocked_count"] > 0 and not skip_blocked:
        raise HttpError(
            422,
            f"存在 {preflight['blocked_count']} 条未通过预检的异常记录，请修正或勾选跳过后再发送",
        )

    sendable_rows = [r for r in preflight["items"] if not r["skip"] and not r["blocked"]]
    if not sendable_rows:
        raise HttpError(422, "当前可发送人数为 0，无法提交")

    lock_person_ids = sorted({int(r["person_id"]) for r in preflight["items"]})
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

    queued_record_ids: list[int] = []
    try:
        with transaction.atomic():
            existing_locked = CertificateDispatchBatch.objects.filter(
                idempotency_key=idempotency_key
            ).first()
            if existing_locked is not None:
                if existing_locked.preview_fingerprint != preview_fingerprint:
                    raise HttpError(409, "幂等键 idempotency_key 冲突，请重新预览")
                return get_certificate_batch_detail(actor, existing_locked.pk)

            # 主键有序行锁防止并发同人重发
            if lock_person_ids:
                list(
                    Person.objects.select_for_update().filter(pk__in=lock_person_ids).order_by("pk")
                )

            batch = CertificateDispatchBatch.objects.create(
                idempotency_key=idempotency_key,
                template_id=preflight["template_id"],
                template_version_id=preflight["template_version_id"],
                sample_person_id=sample_person_id,
                preview_fingerprint=preview_fingerprint,
                confirmed_scope_summary={
                    "sample_person_id": sample_person_id,
                    "sendable_count": len(sendable_rows),
                    "skipped_count": len(skipped_summary),
                    "skipped_items": skipped_summary,
                    "recipient_hashes": {
                        str(r["person_id"]): r["recipient_receive_id_hash"]
                        for r in sendable_rows
                        if r.get("recipient_receive_id_hash")
                    },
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
                    CertificateRecord.objects.create(
                        batch=batch,
                        person_id=row["person_id"],
                        application_id=row["application_id"],
                        certificate_type=preflight["certificate_type"],
                        company_id=row["company_id"],
                        source_contract_id=row["source_contract_id"],
                        template_version_id=preflight["template_version_id"],
                        baseplate_id=row["baseplate_id"],
                        issue_date=row["issue_date"],
                        rendered_fields_snapshot=row["resolved_fields"],
                        manual_override_keys=sorted(row["field_overrides"].keys()),
                        delivery_channel="FEISHU_BOT",
                        status=CertificateRecord.Status.SKIPPED,
                        skip_or_block_reason=reason[:500],
                        created_by=actor,
                    )
                    continue

                app_id = row["application_id"]
                if app_id is None and (row["manual_application_no"] or row["manual_evidence_note"]):
                    created_app = CertificateApplication.objects.create(
                        person_id=row["person_id"],
                        certificate_type=preflight["certificate_type"],
                        application_no=row["manual_application_no"][:128],
                        source_channel=CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE,
                        approval_status=CertificateApplication.ApprovalStatus.APPROVED,
                        evidence_note=row["manual_evidence_note"][:500],
                        is_approval_readonly=False,
                        created_by=actor,
                    )
                    app_id = created_app.pk

                rec = CertificateRecord.objects.create(
                    batch=batch,
                    person_id=row["person_id"],
                    application_id=app_id,
                    certificate_type=preflight["certificate_type"],
                    company_id=row["company_id"],
                    source_contract_id=row["source_contract_id"],
                    template_version_id=preflight["template_version_id"],
                    baseplate_id=row["baseplate_id"],
                    issue_date=row["issue_date"],
                    rendered_fields_snapshot=row["resolved_fields"],
                    manual_override_keys=sorted(row["field_overrides"].keys()),
                    delivery_channel="FEISHU_BOT",
                    status=CertificateRecord.Status.QUEUED,
                    created_by=actor,
                )
                queued_record_ids.append(rec.pk)

            audit_services.record_business_operation(
                actor=actor,
                action="certificate_dispatch_batch.created",
                object_type="certificate_dispatch_batch",
                object_id=str(batch.pk),
                after={
                    "template_id": batch.template_id,
                    "template_version_id": batch.template_version_id,
                    "total_count": batch.total_count,
                    "queued_count": batch.queued_count,
                    "skipped_count": batch.skipped_count,
                    "preview_fingerprint": batch.preview_fingerprint,
                },
            )
            transaction.on_commit(lambda: _enqueue_certificate_deliveries(list(queued_record_ids)))
    except IntegrityError:
        existing_after = CertificateDispatchBatch.objects.filter(
            idempotency_key=idempotency_key
        ).first()
        if existing_after is not None:
            if existing_after.preview_fingerprint != preview_fingerprint:
                raise HttpError(409, "幂等键冲突，请重新预览") from None
            return get_certificate_batch_detail(actor, existing_after.pk)
        raise HttpError(409, "申请编号或离职证明记录冲突，禁止重复提交") from None

    return get_certificate_batch_detail(actor, batch.pk)


def get_certificate_batch_detail(actor, batch_id: int) -> dict[str, Any]:
    if not _can_hr_view_certificates(actor):
        raise PermissionDenied
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    batch = (
        CertificateDispatchBatch.objects.select_related("template", "template_version")
        .filter(pk=batch_id)
        .first()
    )
    if batch is None:
        raise HttpError(404, "证明发送批次不存在")
    visible_pids = set(visible_people_qs.values_list("pk", flat=True))
    records = list(
        CertificateRecord.objects.select_related(
            "person",
            "application",
            "company",
            "template_version",
            "template_version__template",
            "baseplate",
        )
        .filter(batch_id=batch.pk, person_id__in=visible_pids)
        .order_by("id")
    )
    rec_ids = [r.pk for r in records]
    attempts_by_rec: dict[int, list[CertificateDeliveryAttempt]] = {}
    if rec_ids:
        for att in CertificateDeliveryAttempt.objects.filter(record_id__in=rec_ids).order_by(
            "-attempt_no"
        ):
            attempts_by_rec.setdefault(att.record_id, []).append(att)
    uids = {batch.created_by_id} | {r.created_by_id for r in records if r.created_by_id}
    names = iam.user_display_names({u for u in uids if u})
    can_manage = permits_contract_template_action(actor, "hr.issue_certificates")
    return {
        "id": batch.pk,
        "idempotency_key": batch.idempotency_key,
        "template_id": batch.template_id,
        "template_name": batch.template.name,
        "template_version_id": batch.template_version_id,
        "template_version_no": batch.template_version.version_no,
        "certificate_type": batch.template.certificate_type,
        "sample_person_id": batch.sample_person_id,
        "preview_fingerprint": batch.preview_fingerprint,
        "confirmed_scope_summary": batch.confirmed_scope_summary or {},
        "total_count": batch.total_count,
        "queued_count": batch.queued_count,
        "sent_count": batch.sent_count,
        "failed_count": batch.failed_count,
        "result_pending_count": batch.result_pending_count,
        "needs_review_count": batch.needs_review_count,
        "skipped_count": batch.skipped_count,
        "created_by_name": names.get(batch.created_by_id, "—") if batch.created_by_id else "—",
        "created_at": batch.created_at,
        "records": [
            _serialize_record(
                r,
                names=names,
                attempts=attempts_by_rec.get(r.pk, []),
                can_manage=can_manage,
            )
            for r in records
        ],
    }


# ---------------------------------------------------------------------------
# 3. 异步两段式证明 PDF 生成 + 飞书机器人单聊推送（严格铁律 1：事务外执行所有 I/O）
# ---------------------------------------------------------------------------


@sensitive_variables()
def process_certificate_record_delivery(
    record_id: int,
    *,
    actor=None,
    retry_of_attempt_id: int | None = None,
    converter=None,
    transport=None,
) -> dict[str, Any]:
    """渲染/复合成品 PDF 并经飞书机器人单聊推送本人；严禁在 transaction.atomic() 内做任何 I/O。"""

    rec = (
        CertificateRecord.objects.select_related(
            "batch",
            "person",
            "company",
            "template_version",
            "template_version__template",
            "baseplate",
        )
        .filter(pk=record_id)
        .first()
    )
    if rec is None:
        return {"status": "not_found"}

    if retry_of_attempt_id is None and rec.status != CertificateRecord.Status.QUEUED:
        return {"status": "skipped", "record_status": rec.status}

    # Step 1 (Outside TX): 核验本人唯一有效企业飞书账号
    is_resign_cert = _is_resignation_cert_type(rec.certificate_type)
    recipient = integration_services.verify_unique_active_hr_feishu_recipient(
        rec.person_id,
        allow_left_person=is_resign_cert,
    )
    if not recipient["ok"]:
        with transaction.atomic():
            locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
            locked.status = CertificateRecord.Status.NEEDS_REVIEW
            locked.skip_or_block_reason = f"飞书账号核验失败：{recipient['error_message']}"
            locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
            if locked.batch_id:
                _refresh_cert_batch_counts(locked.batch_id)
        return {"status": "needs_review", "error_code": recipient["error_code"]}

    # 校验预览确认后至异步投递期间员工企业飞书账号是否发生换绑
    if rec.batch_id and isinstance(rec.batch.confirmed_scope_summary, dict):
        expected_hashes = rec.batch.confirmed_scope_summary.get("recipient_hashes") or {}
        expected_hash = expected_hashes.get(str(rec.person_id))
        current_hash = hashlib.sha256(
            f"{recipient['app_id']}:{recipient['receive_id_type']}:{recipient['receive_id']}".encode()
        ).hexdigest()[:24]
        if expected_hash and current_hash != expected_hash:
            with transaction.atomic():
                locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
                locked.status = CertificateRecord.Status.NEEDS_REVIEW
                locked.skip_or_block_reason = (
                    "预览确认后员工企业飞书账号发生变化，已拦截推送，请人工核对后再办"
                )
                locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
                if locked.batch_id:
                    _refresh_cert_batch_counts(locked.batch_id)
            return {"status": "needs_review", "error_code": "FEISHU_ACCOUNT_CHANGED"}

    # Step 2 (Outside TX): 生成或读取原 PDF 快照（重试必须沿用原 PDF 快照！）
    pdf_bytes: bytes | None = None
    pdf_path = rec.pdf_file_path or ""
    pdf_sha256 = rec.pdf_sha256 or ""
    newly_saved_path = ""

    if pdf_path:
        try:
            with default_storage.open(pdf_path, "rb") as fh:
                pdf_bytes = fh.read()
        except OSError:
            pdf_bytes = None

    if pdf_bytes is None:
        if retry_of_attempt_id is not None:
            raise HttpError(409, "原证明成品 PDF 快照不可用，禁止重建覆盖重试")
        if rec.template_version is None or rec.baseplate is None:
            with transaction.atomic():
                locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
                locked.status = CertificateRecord.Status.NEEDS_REVIEW
                locked.skip_or_block_reason = "缺少证明模板版本或已核准预盖章底板"
                locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
                if locked.batch_id:
                    _refresh_cert_batch_counts(locked.batch_id)
            return {"status": "needs_review", "error_code": "MISSING_TEMPLATE_OR_BASEPLATE"}
        try:
            with default_storage.open(rec.template_version.source_file_path, "rb") as fh:
                tpl_bytes = fh.read()
            with default_storage.open(rec.baseplate.file_path, "rb") as fh:
                bp_bytes = fh.read()
            filled_docx = render_docx_bytes(tpl_bytes, dict(rec.rendered_fields_snapshot or {}))
            content_pdf, _, _ = convert_docx_to_pdf(filled_docx, converter=converter)
            pdf_bytes, _ = compose_certificate_pdf_with_baseplate(
                content_pdf, bp_bytes, rec.baseplate.file_type
            )
            pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
            target_path = f"hr/certificates/issued/{rec.person_id}/{rec.pk}_{pdf_sha256[:16]}.pdf"
            newly_saved_path = default_storage.save(target_path, ContentFile(pdf_bytes))
            pdf_path = newly_saved_path
        except (ContractRenderError, OSError) as exc:
            err_msg = exc.message if isinstance(exc, ContractRenderError) else "读取模板或底板失败"
            with transaction.atomic():
                locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
                locked.status = CertificateRecord.Status.FAILED
                locked.skip_or_block_reason = f"证明 PDF 生成失败：{err_msg}"
                locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
                if locked.batch_id:
                    _refresh_cert_batch_counts(locked.batch_id)
            return {"status": "failed", "error_code": "PDF_RENDER_FAILED"}

    # Step 3 (Short Atomic TX): 持久化 PDF 路径并创建唯一 CertificateDeliveryAttempt(SENDING)
    try:
        with transaction.atomic():
            locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
            if retry_of_attempt_id is None and locked.status != CertificateRecord.Status.QUEUED:
                return {"status": "skipped", "record_status": locked.status}
            if locked.status == CertificateRecord.Status.SENT:
                return {"status": "already_sent"}
            if not locked.pdf_file_path and pdf_path:
                locked.pdf_file_path = pdf_path
                locked.pdf_sha256 = pdf_sha256
                locked.save(update_fields=["pdf_file_path", "pdf_sha256", "updated_at"])
            max_no = (
                CertificateDeliveryAttempt.objects.filter(record_id=locked.pk).aggregate(
                    m=Max("attempt_no")
                )["m"]
                or 0
            )
            attempt_no = max_no + 1
            delivery_key = f"cert:{locked.pk}:att:{attempt_no}:{uuid4().hex[:12]}"
            attempt = CertificateDeliveryAttempt.objects.create(
                record=locked,
                attempt_no=attempt_no,
                retry_of_attempt_id=retry_of_attempt_id,
                recipient_person_id=locked.person_id,
                verified_feishu_app_id=recipient["app_id"],
                verified_receive_id_type=recipient["receive_id_type"],
                verified_receive_id=recipient["receive_id"],
                verified_receive_id_masked=recipient["receive_id_masked"],
                pdf_sha256=locked.pdf_sha256 or pdf_sha256,
                delivery_key=delivery_key,
                status=CertificateDeliveryAttempt.Status.SENDING,
                created_by=actor,
            )
    except Exception:
        if newly_saved_path:
            with suppress(Exception):
                default_storage.delete(newly_saved_path)
        raise

    # Step 4 (Outside TX): 调飞书机器人上传 PDF 并本人单聊推送（绝不占数据库锁）
    final_status = CertificateRecord.Status.SENT
    att_status = CertificateDeliveryAttempt.Status.SENT
    err_code = ""
    err_msg = ""
    res_data: dict[str, str] = {}

    try:
        res_data = integration_services.deliver_certificate_pdf_via_feishu_bot(
            receive_id=recipient["receive_id"],
            receive_id_type=recipient["receive_id_type"],
            person_name=rec.person.name,
            certificate_type=rec.certificate_type,
            pdf_bytes=pdf_bytes,
            delivery_key=attempt.delivery_key,
            transport=transport,
        )
    except integration_services.MessageDeliveryUnconfirmed as exc:
        # 永久红线 4：回执不明严禁自动重试，置 RESULT_PENDING 交人工先核查原投递
        final_status = CertificateRecord.Status.RESULT_PENDING
        att_status = CertificateDeliveryAttempt.Status.RESULT_PENDING
        err_code = str(exc) or "bot_delivery_unconfirmed"
        err_msg = (
            "飞书消息投递回执不明（超时/限流/响应异常），已转「结果待查」，"
            "请先核查原投递状态，严禁盲目重发"
        )
    except integration_services.FeishuError as exc:
        final_status = CertificateRecord.Status.FAILED
        att_status = CertificateDeliveryAttempt.Status.FAILED
        err_code = str(exc) or "bot_send_rejected"
        err_msg = f"飞书机器人推送明确失败（{err_code}），核对本人账号一致后可按原文件单条重试"

    # Step 5 (Short Atomic TX): 回写投递尝试与证明台账状态（绝不改写 EmploymentContract 签署状态）
    now = timezone.now()
    with transaction.atomic():
        locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
        att_locked = CertificateDeliveryAttempt.objects.select_for_update().get(pk=attempt.pk)
        att_locked.status = att_status
        att_locked.feishu_file_key = res_data.get("file_key", "")
        att_locked.feishu_text_message_id = res_data.get("text_message_id", "")
        att_locked.feishu_message_id = res_data.get("message_id", "")
        att_locked.error_code = err_code
        att_locked.error_message = err_msg
        if att_status == CertificateDeliveryAttempt.Status.SENT:
            att_locked.sent_at = now
        att_locked.save()

        locked.status = final_status
        if final_status == CertificateRecord.Status.SENT:
            locked.latest_message_id = res_data.get("message_id", "")
            locked.latest_sent_at = now
            locked.skip_or_block_reason = ""
        else:
            locked.skip_or_block_reason = err_msg
        locked.save(
            update_fields=[
                "status",
                "latest_message_id",
                "latest_sent_at",
                "skip_or_block_reason",
                "updated_at",
            ]
        )
        if locked.batch_id:
            _refresh_cert_batch_counts(locked.batch_id)

        audit_action = (
            "certificate_record.delivered"
            if final_status == CertificateRecord.Status.SENT
            else (
                "certificate_record.delivery_result_pending"
                if final_status == CertificateRecord.Status.RESULT_PENDING
                else "certificate_record.delivery_failed"
            )
        )
        audit_services.record_business_operation(
            actor=actor,
            action=audit_action,
            object_type="certificate_record",
            object_id=str(locked.pk),
            after={
                "person_id": locked.person_id,
                "company_id": locked.company_id,
                "certificate_type": locked.certificate_type,
                "status": locked.status,
                "attempt_no": att_locked.attempt_no,
                "delivery_channel": "FEISHU_BOT",
                "message_id": att_locked.feishu_message_id,
                "error_code": err_code,
            },
        )

    return {
        "status": final_status,
        "attempt_no": attempt.attempt_no,
        "message_id": res_data.get("message_id", ""),
        "error_code": err_code,
    }


# ---------------------------------------------------------------------------
# 4. 证明办理台账查询、本人下载、结果核查与单条重试（TC-34 / TC-35）
# ---------------------------------------------------------------------------


def _resolve_cert_record_access(actor, record: CertificateRecord) -> bool:
    """Return True if actor has HR management/view scope or is the certificate owner self."""
    if _can_hr_view_certificates(actor):
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        if visible_people_qs.filter(pk=record.person_id).exists():
            return True
    actor_pid = iam.active_person_id(actor)
    return bool(
        actor_pid is not None
        and actor_pid == record.person_id
        and record.status == CertificateRecord.Status.SENT
    )


def list_certificate_records(
    actor,
    *,
    person_id: int | None = None,
    certificate_type: str = "",
    status: str | None = None,
    search: str = "",
    offset: int = 0,
    limit: int = 20,
) -> dict[str, Any]:
    can_hr_view = _can_hr_view_certificates(actor)
    can_manage = permits_contract_template_action(actor, "hr.issue_certificates")

    qs = CertificateRecord.objects.select_related(
        "person",
        "application",
        "company",
        "template_version",
        "template_version__template",
        "baseplate",
    )
    if can_hr_view:
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        if person_id is not None:
            _assert_person_visible(visible_people_qs, person_id)
            qs = qs.filter(person_id=person_id)
        else:
            qs = qs.filter(person_id__in=visible_people_qs.values("pk"))
    else:
        actor_pid = iam.active_person_id(actor)
        if actor_pid is None:
            raise PermissionDenied
        if person_id is not None and int(person_id) != actor_pid:
            raise PermissionDenied("员工本人仅可查看自己的已发证明记录")
        # 员工本人仅看已发成品记录（不暴露草稿/跳过/内部待核对原因）
        qs = qs.filter(person_id=actor_pid, status=CertificateRecord.Status.SENT)

    if certificate_type.strip():
        qs = qs.filter(certificate_type=certificate_type.strip())
    if status and can_hr_view:
        qs = qs.filter(status=status.strip().upper())
    term = search.strip()
    if term:
        qs = qs.filter(
            Q(person__name__icontains=term)
            | Q(person__employee_no__icontains=term)
            | Q(certificate_type__icontains=term)
            | Q(application__application_no__icontains=term)
        )

    total = qs.count()
    rows = list(qs.order_by("-created_at", "-id")[offset : offset + limit])
    rec_ids = [r.pk for r in rows]
    attempts_by_rec: dict[int, list[CertificateDeliveryAttempt]] = {}
    if rec_ids:
        for att in CertificateDeliveryAttempt.objects.filter(record_id__in=rec_ids).order_by(
            "-attempt_no"
        ):
            attempts_by_rec.setdefault(att.record_id, []).append(att)
    uids = {r.created_by_id for r in rows if r.created_by_id}
    for att_list in attempts_by_rec.values():
        for a in att_list:
            if a.created_by_id:
                uids.add(a.created_by_id)
    names = iam.user_display_names(uids)
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "can_issue": can_manage,
        "items": [
            _serialize_record(
                r,
                names=names,
                attempts=attempts_by_rec.get(r.pk, []),
                can_manage=can_manage,
            )
            for r in rows
        ],
    }


def get_certificate_record_detail(actor, record_id: int) -> dict[str, Any]:
    rec = (
        CertificateRecord.objects.select_related(
            "person",
            "application",
            "company",
            "template_version",
            "template_version__template",
            "baseplate",
        )
        .filter(pk=record_id)
        .first()
    )
    if rec is None:
        raise HttpError(404, "证明办理记录不存在")
    if not _resolve_cert_record_access(actor, rec):
        raise PermissionDenied
    attempts = list(
        CertificateDeliveryAttempt.objects.filter(record_id=rec.pk).order_by("-attempt_no")
    )
    uids = {rec.created_by_id} | {a.created_by_id for a in attempts if a.created_by_id}
    names = iam.user_display_names({u for u in uids if u})
    can_manage = permits_contract_template_action(actor, "hr.issue_certificates")
    return _serialize_record(rec, names=names, attempts=attempts, can_manage=can_manage)


def download_certificate_record_pdf(actor, record_id: int) -> FileResponse:
    """下载成品证明 PDF：HR 依范围下载，员工本人仅可下载自己已发成品（绝不暴露空白底板）。"""

    rec = CertificateRecord.objects.select_related("person").filter(pk=record_id).first()
    if rec is None:
        raise HttpError(404, "证明记录不存在")
    can_hr_view = _can_hr_view_certificates(actor)
    if can_hr_view:
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        if not visible_people_qs.filter(pk=rec.person_id).exists():
            raise PermissionDenied
    else:
        actor_pid = iam.active_person_id(actor)
        if actor_pid is None or actor_pid != rec.person_id:
            raise PermissionDenied("仅可下载本人的已发证明成品")
        if rec.status != CertificateRecord.Status.SENT:
            raise PermissionDenied("仅已发送完成的本人证明允许下载")

    if not rec.pdf_file_path:
        raise HttpError(404, "该证明记录尚未生成成品 PDF")
    try:
        stream = default_storage.open(rec.pdf_file_path, "rb")
    except OSError:
        raise HttpError(404, "成品证明文件暂不可用") from None

    fname = integration_services.format_certificate_delivery_filename(
        rec.certificate_type, rec.person.name
    )
    response = FileResponse(
        stream,
        as_attachment=True,
        filename=fname,
        content_type="application/pdf",
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


def query_certificate_delivery_status(
    actor,
    record_id: int,
    *,
    resolved_status: str | None = None,
    confirmed_message_id: str = "",
    note: str = "",
) -> dict[str, Any]:
    """核查结果待查（RESULT_PENDING）的原投递记录；一旦确认已发送，禁止再次重发（TC-35）。"""

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    with transaction.atomic():
        rec = CertificateRecord.objects.select_for_update().filter(pk=record_id).first()
        if rec is None:
            raise HttpError(404, "证明记录不存在")
        _assert_person_visible(visible_people_qs, rec.person_id)

        latest = (
            CertificateDeliveryAttempt.objects.select_for_update()
            .filter(record_id=rec.pk)
            .order_by("-attempt_no")
            .first()
        )
        if resolved_status is not None:
            if rec.status != CertificateRecord.Status.RESULT_PENDING:
                raise HttpError(409, "仅「结果待查」状态的证明记录允许人工回填核查结论")
            clean_st = str(resolved_status).strip().upper()
            if clean_st == "SENT":
                clean_msg = str(confirmed_message_id or "").strip()
                if not clean_msg or not clean_msg.startswith("om_"):
                    raise HttpError(422, "确认已发送时必须填写飞书消息标识（以 om_ 开头）")
                now = timezone.now()
                if latest is not None:
                    latest.status = CertificateDeliveryAttempt.Status.SENT
                    latest.feishu_message_id = clean_msg[:128]
                    latest.sent_at = now
                    latest.error_code = ""
                    latest.error_message = ""
                    latest.save()
                rec.status = CertificateRecord.Status.SENT
                rec.latest_message_id = clean_msg[:128]
                locked_sent_at = now
                rec.latest_sent_at = locked_sent_at
                rec.skip_or_block_reason = ""
                rec.save(
                    update_fields=[
                        "status",
                        "latest_message_id",
                        "latest_sent_at",
                        "skip_or_block_reason",
                        "updated_at",
                    ]
                )
            elif clean_st == "FAILED":
                reason = (note or "经核查原飞书投递未送达，转为明确失败可单条重试").strip()[:500]
                if latest is not None:
                    latest.status = CertificateDeliveryAttempt.Status.FAILED
                    latest.error_code = "CONFIRMED_UNDELIVERED"
                    latest.error_message = reason
                    latest.save()
                rec.status = CertificateRecord.Status.FAILED
                rec.skip_or_block_reason = reason
                rec.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
            else:
                raise HttpError(422, "核查结果仅支持 SENT（确认已送达）或 FAILED（确认未送达）")

            if rec.batch_id:
                _refresh_cert_batch_counts(rec.batch_id)
            audit_services.record_business_operation(
                actor=actor,
                action="certificate_record.delivery_checked",
                object_type="certificate_record",
                object_id=str(rec.pk),
                after={
                    "person_id": rec.person_id,
                    "status": rec.status,
                    "message_id": rec.latest_message_id,
                },
                reason=(note or "核查原飞书投递结果").strip()[:200],
            )

    return get_certificate_record_detail(actor, record_id)


@sensitive_variables()
def retry_certificate_delivery(
    actor,
    record_id: int,
    *,
    converter=None,
    transport=None,
    sync_execute: bool = False,
) -> dict[str, Any]:
    """受控单条重试：仅明确 FAILED 且原企业飞书账号未变更时沿用原 PDF 快照重试（TC-34/35）。"""

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    rec = CertificateRecord.objects.filter(pk=record_id).first()
    if rec is None:
        raise HttpError(404, "证明记录不存在")
    _assert_person_visible(visible_people_qs, rec.person_id)

    if rec.status == CertificateRecord.Status.RESULT_PENDING:
        raise HttpError(409, "该记录处于「结果待查」，严禁直接重发，请先核查原投递状态")
    if rec.status == CertificateRecord.Status.SENT:
        raise HttpError(409, "该证明已发送成功，禁止重复发送")
    if rec.status != CertificateRecord.Status.FAILED:
        raise HttpError(
            409, f"仅「明确失败（FAILED）」状态的证明允许单条重试（当前：{rec.status}）"
        )
    if not rec.pdf_file_path or not rec.pdf_sha256:
        raise HttpError(409, "缺少原始成品 PDF 快照，无法按原文件重试")

    last_failed = (
        CertificateDeliveryAttempt.objects.filter(
            record_id=rec.pk,
            status=CertificateDeliveryAttempt.Status.FAILED,
        )
        .order_by("-attempt_no")
        .first()
    )
    if last_failed is None:
        raise HttpError(409, "未找到明确失败的原投递尝试记录，无法重试")

    # 核对本人当前企业飞书账号是否仍与原失败尝试完全一致（防账号换绑后误发）
    is_resign_cert = _is_resignation_cert_type(rec.certificate_type)
    current_recipient = integration_services.verify_unique_active_hr_feishu_recipient(
        rec.person_id,
        allow_left_person=is_resign_cert,
    )
    if not current_recipient["ok"]:
        raise HttpError(
            422,
            f"重试拦截：员工当前企业飞书账号不可用（{current_recipient['error_message']}）",
        )
    if (
        last_failed.recipient_person_id != rec.person_id
        or last_failed.verified_feishu_app_id != current_recipient["app_id"]
        or last_failed.verified_receive_id_type != current_recipient["receive_id_type"]
        or last_failed.verified_receive_id != current_recipient["receive_id"]
    ):
        raise HttpError(
            409,
            "RETRY_ACCOUNT_CHANGED：员工企业飞书账号已发生变化，禁止按原投递直接重试，请重新核对账号后再办",
        )

    audit_services.record_business_operation(
        actor=actor,
        action="certificate_record.delivery_retried",
        object_type="certificate_record",
        object_id=str(rec.pk),
        after={
            "person_id": rec.person_id,
            "status": rec.status,
            "attempt_no": last_failed.attempt_no,
        },
        reason="明确失败后核对原账号一致，按原成品快照单条重试",
    )

    if sync_execute or transport is not None:
        process_certificate_record_delivery(
            rec.pk,
            actor=actor,
            retry_of_attempt_id=last_failed.pk,
            converter=converter,
            transport=transport,
        )
    else:
        from ..tasks import process_certificate_record_delivery_task

        process_certificate_record_delivery_task.delay(rec.pk, retry_of_attempt_id=last_failed.pk)

    return get_certificate_record_detail(actor, rec.pk)


# ---------------------------------------------------------------------------
# 5. 离职证明双条件触发引擎（TC-19：离职审批通过 + 离职确认单双签完成）
# ---------------------------------------------------------------------------


def evaluate_resignation_certificate_readiness(
    person_id: int,
    *,
    resignation_id: int | None = None,
    personnel_change_id: int | None = None,
    actor=None,
    converter=None,
    transport=None,
    sync_deliver: bool = False,
) -> dict[str, Any]:
    """评估离职证明双前置条件并按同一次离职唯一去重自动开具/待核对（TC-19）。

    - 仅离职审批通过 OR 仅离职确认单双签完成 -> 不开具、不推送；
    - 两者均满足（不论谁先谁后，重复回调幂等去重）->
      * 仅推送离职证明 PDF 本身（严禁附带离职确认单、交接或结算材料）；
      * 账号停用/缺模板/缺底板/主体不明时落 NEEDS_REVIEW 保留原因，绝不静默丢失或重复建单。
    """

    res_obj: Resignation | None = None
    chg_obj: PersonnelChange | None = None
    if resignation_id is not None:
        res_obj = (
            Resignation.objects.select_related("change")
            .filter(pk=resignation_id, person_id=person_id, status="APPLIED")
            .first()
        )
        if res_obj is not None:
            chg_obj = res_obj.change
    if res_obj is None and personnel_change_id is not None:
        chg_obj = PersonnelChange.objects.filter(
            pk=personnel_change_id,
            person_id=person_id,
            change_type="RESIGNATION",
            status="APPLIED",
        ).first()
        if chg_obj is not None:
            res_obj = Resignation.objects.filter(change_id=chg_obj.pk, status="APPLIED").first()
    if res_obj is None and chg_obj is None:
        res_obj, chg_obj = _has_approved_resignation(person_id)

    confirm_contract = _has_signed_resignation_confirmation(person_id)

    if res_obj is None and chg_obj is None:
        return {
            "triggered": False,
            "reason": "离职审批尚未通过，暂不开具离职证明",
            "record_id": None,
            "status": "",
        }
    if confirm_contract is None:
        return {
            "triggered": False,
            "reason": "离职确认单尚未双签完成，暂不开具离职证明",
            "record_id": None,
            "status": "",
        }

    dedup_key = (
        f"resign:{person_id}:res:{res_obj.pk}"
        if res_obj is not None
        else f"resign:{person_id}:chg:{chg_obj.pk}"
    )
    existing = CertificateRecord.objects.filter(resignation_dedup_key=dedup_key).first()
    if existing is not None:
        return {
            "triggered": False,
            "deduplicated": True,
            "reason": "该次离职已生成唯一离职证明记录，幂等去重未重复开具",
            "record_id": existing.pk,
            "status": existing.status,
        }

    person = (
        Person.objects.select_related("company", "organization", "position", "work_location_ref")
        .filter(pk=person_id, status="ACTIVE")
        .first()
    )
    if person is None:
        return {"triggered": False, "reason": "员工档案不存在", "record_id": None, "status": ""}

    today = timezone.localdate(timezone=BJ)
    as_of = res_obj.last_working_date if res_obj and res_obj.last_working_date else today
    comp_res = resolve_contract_company_for_event(
        person.pk,
        event_type=EVENT_RESIGNATION_CERT,
        as_of_date=as_of,
        require_signing_entity=False,
    )

    needs_review_reasons: list[str] = []
    company_id: int | None = None
    company_obj: Organization | None = None
    source_contract_id: int | None = None
    tpl: CertificateTemplate | None = None
    bp: CertificateBaseplate | None = None

    if not comp_res["ok"]:
        needs_review_reasons.append(f"离职前主合同主体不明确：{comp_res['error_message']}")
    else:
        company_id = comp_res["company_id"]
        source_contract_id = comp_res["source_contract_id"]
        company_obj = Organization.objects.filter(pk=company_id).first()
        tpl = (
            CertificateTemplate.objects.select_related("company", "baseplate", "current_version")
            .filter(
                company_id=company_id,
                certificate_type__in=list(RESIGNATION_CERT_TYPES),
                status=CertificateTemplate.Status.PUBLISHED,
                current_version__isnull=False,
            )
            .order_by("id")
            .first()
        )
        if tpl is None:
            needs_review_reasons.append(
                f"签约主体「{comp_res['company_name']}」尚未发布可用的《全职离职证明》模板"
            )
        else:
            bp = tpl.current_version.baseplate or tpl.baseplate
            if (
                bp is None
                or bp.status != CertificateBaseplate.Status.APPROVED
                or bp.company_id != company_id
            ):
                needs_review_reasons.append(
                    f"签约主体「{comp_res['company_name']}」缺少同公司已核准预盖章底板"
                )

    recipient = integration_services.verify_unique_active_hr_feishu_recipient(
        person.pk,
        allow_left_person=True,
    )
    if not recipient["ok"]:
        needs_review_reasons.append(f"本人企业飞书账号不可用：{recipient['error_message']}")

    rendered_fields: dict[str, str] = {}
    if tpl is not None and tpl.current_version_id:
        sys_fields = _build_certificate_system_fields(
            person=person,
            company=company_obj,
            issue_date=today,
            application=None,
            resignation=res_obj,
        )
        for v in tpl.current_version.declared_variables or []:
            rendered_fields[v] = sys_fields.get(v, "")

    initial_status = (
        CertificateRecord.Status.NEEDS_REVIEW
        if needs_review_reasons
        else CertificateRecord.Status.QUEUED
    )

    try:
        with transaction.atomic():
            Person.objects.select_for_update().filter(pk=person.pk).first()
            existing_locked = CertificateRecord.objects.filter(
                resignation_dedup_key=dedup_key
            ).first()
            if existing_locked is not None:
                return {
                    "triggered": False,
                    "deduplicated": True,
                    "reason": "该次离职已生成唯一离职证明记录（并发幂等去重）",
                    "record_id": existing_locked.pk,
                    "status": existing_locked.status,
                }
            app = CertificateApplication.objects.create(
                person=person,
                certificate_type="全职离职证明",
                application_no="",
                source_channel=CertificateApplication.SourceChannel.RESIGNATION_AUTO,
                approval_status=CertificateApplication.ApprovalStatus.APPROVED,
                source_resignation=res_obj,
                source_personnel_change=chg_obj,
                is_approval_readonly=True,
                evidence_note="离职审批通过且离职确认单双签完成自动触发",
                created_by=actor,
            )
            rec = CertificateRecord.objects.create(
                person=person,
                application=app,
                certificate_type=tpl.certificate_type if tpl else "全职离职证明",
                company_id=company_id,
                source_contract_id=source_contract_id,
                template_version=tpl.current_version if tpl else None,
                baseplate=bp,
                issue_date=today,
                rendered_fields_snapshot=rendered_fields,
                delivery_channel="FEISHU_BOT",
                status=initial_status,
                skip_or_block_reason="；".join(needs_review_reasons),
                resignation_dedup_key=dedup_key,
                created_by=actor,
            )
            audit_services.record_business_operation(
                actor=actor,
                action="certificate_record.resignation_auto_queued",
                object_type="certificate_record",
                object_id=str(rec.pk),
                after={
                    "person_id": person.pk,
                    "company_id": company_id,
                    "certificate_type": rec.certificate_type,
                    "status": rec.status,
                },
            )
            if initial_status == CertificateRecord.Status.QUEUED and not sync_deliver:
                transaction.on_commit(lambda: _enqueue_certificate_deliveries([rec.pk]))
    except IntegrityError:
        existing_after = CertificateRecord.objects.filter(resignation_dedup_key=dedup_key).first()
        return {
            "triggered": False,
            "deduplicated": True,
            "reason": "该次离职已生成唯一离职证明记录",
            "record_id": existing_after.pk if existing_after else None,
            "status": existing_after.status if existing_after else "",
        }

    if initial_status == CertificateRecord.Status.QUEUED and sync_deliver:
        process_certificate_record_delivery(
            rec.pk,
            actor=actor,
            converter=converter,
            transport=transport,
        )
        rec.refresh_from_db()

    return {
        "triggered": True,
        "deduplicated": False,
        "reason": "；".join(needs_review_reasons)
        if needs_review_reasons
        else "双条件满足已触发离职证明推送",
        "record_id": rec.pk,
        "status": rec.status,
    }


def trigger_resignation_certificate_evaluation_api(
    actor, payload: dict[str, Any]
) -> dict[str, Any]:
    """供人事或审批流在离职审批通过/离职确认单双签后显式检查并触发离职证明。"""
    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)
    person_id = int(payload["person_id"])
    _assert_person_visible(visible_people_qs, person_id)
    return evaluate_resignation_certificate_readiness(
        person_id,
        resignation_id=payload.get("resignation_id"),
        personnel_change_id=payload.get("personnel_change_id"),
        actor=actor,
        sync_deliver=False,
    )
