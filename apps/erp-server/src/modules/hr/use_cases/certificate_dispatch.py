"""MMOS 2.18.0 闭环 D：证明 5 步批量办理、飞书机器人单聊推送、结果核查/单条重试与离职双条件触发。"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
from contextlib import suppress
from datetime import date, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import IntegrityError, transaction
from django.db.models import Q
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
    EmploymentAssignment,
    EmploymentContract,
    Person,
    PersonnelChange,
    Resignation,
)
from .contract_batch_dispatch import (
    _assert_person_visible,
    _is_global_people_scope,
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
    render_preview_pdf_cached,
)
from .onboarding_access import permits_contract_action, permits_contract_template_action

logger = logging.getLogger("modules.hr.certificate_dispatch")
BJ = ZoneInfo("Asia/Shanghai")
MAX_CERT_BATCH_SIZE = 100
_PREVIEW_TOKEN_TTL_SECONDS = 1800
_CERT_ISSUED_PATH_RE = re.compile(r"^hr/certificates/issued/\d+/\d+_[0-9a-f]+\.pdf$")
_ACTIVE_APP_RECORD_STATUSES = (
    CertificateRecord.Status.QUEUED,
    CertificateRecord.Status.SENDING,
    CertificateRecord.Status.SENT,
    CertificateRecord.Status.RESULT_PENDING,
)
_SALARY_CERT_TYPE_KEYWORDS = ("薪资", "收入", "工资", "薪酬")
_SALARY_CERT_VAR_KEYWORDS = (
    "薪资",
    "月薪",
    "年薪",
    "工资",
    "收入",
    "薪酬",
    "基本工资",
    "岗位工资",
    "绩效",
    "补贴",
)

RESIGNATION_CERT_TYPES = frozenset({"全职离职证明", "离职证明"})

_FEISHU_BOT_ERROR_REASON_ZH: dict[str, str] = {
    "bot_file_upload_rejected": (
        "飞书应用上传文件权限不足（请核对开放平台 im:resource:upload 权限）或文件上传被拒"
    ),
    "bot_send_rejected": "飞书机器人发送单聊消息被拒",
    "bot_token_unavailable": "飞书机器人应用配置或凭据不可用",
    "feishu_bot_not_configured": "飞书机器人应用配置或凭据不可用",
    "feishu_app_unknown": "飞书机器人应用配置或凭据不可用",
    "bot_file_invalid": "证明文件校验或大小不合规",
    "bot_file_too_large": "证明文件校验或大小不合规",
    "bot_file_name_invalid": "证明文件校验或大小不合规",
    "bot_file_type_invalid": "证明文件校验或大小不合规",
    "bot_recipient_invalid": "收件人飞书账号无效或未通过本人核验",
    "bot_recipient_unverified": "收件人飞书账号无效或未通过本人核验",
    "bot_content_invalid": "飞书消息请求参数或响应格式异常",
    "bot_message_key_invalid": "飞书消息请求参数或响应格式异常",
    "bot_response_invalid": "飞书消息请求参数或响应格式异常",
}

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


def _delete_storage_safely(path: str) -> None:
    if not path:
        return
    with suppress(Exception):
        default_storage.delete(path)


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


def _is_salary_certificate(
    certificate_type: str,
    declared_variables: list[str] | tuple[str, ...] | None = None,
) -> bool:
    clean_type = str(certificate_type or "").strip()
    if any(kw in clean_type for kw in _SALARY_CERT_TYPE_KEYWORDS):
        return True
    for var_name in declared_variables or []:
        clean_var = str(var_name or "").strip()
        if any(kw in clean_var for kw in _SALARY_CERT_VAR_KEYWORDS):
            return True
    return False


def _is_record_salary_certificate(rec: CertificateRecord) -> bool:
    declared = (
        list(rec.template_version.declared_variables or [])
        if rec.template_version_id and rec.template_version is not None
        else []
    )
    snap_keys = (
        list(rec.rendered_fields_snapshot.keys())
        if isinstance(rec.rendered_fields_snapshot, dict)
        else []
    )
    return _is_salary_certificate(rec.certificate_type, declared + snap_keys)


def _is_application_salary_certificate(app: CertificateApplication) -> bool:
    app_keys = (
        list(app.application_fields.keys()) if isinstance(app.application_fields, dict) else []
    )
    return _is_salary_certificate(app.certificate_type, app_keys)


def _can_access_salary_cert_for_person(actor, person_id: int) -> bool:
    if iam.business_permissions_enabled():
        from ..services import can_access_person_sensitive_field

        return can_access_person_sensitive_field(actor, int(person_id), "hr.view_person_salary")
    return bool(getattr(actor, "is_superuser", False) or actor.has_perm("hr.view_person_salary"))


def _preview_token_cache_key(actor_id: int, fingerprint: str) -> str:
    return f"mmos:cert_preview_verified:{actor_id}:{fingerprint}"


def _make_cert_preview_token(actor_id: int, fingerprint: str, sample_person_id: int) -> str:
    secret = (getattr(settings, "SECRET_KEY", "") or "mmos-cert-preview").encode("utf-8")
    msg = f"cert_preview:{actor_id}:{fingerprint}:{sample_person_id}".encode()
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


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


def _has_signed_resignation_confirmation(
    person_id: int,
    *,
    resignation: Resignation | None = None,
    change: PersonnelChange | None = None,
) -> EmploymentContract | None:
    """查找本次在职/离职周期内已双签的离职确认单（防止返聘员工误复用上一周期旧确认单）。"""

    person = Person.objects.filter(pk=person_id).only("hire_date").first()
    latest_asgn = (
        EmploymentAssignment.objects.filter(person_id=person_id)
        .order_by("-effective_from", "-pk")
        .only("effective_from")
        .first()
    )
    cycle_candidates = [
        d
        for d in (
            person.hire_date if person else None,
            latest_asgn.effective_from if latest_asgn else None,
        )
        if d is not None
    ]
    cycle_start = max(cycle_candidates) if cycle_candidates else None

    for contract in EmploymentContract.objects.filter(
        status="ACTIVE",
        details__person_id=person_id,
        details__contract_category="RESIGNATION_CONFIRMATION",
    ).order_by("-pk"):
        det = contract.details if isinstance(contract.details, dict) else {}
        if not (
            det.get("state") in {"signed", "archived"} or det.get("signing_status") == "signed"
        ):
            continue
        if resignation is not None and det.get("resignation_id") is not None:
            try:
                if int(det["resignation_id"]) != resignation.pk:
                    continue
            except (TypeError, ValueError):
                pass
        if change is not None and det.get("personnel_change_id") is not None:
            try:
                if int(det["personnel_change_id"]) != change.pk:
                    continue
            except (TypeError, ValueError):
                pass
        explicit_date = (
            _parse_date_flexible(det.get("signed_at"))
            or _parse_date_flexible(det.get("completed_at"))
            or _parse_date_flexible(det.get("effective_date"))
            or _parse_date_flexible(det.get("starts_on"))
        )
        if cycle_start is not None:
            if explicit_date is not None:
                if explicit_date < cycle_start:
                    continue
            elif contract.created_at is not None:
                created_day = contract.created_at.astimezone(BJ).date()
                if created_day < cycle_start - timedelta(days=30):
                    continue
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
                "manual_application_no": r.get("manual_application_no") or "",
                "manual_evidence_note": r.get("manual_evidence_note") or "",
                "company_id": r["company_id"],
                "baseplate_id": r["baseplate_id"],
                "issue_date": r["issue_date"].isoformat()
                if isinstance(r["issue_date"], date)
                else str(r["issue_date"] or ""),
                "skip": r["skip"],
                "skip_reason": r.get("skip_reason") or "",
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
    can_retry_val = bool(
        can_manage
        and rec.status == CertificateRecord.Status.FAILED
        and bool(rec.pdf_file_path)
        and bool(rec.pdf_sha256)
        and latest is not None
        and latest.status == CertificateDeliveryAttempt.Status.FAILED
    )
    has_blocking_attempt = any(
        a is not None
        and a.status
        in {
            CertificateDeliveryAttempt.Status.SENDING,
            CertificateDeliveryAttempt.Status.RESULT_PENDING,
            CertificateDeliveryAttempt.Status.SENT,
        }
        for a in att_list
    )
    can_reverify_val = bool(
        can_manage
        and not has_blocking_attempt
        and (
            rec.status == CertificateRecord.Status.NEEDS_REVIEW
            or (rec.status == CertificateRecord.Status.FAILED and not can_retry_val)
        )
    )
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
        "can_retry": can_retry_val,
        "can_reverify": can_reverify_val,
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
    all_rows = list(qs.order_by("-created_at", "-id"))
    filtered_rows = [
        r
        for r in all_rows
        if not _is_application_salary_certificate(r)
        or _can_access_salary_cert_for_person(actor, r.person_id)
    ]
    total = len(filtered_rows)
    rows = filtered_rows[offset : offset + limit]
    names = iam.user_display_names({r.created_by_id for r in rows if r.created_by_id})
    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [_serialize_application(r, names) for r in rows],
    }


@sensitive_variables()
def create_certificate_application(
    actor,
    payload: dict[str, Any],
    *,
    allow_internal_channels: bool = False,
) -> dict[str, Any]:
    """登记证明申请或审批凭据（外部仅可建 HR_MANUAL_EVIDENCE，且离职证明严禁绕过双前置条件）。"""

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

    if (
        not allow_internal_channels
        and source_channel != CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE
    ):
        raise HttpError(
            422,
            "外部登记接口仅允许登记「人事按实际审批凭据（HR_MANUAL_EVIDENCE）」，"
            "严禁手工伪造审批同步或离职自动触发单据",
        )

    # §6.4 红线：离职证明禁止通过手工登记凭据绕过「离职审批通过 + 离职确认单双签完成」
    if (
        _is_resignation_cert_type(cert_type)
        and source_channel == CertificateApplication.SourceChannel.HR_MANUAL_EVIDENCE
    ):
        raise HttpError(
            422,
            "全职离职证明严禁通过手工凭据登记绕过双前置条件（须同时满足离职审批通过与离职确认单双签完成）",
        )

    app_fields = {
        str(k).strip(): str(v)
        for k, v in dict(payload.get("application_fields") or {}).items()
        if isinstance(k, str) and k.strip() and v is not None
    }
    if _is_salary_certificate(cert_type, list(app_fields.keys())) and (
        not _can_access_salary_cert_for_person(actor, person.pk)
    ):
        raise PermissionDenied(
            "缺少查看人员薪资权限（hr.view_person_salary），无权登记薪资类证明申请"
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
    is_salary_cert = _is_salary_certificate(tpl.certificate_type, declared_vars)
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
        if is_salary_cert and not _can_access_salary_cert_for_person(actor, person.pk):
            raise PermissionDenied(
                "缺少查看人员薪资权限（hr.view_person_salary），无权为该员工办理薪资类证明"
            )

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
            blockers.append(f"主体核对未通过：{comp_res['error_message']}")
        elif resolved_company_id != tpl.company_id:
            blockers.append(
                f"员工对应主合同主体为「{resolved_company_name}」，与所选证明模板签发公司"
                f"「{tpl.company.organization_name}」不一致，禁止跨公司使用预盖章底板"
            )

        # 2. 核对证明申请依据（离职证明双条件；常规证明查待办/多条选择/手工凭据并排除已占用）
        resignation_obj: Resignation | None = None
        chg_obj: PersonnelChange | None = None
        resignation_dedup_key = ""
        selected_app: CertificateApplication | None = None
        candidate_apps_payload: list[dict[str, Any]] = []
        manual_app_no = str(raw_item.get("manual_application_no") or "").strip()
        manual_evidence_note = str(raw_item.get("manual_evidence_note") or "").strip()
        requested_app_id = raw_item.get("application_id")

        if is_resign_cert:
            resignation_obj, chg_obj = _has_approved_resignation(person.pk)
            confirm_contract = _has_signed_resignation_confirmation(
                person.pk,
                resignation=resignation_obj,
                change=chg_obj,
            )
            if resignation_obj is None and chg_obj is None:
                blockers.append("缺少已审批通过的离职记录，禁止开具离职证明（严禁手工凭据绕过）")
            if confirm_contract is None:
                blockers.append("离职确认单尚未完成双方签署，禁止开具离职证明（严禁手工凭据绕过）")
            if resignation_obj is not None:
                resignation_dedup_key = f"resign:{person.pk}:res:{resignation_obj.pk}"
            elif chg_obj is not None:
                resignation_dedup_key = f"resign:{person.pk}:chg:{chg_obj.pk}"
            if resignation_dedup_key:
                existing_resign_rec = (
                    CertificateRecord.objects.filter(resignation_dedup_key=resignation_dedup_key)
                    .only("id", "status")
                    .first()
                )
                if existing_resign_rec is not None:
                    if existing_resign_rec.status in {
                        CertificateRecord.Status.NEEDS_REVIEW,
                        CertificateRecord.Status.FAILED,
                    }:
                        blockers.append(
                            "该次离职已存在待人工复核或失败的离职证明记录，请前往「证明办理记录」点击「重新核验并重发」，无需重复建单"
                        )
                    else:
                        blockers.append("该次离职已生成唯一离职证明记录，禁止重复开具")
        else:
            occupied_app_ids = set(
                CertificateRecord.objects.filter(
                    person_id=person.pk,
                    application_id__isnull=False,
                    status__in=_ACTIVE_APP_RECORD_STATUSES,
                ).values_list("application_id", flat=True)
            )
            all_apps = list(
                CertificateApplication.objects.select_related("person")
                .filter(person_id=person.pk, certificate_type=tpl.certificate_type)
                .order_by("-created_at", "-id")
            )
            unoccupied_apps = [a for a in all_apps if a.pk not in occupied_app_ids]
            approved_apps = [
                a
                for a in unoccupied_apps
                if a.approval_status == CertificateApplication.ApprovalStatus.APPROVED
            ]
            names_map = iam.user_display_names(
                {a.created_by_id for a in unoccupied_apps if a.created_by_id}
            )
            candidate_apps_payload = [_serialize_application(a, names_map) for a in unoccupied_apps]

            if requested_app_id is not None:
                req_id_int = int(requested_app_id)
                if req_id_int in occupied_app_ids:
                    blockers.append("所选证明申请单已用于办理或推送其他证明，禁止重复使用")
                else:
                    selected_app = next((a for a in unoccupied_apps if a.pk == req_id_int), None)
                    if selected_app is None:
                        blockers.append("指定的证明申请单不存在或不属于当前员工/证明类型")
                    elif (
                        selected_app.approval_status
                        != CertificateApplication.ApprovalStatus.APPROVED
                    ):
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
                a.approval_status == CertificateApplication.ApprovalStatus.PENDING
                for a in unoccupied_apps
            ):
                blockers.append("该员工的证明申请仍在审批中，审批通过前禁止发送")
            else:
                blockers.append(
                    "未找到已通过的证明申请单，请先同步审批通过单据或填写实际审批凭据编号/说明"
                )

        # 审批同步申请单字段只读锁定（is_approval_readonly=True 时禁止手工改填申请编号及审批字段）
        approval_readonly_fields: set[str] = set()
        if selected_app is not None and selected_app.is_approval_readonly:
            approval_readonly_fields.add("申请编号")
            for k, v in dict(selected_app.application_fields or {}).items():
                if isinstance(k, str) and k.strip() and str(v).strip():
                    approval_readonly_fields.add(k.strip())
            illegal_approval_keys = [
                k
                for k in field_overrides
                if k in approval_readonly_fields and k not in CERT_CONTROLLED_READONLY_FIELDS
            ]
            if illegal_approval_keys:
                blockers.append(
                    f"审批同步只读字段禁止手动改填：{'、'.join(sorted(illegal_approval_keys))}"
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
            readonly = (
                var_name in CERT_CONTROLLED_READONLY_FIELDS or var_name in approval_readonly_fields
            )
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
                    and k not in approval_readonly_fields
                },
                "resolved_fields": resolved_fields,
                "field_metas": field_metas,
                "_resignation_dedup_key": resignation_dedup_key,
                "_resignation_id": resignation_obj.pk if resignation_obj else None,
                "_personnel_change_id": chg_obj.pk if chg_obj else None,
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
) -> tuple[bytes, int, str, int, str, str]:
    """证明样例预览 PDF（2 路并发限流 + 签发服务端预览令牌；叠加预盖章底板；绝不触发飞书推送）。"""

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
        content_pdf, _, _, _ = render_preview_pdf_cached(
            source_bytes=source_bytes,
            context=target["resolved_fields"],
            converter=converter,
        )
        merged_pdf, page_count = compose_certificate_pdf_with_baseplate(
            content_pdf, bp_bytes, bp.file_type
        )
    except ContractRenderError as exc:
        status_code = 503 if exc.code == "PREVIEW_BUSY" else 422
        raise HttpError(status_code, exc.message) from None
    except integration_services.STORAGE_IO_ERRORS:
        raise HttpError(422, "证明模板或预盖章底板读取失败") from None

    fingerprint = preflight["preflight_fingerprint"]
    sample_pid = int(target["person_id"])
    actor_id = int(getattr(actor, "pk", 0) or 0)
    preview_token = _make_cert_preview_token(actor_id, fingerprint, sample_pid)
    cache.set(
        _preview_token_cache_key(actor_id, fingerprint),
        {"token": preview_token, "sample_person_id": sample_pid},
        timeout=_PREVIEW_TOKEN_TTL_SECONDS,
    )

    return (
        merged_pdf,
        page_count,
        fingerprint,
        sample_pid,
        target["item_key"],
        preview_token,
    )


def _refresh_cert_batch_counts(batch_id: int) -> None:
    statuses = list(
        CertificateRecord.objects.filter(batch_id=batch_id).values_list("status", flat=True)
    )
    CertificateDispatchBatch.objects.filter(pk=batch_id).update(
        total_count=len(statuses),
        queued_count=sum(
            1
            for s in statuses
            if s in {CertificateRecord.Status.QUEUED, CertificateRecord.Status.SENDING}
        ),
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


def _enqueue_certificate_retry(record_id: int, retry_of_attempt_id: int) -> None:
    from ..tasks import process_certificate_record_delivery_task

    process_certificate_record_delivery_task.delay(
        record_id,
        retry_of_attempt_id=retry_of_attempt_id,
    )


@sensitive_variables()
def dispatch_certificate_batch(actor, payload: dict[str, Any]) -> dict[str, Any]:
    """确认提交证明批量办理：复核指纹/预览令牌/账号防换绑/有序锁建档，事务提交后异步入队飞书单聊推送。"""

    _require_issue_certificates(actor)
    _visible_people_scope_and_qs(actor)

    idempotency_key = str(payload.get("idempotency_key") or "").strip()
    preview_fingerprint = str(payload.get("preview_fingerprint") or "").strip()
    preview_token = str(payload.get("preview_token") or "").strip()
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

    sample_person_id = int(payload.get("sample_person_id") or sendable_rows[0]["person_id"])
    actor_id = int(getattr(actor, "pk", 0) or 0)
    cached_preview = cache.get(_preview_token_cache_key(actor_id, preview_fingerprint))
    expected_token = _make_cert_preview_token(actor_id, preview_fingerprint, sample_person_id)
    token_ok = False
    if preview_token and hmac.compare_digest(preview_token, expected_token):
        token_ok = isinstance(cached_preview, dict) and hmac.compare_digest(
            str(cached_preview.get("token") or ""), preview_token
        )
    if not token_ok:
        raise HttpError(
            409,
            "PREVIEW_REQUIRED：请先完成 Step 4 成品样例 PDF 预览并获取有效预览令牌后再确认发送",
        )

    is_resign_cert = _is_resignation_cert_type(preflight["certificate_type"])
    lock_person_ids = sorted({int(r["person_id"]) for r in preflight["items"]})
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
                        application_id=None,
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
                resign_dedup_key = row.get("_resignation_dedup_key") or None
                if is_resign_cert:
                    # 离职证明严禁建 HR_MANUAL_EVIDENCE，强制写去重键并落 RESIGNATION_AUTO
                    if not resign_dedup_key:
                        raise HttpError(422, "离职证明缺少有效离职审批依据，无法开具")
                    if CertificateRecord.objects.filter(
                        resignation_dedup_key=resign_dedup_key
                    ).exists():
                        raise HttpError(409, "该次离职已生成唯一离职证明记录，禁止重复开具")
                    created_app = CertificateApplication.objects.create(
                        person_id=row["person_id"],
                        certificate_type=preflight["certificate_type"],
                        application_no="",
                        source_channel=CertificateApplication.SourceChannel.RESIGNATION_AUTO,
                        approval_status=CertificateApplication.ApprovalStatus.APPROVED,
                        source_resignation_id=row.get("_resignation_id"),
                        source_personnel_change_id=row.get("_personnel_change_id"),
                        is_approval_readonly=True,
                        evidence_note="离职审批通过且离职确认单双签完成批量办理",
                        created_by=actor,
                    )
                    app_id = created_app.pk
                else:
                    if app_id is not None:
                        if CertificateRecord.objects.filter(
                            application_id=app_id,
                            status__in=_ACTIVE_APP_RECORD_STATUSES,
                        ).exists():
                            raise HttpError(
                                409, "所选证明申请单已用于办理或推送其他证明，禁止重复使用"
                            )
                    elif row["manual_application_no"] or row["manual_evidence_note"]:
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
                    resignation_dedup_key=resign_dedup_key,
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
        raise HttpError(409, "申请单、申请编号或离职证明记录冲突，禁止重复提交") from None

    return get_certificate_batch_detail(actor, batch.pk)


def get_certificate_batch_detail(actor, batch_id: int) -> dict[str, Any]:
    if not _can_hr_view_certificates(actor):
        raise PermissionDenied
    visible_people_qs, people_scope = _visible_people_scope_and_qs(actor)
    is_global_scope = _is_global_people_scope(people_scope)
    batch = (
        CertificateDispatchBatch.objects.select_related("template", "template_version")
        .filter(pk=batch_id)
        .first()
    )
    if batch is None:
        raise HttpError(404, "证明发送批次不存在")

    base_qs = CertificateRecord.objects.select_related(
        "person",
        "application",
        "company",
        "template_version",
        "template_version__template",
        "baseplate",
    ).filter(batch_id=batch.pk)
    has_any_records = base_qs.exists()
    if is_global_scope:
        scoped_records = list(base_qs.order_by("id"))
    else:
        scoped_records = list(
            base_qs.filter(person_id__in=visible_people_qs.values("pk")).order_by("id")
        )

    is_batch_salary = _is_salary_certificate(
        batch.template.certificate_type,
        list(batch.template_version.declared_variables or []),
    )
    records = [
        r
        for r in scoped_records
        if not (is_batch_salary or _is_record_salary_certificate(r))
        or _can_access_salary_cert_for_person(actor, r.person_id)
    ]

    actor_pk = getattr(actor, "pk", None)
    if has_any_records and not records:
        if is_batch_salary and scoped_records:
            raise PermissionDenied(
                "缺少查看人员薪资权限（hr.view_person_salary），无权查看薪资类证明批次"
            )
        if not is_global_scope and batch.created_by_id != actor_pk:
            raise PermissionDenied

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

    # 严格按可见记录裁剪 confirmed_scope_summary 并重算全部计数，绝不泄漏跨部门批次元数据
    visible_pids = {r.person_id for r in records}
    raw_summary = (
        dict(batch.confirmed_scope_summary)
        if isinstance(batch.confirmed_scope_summary, dict)
        else {}
    )
    needs_trim = (not is_global_scope) or (len(records) != batch.total_count)
    if needs_trim:
        trimmed_skipped = [
            it
            for it in (raw_summary.get("skipped_items") or [])
            if isinstance(it, dict) and it.get("person_id") in visible_pids
        ]
        trimmed_hashes = {
            k: v
            for k, v in dict(raw_summary.get("recipient_hashes") or {}).items()
            if str(k).isdigit() and int(k) in visible_pids
        }
        trimmed_sample_pid = (
            batch.sample_person_id
            if batch.sample_person_id in visible_pids
            else (records[0].person_id if records else None)
        )
        summary_out = {
            "sample_person_id": trimmed_sample_pid,
            "sendable_count": sum(
                1 for r in records if r.status != CertificateRecord.Status.SKIPPED
            ),
            "skipped_count": sum(
                1 for r in records if r.status == CertificateRecord.Status.SKIPPED
            ),
            "skipped_items": trimmed_skipped,
            "recipient_hashes": trimmed_hashes,
        }
        sample_pid_out = trimmed_sample_pid
    else:
        summary_out = raw_summary
        sample_pid_out = batch.sample_person_id

    return {
        "id": batch.pk,
        "idempotency_key": batch.idempotency_key,
        "template_id": batch.template_id,
        "template_name": batch.template.name,
        "template_version_id": batch.template_version_id,
        "template_version_no": batch.template_version.version_no,
        "certificate_type": batch.template.certificate_type,
        "sample_person_id": sample_pid_out,
        "preview_fingerprint": batch.preview_fingerprint,
        "confirmed_scope_summary": summary_out,
        "total_count": len(records),
        "queued_count": sum(
            1
            for r in records
            if r.status in {CertificateRecord.Status.QUEUED, CertificateRecord.Status.SENDING}
        ),
        "sent_count": sum(1 for r in records if r.status == CertificateRecord.Status.SENT),
        "failed_count": sum(1 for r in records if r.status == CertificateRecord.Status.FAILED),
        "result_pending_count": sum(
            1 for r in records if r.status == CertificateRecord.Status.RESULT_PENDING
        ),
        "needs_review_count": sum(
            1 for r in records if r.status == CertificateRecord.Status.NEEDS_REVIEW
        ),
        "skipped_count": sum(1 for r in records if r.status == CertificateRecord.Status.SKIPPED),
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

    if rec.status not in {
        CertificateRecord.Status.QUEUED,
        CertificateRecord.Status.SENDING,
    }:
        return {"status": "skipped", "record_status": rec.status}

    def _mark_needs_review_if_mutable(reason_text: str, error_code: str) -> dict[str, Any]:
        with transaction.atomic():
            locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
            if locked.status in {
                CertificateRecord.Status.SENT,
                CertificateRecord.Status.SENDING,
                CertificateRecord.Status.RESULT_PENDING,
            }:
                return {"status": "skipped", "record_status": locked.status}
            locked.status = CertificateRecord.Status.NEEDS_REVIEW
            locked.skip_or_block_reason = reason_text
            locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
            if locked.batch_id:
                _refresh_cert_batch_counts(locked.batch_id)
        return {"status": "needs_review", "error_code": error_code}

    # 先快速检查是否因 acks_late Worker 宕机重投而已有 SENDING 尝试（绝不重复投递！）
    if (
        rec.status == CertificateRecord.Status.SENDING
        or CertificateDeliveryAttempt.objects.filter(
            record_id=record_id, status=CertificateDeliveryAttempt.Status.SENDING
        ).exists()
    ):
        with transaction.atomic():
            locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
            sending_atts = list(
                CertificateDeliveryAttempt.objects.select_for_update().filter(
                    record_id=locked.pk,
                    status=CertificateDeliveryAttempt.Status.SENDING,
                )
            )
            if sending_atts or locked.status == CertificateRecord.Status.SENDING:
                msg = (
                    "原推送任务在确认回执前中断并重投，为防重复推送已自动转入「结果待查」，"
                    "请先核查原飞书投递状态"
                )
                for att_s in sending_atts:
                    att_s.status = CertificateDeliveryAttempt.Status.RESULT_PENDING
                    att_s.error_code = "WORKER_REDELIVERED_UNCONFIRMED"
                    att_s.error_message = msg
                    att_s.save(update_fields=["status", "error_code", "error_message"])
                locked.status = CertificateRecord.Status.RESULT_PENDING
                locked.skip_or_block_reason = msg
                locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
                if locked.batch_id:
                    _refresh_cert_batch_counts(locked.batch_id)
                audit_services.record_business_operation(
                    actor=actor,
                    action="certificate_record.delivery_result_pending",
                    object_type="certificate_record",
                    object_id=str(locked.pk),
                    after={
                        "person_id": locked.person_id,
                        "status": locked.status,
                        "error_code": "WORKER_REDELIVERED_UNCONFIRMED",
                    },
                )
                return {"status": "result_pending", "error_code": "WORKER_REDELIVERED_UNCONFIRMED"}

    # Step 1 (Outside TX): 核验本人唯一有效企业飞书账号
    is_resign_cert = _is_resignation_cert_type(rec.certificate_type)
    recipient = integration_services.verify_unique_active_hr_feishu_recipient(
        rec.person_id,
        allow_left_person=is_resign_cert,
    )
    if not recipient["ok"]:
        return _mark_needs_review_if_mutable(
            f"飞书账号核验失败：{recipient['error_message']}",
            recipient["error_code"],
        )

    # 重试执行前二次核验：原失败尝试对应的接收人四元组必须与当前账号完全一致
    orig_attempt: CertificateDeliveryAttempt | None = None
    if retry_of_attempt_id is not None:
        orig_attempt = CertificateDeliveryAttempt.objects.filter(
            pk=retry_of_attempt_id,
            record_id=rec.pk,
        ).first()
        if orig_attempt is None or orig_attempt.status != CertificateDeliveryAttempt.Status.FAILED:
            return {"status": "skipped", "error_code": "INVALID_RETRY_ORIGIN"}
        if (
            orig_attempt.recipient_person_id != rec.person_id
            or orig_attempt.verified_feishu_app_id != recipient["app_id"]
            or orig_attempt.verified_receive_id_type != recipient["receive_id_type"]
            or orig_attempt.verified_receive_id != recipient["receive_id"]
        ):
            return _mark_needs_review_if_mutable(
                "重试执行前复核发现员工企业飞书账号已变更，已拦截推送，请人工核对后再办",
                "RETRY_ACCOUNT_CHANGED",
            )

    # 校验预览确认后至异步投递期间员工企业飞书账号是否发生换绑
    if rec.batch_id and isinstance(rec.batch.confirmed_scope_summary, dict):
        expected_hashes = rec.batch.confirmed_scope_summary.get("recipient_hashes") or {}
        expected_hash = expected_hashes.get(str(rec.person_id))
        current_hash = hashlib.sha256(
            f"{recipient['app_id']}:{recipient['receive_id_type']}:{recipient['receive_id']}".encode()
        ).hexdigest()[:24]
        if expected_hash and current_hash != expected_hash:
            return _mark_needs_review_if_mutable(
                "预览确认后员工企业飞书账号发生变化，已拦截推送，请人工核对后再办",
                "FEISHU_ACCOUNT_CHANGED",
            )

    # Step 2 (Outside TX): 生成或读取原 PDF 快照（重试必须沿用原 PDF 快照并核对 sha256！）
    pdf_bytes: bytes | None = None
    pdf_path = rec.pdf_file_path or ""
    pdf_sha256 = rec.pdf_sha256 or ""
    newly_saved_path = ""

    if pdf_path:
        try:
            with default_storage.open(pdf_path, "rb") as fh:
                pdf_bytes = fh.read()
        except integration_services.STORAGE_IO_ERRORS:
            pdf_bytes = None

    if retry_of_attempt_id is not None:
        if (
            pdf_bytes is None
            or not pdf_sha256
            or orig_attempt is None
            or not orig_attempt.pdf_sha256
        ):
            return _mark_needs_review_if_mutable(
                "原证明成品 PDF 快照不可用，禁止重建覆盖重试",
                "SNAPSHOT_MISSING",
            )
        actual_sha = hashlib.sha256(pdf_bytes).hexdigest()
        if actual_sha != pdf_sha256 or actual_sha != orig_attempt.pdf_sha256:
            return _mark_needs_review_if_mutable(
                "原证明成品 PDF 哈希校验不一致，已拦截重试，请人工核对",
                "PDF_SHA256_MISMATCH",
            )

    if pdf_bytes is None:
        fresh_bp = (
            CertificateBaseplate.objects.filter(pk=rec.baseplate_id).first()
            if rec.baseplate_id
            else None
        )
        if rec.template_version is None:
            return _mark_needs_review_if_mutable(
                "证明模板版本不存在，无法重新生成证明成品",
                "TEMPLATE_VERSION_MISSING",
            )
        if fresh_bp is None:
            return _mark_needs_review_if_mutable(
                "关联预盖章底板不存在，已拦截推送",
                "BASEPLATE_NOT_FOUND",
            )
        if (
            fresh_bp.status != CertificateBaseplate.Status.APPROVED
            or fresh_bp.company_id != rec.company_id
        ):
            return _mark_needs_review_if_mutable(
                "关联预盖章底板已停用、未核准或与签发主体不一致，已拦截推送",
                "BASEPLATE_NOT_APPROVED",
            )
        try:
            try:
                with default_storage.open(rec.template_version.source_file_path, "rb") as fh:
                    tpl_bytes = fh.read()
            except integration_services.STORAGE_IO_ERRORS:
                return _mark_needs_review_if_mutable(
                    "证明模板 Word 底稿读取失败，可能为文件不存在或存储暂不可用，请核对后重试",
                    "TEMPLATE_READ_FAILED",
                )
            try:
                with default_storage.open(fresh_bp.file_path, "rb") as fh:
                    bp_bytes = fh.read()
            except integration_services.STORAGE_IO_ERRORS:
                return _mark_needs_review_if_mutable(
                    "预盖章底板文件读取失败，可能为文件不存在或存储暂不可用，请核对后重试",
                    "BASEPLATE_READ_FAILED",
                )
            filled_docx = render_docx_bytes(tpl_bytes, dict(rec.rendered_fields_snapshot or {}))
            content_pdf, _, _ = convert_docx_to_pdf(filled_docx, converter=converter)
            pdf_bytes, _ = compose_certificate_pdf_with_baseplate(
                content_pdf, bp_bytes, fresh_bp.file_type
            )
            pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
            target_path = f"hr/certificates/issued/{rec.person_id}/{rec.pk}_{pdf_sha256[:16]}.pdf"
            newly_saved_path = default_storage.save(target_path, ContentFile(pdf_bytes))
            pdf_path = newly_saved_path
        except ContractRenderError as exc:
            return _mark_needs_review_if_mutable(
                f"证明 PDF 生成失败：{exc.message}",
                exc.code,
            )
        except integration_services.STORAGE_IO_ERRORS:
            return _mark_needs_review_if_mutable(
                "证明 PDF 写入暂不可用，请核对渲染服务与存储后重试",
                "RENDER_STORAGE_IO_FAILED",
            )

    def _delete_storage_quietly(path: str) -> None:
        if path:
            with suppress(Exception):
                default_storage.delete(path)

    # Step 3 (Short Atomic TX): 持久化 PDF、切离 QUEUED->SENDING 并建唯一 Attempt(SENDING)
    # 严禁在 transaction.atomic() 内执行任何存储 I/O（孤儿文件统一在退出事务后删除）
    early_result: dict[str, Any] | None = None
    orphan_to_delete = ""
    try:
        with transaction.atomic():
            locked = CertificateRecord.objects.select_for_update().get(pk=record_id)
            existing_atts = list(
                CertificateDeliveryAttempt.objects.select_for_update()
                .filter(record_id=locked.pk)
                .order_by("-attempt_no")
            )
            if locked.status == CertificateRecord.Status.SENT or any(
                a.status == CertificateDeliveryAttempt.Status.SENT for a in existing_atts
            ):
                early_result = {"status": "already_sent"}
            elif locked.status == CertificateRecord.Status.RESULT_PENDING or any(
                a.status == CertificateDeliveryAttempt.Status.RESULT_PENDING for a in existing_atts
            ):
                early_result = {"status": "result_pending", "record_status": locked.status}
            elif locked.status == CertificateRecord.Status.SENDING or any(
                a.status == CertificateDeliveryAttempt.Status.SENDING for a in existing_atts
            ):
                msg = (
                    "原推送任务在确认回执前中断并重投，为防重复推送已自动转入「结果待查」，"
                    "请先核查原飞书投递状态"
                )
                for att_s in existing_atts:
                    if att_s.status == CertificateDeliveryAttempt.Status.SENDING:
                        att_s.status = CertificateDeliveryAttempt.Status.RESULT_PENDING
                        att_s.error_code = "WORKER_REDELIVERED_UNCONFIRMED"
                        att_s.error_message = msg
                        att_s.save(update_fields=["status", "error_code", "error_message"])
                locked.status = CertificateRecord.Status.RESULT_PENDING
                locked.skip_or_block_reason = msg
                locked.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
                if locked.batch_id:
                    _refresh_cert_batch_counts(locked.batch_id)
                audit_services.record_business_operation(
                    actor=actor,
                    action="certificate_record.delivery_result_pending",
                    object_type="certificate_record",
                    object_id=str(locked.pk),
                    after={
                        "person_id": locked.person_id,
                        "status": locked.status,
                        "error_code": "WORKER_REDELIVERED_UNCONFIRMED",
                    },
                )
                early_result = {
                    "status": "result_pending",
                    "error_code": "WORKER_REDELIVERED_UNCONFIRMED",
                }
            elif locked.status != CertificateRecord.Status.QUEUED:
                early_result = {"status": "skipped", "record_status": locked.status}
            elif retry_of_attempt_id is not None and any(
                a.retry_of_attempt_id == retry_of_attempt_id for a in existing_atts
            ):
                early_result = {"status": "skipped", "error_code": "RETRY_ALREADY_EXECUTED"}
            else:
                update_fields = ["status", "updated_at"]
                if not locked.pdf_file_path and pdf_path:
                    locked.pdf_file_path = pdf_path
                    locked.pdf_sha256 = pdf_sha256
                    update_fields.extend(["pdf_file_path", "pdf_sha256"])
                elif (
                    locked.pdf_file_path
                    and newly_saved_path
                    and locked.pdf_file_path != newly_saved_path
                ):
                    orphan_to_delete = newly_saved_path
                    newly_saved_path = ""
                locked.status = CertificateRecord.Status.SENDING
                locked.save(update_fields=update_fields)
                max_no = existing_atts[0].attempt_no if existing_atts else 0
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
        _delete_storage_quietly(newly_saved_path)
        _delete_storage_quietly(orphan_to_delete)
        raise

    if orphan_to_delete:
        _delete_storage_quietly(orphan_to_delete)

    if early_result is not None:
        _delete_storage_quietly(newly_saved_path)
        return early_result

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
        res_data = {"file_key": getattr(exc, "file_key", "") or ""}
        err_msg = (
            "飞书消息投递回执不明（超时/限流/响应异常），已转「结果待查」，"
            "请先核查原投递状态，严禁盲目重发"
        )
    except integration_services.FeishuError as exc:
        final_status = CertificateRecord.Status.FAILED
        att_status = CertificateDeliveryAttempt.Status.FAILED
        err_code = str(exc).strip() or "bot_send_rejected"
        res_data = {"file_key": getattr(exc, "file_key", "") or ""}
        reason_zh = _FEISHU_BOT_ERROR_REASON_ZH.get(err_code, "飞书接口拒绝推送")
        err_msg = f"飞书机器人推送失败：{reason_zh}，核对配置与本人账号一致后可按原文件单条重试"
    except Exception:
        # 永久红线 4：未预期异常同样回执不明，严禁自动重试或卡死在推送中，统一转结果待查
        logger.exception(
            "Unexpected error during certificate Feishu bot delivery (record_id=%s, attempt_no=%s)",
            record_id,
            attempt.attempt_no,
        )
        final_status = CertificateRecord.Status.RESULT_PENDING
        att_status = CertificateDeliveryAttempt.Status.RESULT_PENDING
        err_code = "bot_delivery_unexpected_error"
        res_data = {}
        err_msg = (
            "飞书机器人投递过程发生未预期异常，已转「结果待查」，请先核查原投递状态，严禁盲目重发"
        )

    # Step 5 (Short Atomic TX): 先落盘投递尝试与证明台账最终状态（不改写合同签署状态）
    now = timezone.now()
    audit_action = (
        "certificate_record.delivered"
        if final_status == CertificateRecord.Status.SENT
        else (
            "certificate_record.delivery_result_pending"
            if final_status == CertificateRecord.Status.RESULT_PENDING
            else "certificate_record.delivery_failed"
        )
    )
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

        audit_after = {
            "person_id": locked.person_id,
            "company_id": locked.company_id,
            "certificate_type": locked.certificate_type,
            "status": locked.status,
            "attempt_no": att_locked.attempt_no,
            "delivery_channel": "FEISHU_BOT",
            "message_id": att_locked.feishu_message_id,
            "error_code": err_code,
        }

    # 状态已安全提交；次级审计写入异常不得反向回滚已投递单据使其锁死在 SENDING
    try:
        audit_services.record_business_operation(
            actor=actor,
            action=audit_action,
            object_type="certificate_record",
            object_id=str(record_id),
            after=audit_after,
        )
    except Exception:
        logger.exception(
            "Failed to record certificate delivery audit log after state commit "
            "(record_id=%s, status=%s, attempt_no=%s)",
            record_id,
            final_status,
            attempt.attempt_no,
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
    """Return True if actor has HR scope (with salary gate) or is the owner self."""
    if _can_hr_view_certificates(actor):
        visible_people_qs, _ = _visible_people_scope_and_qs(actor)
        if visible_people_qs.filter(pk=record.person_id).exists() and (
            not _is_record_salary_certificate(record)
            or _can_access_salary_cert_for_person(actor, record.person_id)
        ):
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
    actor_pid = iam.active_person_id(actor)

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
            if visible_people_qs.filter(pk=person_id).exists():
                qs = qs.filter(person_id=person_id)
            elif actor_pid is not None and int(person_id) == actor_pid:
                # 部门 HR 查看自己本人的已发成品证明（即使本人不在其管理范围）
                qs = qs.filter(person_id=actor_pid, status=CertificateRecord.Status.SENT)
            else:
                raise PermissionDenied
        else:
            qs = qs.filter(person_id__in=visible_people_qs.values("pk"))
    else:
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

    all_rows = list(qs.order_by("-created_at", "-id"))
    if can_hr_view:
        filtered_rows = [
            r
            for r in all_rows
            if not _is_record_salary_certificate(r)
            or _can_access_salary_cert_for_person(actor, r.person_id)
            or (
                actor_pid is not None
                and actor_pid == r.person_id
                and r.status == CertificateRecord.Status.SENT
            )
        ]
    else:
        filtered_rows = all_rows

    total = len(filtered_rows)
    rows = filtered_rows[offset : offset + limit]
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
    """下载成品证明 PDF：HR 依范围及薪资权限下载，部门 HR/员工本人回退本人已发成品自查。"""

    rec = (
        CertificateRecord.objects.select_related("person", "template_version")
        .filter(pk=record_id)
        .first()
    )
    if rec is None:
        raise HttpError(404, "证明记录不存在")
    if not _resolve_cert_record_access(actor, rec):
        raise PermissionDenied("无权下载该证明成品文件")

    if not rec.pdf_file_path:
        raise HttpError(404, "该证明记录尚未生成成品 PDF")
    if not _CERT_ISSUED_PATH_RE.fullmatch(rec.pdf_file_path.replace("\\", "/")):
        raise HttpError(404, "成品证明文件路径无效")
    try:
        stream = default_storage.open(rec.pdf_file_path, "rb")
    except integration_services.STORAGE_IO_ERRORS:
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
        rec = (
            CertificateRecord.objects.select_for_update(of=("self",))
            .select_related("template_version")
            .filter(pk=record_id)
            .first()
        )
        if rec is None:
            raise HttpError(404, "证明记录不存在")
        _assert_person_visible(visible_people_qs, rec.person_id)
        if _is_record_salary_certificate(rec) and not _can_access_salary_cert_for_person(
            actor, rec.person_id
        ):
            raise PermissionDenied("缺少查看人员薪资权限（hr.view_person_salary）")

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
    """受控单条重试：事务锁内原子校验并置 QUEUED，仅 FAILED 且账号未变更时沿用原 PDF 重试。"""

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    retry_attempt_id: int | None = None
    with transaction.atomic():
        rec = (
            CertificateRecord.objects.select_for_update(of=("self",))
            .select_related("template_version")
            .filter(pk=record_id)
            .first()
        )
        if rec is None:
            raise HttpError(404, "证明记录不存在")
        _assert_person_visible(visible_people_qs, rec.person_id)
        if _is_record_salary_certificate(rec) and not _can_access_salary_cert_for_person(
            actor, rec.person_id
        ):
            raise PermissionDenied("缺少查看人员薪资权限（hr.view_person_salary）")

        if rec.status == CertificateRecord.Status.RESULT_PENDING:
            raise HttpError(409, "该记录处于「结果待查」，严禁直接重发，请先核查原投递状态")
        if rec.status == CertificateRecord.Status.SENT:
            raise HttpError(409, "该证明已发送成功，禁止重复发送")
        if rec.status in {CertificateRecord.Status.QUEUED, CertificateRecord.Status.SENDING}:
            raise HttpError(409, "该证明正在推送队列中，禁止重复点击重试")
        if rec.status != CertificateRecord.Status.FAILED:
            raise HttpError(
                409, f"仅「明确失败（FAILED）」状态的证明允许单条重试（当前：{rec.status}）"
            )
        if not rec.pdf_file_path or not rec.pdf_sha256:
            raise HttpError(409, "缺少原始成品 PDF 快照，无法按原文件重试")

        all_attempts = list(
            CertificateDeliveryAttempt.objects.select_for_update()
            .filter(record_id=rec.pk)
            .order_by("-attempt_no")
        )
        if any(
            a.status
            in {
                CertificateDeliveryAttempt.Status.SENDING,
                CertificateDeliveryAttempt.Status.RESULT_PENDING,
                CertificateDeliveryAttempt.Status.SENT,
            }
            for a in all_attempts
        ):
            raise HttpError(409, "存在进行中、结果待查或已送达的投递尝试，禁止重复发起重试")

        last_failed = all_attempts[0] if all_attempts else None
        if last_failed is None or last_failed.status != CertificateDeliveryAttempt.Status.FAILED:
            raise HttpError(409, "未找到明确失败的最新原投递尝试记录，无法重试")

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

        rec.status = CertificateRecord.Status.QUEUED
        rec.skip_or_block_reason = ""
        rec.save(update_fields=["status", "skip_or_block_reason", "updated_at"])
        if rec.batch_id:
            _refresh_cert_batch_counts(rec.batch_id)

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
        retry_attempt_id = last_failed.pk
        if not (sync_execute or transport is not None):
            transaction.on_commit(
                lambda rid=rec.pk, aid=last_failed.pk: _enqueue_certificate_retry(rid, aid)
            )

    if sync_execute or transport is not None:
        process_certificate_record_delivery(
            record_id,
            actor=actor,
            retry_of_attempt_id=retry_attempt_id,
            converter=converter,
            transport=transport,
        )

    return get_certificate_record_detail(actor, record_id)


@sensitive_variables()
def reverify_certificate_record(
    actor,
    record_id: int,
    *,
    converter=None,
    transport=None,
    sync_execute: bool = False,
) -> dict[str, Any]:
    """对处于「人工复核（NEEDS_REVIEW）」或明确失败且未锁死的证明记录重新核验前置条件并重新入队推送。

    严格遵守铁律 1：全部外部飞书账号核验、模板/底板与公司主体解析均在事务与锁外执行，
    仅在短事务内持行锁原子更新记录状态并经 transaction.on_commit 异步投递。
    """

    _require_issue_certificates(actor)
    visible_people_qs, _ = _visible_people_scope_and_qs(actor)

    rec = (
        CertificateRecord.objects.select_related(
            "batch",
            "person",
            "person__company",
            "person__organization",
            "person__position",
            "person__work_location_ref",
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
        raise HttpError(404, "证明记录不存在")
    _assert_person_visible(visible_people_qs, rec.person_id)
    if _is_record_salary_certificate(rec) and not _can_access_salary_cert_for_person(
        actor, rec.person_id
    ):
        raise PermissionDenied("缺少查看人员薪资权限（hr.view_person_salary）")

    if rec.status == CertificateRecord.Status.RESULT_PENDING:
        raise HttpError(409, "该记录处于「结果待查」，严禁直接重发，请先核查原投递状态")
    if rec.status == CertificateRecord.Status.SENT:
        raise HttpError(409, "该证明已发送成功，无需重新核验")
    if rec.status in {CertificateRecord.Status.QUEUED, CertificateRecord.Status.SENDING}:
        raise HttpError(409, "该证明正在推送队列中，请勿重复操作")
    if rec.status not in {
        CertificateRecord.Status.NEEDS_REVIEW,
        CertificateRecord.Status.FAILED,
    }:
        raise HttpError(409, f"当前状态不支持重新核验并重发（当前状态：{rec.status}）")

    latest_attempt_probe = (
        CertificateDeliveryAttempt.objects.filter(record_id=rec.pk).order_by("-attempt_no").first()
    )
    if (
        rec.status == CertificateRecord.Status.FAILED
        and bool(rec.pdf_file_path)
        and bool(rec.pdf_sha256)
        and latest_attempt_probe is not None
        and latest_attempt_probe.status == CertificateDeliveryAttempt.Status.FAILED
    ):
        raise HttpError(
            409,
            "该记录已生成成品 PDF 且最新投递明确失败，"
            "请使用「单条重试」按原文件重试，严禁绕过原文件校验",
        )

    if CertificateDeliveryAttempt.objects.filter(
        record_id=rec.pk,
        status__in=[
            CertificateDeliveryAttempt.Status.SENDING,
            CertificateDeliveryAttempt.Status.RESULT_PENDING,
            CertificateDeliveryAttempt.Status.SENT,
        ],
    ).exists():
        raise HttpError(409, "该记录存在进行中、结果待查或已送达的投递尝试，禁止重新核验重发")

    person = rec.person
    today = timezone.localdate(timezone=BJ)
    is_resign_cert = _is_resignation_cert_type(rec.certificate_type)
    needs_review_reasons: list[str] = []
    company_id: int | None = rec.company_id
    company_obj: Organization | None = rec.company
    source_contract_id: int | None = rec.source_contract_id
    tpl: CertificateTemplate | None = (
        rec.template_version.template if rec.template_version_id else None
    )
    tpl_version: CertificateTemplateVersion | None = rec.template_version
    bp: CertificateBaseplate | None = rec.baseplate
    issue_date_val: date = rec.issue_date or today
    res_obj: Resignation | None = None

    if is_resign_cert:
        res_obj, chg_obj = _has_approved_resignation(person.pk)
        confirm_contract = _has_signed_resignation_confirmation(
            person.pk,
            resignation=res_obj,
            change=chg_obj,
        )
        if res_obj is None and chg_obj is None:
            needs_review_reasons.append("离职审批尚未通过，暂不可开具离职证明")
        if confirm_contract is None:
            needs_review_reasons.append("离职确认单尚未完成双方签署，暂不可开具离职证明")

        as_of = res_obj.last_working_date if res_obj and res_obj.last_working_date else today
        comp_res = resolve_contract_company_for_event(
            person.pk,
            event_type=EVENT_RESIGNATION_CERT,
            as_of_date=as_of,
            require_signing_entity=False,
        )
        if not comp_res["ok"]:
            needs_review_reasons.append(f"离职前主合同主体不明确：{comp_res['error_message']}")
            company_id = None
            company_obj = None
            source_contract_id = None
            tpl = None
            tpl_version = None
            bp = None
        else:
            company_id = comp_res["company_id"]
            source_contract_id = comp_res["source_contract_id"]
            company_obj = Organization.objects.filter(pk=company_id).first()
            tpl = (
                CertificateTemplate.objects.select_related(
                    "company", "baseplate", "current_version", "current_version__baseplate"
                )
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
                tpl_version = None
                bp = None
                needs_review_reasons.append(
                    f"签约主体「{comp_res['company_name']}」尚未发布可用的《全职离职证明》模板"
                )
            else:
                tpl_version = tpl.current_version
                bp = (
                    tpl_version.baseplate
                    if (
                        tpl_version.baseplate is not None
                        and tpl_version.baseplate.status == CertificateBaseplate.Status.APPROVED
                        and tpl_version.baseplate.company_id == company_id
                    )
                    else tpl.baseplate
                )
                if (
                    bp is None
                    or bp.status != CertificateBaseplate.Status.APPROVED
                    or bp.company_id != company_id
                ):
                    needs_review_reasons.append(
                        f"签约主体「{comp_res['company_name']}」缺少同公司已核准预盖章底板"
                    )
    else:
        app = rec.application
        p_start = app.applicable_period_start if app else None
        p_end = app.applicable_period_end if app else None
        if company_id is None:
            comp_res = resolve_contract_company_for_event(
                person.pk,
                event_type=EVENT_IN_SERVICE,
                as_of_date=issue_date_val,
                period_start=p_start,
                period_end=p_end,
                require_signing_entity=False,
            )
            if comp_res["ok"]:
                company_id = comp_res["company_id"]
                source_contract_id = comp_res["source_contract_id"]
                company_obj = Organization.objects.filter(pk=company_id).first()
            else:
                needs_review_reasons.append(f"签约主体不明确：{comp_res['error_message']}")

        # 优先刷新同一模板的最新已发布 current_version（解决升版或换底板后死锁）
        refreshed_tpl: CertificateTemplate | None = None
        if tpl is not None:
            refreshed_tpl = (
                CertificateTemplate.objects.select_related(
                    "company", "baseplate", "current_version", "current_version__baseplate"
                )
                .filter(
                    pk=tpl.pk,
                    status=CertificateTemplate.Status.PUBLISHED,
                    current_version__isnull=False,
                )
                .first()
            )
        if refreshed_tpl is None and company_id is not None:
            refreshed_tpl = (
                CertificateTemplate.objects.select_related(
                    "company", "baseplate", "current_version", "current_version__baseplate"
                )
                .filter(
                    company_id=company_id,
                    certificate_type=rec.certificate_type,
                    status=CertificateTemplate.Status.PUBLISHED,
                    current_version__isnull=False,
                )
                .order_by("id")
                .first()
            )
        tpl = refreshed_tpl
        tpl_version = tpl.current_version if tpl is not None else None
        if tpl is None or tpl_version is None:
            needs_review_reasons.append("缺少已发布的对应证明模板版本")
        else:
            target_company_id = company_id if company_id is not None else tpl.company_id
            # 按优先级选取同公司已核准底板：新版底板 -> 模板主底板 -> 记录原底板
            candidate_bps = (tpl_version.baseplate, tpl.baseplate, rec.baseplate)
            approved_bp = next(
                (
                    cand
                    for cand in candidate_bps
                    if cand is not None
                    and cand.status == CertificateBaseplate.Status.APPROVED
                    and cand.company_id == target_company_id
                ),
                None,
            )
            bp = approved_bp or tpl_version.baseplate or tpl.baseplate
            if (
                bp is None
                or bp.status != CertificateBaseplate.Status.APPROVED
                or bp.company_id != target_company_id
            ):
                needs_review_reasons.append("缺少同签约主体已核准的预盖章底板")

    # P1-7：在解析出最终生效的模板版本（可能新增薪资变量）后，
    # 在填充薪资与写库/入队前强制复核薪资权限
    resolved_cert_type = tpl.certificate_type if tpl is not None else rec.certificate_type
    resolved_declared_vars = (
        list(tpl_version.declared_variables or []) if tpl_version is not None else []
    )
    if (
        _is_salary_certificate(resolved_cert_type, resolved_declared_vars)
        or _is_record_salary_certificate(rec)
    ) and not _can_access_salary_cert_for_person(actor, rec.person_id):
        raise PermissionDenied("缺少查看人员薪资权限（hr.view_person_salary）")

    recipient = integration_services.verify_unique_active_hr_feishu_recipient(
        person.pk,
        allow_left_person=is_resign_cert,
    )
    if not recipient["ok"]:
        needs_review_reasons.append(f"本人企业飞书账号不可用：{recipient['error_message']}")

    prev_snapshot = (
        dict(rec.rendered_fields_snapshot) if isinstance(rec.rendered_fields_snapshot, dict) else {}
    )
    rendered_fields: dict[str, str] = dict(prev_snapshot)
    if tpl_version is not None:
        sys_fields = _build_certificate_system_fields(
            person=person,
            company=company_obj,
            issue_date=issue_date_val,
            application=rec.application,
            resignation=res_obj,
        )
        mapping_by_var: dict[str, dict[str, Any]] = {}
        for m in tpl_version.field_mappings or []:
            if isinstance(m, dict) and isinstance(m.get("var"), str):
                mapping_by_var[m["var"].strip()] = m
        missing_required: list[str] = []
        for v in tpl_version.declared_variables or []:
            m = mapping_by_var.get(v) or {}
            spec = CERTIFICATE_VARIABLE_REGISTRY.get(v)
            required = bool(m.get("required", spec.default_required if spec else True))
            default_val = str(m.get("default_value") or "")
            empty_display = str(m.get("empty_display") or "")
            sys_val = sys_fields.get(v, "")
            prev_val = str(prev_snapshot.get(v) or "")
            if v in CERT_CONTROLLED_READONLY_FIELDS or sys_val != "":
                final_val = sys_val
            elif prev_val != "":
                final_val = prev_val
            elif default_val != "":
                final_val = default_val
            elif not required and empty_display != "":
                final_val = empty_display
            else:
                final_val = ""
            rendered_fields[v] = final_val
            if required and not final_val.strip():
                missing_required.append(v)
        if missing_required:
            needs_review_reasons.append(f"缺少必填证明字段：{'、'.join(missing_required)}")

    next_status = (
        CertificateRecord.Status.NEEDS_REVIEW
        if needs_review_reasons
        else CertificateRecord.Status.QUEUED
    )
    recipient_hash = (
        hashlib.sha256(
            f"{recipient['app_id']}:{recipient['receive_id_type']}:{recipient['receive_id']}".encode()
        ).hexdigest()[:24]
        if recipient["ok"]
        else ""
    )

    with transaction.atomic():
        Person.objects.select_for_update().filter(pk=rec.person_id).first()
        if rec.application_id:
            app_locked = (
                CertificateApplication.objects.select_for_update()
                .filter(pk=rec.application_id)
                .first()
            )
            if (
                app_locked is None
                or app_locked.approval_status != CertificateApplication.ApprovalStatus.APPROVED
            ):
                raise HttpError(409, "关联的证明申请单当前未处于审批通过状态，禁止重新核验重发")
            if (
                CertificateRecord.objects.filter(
                    application_id=rec.application_id,
                    status__in=_ACTIVE_APP_RECORD_STATUSES,
                )
                .exclude(pk=record_id)
                .exists()
            ):
                raise HttpError(409, "该证明申请单已被其他在途或已送达的证明记录占用，禁止重复发证")

        locked = (
            CertificateRecord.objects.select_for_update(of=("self",))
            .select_related("template_version")
            .filter(pk=record_id)
            .first()
        )
        if locked is None:
            raise HttpError(404, "证明记录不存在")
        if locked.status not in {
            CertificateRecord.Status.NEEDS_REVIEW,
            CertificateRecord.Status.FAILED,
        }:
            raise HttpError(409, f"证明记录状态已变更，当前不可重新核验（当前：{locked.status}）")
        locked_attempts = list(
            CertificateDeliveryAttempt.objects.select_for_update()
            .filter(record_id=locked.pk)
            .order_by("-attempt_no")
        )
        if any(
            a.status
            in {
                CertificateDeliveryAttempt.Status.SENDING,
                CertificateDeliveryAttempt.Status.RESULT_PENDING,
                CertificateDeliveryAttempt.Status.SENT,
            }
            for a in locked_attempts
        ):
            raise HttpError(409, "存在进行中、结果待查或已送达的投递尝试，禁止重新核验重发")
        latest_locked_att = locked_attempts[0] if locked_attempts else None
        if (
            locked.status == CertificateRecord.Status.FAILED
            and bool(locked.pdf_file_path)
            and bool(locked.pdf_sha256)
            and latest_locked_att is not None
            and latest_locked_att.status == CertificateDeliveryAttempt.Status.FAILED
        ):
            raise HttpError(
                409,
                "该记录已生成成品 PDF 且最新投递明确失败，"
                "请使用「单条重试」按原文件重试，严禁绕过原文件校验",
            )

        old_pdf_path = locked.pdf_file_path or ""
        locked.company_id = company_id
        locked.source_contract_id = source_contract_id
        locked.template_version = tpl_version
        locked.baseplate = bp
        locked.issue_date = issue_date_val
        locked.rendered_fields_snapshot = rendered_fields
        # 重新核验后由投递任务基于最新模板/底板与核验后字段重新渲染成品 PDF
        locked.pdf_file_path = ""
        locked.pdf_sha256 = ""
        locked.status = next_status
        locked.skip_or_block_reason = "；".join(needs_review_reasons)
        locked.save(
            update_fields=[
                "company",
                "source_contract_id",
                "template_version",
                "baseplate",
                "issue_date",
                "rendered_fields_snapshot",
                "pdf_file_path",
                "pdf_sha256",
                "status",
                "skip_or_block_reason",
                "updated_at",
            ]
        )
        if old_pdf_path and _CERT_ISSUED_PATH_RE.fullmatch(old_pdf_path.replace("\\", "/")):
            transaction.on_commit(lambda p=old_pdf_path: _delete_storage_safely(p))

        if locked.batch_id:
            if next_status == CertificateRecord.Status.QUEUED and recipient_hash:
                batch_locked = CertificateDispatchBatch.objects.select_for_update().get(
                    pk=locked.batch_id
                )
                summary = (
                    dict(batch_locked.confirmed_scope_summary)
                    if isinstance(batch_locked.confirmed_scope_summary, dict)
                    else {}
                )
                hashes = (
                    dict(summary.get("recipient_hashes"))
                    if isinstance(summary.get("recipient_hashes"), dict)
                    else {}
                )
                hashes[str(locked.person_id)] = recipient_hash
                summary["recipient_hashes"] = hashes
                batch_locked.confirmed_scope_summary = summary
                batch_locked.save(update_fields=["confirmed_scope_summary", "updated_at"])
            _refresh_cert_batch_counts(locked.batch_id)

        audit_services.record_business_operation(
            actor=actor,
            action="certificate_record.reverified",
            object_type="certificate_record",
            object_id=str(locked.pk),
            after={
                "person_id": locked.person_id,
                "company_id": locked.company_id,
                "certificate_type": locked.certificate_type,
                "status": locked.status,
            },
            reason=(
                "重新核验前置条件通过并重新入队推送"
                if next_status == CertificateRecord.Status.QUEUED
                else "重新核验后仍存在阻断项，维持待人工复核"
            ),
        )
        if next_status == CertificateRecord.Status.QUEUED and not (
            sync_execute or transport is not None
        ):
            transaction.on_commit(lambda rid=locked.pk: _enqueue_certificate_deliveries([rid]))

    if next_status == CertificateRecord.Status.QUEUED and (sync_execute or transport is not None):
        process_certificate_record_delivery(
            record_id,
            actor=actor,
            converter=converter,
            transport=transport,
        )

    return get_certificate_record_detail(actor, record_id)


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

    confirm_contract = _has_signed_resignation_confirmation(
        person_id,
        resignation=res_obj,
        change=chg_obj,
    )

    if res_obj is None and chg_obj is None:
        return {
            "triggered": False,
            "deduplicated": False,
            "reason": "离职审批尚未通过，暂不开具离职证明",
            "record_id": None,
            "status": "",
        }
    if confirm_contract is None:
        return {
            "triggered": False,
            "deduplicated": False,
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
        can_reuse_existing = (
            existing.status
            in {
                CertificateRecord.Status.NEEDS_REVIEW,
                CertificateRecord.Status.FAILED,
            }
            and not CertificateDeliveryAttempt.objects.filter(
                record_id=existing.pk,
                status__in=[
                    CertificateDeliveryAttempt.Status.SENDING,
                    CertificateDeliveryAttempt.Status.RESULT_PENDING,
                    CertificateDeliveryAttempt.Status.SENT,
                ],
            ).exists()
        )
        if not can_reuse_existing:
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
        return {
            "triggered": False,
            "deduplicated": False,
            "reason": "员工档案不存在",
            "record_id": None,
            "status": "",
        }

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
        mapping_by_var: dict[str, dict[str, Any]] = {}
        for m in tpl.current_version.field_mappings or []:
            if isinstance(m, dict) and isinstance(m.get("var"), str):
                mapping_by_var[m["var"].strip()] = m
        missing_required: list[str] = []
        for v in tpl.current_version.declared_variables or []:
            m = mapping_by_var.get(v) or {}
            spec = CERTIFICATE_VARIABLE_REGISTRY.get(v)
            required = bool(m.get("required", spec.default_required if spec else True))
            default_val = str(m.get("default_value") or "")
            empty_display = str(m.get("empty_display") or "")
            sys_val = sys_fields.get(v, "")
            if sys_val != "":
                final_val = sys_val
            elif default_val != "":
                final_val = default_val
            elif not required and empty_display != "":
                final_val = empty_display
            else:
                final_val = ""
            rendered_fields[v] = final_val
            if required and not final_val.strip():
                missing_required.append(v)
        if missing_required:
            needs_review_reasons.append(f"缺少必填离职证明字段：{'、'.join(missing_required)}")

    initial_status = (
        CertificateRecord.Status.NEEDS_REVIEW
        if needs_review_reasons
        else CertificateRecord.Status.QUEUED
    )
    recipient_hash = (
        hashlib.sha256(
            f"{recipient['app_id']}:{recipient['receive_id_type']}:{recipient['receive_id']}".encode()
        ).hexdigest()[:24]
        if recipient["ok"]
        else ""
    )

    try:
        with transaction.atomic():
            Person.objects.select_for_update().filter(pk=person.pk).first()
            existing_locked = (
                CertificateRecord.objects.select_for_update()
                .filter(resignation_dedup_key=dedup_key)
                .first()
            )
            if existing_locked is not None:
                can_update_existing = (
                    existing_locked.status
                    in {
                        CertificateRecord.Status.NEEDS_REVIEW,
                        CertificateRecord.Status.FAILED,
                    }
                    and not CertificateDeliveryAttempt.objects.select_for_update()
                    .filter(
                        record_id=existing_locked.pk,
                        status__in=[
                            CertificateDeliveryAttempt.Status.SENDING,
                            CertificateDeliveryAttempt.Status.RESULT_PENDING,
                            CertificateDeliveryAttempt.Status.SENT,
                        ],
                    )
                    .exists()
                )
                if not can_update_existing:
                    return {
                        "triggered": False,
                        "deduplicated": True,
                        "reason": "该次离职已生成唯一离职证明记录（并发幂等去重）",
                        "record_id": existing_locked.pk,
                        "status": existing_locked.status,
                    }
                old_pdf_path = existing_locked.pdf_file_path or ""
                existing_locked.certificate_type = (
                    tpl.certificate_type if tpl else existing_locked.certificate_type
                )
                existing_locked.company_id = company_id
                existing_locked.source_contract_id = source_contract_id
                existing_locked.template_version = tpl.current_version if tpl else None
                existing_locked.baseplate = bp
                existing_locked.issue_date = today
                existing_locked.rendered_fields_snapshot = rendered_fields
                existing_locked.pdf_file_path = ""
                existing_locked.pdf_sha256 = ""
                existing_locked.status = initial_status
                existing_locked.skip_or_block_reason = "；".join(needs_review_reasons)
                existing_locked.save(
                    update_fields=[
                        "certificate_type",
                        "company",
                        "source_contract_id",
                        "template_version",
                        "baseplate",
                        "issue_date",
                        "rendered_fields_snapshot",
                        "pdf_file_path",
                        "pdf_sha256",
                        "status",
                        "skip_or_block_reason",
                        "updated_at",
                    ]
                )
                if old_pdf_path and _CERT_ISSUED_PATH_RE.fullmatch(old_pdf_path.replace("\\", "/")):
                    transaction.on_commit(lambda p=old_pdf_path: _delete_storage_safely(p))
                if existing_locked.batch_id:
                    if initial_status == CertificateRecord.Status.QUEUED and recipient_hash:
                        batch_locked = CertificateDispatchBatch.objects.select_for_update().get(
                            pk=existing_locked.batch_id
                        )
                        summary = (
                            dict(batch_locked.confirmed_scope_summary)
                            if isinstance(batch_locked.confirmed_scope_summary, dict)
                            else {}
                        )
                        hashes = (
                            dict(summary.get("recipient_hashes"))
                            if isinstance(summary.get("recipient_hashes"), dict)
                            else {}
                        )
                        hashes[str(person.pk)] = recipient_hash
                        summary["recipient_hashes"] = hashes
                        batch_locked.confirmed_scope_summary = summary
                        batch_locked.save(update_fields=["confirmed_scope_summary", "updated_at"])
                    _refresh_cert_batch_counts(existing_locked.batch_id)
                rec = existing_locked
                audit_services.record_business_operation(
                    actor=actor,
                    action="certificate_record.resignation_reverified",
                    object_type="certificate_record",
                    object_id=str(rec.pk),
                    after={
                        "person_id": person.pk,
                        "company_id": company_id,
                        "certificate_type": rec.certificate_type,
                        "status": rec.status,
                    },
                )
            else:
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
                transaction.on_commit(lambda rid=rec.pk: _enqueue_certificate_deliveries([rid]))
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
