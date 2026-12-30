"""Scope filtering precedes aggregation, search, totals and pagination."""

import io
import json
import re
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from django.core.exceptions import EmptyResultSet, PermissionDenied
from django.db import connection, transaction
from django.db.models import Case, CharField, Count, Exists, F, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce, Substr
from django.http import FileResponse, Http404
from django.views.decorators.debug import sensitive_variables
from ninja.errors import HttpError

from modules.hr.models import Person

from ..dto.finance_approval_source import FinanceApprovalSourceError
from ..feishu.approval_client import ApprovalReadError, FeishuApprovalClient
from ..feishu.approval_field_mapping import DISPLAY_MAPPINGS
from ..feishu.attendance_forms import attendance_codes
from ..feishu.finance_approval_attachments import download_attachment_bytes
from ..feishu.oauth_client import FeishuError
from ..models import (
    ApprovalDisplayMetadata,
    ApprovalEvidence,
    ApprovalExecutionJob,
    AttendanceApprovalHistoryItem,
    AttendanceApprovalRead,
)
from .approval_display_access import (
    approval_read_scopes,
    bound_metadata,
    display_events,
    display_metadata,
    full_scope,
    outing_configs,
)
from .approval_display_latest import latest_display_ids
from .approval_display_metadata import SAFE_ERRORS, UNMATCHED_REASONS, enrich_approval_display

EXECUTION_ERRORS = {
    "approval_before_activation": "审批发起早于启用起点，仅保留观察记录",
    "approval_creation_time_required": "缺少审批发起时间，需要人工核实",
    "approval_creation_time_changed": "审批发起时间发生变化，需要人工核实",
    "approval_creation_time_invalid": "审批发起时间异常，需要人工核实",
    "past_effective_date": "首次核验时生效日期已过，需要人工核实",
    "superseded_by_later_assignment": "已有更晚的生效任职记录，该迟到审批已保留待人工核实",
    "assignment_version_changed": "人员任职已变更，需要人工核实",
    "approval_authority_denied": "执行授权已失效，请检查权限后重新核验",
    "approval_policy_expired": "人事审批执行授权已到期或停用，请续期授权后重新核验",
    "approval_type_disabled": "该审批类型已移出自动执行范围，请检查配置后重新核验",
    "approval_processing_blocked": "核验重试已停止，请检查配置后重新核验",
    "approval_target_mapping_changed": "审批目标映射已变更或停用，需要重新核验",
    "approval_retry_exhausted": "核验重试次数已用尽，请检查配置后重新核验",
    "approval_read_unavailable": "飞书读取暂不可用，请稍后重新核验",
    "approval_read_rejected": "飞书审批读取被拒绝，请检查应用权限或审批状态后重新核验",
    "approval_read_not_configured": "飞书审批读取凭证未配置，请检查集成配置",
    "approval_detail_invalid": "飞书审批详情格式异常，需要人工核实",
    "approval_detail_not_current": "飞书审批状态正在同步更新，请稍后重新核验",
    "approval_revoked_after_effect": "生效后审批已撤销，需要人工补偿",
    "approval_no_longer_approved": "审批已取消或撤销，计划已停止",
    "approval_not_approved": "审批尚未通过，暂未同步到系统",
    "approval_transfer_kind_unsupported": (
        "当前申请类型暂不支持自动同步（仅支持调岗或工作地点变更），请人工核实"
    ),
    "approval_target_mapping_required": (
        "目标部门或职位尚未配置映射，请先在飞书同步中心完成映射后重新核验"
    ),
    "approval_target_invalid": "审批单中的目标部门或职位无效或已停用，需要人工核实",
    "approval_work_location_mapping_required": (
        "目标工作地点尚未配置映射，请先在飞书同步中心完成映射后重新核验"
    ),
    "approval_work_location_target_invalid": "审批单中的目标工作地点无效，需要人工核实",
    "approval_work_location_authority_required": (
        "缺少工作地点变更执行授权，请检查执行授权后重新核验"
    ),
    "approval_subject_mapping_required": "该审批类型尚未配置人员定位规则，需要人工核实",
    "approval_subject_invalid": "审批表单中未识别到有效员工信息，需要人工核实",
    "approval_identity_conflict": (
        "员工飞书身份映射缺失或与人员主库工号、公司不一致，请检查身份映射"
    ),
    "approval_contact_unavailable": "飞书通讯录读取失败，请检查通讯录权限后重新核验",
    "approval_date_invalid": "审批表单缺少有效生效日期或日期格式异常，需要人工核实",
    "approval_mapping_required": "该审批类型尚未配置字段映射，需要人工核实",
    "approval_business_conflict": "人员当前任职或状态与审批内容冲突，需要人工核实",
    "approval_execution_queue_unavailable": "异步核验队列暂不可用，请稍后重试",
    "approval_execution_unconfirmed": "审批终态核验未确认，请稍后重新核验",
    "approval_execution_failed": "审批核验执行异常，请稍后重新核验",
    "personal_info_approval_time_invalid": "个人信息变更审批通过时间异常，需要人工核实",
    "personal_info_approval_not_current": "个人信息变更审批状态正在更新，请稍后重新核验",
    "personal_info_change_types_invalid": "个人信息变更类型不合法，需要人工核实",
    "personal_info_selected_fields_missing": "个人信息变更未填写有效变更字段，需要人工核实",
    "personal_info_field_invalid": "个人信息变更字段格式异常，需要人工核实",
    "personal_info_bank_fields_missing": "银行信息变更缺少必填字段，需要人工核实",
    "personal_info_bank_fields_invalid": "银行信息变更字段格式异常，需要人工核实",
    "personal_info_graduation_invalid": "毕业时间格式异常，需要人工核实",
    "personal_info_attachment_invalid": "个人信息变更附件异常，需要人工核实",
}


@contextmanager
def _without_jit():
    """Avoid compilation-heavy read plans without changing the caller's JIT setting."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SHOW jit")
            previous = cursor.fetchone()[0]
            cursor.execute("SET LOCAL jit = off")
        yield
        # On error, atomic rolls back this transaction/savepoint and its local setting.
        # On success, restore explicitly because an outer transaction may remain open.
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('jit', %s, true)", [previous])


FORM_DETAIL_FIELDS = 24
FORM_DETAIL_CHARS = 4000
FORM_KIND_KEYS = {
    "LEAVE": ("leave_type",),
    "OVERTIME": ("overtime_type",),
    "BUSINESS_TRIP": ("trip_type",),
    "REMOTE_WORK": ("outing_type",),
    "POSITION_TRANSFER": ("application_type", "location_change_mode"),
    "SALARY_ADJUSTMENT": ("change_kind",),
    "PROBATION_CONVERSION": ("conversion_type", "probation_result"),
    "PERSONAL_INFO_CHANGE": ("change_types",),
}


def _form_kind_keys(approval_type):
    if approval_type:
        return FORM_KIND_KEYS.get(approval_type, ())
    return tuple(dict.fromkeys(k for keys in FORM_KIND_KEYS.values() for k in keys))


def _form_kind_options(*, approval_type, full, people, person_id):
    keys = _form_kind_keys(approval_type)
    if not keys:
        return []
    meta_qs = (
        display_metadata().filter(status="READ")
        if full
        else bound_metadata().filter(person_mapping__person_id__in=people)
    ).filter(~Q(approval_code__in=set(attendance_codes())) | Q(config__in=outing_configs()))
    if approval_type:
        meta_qs = meta_qs.filter(approval_code=DISPLAY_MAPPINGS[approval_type].approval_code)
    if person_id is not None:
        meta_qs = meta_qs.filter(person_mapping__person_id=person_id)
    has_key = Q()
    for key in keys:
        has_key |= Q(outing_fields__has_key=key)
    options = set()
    for fields in meta_qs.filter(has_key).values_list("outing_fields", flat=True).distinct():
        if not isinstance(fields, dict):
            continue
        for key in keys:
            raw = fields.get(key)
            if not isinstance(raw, str):
                continue
            parts = raw.split("、") if key == "change_types" else (raw,)
            for part in parts:
                text = part.strip()
                if text:
                    options.add(text)
    return sorted(options)


def _form_kind_condition(form_kind, keys):
    cond = Q()
    for key in keys:
        if key == "change_types":
            cond |= (
                Q(outing_fields__change_types=form_kind)
                | Q(outing_fields__change_types__startswith=f"{form_kind}、")
                | Q(outing_fields__change_types__endswith=f"、{form_kind}")
                | Q(outing_fields__change_types__contains=f"、{form_kind}、")
            )
        else:
            cond |= Q(outing_fields__contains={key: form_kind})
    return cond


READ_FAILURE_REASONS: dict[str, str] = {
    "approval_detail_invalid": "飞书审批详情格式异常，暂无法解析",
    "approval_read_unavailable": "飞书审批服务暂不可用或触发限流，请稍后重试",
    "approval_read_rejected": "飞书审批读取权限或实例访问被拒绝",
    "approval_read_not_configured": "当前环境尚未配置可用的飞书审批读取应用",
    "approval_display_invalid": "审批展示资料字段校验未通过",
    "approval_display_stale": "飞书审批状态已变更，等待重新读取",
    "approval_subject_unmatched": "审批人飞书账号尚未匹配人员主库",
    "approval_subject_missing": "审批单缺少申请人/人员字段，无法识别归属",
    "approval_subject_ambiguous": "审批单包含多名人员，归属待核对",
}

_PREVIEWABLE_EVIDENCE_MIME: dict[str, str] = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".bmp": "image/bmp",
    ".txt": "text/plain; charset=utf-8",
}

_SAFE_EVIDENCE_EXTENSIONS: frozenset[str] = frozenset(
    {
        *_PREVIEWABLE_EVIDENCE_MIME,
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".csv",
        ".zip",
    }
)

_SYNC_DEDUP_TRANSPORTS = frozenset(
    {
        "HTTP_SIGNED",
        "SDK_WEBSOCKET",
        "MANUAL_SYNC",
        "API_POLL",
        "POLL_RECOVERY",
        "HISTORY_BACKFILL",
    }
)

_TRANSPORT_PRIORITY: dict[str, int] = {
    "HTTP_SIGNED": 6,
    "SDK_WEBSOCKET": 5,
    "MANUAL_SYNC": 4,
    "API_POLL": 3,
    "POLL_RECOVERY": 2,
    "HISTORY_BACKFILL": 1,
}


def _read_failure_reason(code: str) -> str:
    return READ_FAILURE_REASONS.get(code, "飞书审批读取失败，请稍后重试")


def _evidence_attachments(projection, approval_type: str) -> list[dict[str, object]]:
    if approval_type != "SALARY_ADJUSTMENT" or projection is None or projection.status != "READ":
        return []
    fields = projection.outing_fields if isinstance(projection.outing_fields, dict) else {}
    raw_list = fields.get("evidence_attachments")
    if isinstance(raw_list, list) and raw_list:
        cleaned: list[dict[str, object]] = []
        for idx, item in enumerate(raw_list[:20]):
            if isinstance(item, dict):
                name = str(item.get("name") or f"证明材料 {idx + 1}").strip()[:180]
                item_idx = item.get("index")
                cleaned.append(
                    {
                        "index": item_idx if type(item_idx) is int and item_idx >= 0 else idx,
                        "name": name or f"证明材料 {idx + 1}",
                    }
                )
        if cleaned:
            return cleaned
    # 兼容旧已读记录：仅有 attachment_count 时按数量兜底展示可读取入口
    raw_count = fields.get("attachment_count")
    try:
        count = int(str(raw_count).strip()) if raw_count not in (None, "") else 0
    except ValueError:
        count = 0
    if 0 < count <= 20:
        return [{"index": idx, "name": f"证明材料 {idx + 1}"} for idx in range(count)]
    return []


def _safe_evidence_filename(display_name: str, instance_code: str, index: int) -> tuple[str, str]:
    fallback = f"salary-evidence-{instance_code}-{index + 1}.bin"
    base = re.split(r"[/\\]", (display_name or "").strip())[-1]
    cleaned = re.sub(r'[\x00-\x1f\x7f<>:"/\\|?*]', "", base).strip(" .")
    if not cleaned:
        return fallback, ".bin"
    path = Path(cleaned)
    suffix = path.suffix.lower()
    if suffix not in _SAFE_EVIDENCE_EXTENSIONS or not path.stem.strip(" ."):
        return fallback, ".bin"
    stem = path.stem.strip(" .")[: 180 - len(suffix)]
    return (f"{stem}{suffix}" if stem else fallback), suffix


def _form_detail(projection):
    """把读取器归一后的明细限制成扁平的短字符串；读取失败时不给字段。"""
    if projection is None or projection.status != "READ":
        return None
    fields = projection.outing_fields if isinstance(projection.outing_fields, dict) else {}
    detail = {}
    for key, value in fields.items():
        if len(detail) >= FORM_DETAIL_FIELDS:
            break
        if not isinstance(key, str) or key == "feishu_status":
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            continue
        detail[key] = str(value)[:FORM_DETAIL_CHARS]
    return detail or None


def _execution_error(code):
    return (
        EXECUTION_ERRORS.get(code, "核验未完成，请检查读取权限、身份映射与执行授权")
        if code
        else None
    )


def _scope(actor):
    approvals, people = approval_read_scopes(actor)
    ids = Person.objects.filter(approvals.people_filter(), people.people_filter()).values("pk")
    return ids, full_scope(approvals) and full_scope(people)


def _visible(actor, *, scope=None, latest_rows=False):
    people, full = _scope(actor) if scope is None else scope
    latest = (
        display_events()
        .filter(
            config_id=OuterRef("config_id"),
            instance_code=OuterRef("instance_code"),
        )
        .order_by("-event_version", "-pk")
    )
    metadata = display_metadata().filter(
        config_id=OuterRef("config_id"),
        instance_code=OuterRef("instance_code"),
        approval_code=OuterRef("approval_code"),
        source_event_id=OuterRef("instance_latest_id"),
    )
    bound = bound_metadata().filter(pk=OuterRef("metadata_id"))
    evidence = ApprovalEvidence.objects.filter(
        event_id=OuterRef("instance_latest_id"),
        event__transport="API_CONFIRMED",
        event__config_version=F("event__config__version"),
        person_id=F("person_mapping__person_id"),
        person_mapping__version=F("mapping_version"),
        person_mapping__app_id=F("event__app_id"),
        person_mapping__tenant_id=F("event__tenant_id"),
        person__company_id=F("event__config__company_id"),
        person__person_type="INTERNAL",
        person_mapping__employee_no_snapshot=F("person__employee_no"),
    ).order_by("-pk")
    rows = (
        display_events()
        # A globally latest tenant/instance event is also latest in its config.
        # History still resolves the latest event within each original config.
        .annotate(instance_latest_id=F("pk") if latest_rows else Subquery(latest.values("pk")[:1]))
        .annotate(
            metadata_id=Subquery(metadata.values("pk")[:1]),
        )
        .annotate(
            person_id=Coalesce(
                Subquery(evidence.values("person_id")[:1]),
                Subquery(bound.values("person_mapping__person_id")[:1]),
            )
        )
    )
    # Full people scope includes every bound person and unbound receipt.
    # Keep the app/config boundary and subject annotations, but avoid expanding
    # correlated subject proofs just to establish this tautological predicate.
    return rows if full else rows.filter(person_id__in=people)


def _changes(actor, visible):
    from modules.hr.services import personnel_change_status_projection

    try:
        changes = personnel_change_status_projection(actor)
    except PermissionDenied:
        return None
    # Bound current subject-proof reads to receipts that produced eligible HR
    # changes, rather than repeating an unconstrained inbox visibility subquery.
    source_ids = list(changes.values_list("source_event_id", flat=True))
    # IDs are a candidate bound, not a proof cache: mapping/config/latest-receipt
    # changes between statements must still remove a historical source's status.
    current_sources = visible.filter(pk__in=source_ids).values("pk")
    return changes.filter(
        source_event_id__in=source_ids,
    ).filter(source_event_id__in=Subquery(current_sources))


def _entries(actor, rows, *, read=None):
    from modules.hr.services import personnel_change_references

    rows = list(rows)
    jobs = {
        job.pk: job
        for job in ApprovalExecutionJob.objects.filter(
            pk__in=[getattr(row, "display_job_id", None) for row in rows]
        ).select_related("policy")
    }
    can_configure = False
    if jobs:
        from modules.iam.services import require_sync_operation

        try:
            require_sync_operation(actor, "integration.configure_hr_approvals")
            can_configure = True
        except PermissionDenied:
            pass
    metadata = {
        m.pk: m
        for m in ApprovalDisplayMetadata.objects.filter(
            pk__in=[r.metadata_id for r in rows]
        ).select_related("person_mapping__person", "target_department", "target_position")
    }
    persons = {p.pk: p for p in Person.objects.filter(pk__in=[r.person_id for r in rows])}
    # Approval visibility applies even when the actor cannot read HR history.
    visible = _visible(actor) if read is None else read["visible"]
    changes = _changes(actor, visible) if read is None else read["changes"]
    if changes is None:
        all_events = []
    else:
        # Repeated sync snapshots without an HR change cannot contribute a link.
        # The shared projection rechecks source visibility in this statement.
        all_events = list(
            changes.filter(source_event__instance_code__in=[r.instance_code for r in rows])
            .values("source_event_id", "source_event__instance_code")
            .distinct()
        )
    try:
        changes = personnel_change_references(actor, [e["source_event_id"] for e in all_events])
    except PermissionDenied:
        changes = []
    instance_for_event = {
        e["source_event_id"]: e["source_event__instance_code"] for e in all_events
    }
    grouped = {}
    for change in changes:
        grouped.setdefault(instance_for_event[change["source_event_id"]], []).append(change)
    result = []
    for row in rows:
        projection = metadata.get(row.metadata_id)
        person = persons.get(row.person_id)
        linked = grouped.get(row.instance_code, [])
        job = jobs.get(getattr(row, "display_job_id", None))
        from ..feishu.approval_field_mapping import default_display_mappings
        from ..feishu.outing import OUTING_CODES
        from .approval_execution_policy import _retryable

        kind = next(
            (
                m.approval_type
                for m in DISPLAY_MAPPINGS.values()
                if m.approval_code == row.approval_code
            ),
            None,
        ) or next(
            (
                m.approval_type
                for m in default_display_mappings().values()
                if m.approval_code == row.approval_code
            ),
            None,
        )
        if kind is None and row.approval_code in OUTING_CODES:
            kind = "OUTING_REQUEST"
        kind = kind or "UNKNOWN"
        unmatched_code = None
        subject_ref_name = None
        subject_ref_employee_no = None
        if person is None and projection is not None and projection.status == "READ":
            raw_code = projection.unmatched_reason_code or ""
            if not raw_code:
                if projection.error_code == "approval_subject_missing":
                    raw_code = "subject_missing"
                elif projection.error_code == "approval_subject_ambiguous":
                    raw_code = "subject_ambiguous"
            if raw_code in UNMATCHED_REASONS:
                unmatched_code = raw_code
            subject_ref_name = projection.subject_ref_name or None
            subject_ref_employee_no = projection.subject_ref_employee_no or None
        result.append(
            dict(
                instance_code=row.instance_code,
                latest_event_id=row.pk,
                serial_number=projection.serial_number if projection else None,
                approval_type=kind,
                person_id=person.pk if person else None,
                employee_no=person.employee_no if person else None,
                person_name=person.name if person else None,
                subject_ref_name=subject_ref_name,
                subject_ref_employee_no=subject_ref_employee_no,
                unmatched_reason_code=unmatched_code,
                unmatched_reason=UNMATCHED_REASONS.get(unmatched_code) if unmatched_code else None,
                feishu_status=row.approval_status,
                erp_status=getattr(
                    row, "erp_status", linked[-1]["status"] if linked else row.status
                ),
                metadata_status=projection.status if projection else "NOT_READ",
                metadata_error_code=projection.error_code
                if projection and projection.error_code in SAFE_ERRORS
                else "",
                received_at=row.created_at,
                occurred_at=row.occurred_at,
                form_detail=_form_detail(projection),
                effective_at=job.effective_at
                if job and job.effective_at
                else (projection.effective_at if projection else None),
                personnel_change_ids=[c["id"] for c in linked],
                read_only=True,
                execution_job_id=job.pk if job else None,
                execution_error=_execution_error(job.error_code) if job else None,
                can_retry_execution=bool(job and can_configure and _retryable(job)),
                execution_started_at=job.policy.started_at if job else None,
                applied_at=getattr(row, "change_applied_at", None),
            )
        )
    return result


def _with_erp_status(rows, changes):
    jobs = ApprovalExecutionJob.objects.filter(
        config_id=OuterRef("config_id"),
        instance_code=OuterRef("instance_code"),
        approval_code=OuterRef("approval_code"),
        policy__config_id=F("config_id"),
    ).order_by("-pk")
    rows = rows.annotate(
        display_job_id=Subquery(jobs.values("pk")[:1]),
        job_state=Subquery(jobs.values("state")[:1]),
    ).annotate(
        job_erp_status=Case(
            When(job_state="PENDING", then=Value("RECEIVED")),
            When(job_state="RUNNING", then=Value("PROCESSING")),
            default=F("job_state"),
            output_field=CharField(),
        )
    )
    if changes is not None:
        changes = changes.filter(
            source_event__tenant_id=OuterRef("tenant_id"),
            source_event__instance_code=OuterRef("instance_code"),
        ).order_by("-pk")
        return rows.annotate(
            erp_status=Coalesce(
                F("job_erp_status"), Subquery(changes.values("status")[:1]), F("status")
            ),
            change_applied_at=Subquery(changes.values("applied_at")[:1]),
        )
    return rows.annotate(erp_status=Coalesce(F("job_erp_status"), F("status")))


def _summaries(groups):
    summary = Counter()
    approvals = Counter()
    for group in groups:
        summary[group["erp_status"]] += group["n"]
        approvals[group["approval_status"]] += group["n"]
    return dict(summary), {
        "pending": approvals["PENDING"],
        "approved": approvals["APPROVED"],
        "waiting": summary["WAITING"],
        "needs_attention": sum(
            summary[state]
            for state in ["FAILED", "CONFLICT", "REVIEW_REQUIRED", "COMPENSATION_REQUIRED"]
        ),
        "observed": summary["OBSERVED"],
    }


def _summary_page(rows, offset, limit):
    """Evaluate current eligibility once, sharing its snapshot across totals and page."""
    try:
        sql, params = rows.defer("details").order_by().query.sql_with_params()
    except EmptyResultSet:
        summary, statistics = _summaries([])
        return summary, statistics, []
    # The only interpolated SQL is compiled by Django; user values stay parameters.
    # LEFT JOIN keeps the aggregate available even when the requested page is empty.
    query = f"""
        WITH eligible AS MATERIALIZED ({sql}),
        grouped AS (
            SELECT erp_status, approval_status, COUNT(*) AS n
            FROM eligible GROUP BY erp_status, approval_status
        ), totals AS (
            SELECT COALESCE(json_agg(grouped), '[]'::json)::text AS summary_json
            FROM grouped
        )
        SELECT page.*, totals.summary_json FROM totals
        LEFT JOIN LATERAL (
            SELECT * FROM eligible ORDER BY created_at DESC, id DESC
            LIMIT %s OFFSET %s
        ) page ON true
    """
    result = list(rows.model.objects.raw(query, (*params, limit, offset)))
    summary, statistics = _summaries(json.loads(result[0].summary_json))
    return summary, statistics, [row for row in result if row.pk is not None]


@_without_jit()
def approval_display_page(
    actor,
    *,
    q="",
    offset=0,
    limit=50,
    person_id=None,
    approval_type=None,
    form_kind=None,
    feishu_status=None,
    erp_status=None,
    received_from=None,
    received_to=None,
    occurred_from=None,
    occurred_to=None,
    _attendance_person=False,
):
    from modules.iam.services import read_scope

    with read_scope():
        return _approval_display_page(
            actor,
            q=q,
            offset=offset,
            limit=limit,
            person_id=person_id,
            approval_type=approval_type,
            form_kind=form_kind,
            feishu_status=feishu_status,
            erp_status=erp_status,
            received_from=received_from,
            received_to=received_to,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            _attendance_person=_attendance_person,
        )


def _approval_display_page(
    actor,
    *,
    q="",
    offset=0,
    limit=50,
    person_id=None,
    approval_type=None,
    form_kind=None,
    feishu_status=None,
    erp_status=None,
    received_from=None,
    received_to=None,
    occurred_from=None,
    occurred_to=None,
    _attendance_person=False,
):
    if _attendance_person:
        from modules.iam.services import business_read_scope

        people_scope = business_read_scope(actor, "hr.view_people")
        ids = Person.objects.filter(people_scope.people_filter(), pk=person_id).values("pk")
        if approval_type not in {"LEAVE", "OVERTIME"} or person_id is None or not ids.exists():
            raise PermissionDenied
        scope = ids, False
        feishu_status = "APPROVED"
    else:
        scope = _scope(actor)
    visible = _visible(actor, scope=scope)
    read = {"visible": visible, "changes": None if _attendance_person else _changes(actor, visible)}
    # Materialize only one ID per instance, not the historical event payloads.
    # The full display boundary and latest selection precede every user filter;
    # otherwise an old matching event can reappear after a newer status/app cutover.
    latest_ids = latest_display_ids()
    newer = display_events().filter(
        Q(event_version__gt=OuterRef("event_version"))
        | Q(event_version=OuterRef("event_version"), pk__gt=OuterRef("pk")),
        tenant_id=OuterRef("tenant_id"),
        instance_code=OuterRef("instance_code"),
    )
    rows = (
        _visible(actor, scope=scope, latest_rows=True)
        # A newer event may arrive after the candidate scan under READ COMMITTED.
        # Only a still-latest event may use its own ID as current subject proof.
        .filter(~Exists(newer), pk__in=latest_ids)
        .order_by("-created_at", "-pk")
    )
    if received_from:
        rows = rows.filter(
            created_at__gte=datetime.combine(received_from, time.min, ZoneInfo("Asia/Shanghai"))
        )
    if received_to:
        rows = rows.filter(
            created_at__lte=datetime.combine(received_to, time.max, ZoneInfo("Asia/Shanghai"))
        )
    if person_id is not None:
        rows = rows.filter(person_id=person_id)
    if _attendance_person:
        valid = bound_metadata().filter(
            person_mapping__person_id=person_id, outing_fields__feishu_status="APPROVED"
        )
        rows = rows.filter(metadata_id__in=valid.values("pk"))
    if occurred_from or occurred_to:
        periods = display_metadata().annotate(
            start_day=Substr(KeyTextTransform("start_at", "outing_fields"), 1, 10),
            end_day=Substr(KeyTextTransform("end_at", "outing_fields"), 1, 10),
        )
        if occurred_from:
            periods = periods.filter(end_day__gte=occurred_from.isoformat())
        if occurred_to:
            periods = periods.filter(start_day__lte=occurred_to.isoformat())
        rows = rows.filter(metadata_id__in=periods.values("pk"))
    if approval_type:
        rows = rows.filter(approval_code=DISPLAY_MAPPINGS[approval_type].approval_code)
    form_kind = (form_kind or "").strip()
    if form_kind:
        keys = _form_kind_keys(approval_type)
        if keys:
            matched_meta = (
                display_metadata()
                .filter(status="READ")
                .filter(_form_kind_condition(form_kind, keys))
            )
            rows = rows.filter(metadata_id__in=matched_meta.values("pk"))
        else:
            rows = rows.none()
    if feishu_status:
        rows = rows.filter(approval_status=feishu_status)
    q = q.strip()
    if q:
        persons = Person.objects.filter(Q(name__icontains=q) | Q(employee_no__icontains=q)).values(
            "pk"
        )
        metas = (
            display_metadata()
            .filter(
                Q(serial_number__icontains=q)
                | Q(subject_ref_name__icontains=q)
                | Q(subject_ref_employee_no__icontains=q)
            )
            .values("pk")
        )
        rows = rows.filter(Q(person_id__in=persons) | Q(metadata_id__in=metas))
    rows = _with_erp_status(rows, read["changes"])
    if erp_status:
        rows = rows.filter(erp_status=erp_status)
    summary, statistics, page = _summary_page(rows, offset, limit)
    form_kind_options = (
        []
        if _attendance_person
        else _form_kind_options(
            approval_type=approval_type,
            full=scope[1],
            people=scope[0],
            person_id=person_id,
        )
    )
    from .attendance_approval_reads import (
        approval_history_progress,
        can_backfill_approval_type,
    )

    history_state = None
    history_progress = None
    if approval_type and approval_type in DISPLAY_MAPPINGS:
        raw_progress = approval_history_progress(DISPLAY_MAPPINGS[approval_type].approval_code)
        if scope[1]:
            if approval_type in {"LEAVE", "OVERTIME"} or raw_progress["state"] != "NOT_READ":
                history_state = raw_progress["state"]
                history_progress = raw_progress
        else:
            # 非全范围用户不暴露全公司补读总计数字，
            # 仅在后台进行中或考勤未补读时保留状态以支持自动刷新。
            if raw_progress["state"] == "READING":
                history_state = "READING"
            elif approval_type in {"LEAVE", "OVERTIME"}:
                history_state = raw_progress["state"]
    known_failures = 0
    known_pending = 0
    read_failure_items: list[dict[str, object]] = []
    if approval_type and approval_type in DISPLAY_MAPPINGS:
        approval_code = DISPLAY_MAPPINGS[approval_type].approval_code
        if _attendance_person:
            known = bound_metadata().filter(
                person_mapping__person_id=person_id,
                config_id=OuterRef("config_id"),
                instance_code=OuterRef("instance_code"),
            )
            known_reads = AttendanceApprovalRead.objects.filter(
                Exists(known), approval_code=approval_code
            )
        elif scope[1]:
            known_reads = AttendanceApprovalRead.objects.filter(
                config__in=outing_configs(), approval_code=approval_code
            )
        else:
            known = bound_metadata().filter(
                person_mapping__person_id__in=scope[0],
                config_id=OuterRef("config_id"),
                instance_code=OuterRef("instance_code"),
            )
            known_reads = AttendanceApprovalRead.objects.filter(
                Exists(known), approval_code=approval_code
            )
        read_counts = known_reads.aggregate(
            failures=Count("pk", filter=~Q(error_code="")),
            pending=Count("pk", filter=Q(state__in=["pending", "running"])),
        )
        known_failures = read_counts["failures"] or 0
        known_pending = read_counts["pending"] or 0
        if known_failures > 0:
            failed_rows = list(
                known_reads.exclude(error_code="")
                .order_by("-updated_at", "-pk")
                .values("instance_code", "error_code")[:20]
            )
            failed_codes = [item["instance_code"] for item in failed_rows]
            serial_map = dict(
                display_metadata()
                .filter(approval_code=approval_code, instance_code__in=failed_codes)
                .exclude(serial_number__isnull=True)
                .exclude(serial_number="")
                .values_list("instance_code", "serial_number")
            )
            seen_failed: set[str] = set()
            for item in failed_rows:
                code = item["instance_code"]
                if code in seen_failed:
                    continue
                seen_failed.add(code)
                err = (
                    item["error_code"]
                    if item["error_code"] in SAFE_ERRORS
                    else "approval_read_unavailable"
                )
                read_failure_items.append(
                    {
                        "instance_code": code,
                        "serial_number": serial_map.get(code),
                        "error_code": err,
                        "reason": _read_failure_reason(err),
                    }
                )
        if not _attendance_person and scope[1] and len(read_failure_items) < 20:
            seen_codes = {str(item["instance_code"]) for item in read_failure_items}
            hist_failed = list(
                AttendanceApprovalHistoryItem.objects.filter(
                    history__config__in=outing_configs(),
                    history__approval_code=approval_code,
                    read__state="failed",
                )
                .exclude(read__instance_code__in=seen_codes)
                .order_by("-read__updated_at", "-pk")
                .values("read__instance_code", "read__error_code")[: 20 - len(read_failure_items)]
            )
            if hist_failed:
                h_codes = [item["read__instance_code"] for item in hist_failed]
                h_serials = dict(
                    display_metadata()
                    .filter(approval_code=approval_code, instance_code__in=h_codes)
                    .exclude(serial_number__isnull=True)
                    .exclude(serial_number="")
                    .values_list("instance_code", "serial_number")
                )
                for item in hist_failed:
                    code = item["read__instance_code"]
                    if code in seen_codes:
                        continue
                    seen_codes.add(code)
                    raw_err = item["read__error_code"] or ""
                    err = raw_err if raw_err in SAFE_ERRORS else "approval_read_unavailable"
                    read_failure_items.append(
                        {
                            "instance_code": code,
                            "serial_number": h_serials.get(code),
                            "error_code": err,
                            "reason": _read_failure_reason(err),
                        }
                    )
    if not _attendance_person and scope[1] and history_progress is not None:
        known_failures = max(known_failures, history_progress["failed_count"])
        known_pending = max(known_pending, history_progress["pending_count"])
    return {
        "history_read_state": history_state,
        "history_progress": history_progress,
        "can_backfill": (
            can_backfill_approval_type(actor, approval_type)
            if approval_type and not _attendance_person
            else bool(_attendance_person and can_backfill_approval_type(actor, approval_type))
        ),
        "read_failures": known_failures,
        "read_failure_items": read_failure_items,
        "pending_reads": known_pending,
        "count": sum(summary.values()),
        "summary": summary,
        "statistics": statistics,
        "form_kind_options": form_kind_options,
        "items": _entries(actor, page, read=read),
    }


@_without_jit()
def approval_display_detail(actor, instance_code):
    from modules.iam.services import read_scope

    with read_scope():
        return _approval_display_detail(actor, instance_code)


TIMELINE_FETCH_LIMIT = 200
TIMELINE_MAX_ITEMS = 50


def _is_duplicate_sync_event(prev: dict, item: dict) -> bool:
    if prev["feishu_status"] != item["feishu_status"] or prev["erp_status"] != item["erp_status"]:
        return False
    if (
        prev["transport"] not in _SYNC_DEDUP_TRANSPORTS
        or item["transport"] not in _SYNC_DEDUP_TRANSPORTS
    ):
        return False
    prev_at = prev.get("occurred_at")
    item_at = item.get("occurred_at")
    if prev_at is None or item_at is None:
        return False
    if abs((item_at - prev_at).total_seconds()) > 2.0:
        return False
    prev_ver = prev.get("event_version")
    item_ver = item.get("event_version")
    if prev_ver is not None and item_ver is not None and prev_ver != item_ver:
        # 线上飞书 event_version 为 13 位毫秒时间戳，相邻同步通道间差值通常在 2000ms 内；
        # 小序号版本（如单测构造的 100/200/300）且同传输通道代表不同事件版本，不合并。
        is_ms_pair = prev_ver >= 10**12 and item_ver >= 10**12
        if (
            not (is_ms_pair and abs(item_ver - prev_ver) <= 2000)
            and prev["transport"] == item["transport"]
        ):
            return False
    return True


def _collapse_timeline(rows):
    """合并连续纯轮询检查节点及相邻重复同步事件，并限制详情时间线长度。"""
    entries = []
    for e in rows:
        details = e.details if isinstance(e.details, dict) else {}
        item = dict(
            id=e.pk,
            event_version=e.event_version,
            feishu_status=e.approval_status,
            erp_status=e.status,
            transport=e.transport,
            occurred_at=e.occurred_at,
            received_at=e.created_at,
            last_checked_at=details.get("last_checked_at"),
            check_count=int(details.get("check_count") or 1),
        )
        if (
            entries
            and item["transport"] == "API_CONFIRMED"
            and entries[-1]["transport"] == "API_CONFIRMED"
            and entries[-1]["feishu_status"] == item["feishu_status"]
            and entries[-1]["erp_status"] == item["erp_status"]
        ):
            prev = entries[-1]
            prev["check_count"] += item["check_count"]
            prev["last_checked_at"] = (
                item["last_checked_at"]
                or (item["occurred_at"].isoformat() if item["occurred_at"] else None)
                or prev["last_checked_at"]
            )
            continue
        if entries and _is_duplicate_sync_event(entries[-1], item):
            prev = entries[-1]
            prev["check_count"] += item["check_count"]
            if _TRANSPORT_PRIORITY.get(item["transport"], 0) > _TRANSPORT_PRIORITY.get(
                prev["transport"], 0
            ):
                prev["transport"] = item["transport"]
            if item["received_at"] and (
                not prev["received_at"] or item["received_at"] > prev["received_at"]
            ):
                prev["received_at"] = item["received_at"]
            prev["last_checked_at"] = (
                item["last_checked_at"]
                or (item["received_at"].isoformat() if item["received_at"] else None)
                or prev["last_checked_at"]
            )
            continue
        entries.append(item)
    if len(entries) > TIMELINE_MAX_ITEMS:
        entries = [entries[0], *entries[-(TIMELINE_MAX_ITEMS - 1) :]]
    return entries


def _approval_display_detail(actor, instance_code):
    visible = _visible(actor).filter(instance_code=instance_code)
    read = {"visible": visible, "changes": _changes(actor, visible)}
    recent_desc = list(visible.order_by("-event_version", "-pk")[:TIMELINE_FETCH_LIMIT])
    if not recent_desc:
        raise Http404
    row = _with_erp_status(visible.filter(pk=recent_desc[0].pk), read["changes"]).first()
    if row is None:
        raise Http404
    timeline_rows = list(reversed(recent_desc))
    if len(recent_desc) == TIMELINE_FETCH_LIMIT:
        first_row = visible.order_by("event_version", "pk").first()
        if first_row is not None and first_row.pk != timeline_rows[0].pk:
            timeline_rows.insert(0, first_row)
    result = _entries(actor, [row], read=read)[0]
    projection = (
        display_metadata()
        .select_related("target_department", "target_position")
        .filter(pk=row.metadata_id)
        .first()
    )
    target = dict(department_id=None, department_name=None, position_id=None, position_name=None)
    if projection:
        for key, label in [("department", "organization_name"), ("position", "position_name")]:
            obj = getattr(projection, "target_" + key)
            if obj and obj.company_id == row.config.company_id:
                target[key + "_id"], target[key + "_name"] = obj.pk, getattr(obj, label)
    reason = result["execution_error"]
    if not reason and not result["execution_job_id"] and row.status == "OBSERVED":
        if row.approval_status == "PENDING":
            reason = "飞书审批尚未通过，待审批通过后再按策略处理"
        elif row.approval_status == "APPROVED" and result["approval_type"] in {
            "POSITION_TRANSFER",
            "PROBATION_CONVERSION",
            "RESIGNATION",
            "PERSONAL_INFO_CHANGE",
        }:
            reason = "当前未开启审批自动生效，仅作记录留存"
    if result["metadata_status"] == "NOT_READ":
        reason = (reason + "；" if reason else "") + "详情未读取"
    elif result["metadata_status"] == "FAILED":
        reason = (reason + "；" if reason else "") + "详情读取失败"
    before, after = None, None
    if result["personnel_change_ids"]:
        from modules.hr.services import personnel_change_detail

        try:
            detail = personnel_change_detail(actor, result["personnel_change_ids"][-1])
            if detail["result_available"]:
                keys = ("department_name", "position_name", "employment_status", "probation_status")
                before = {key: detail["before"][key] for key in keys}
                after = {key: detail["after"][key] for key in keys}
        except (PermissionDenied, Http404):
            pass
    return dict(
        **result,
        target=target,
        unprocessed_reason=reason,
        execution_before=before,
        execution_after=after,
        evidence_attachments=_evidence_attachments(projection, result["approval_type"]),
        timeline=_collapse_timeline(timeline_rows),
    )


@sensitive_variables()
def approval_display_attachment(
    actor,
    instance_code: str,
    attachment_index: int,
    *,
    preview: bool = False,
    client=None,
    transport=None,
) -> FileResponse:
    """薪资变动审批证明材料只读代理（预览/下载）：严格权限校验与 SSRF 白名单，绝不在事务内 HTTP。"""
    from modules.iam.services import invalidate_read_scope, read_scope

    from .file_previews import inspect_preview

    if attachment_index < 0 or attachment_index >= 20:
        raise HttpError(404, "证明材料附件不存在")
    salary_mapping = DISPLAY_MAPPINGS.get("SALARY_ADJUSTMENT")
    evidence_widget_id = salary_mapping.fields.get("evidence") if salary_mapping else ""
    if not salary_mapping or not evidence_widget_id:
        raise HttpError(404, "当前未配置证明材料字段映射")

    with read_scope():
        latest = (
            _visible(actor)
            .filter(instance_code=instance_code)
            .order_by("-event_version", "-pk")
            .first()
        )
        if latest is None or latest.approval_code != salary_mapping.approval_code:
            raise Http404
        app_id = latest.app_id
        approval_code = latest.approval_code
        projection = display_metadata().filter(pk=latest.metadata_id).first()
        if projection is None or projection.status != "READ":
            raise Http404
        saved_attachments = _evidence_attachments(projection, "SALARY_ADJUSTMENT")
        saved_name = next(
            (str(item["name"]) for item in saved_attachments if item["index"] == attachment_index),
            "",
        )

    # 事务外实时向飞书读取签名链接并经 SSRF 域名白名单下载字节流
    try:
        reader = client or FeishuApprovalClient(app_id=app_id)
        remote_items = reader.fetch_evidence_attachment_urls(
            instance_code, approval_code, evidence_widget_id
        )
    except ApprovalReadError as exc:
        if exc.code == "approval_read_not_configured":
            raise HttpError(409, "当前环境未配置可用的飞书审批读取应用") from None
        if exc.code == "approval_read_rejected":
            raise HttpError(503, "飞书审批读取权限被拒绝，暂无法读取附件") from None
        raise HttpError(
            503,
            "飞书接口暂时限流或不可用，请稍后重试"
            if exc.retryable
            else "飞书审批附件信息读取失败，请稍后重试",
        ) from None
    except FeishuError:
        raise HttpError(503, "飞书服务暂时不可用，请稍后重试") from None
    except FinanceApprovalSourceError:
        raise HttpError(409, "飞书附件地址校验未通过，已拦截读取") from None

    if attachment_index >= len(remote_items):
        raise HttpError(404, "证明材料附件不存在或已在飞书变更")
    url, remote_name = remote_items[attachment_index]
    try:
        data = download_attachment_bytes(url, transport=transport)
    except FinanceApprovalSourceError as error:
        messages = {
            "finance_approval_attachment_expired": "飞书附件已过期或无权访问，请稍后重试",
            "finance_approval_attachment_too_large": "附件超过 20MB，请在飞书客户端查看",
            "finance_approval_attachment_unconfirmed": "飞书附件地址校验未通过，已拦截读取",
        }
        raise HttpError(409, messages.get(error.code, "飞书附件暂不可读取，请稍后重试")) from None

    # 慢网络请求结束后绕过外层 read_scope 缓存并重查数据库用户与权限，防止权限回收期间泄露字节流
    invalidate_read_scope()
    fresh_actor = actor.__class__.objects.filter(pk=actor.pk, is_active=True).first()
    if (
        fresh_actor is None
        or not _visible(fresh_actor).filter(instance_code=instance_code).exists()
    ):
        raise Http404

    # 优先采用飞书实时返回的真实文件名（避免历史记录兜底文案“证明材料 1”覆盖合法扩展名）
    filename, suffix = _safe_evidence_filename(remote_name, instance_code, attachment_index)
    if suffix == ".bin" and saved_name:
        filename, suffix = _safe_evidence_filename(saved_name, instance_code, attachment_index)

    stream_bytes = data
    can_inline = False
    content_type = "application/octet-stream"
    if preview:
        inspected_bytes, preview_info = inspect_preview(
            io.BytesIO(data), name=filename, size=len(data)
        )
        if preview_info["preview_kind"] in ("pdf", "image") and inspected_bytes:
            stream_bytes = inspected_bytes
            can_inline = True
            content_type = preview_info["content_type"]
            if suffix == ".bin":
                inferred_ext = {
                    "application/pdf": ".pdf",
                    "image/png": ".png",
                    "image/jpeg": ".jpg",
                    "image/webp": ".webp",
                }.get(content_type)
                if inferred_ext:
                    filename = f"{Path(filename).stem}{inferred_ext}"
    response = FileResponse(
        io.BytesIO(stream_bytes),
        as_attachment=not can_inline,
        filename=filename,
        content_type=content_type,
    )
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


@_without_jit()
def approval_display_references(actor, event_ids):
    return dict(_visible(actor).filter(pk__in=event_ids).values_list("pk", "instance_code"))


def rematch_approval_display(actor, instance_code, *, client=None, contact_client=None):
    """对可见审批单执行一次严格重读与重匹配（绝不按姓名自动绑定），并记录审计日志。"""
    from ninja.errors import HttpError

    from modules.audit.services import record_business_operation

    from ..feishu.approval_client import ApprovalReadError

    latest = (
        _visible(actor)
        .filter(instance_code=instance_code)
        .order_by("-event_version", "-pk")
        .first()
    )
    if latest is None:
        raise Http404
    try:
        enrich_approval_display(
            latest.pk,
            client=client,
            contact_client=contact_client,
            _force=True,
            _raise_on_error=True,
        )
    except ApprovalReadError as exc:
        if exc.code == "approval_read_not_configured":
            raise HttpError(409, "当前环境未配置可用的飞书审批读取应用或同步开关已关闭") from None
        if exc.code == "approval_read_rejected":
            raise HttpError(503, "飞书审批读取权限被拒绝，请检查应用权限配置。") from None
        if exc.code in {"approval_detail_invalid", "approval_display_invalid"}:
            raise HttpError(503, "飞书审批详情格式异常，暂无法完成解析。") from None
        raise HttpError(
            503,
            "飞书接口暂时限流或不可用，请稍后重试。"
            if exc.retryable
            else "飞书审批详情读取失败，请检查权限或稍后重试。",
        ) from None
    detail = approval_display_detail(actor, instance_code)
    record_business_operation(
        actor=actor,
        action="hr_approval.rematched",
        object_type="approval_display_metadata",
        object_id=latest.pk,
        after={
            "instance_code": instance_code,
            "matched": detail["person_id"] is not None,
            "unmatched_reason_code": detail["unmatched_reason_code"] or "",
        },
    )
    return detail


def approved_attendance_display_records(*, person_ids, approval_codes):
    """返回配置版本、人员映射版本均有效且未被后续事件撤销的已通过考勤审批投影。"""
    from django.conf import settings

    from ..models import IntegrationInboxEvent

    if not person_ids or not approval_codes:
        return ApprovalDisplayMetadata.objects.none()
    newer_non_approved = (
        IntegrationInboxEvent.objects.filter(
            config_id=OuterRef("config_id"),
            instance_code=OuterRef("instance_code"),
        )
        .annotate(_ev_ver=Coalesce(F("event_version"), Value(0)))
        .filter(
            Q(_ev_ver__gt=Coalesce(OuterRef("source_event__event_version"), Value(0)))
            | Q(
                _ev_ver=Coalesce(OuterRef("source_event__event_version"), Value(0)),
                pk__gt=OuterRef("source_event_id"),
            )
        )
        .exclude(approval_status__iexact="APPROVED")
    )
    qs = (
        ApprovalDisplayMetadata.objects.filter(
            approval_code__in=list(approval_codes),
            status="READ",
            config_version=F("config__version"),
            config__tenant__status="ACTIVE",
            config__company__status="ACTIVE",
            person_mapping__person_id__in=list(person_ids),
            person_mapping__app_id=F("config__app_id"),
            person_mapping__tenant_id=F("config__tenant_id"),
            person_mapping__employee_no_snapshot=F("person_mapping__person__employee_no"),
            source_event__approval_status__iexact="APPROVED",
        )
        .filter(
            Q(mapping_version__isnull=True)
            | Q(mapping_version=0)
            | Q(mapping_version=F("person_mapping__version"))
        )
        .filter(~Exists(newer_non_approved))
    )
    if getattr(settings, "FEISHU_APPROVAL_APP_PROFILE", "legacy") == "hr":
        qs = qs.filter(config__in=outing_configs())
    return qs.select_related("person_mapping", "source_event").order_by("pk")


_BEIJING = ZoneInfo("Asia/Shanghai")


def _parse_resignation_last_workday(effective_at, outing_fields) -> date | None:
    """从离职审批元数据提取最后工作日：优先 effective_at（北京时间减 1 天），其次 last_workday。"""
    if effective_at is not None:
        local_date = (
            effective_at.astimezone(_BEIJING).date()
            if effective_at.tzinfo is not None
            else effective_at.date()
        )
        return local_date - timedelta(days=1)
    if not isinstance(outing_fields, dict):
        return None
    raw = outing_fields.get("last_workday")
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            return date.fromisoformat(text)
        if re.fullmatch(
            r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})",
            text,
        ):
            return datetime.fromisoformat(text).astimezone(_BEIJING).date()
    except (ValueError, OverflowError):
        return None
    return None


def approved_resignation_approval_dates(person_ids) -> dict[int, date]:
    """只读读取已安全绑定且最新状态为 APPROVED 的历史离职审批最后工作日（不写库、不改写人员状态）。

    仅筛选当前 RESIGNATION 定义、严格复用 display_events / latest_display_ids / bound_metadata
    口径，排除 REVERTED / CANCELED / REJECTED / PENDING / DELETED 或绑定失效的记录。
    同一人若有多条已通过未撤销离职审批，按 (最后工作日, 最新事件版本, 记录主键) 确定性取最新一条。
    """
    target_ids = sorted({int(pid) for pid in person_ids if pid is not None})
    if not target_ids:
        return {}
    mapping = DISPLAY_MAPPINGS.get("RESIGNATION")
    if mapping is None or not mapping.approval_code:
        return {}
    resignation_code = mapping.approval_code

    base_meta = bound_metadata().filter(
        status="READ",
        approval_code=resignation_code,
        person_mapping__person_id__in=target_ids,
        source_event_id__isnull=False,
    )
    if not base_meta.exists():
        return {}

    latest_ids = latest_display_ids()
    if not latest_ids:
        return {}

    newer = display_events().filter(
        Q(event_version__gt=OuterRef("event_version"))
        | Q(event_version=OuterRef("event_version"), pk__gt=OuterRef("pk")),
        tenant_id=OuterRef("tenant_id"),
        instance_code=OuterRef("instance_code"),
    )
    latest_approved_events = (
        display_events()
        .filter(
            pk__in=latest_ids,
            approval_code=resignation_code,
            approval_status__iexact="APPROVED",
        )
        .filter(~Exists(newer))
    )
    rows = (
        base_meta.filter(
            source_event_id__in=Subquery(latest_approved_events.values("pk")),
            config_id=F("source_event__config_id"),
            instance_code=F("source_event__instance_code"),
            approval_code=F("source_event__approval_code"),
        )
        .select_related("person_mapping", "source_event")
        .order_by("pk")
    )

    best: dict[int, tuple[tuple[date, int, int], date]] = {}
    for row in rows:
        outing_fields = row.outing_fields if isinstance(row.outing_fields, dict) else {}
        feishu_status = outing_fields.get("feishu_status")
        if feishu_status is not None and str(feishu_status).strip().upper() != "APPROVED":
            continue
        last_workday = _parse_resignation_last_workday(row.effective_at, outing_fields)
        if last_workday is None:
            continue
        person_id = row.person_mapping.person_id
        event_version = int(row.source_event.event_version or 0)
        rank = (last_workday, event_version, row.pk)
        prev = best.get(person_id)
        if prev is None or rank > prev[0]:
            best[person_id] = (rank, last_workday)
    return {person_id: day for person_id, (_, day) in best.items()}
