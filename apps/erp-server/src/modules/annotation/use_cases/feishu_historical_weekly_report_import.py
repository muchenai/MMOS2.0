"""Idempotent, auditable historical weekly operating report import from Feishu Bitable."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from django.db import InterfaceError, OperationalError, transaction
from django.utils import timezone as dj_timezone

from modules.audit.services import record_business_operation
from modules.iam.models import FeishuIdentity

from ..models import (
    HistoricalProjectImportBatch,
    OperatingReportEvent,
    OperatingWeeklyReport,
    Project,
    ProjectWorkItem,
)
from ..operations_schemas import decimal_text
from ..project_names import NAME_WHITESPACE
from .feishu_historical_import import extract_text
from .feishu_historical_output_import import (
    DEFAULT_APP_TOKEN,
    _feishu_request_with_retry,
    _fetch_bitable_search,
)
from .operations.report_queries import FIELD_NAMES
from .operations.source_reads import ReportSourceReads
from .operations.sources import calculate_report
from .operations.work_items import sync_operating_work_item

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_WEEKLY_TABLE_ID = "tblbAq1J3FVjavgm"
DEFAULT_WEEKLY_VIEW_ID = "vewYrSy8iW"
DEFAULT_WEEKLY_SOURCE_URL = (
    "https://zx6w57w0j34.feishu.cn/wiki/TypPwbGZYi9veXkd1pBchLl3nCm"
    f"?table={DEFAULT_WEEKLY_TABLE_ID}&view={DEFAULT_WEEKLY_VIEW_ID}"
)

HISTORICAL_WEEKLY_KEY_PREFIX = "hist-weekly:"

WEEKLY_FIELD_NAMES: tuple[str, ...] = (
    "WEEK_ID",
    "开始时间",
    "提交日期",
    "项目名称",
    "核对有效量",
    "本周项目补贴发生费用（元）",
    "本周额外成本计算（元）",
    "关键偏差（人员、质量、交付、亏损维度上存在的问题）",
    "针对性应对措施",
    "下周计划（完成量）",
    "下周上人计划",
    "补充备注",
    "批注列（由PMO填写）",
)

MIN_VALID_YEAR = 2020
MAX_VALID_YEAR = 2031
MAX_ABS_NUM = Decimal("1e18")
WEEK_ID_NUM_RE = re.compile(r"(\d+)")


def _normalize_key(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE).lower()


def _unwrap_feishu_scalar(value: Any) -> Any:
    current = value
    for _ in range(5):
        if isinstance(current, dict) and "value" in current:
            current = current["value"]
            continue
        if isinstance(current, list):
            non_empty = [item for item in current if item not in (None, "")]
            if not non_empty:
                return None
            if len(non_empty) == 1:
                current = non_empty[0]
                continue
            return non_empty
        break
    return current


def parse_feishu_datetime(value: Any) -> datetime | None:
    """Parse a Feishu timestamp/date field into an Asia/Shanghai timezone-aware datetime."""
    scalar = _unwrap_feishu_scalar(value)
    if scalar is None or scalar == "" or isinstance(scalar, bool):
        return None
    if isinstance(scalar, dict):
        if "text" in scalar:
            scalar = scalar["text"]
        else:
            return None
    if isinstance(scalar, list):
        return None
    if isinstance(scalar, (int, float)):
        raw_num = float(scalar)
        if raw_num != raw_num or abs(raw_num) > 1e15:
            return None
        seconds = raw_num / 1000.0 if abs(raw_num) >= 1e11 else raw_num
        try:
            dt = datetime.fromtimestamp(seconds, tz=SHANGHAI_TZ)
        except (OverflowError, OSError, ValueError):
            return None
        if not (MIN_VALID_YEAR <= dt.year <= MAX_VALID_YEAR):
            return None
        return dt

    text = str(scalar).strip()
    if not text:
        return None
    if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return parse_feishu_datetime(float(text))
    normalized = text.replace("/", "-")
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        try:
            parsed_date = date.fromisoformat(normalized[:10])
        except ValueError:
            return None
        dt = datetime.combine(parsed_date, time(0, 0), tzinfo=SHANGHAI_TZ)
    else:
        dt = dt.replace(tzinfo=SHANGHAI_TZ) if dt.tzinfo is None else dt.astimezone(SHANGHAI_TZ)
    if not (MIN_VALID_YEAR <= dt.year <= MAX_VALID_YEAR):
        return None
    return dt


def parse_weekly_decimal(value: Any) -> tuple[str | None, bool]:
    """Parse Feishu numeric cell to normalized finite non-negative decimal string.

    Returns (normalized_text_or_None, is_valid).
    Blank / None -> (None, True). Explicit 0 -> ("0", True). Negative or invalid -> (None, False).
    """
    scalar = _unwrap_feishu_scalar(value)
    if scalar is None or scalar == "":
        return None, True
    if isinstance(scalar, (bool, list)):
        return None, False
    if isinstance(scalar, dict):
        if "text" in scalar:
            scalar = scalar["text"]
        else:
            return None, False
    raw = str(scalar).strip()
    if not raw:
        return None, True
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        return None, False
    if not dec.is_finite() or dec < 0 or abs(dec) >= MAX_ABS_NUM:
        return None, False
    if dec == 0:
        return "0", True
    rendered = format(dec.normalize(), "f")
    if rendered == "-0":
        rendered = "0"
    try:
        return decimal_text(rendered), True
    except ValueError:
        return None, False


def parse_weekly_text(value: Any) -> str:
    return extract_text(value).strip()


def weekly_snapshot_fingerprint(snapshot: dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "table_id": snapshot.get("table_id", ""),
            "records": snapshot.get("records", []),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def fetch_feishu_weekly_snapshot(
    *,
    app_token: str = DEFAULT_APP_TOKEN,
    table_id: str = DEFAULT_WEEKLY_TABLE_ID,
    source_url: str = DEFAULT_WEEKLY_SOURCE_URL,
    progress_cb=None,
) -> dict[str, Any]:
    app_id = os.environ.get("FEISHU_HR_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_HR_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise RuntimeError("Missing FEISHU_HR_APP_ID / FEISHU_HR_APP_SECRET environment variables")
    token_resp = _feishu_request_with_retry(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        method="POST",
        payload={"app_id": app_id, "app_secret": app_secret},
        timeout=30,
    )
    tenant_token = token_resp["tenant_access_token"]
    records = _fetch_bitable_search(
        tenant_token,
        app_token,
        table_id,
        field_names=WEEKLY_FIELD_NAMES,
        progress_cb=progress_cb,
    )
    snapshot = {
        "schema_version": 1,
        "fetched_at": dj_timezone.now().isoformat(),
        "app_token": app_token,
        "table_id": table_id,
        "source_url": source_url,
        "records": records,
    }
    snapshot["fingerprint"] = weekly_snapshot_fingerprint(snapshot)
    return snapshot


def _week_id_sort_number(week_id: str) -> int:
    match = WEEK_ID_NUM_RE.search(week_id or "")
    return int(match.group(1)) if match else -1


def _report_request_digest(
    *,
    record_id: str,
    project_id: int,
    week_start: date,
    checked_quantity: str,
    subsidy: str,
    extra_cost: str,
    deviation: str,
    measures: str,
    plan_quantity: str | None,
    staffing_plan: str,
    remarks: str,
    pmo_comment: str,
) -> str:
    payload = {
        "source": "historical_feishu_weekly_report",
        "record_id": record_id,
        "project_id": project_id,
        "week_start": week_start.isoformat(),
        "checked_quantity": checked_quantity,
        "subsidy": subsidy,
        "extra_cost": extra_cost,
        "deviation": deviation,
        "measures": measures,
        "plan_quantity": plan_quantity,
        "staffing_plan": staffing_plan,
        "remarks": remarks,
        "pmo_comment": pmo_comment,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


@dataclass(slots=True)
class PreparedWeeklyReport:
    record_id: str
    week_id: str
    project_id: int
    project_code: str
    project_name: str
    week_start: date
    first_submitted_at: datetime
    checked_quantity: str
    subsidy: str
    extra_cost: str
    deviation: str
    measures: str
    plan_quantity: str | None
    staffing_plan: str
    remarks: str
    pmo_comment: str
    comment_version: int
    created_by_user_id: int | None
    created_by_source: str  # "project_pm" | "fallback_actor"
    idempotency_key: str
    request_digest: str
    populated_human_fields: int


@dataclass(slots=True)
class SkippedWeeklyRow:
    record_id: str
    week_id: str
    raw_project_name: str
    week_start: str
    reason: str
    detail: str = ""


@dataclass(slots=True)
class ProtectedWeeklyReport:
    project_id: int
    project_code: str
    project_name: str
    week_start: str
    existing_report_id: int
    incoming_record_id: str
    incoming_week_id: str
    reason: str


@dataclass(slots=True)
class HistoricalWeeklyReportPlan:
    fingerprint: str
    source_url: str
    table_id: str
    raw_total: int
    reports: list[PreparedWeeklyReport] = field(default_factory=list)
    unchanged_existing_count: int = 0
    unmatched_project_rows: list[SkippedWeeklyRow] = field(default_factory=list)
    skipped_rows: list[SkippedWeeklyRow] = field(default_factory=list)
    protected_reports: list[ProtectedWeeklyReport] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        dates = [r.week_start for r in self.reports]
        unmatched_by_name = Counter(r.raw_project_name for r in self.unmatched_project_rows)
        skipped_by_reason = Counter(r.reason for r in self.skipped_rows)
        return {
            "fingerprint": self.fingerprint,
            "table_id": self.table_id,
            "source_url": self.source_url,
            "raw_total": self.raw_total,
            "ready_to_create": len(self.reports),
            "unchanged_existing": self.unchanged_existing_count,
            "distinct_projects": len({r.project_id for r in self.reports}),
            "week_start_min": min(dates).isoformat() if dates else None,
            "week_start_max": max(dates).isoformat() if dates else None,
            "with_checked_quantity": sum(1 for r in self.reports if r.checked_quantity != ""),
            "with_subsidy": sum(1 for r in self.reports if r.subsidy != "0"),
            "with_extra_cost": sum(1 for r in self.reports if r.extra_cost != "0"),
            "with_deviation": sum(1 for r in self.reports if r.deviation != ""),
            "with_measures": sum(1 for r in self.reports if r.measures != ""),
            "with_plan_quantity": sum(1 for r in self.reports if r.plan_quantity is not None),
            "with_staffing_plan": sum(1 for r in self.reports if r.staffing_plan != ""),
            "with_remarks": sum(1 for r in self.reports if r.remarks != ""),
            "with_pmo_comment": sum(1 for r in self.reports if r.pmo_comment != ""),
            "created_by_project_pm": sum(
                1 for r in self.reports if r.created_by_source == "project_pm"
            ),
            "created_by_fallback_actor": sum(
                1 for r in self.reports if r.created_by_source == "fallback_actor"
            ),
            "unmatched_project_row_count": len(self.unmatched_project_rows),
            "unmatched_project_names": dict(unmatched_by_name.most_common()),
            "skipped_row_count": len(self.skipped_rows),
            "skipped_by_reason": dict(skipped_by_reason),
            "protected_report_count": len(self.protected_reports),
        }


def _build_project_indexes() -> tuple[dict[str, Project], dict[str, int]]:
    projects = list(
        Project.objects.filter(is_legacy=False).select_related("pm", "parent").order_by("pk")
    )
    by_name_key: dict[str, Project] = {}
    ambiguous_keys: set[str] = set()
    pm_emp_nos: set[str] = set()
    for project in projects:
        key = _normalize_key(project.project_name)
        if not key:
            continue
        if key in by_name_key:
            ambiguous_keys.add(key)
        else:
            by_name_key[key] = project
        if project.pm_id and project.pm and project.pm.employee_no:
            pm_emp_nos.add(project.pm.employee_no.strip().upper())

    for key in ambiguous_keys:
        by_name_key.pop(key, None)

    emp_to_user_id: dict[str, int] = {}
    if pm_emp_nos:
        for emp_no, user_id in (
            FeishuIdentity.objects.filter(
                is_active=True,
                user__is_active=True,
            )
            .order_by("-updated_at", "-pk")
            .values_list("employee_no", "user_id")
        ):
            norm = (emp_no or "").strip().upper()
            if norm in pm_emp_nos and norm not in emp_to_user_id:
                emp_to_user_id[norm] = user_id

    return by_name_key, emp_to_user_id


def _current_business_week_start(*, now: datetime | None = None) -> date:
    local_today = dj_timezone.localdate(now or dj_timezone.now(), timezone=SHANGHAI_TZ)
    return local_today - timedelta(days=(local_today.weekday() - 4) % 7)


def _human_field_count(
    *,
    checked_quantity: str,
    subsidy: str,
    extra_cost: str,
    deviation: str,
    measures: str,
    plan_quantity: str | None,
    staffing_plan: str,
    remarks: str,
    pmo_comment: str,
) -> int:
    return sum(
        (
            checked_quantity != "",
            subsidy != "0",
            extra_cost != "0",
            deviation != "",
            measures != "",
            plan_quantity is not None,
            staffing_plan != "",
            remarks != "",
            pmo_comment != "",
        )
    )


def build_historical_weekly_report_plan(
    snapshot: dict[str, Any],
    *,
    fallback_actor_id: int | None = None,
    fill_blank_narrative: str = "",
    as_of: datetime | None = None,
) -> HistoricalWeeklyReportPlan:
    """Build a deterministic, read-only import plan from a frozen Feishu weekly report snapshot."""
    records = snapshot.get("records") or []
    fingerprint = snapshot.get("fingerprint") or weekly_snapshot_fingerprint(snapshot)
    plan = HistoricalWeeklyReportPlan(
        fingerprint=fingerprint,
        source_url=str(snapshot.get("source_url") or DEFAULT_WEEKLY_SOURCE_URL),
        table_id=str(snapshot.get("table_id") or DEFAULT_WEEKLY_TABLE_ID),
        raw_total=len(records),
    )

    by_name_key, emp_to_user_id = _build_project_indexes()
    current_week = _current_business_week_start(now=as_of)

    candidates: dict[tuple[int, date], PreparedWeeklyReport] = {}

    for rec in records:
        record_id = str(rec.get("record_id") or "").strip()
        fields = rec.get("fields") or {}
        week_id = parse_weekly_text(fields.get("WEEK_ID"))
        raw_project_name = parse_weekly_text(fields.get("项目名称"))
        start_dt = parse_feishu_datetime(fields.get("开始时间"))
        submit_dt = parse_feishu_datetime(fields.get("提交日期"))

        if not record_id:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id="",
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start="",
                    reason="missing_record_id",
                )
            )
            continue

        if not raw_project_name and start_dt is None and submit_dt is None:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name="",
                    week_start="",
                    reason="blank_row",
                )
            )
            continue

        if start_dt is not None:
            week_start = start_dt.date()
        elif submit_dt is not None:
            sub_date = submit_dt.date()
            week_start = sub_date - timedelta(days=(sub_date.weekday() - 4) % 7)
        else:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start="",
                    reason="missing_week_start",
                )
            )
            continue

        if week_start.weekday() != 4:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="invalid_week_start_not_friday",
                )
            )
            continue

        if week_start > current_week:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="future_week_start",
                )
            )
            continue

        if not raw_project_name:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name="",
                    week_start=week_start.isoformat(),
                    reason="missing_project_name",
                )
            )
            continue

        project = by_name_key.get(_normalize_key(raw_project_name))
        if project is None:
            plan.unmatched_project_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="unmatched_project",
                )
            )
            continue

        checked_val, checked_ok = parse_weekly_decimal(fields.get("核对有效量"))
        if not checked_ok:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="invalid_checked_quantity",
                    detail=str(fields.get("核对有效量")),
                )
            )
            continue

        subsidy_val, subsidy_ok = parse_weekly_decimal(fields.get("本周项目补贴发生费用（元）"))
        if not subsidy_ok:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="invalid_subsidy",
                    detail=str(fields.get("本周项目补贴发生费用（元）")),
                )
            )
            continue

        extra_val, extra_ok = parse_weekly_decimal(fields.get("本周额外成本计算（元）"))
        if not extra_ok:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="invalid_extra_cost",
                    detail=str(fields.get("本周额外成本计算（元）")),
                )
            )
            continue

        plan_val, plan_ok = parse_weekly_decimal(fields.get("下周计划（完成量）"))
        if not plan_ok:
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=record_id,
                    week_id=week_id,
                    raw_project_name=raw_project_name,
                    week_start=week_start.isoformat(),
                    reason="invalid_plan_quantity",
                    detail=str(fields.get("下周计划（完成量）")),
                )
            )
            continue

        checked_quantity = "" if checked_val is None else checked_val
        subsidy = "0" if subsidy_val is None else subsidy_val
        extra_cost = "0" if extra_val is None else extra_val
        plan_quantity = plan_val

        deviation = parse_weekly_text(
            fields.get("关键偏差（人员、质量、交付、亏损维度上存在的问题）")
        )
        measures = parse_weekly_text(fields.get("针对性应对措施"))
        if fill_blank_narrative:
            deviation = deviation or fill_blank_narrative
            measures = measures or fill_blank_narrative
        staffing_plan = parse_weekly_text(fields.get("下周上人计划"))
        remarks = parse_weekly_text(fields.get("补充备注"))
        pmo_comment = parse_weekly_text(fields.get("批注列（由PMO填写）"))
        comment_version = 1 if pmo_comment else 0

        first_submitted_at = (
            submit_dt
            if submit_dt is not None
            else datetime.combine(week_start, time(18, 0), tzinfo=SHANGHAI_TZ)
        )

        pm_user_id: int | None = None
        if project.pm_id and project.pm and project.pm.employee_no:
            pm_user_id = emp_to_user_id.get(project.pm.employee_no.strip().upper())

        created_by_user_id = pm_user_id if pm_user_id is not None else fallback_actor_id
        created_by_source = "project_pm" if pm_user_id is not None else "fallback_actor"

        idempotency_key = f"{HISTORICAL_WEEKLY_KEY_PREFIX}{record_id}"
        request_digest = _report_request_digest(
            record_id=record_id,
            project_id=project.pk,
            week_start=week_start,
            checked_quantity=checked_quantity,
            subsidy=subsidy,
            extra_cost=extra_cost,
            deviation=deviation,
            measures=measures,
            plan_quantity=plan_quantity,
            staffing_plan=staffing_plan,
            remarks=remarks,
            pmo_comment=pmo_comment,
        )
        populated = _human_field_count(
            checked_quantity=checked_quantity,
            subsidy=subsidy,
            extra_cost=extra_cost,
            deviation=deviation,
            measures=measures,
            plan_quantity=plan_quantity,
            staffing_plan=staffing_plan,
            remarks=remarks,
            pmo_comment=pmo_comment,
        )

        item = PreparedWeeklyReport(
            record_id=record_id,
            week_id=week_id,
            project_id=project.pk,
            project_code=project.project_code,
            project_name=project.project_name,
            week_start=week_start,
            first_submitted_at=first_submitted_at,
            checked_quantity=checked_quantity,
            subsidy=subsidy,
            extra_cost=extra_cost,
            deviation=deviation,
            measures=measures,
            plan_quantity=plan_quantity,
            staffing_plan=staffing_plan,
            remarks=remarks,
            pmo_comment=pmo_comment,
            comment_version=comment_version,
            created_by_user_id=created_by_user_id,
            created_by_source=created_by_source,
            idempotency_key=idempotency_key,
            request_digest=request_digest,
            populated_human_fields=populated,
        )

        key = (project.pk, week_start)
        prev = candidates.get(key)
        if prev is None:
            candidates[key] = item
        else:
            prev_rank = (
                prev.populated_human_fields,
                _week_id_sort_number(prev.week_id),
                prev.record_id,
            )
            curr_rank = (
                item.populated_human_fields,
                _week_id_sort_number(item.week_id),
                item.record_id,
            )
            if curr_rank > prev_rank:
                loser, candidates[key] = prev, item
            else:
                loser = item
            plan.skipped_rows.append(
                SkippedWeeklyRow(
                    record_id=loser.record_id,
                    week_id=loser.week_id,
                    raw_project_name=loser.project_name,
                    week_start=loser.week_start.isoformat(),
                    reason="duplicate_project_week",
                    detail=f"kept={candidates[key].week_id or candidates[key].record_id}",
                )
            )

    existing_map: dict[tuple[int, date], OperatingWeeklyReport] = {}
    if candidates:
        project_ids = {pid for pid, _ in candidates}
        for existing in OperatingWeeklyReport.objects.filter(project_id__in=project_ids).only(
            "id",
            "project_id",
            "week_start",
            "idempotency_key",
            "request_digest",
            "version",
            "comment_version",
        ):
            existing_map[(existing.project_id, existing.week_start)] = existing

    for key in sorted(candidates, key=lambda pair: (pair[1], pair[0])):
        item = candidates[key]
        existing = existing_map.get(key)
        if existing is None:
            plan.reports.append(item)
            continue
        if (
            existing.idempotency_key == item.idempotency_key
            and existing.request_digest == item.request_digest
            and existing.version == 1
            and existing.comment_version == item.comment_version
        ):
            plan.unchanged_existing_count += 1
            continue
        reason = (
            "existing_non_historical_report"
            if not existing.idempotency_key.startswith(HISTORICAL_WEEKLY_KEY_PREFIX)
            else "existing_report_modified_or_different_record"
        )
        plan.protected_reports.append(
            ProtectedWeeklyReport(
                project_id=item.project_id,
                project_code=item.project_code,
                project_name=item.project_name,
                week_start=item.week_start.isoformat(),
                existing_report_id=existing.pk,
                incoming_record_id=item.record_id,
                incoming_week_id=item.week_id,
                reason=reason,
            )
        )

    return plan


def write_historical_weekly_report_reports(
    plan: HistoricalWeeklyReportPlan, report_dir: Path
) -> dict[str, str]:
    report_dir.mkdir(parents=True, exist_ok=True)
    outputs: dict[str, str] = {}

    summary_path = report_dir / "preview_summary.json"
    summary_path.write_text(
        json.dumps(plan.summary(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    outputs["preview_summary"] = str(summary_path)

    unmatched_path = report_dir / "unmatched_project_rows.csv"
    with unmatched_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["record_id", "week_id", "raw_project_name", "week_start", "reason"])
        for row in plan.unmatched_project_rows:
            writer.writerow(
                [row.record_id, row.week_id, row.raw_project_name, row.week_start, row.reason]
            )
    outputs["unmatched_project_rows"] = str(unmatched_path)

    skipped_path = report_dir / "skipped_rows.csv"
    with skipped_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["record_id", "week_id", "raw_project_name", "week_start", "reason", "detail"]
        )
        for row in plan.skipped_rows:
            writer.writerow(
                [
                    row.record_id,
                    row.week_id,
                    row.raw_project_name,
                    row.week_start,
                    row.reason,
                    row.detail,
                ]
            )
    outputs["skipped_rows"] = str(skipped_path)

    protected_path = report_dir / "protected_reports.csv"
    with protected_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "project_id",
                "project_code",
                "project_name",
                "week_start",
                "existing_report_id",
                "incoming_record_id",
                "incoming_week_id",
                "reason",
            ]
        )
        for row in plan.protected_reports:
            writer.writerow(
                [
                    row.project_id,
                    row.project_code,
                    row.project_name,
                    row.week_start,
                    row.existing_report_id,
                    row.incoming_record_id,
                    row.incoming_week_id,
                    row.reason,
                ]
            )
    outputs["protected_reports"] = str(protected_path)

    return outputs


def _is_report_complete(report: OperatingWeeklyReport) -> bool:
    return (
        report.calculation_status == "SUCCEEDED"
        and report.calculation_version == report.desired_version
        and not report.result.get("issues")
        and all(
            report.result.get(key) is True
            for key in ("value_complete", "cost_complete", "profit_complete")
        )
    )


def _reconcile_existing_work_items(
    reports: list[OperatingWeeklyReport], *, now: datetime
) -> tuple[int, int, int]:
    if not reports:
        return 0, 0, 0
    operating_by_key = {f"operating:{r.project_id}:{r.week_start}": r for r in reports}
    staffing_by_key = {f"staffing:{r.project_id}:{r.week_start}": r for r in reports}
    all_keys = set(operating_by_key) | set(staffing_by_key)

    existing_items = list(ProjectWorkItem.objects.filter(source_key__in=all_keys))
    if not existing_items:
        return 0, 0, 0

    to_update: list[ProjectWorkItem] = []
    reconciled_done = 0
    reconciled_open = 0
    staffing_done = 0

    for item in existing_items:
        if item.source_key in operating_by_key:
            report = operating_by_key[item.source_key]
            complete = _is_report_complete(report)
            item.assignee_id = report.project.pm_id
            item.status = "DONE" if complete else "OPEN"
            item.completed_at = (item.completed_at or now) if complete else None
            item.evidence = {
                "report_id": report.pk,
                "week_start": str(report.week_start),
                "issues": report.result.get("issues", []),
                "input_version": report.desired_version,
                "calculated_version": report.calculation_version,
                "calculation_status": report.calculation_status,
                "error_code": report.error_code,
            }
            to_update.append(item)
            if complete:
                reconciled_done += 1
            else:
                reconciled_open += 1
        elif item.source_key in staffing_by_key:
            report = staffing_by_key[item.source_key]
            has_plan = bool(report.staffing_plan.strip())
            item.status = "DONE" if has_plan else "OPEN"
            item.completed_at = (item.completed_at or now) if has_plan else None
            item.evidence = {
                "report_id": report.pk,
                "week_start": str(report.week_start),
                "issues": [
                    {
                        "code": "OPTIONAL_STAFFING_PLAN",
                        "message": "下周上人计划按需填写，不阻断周报提交",
                    }
                ],
            }
            to_update.append(item)
            if has_plan:
                staffing_done += 1

    if to_update:
        ProjectWorkItem.objects.bulk_update(
            to_update,
            ["assignee", "status", "completed_at", "evidence"],
            batch_size=500,
        )
    return reconciled_done, reconciled_open, staffing_done


@transaction.atomic
def apply_historical_weekly_report_plan(
    plan: HistoricalWeeklyReportPlan,
    *,
    actor,
    idempotency_key: str,
    calculate: bool = True,
    sync_all_work_items: bool = False,
    calc_batch_size: int = 100,
    progress_cb=None,
) -> dict[str, Any]:
    """Atomically persist historical weekly reports, compute operating results, and reconcile."""
    clean_key = (idempotency_key or "").strip()
    if not clean_key:
        raise ValueError("idempotency_key is required")

    existing_batch = (
        HistoricalProjectImportBatch.objects.select_for_update()
        .filter(actor=actor, idempotency_key=clean_key)
        .first()
    )
    if existing_batch is not None:
        if existing_batch.fingerprint != plan.fingerprint:
            raise ValueError(
                "idempotency_key has already been used with a different weekly report snapshot"
            )
        return {
            "replayed": True,
            "batch_id": existing_batch.pk,
            "result": existing_batch.result,
        }

    batch = HistoricalProjectImportBatch.objects.create(
        actor=actor,
        idempotency_key=clean_key,
        fingerprint=plan.fingerprint,
        result={},
    )

    project_ids = {item.project_id for item in plan.reports}
    projects_by_id = {
        proj.pk: proj
        for proj in Project.objects.filter(pk__in=project_ids).select_related("parent", "pm")
    }
    live_existing = {
        (row.project_id, row.week_start): row
        for row in OperatingWeeklyReport.objects.filter(project_id__in=project_ids).only(
            "id",
            "project_id",
            "week_start",
            "idempotency_key",
            "request_digest",
            "version",
            "comment_version",
        )
    }

    now = dj_timezone.now()
    to_create: list[OperatingWeeklyReport] = []
    skipped_concurrent = 0
    unchanged_live = 0

    for item in plan.reports:
        existing = live_existing.get((item.project_id, item.week_start))
        if existing is not None:
            if (
                existing.idempotency_key == item.idempotency_key
                and existing.request_digest == item.request_digest
                and existing.version == 1
                and existing.comment_version == item.comment_version
            ):
                unchanged_live += 1
            else:
                skipped_concurrent += 1
            continue
        project = projects_by_id[item.project_id]
        created_by_id = item.created_by_user_id or actor.pk
        report = OperatingWeeklyReport(
            project=project,
            week_start=item.week_start,
            checked_quantity=item.checked_quantity,
            subsidy=item.subsidy,
            extra_cost=item.extra_cost,
            deviation=item.deviation,
            measures=item.measures,
            plan_quantity=item.plan_quantity,
            staffing_plan=item.staffing_plan,
            remarks=item.remarks,
            pmo_comment=item.pmo_comment,
            version=1,
            comment_version=item.comment_version,
            first_submitted_at=item.first_submitted_at,
            created_by_id=created_by_id,
            idempotency_key=item.idempotency_key,
            request_digest=item.request_digest,
            desired_version=1,
            calculation_status="PENDING",
            calculation_version=0,
            result={},
            computed_at=None,
            error_code="",
        )
        to_create.append(report)

    created_reports: list[OperatingWeeklyReport] = []
    if to_create:
        created_reports = OperatingWeeklyReport.objects.bulk_create(to_create, batch_size=500)
        for report in created_reports:
            report.project = projects_by_id[report.project_id]

    events_to_create: list[OperatingReportEvent] = []
    sorted_field_names = sorted(FIELD_NAMES)
    for report in created_reports:
        events_to_create.append(
            OperatingReportEvent(
                report=report,
                actor_id=report.created_by_id,
                action="created",
                version=1,
                comment_version=report.comment_version,
                changed_fields=sorted_field_names,
            )
        )
        if report.pmo_comment:
            events_to_create.append(
                OperatingReportEvent(
                    report=report,
                    actor=actor,
                    action="commented",
                    version=1,
                    comment_version=report.comment_version,
                    changed_fields=["pmo_comment"],
                )
            )
    if events_to_create:
        OperatingReportEvent.objects.bulk_create(events_to_create, batch_size=1000)

    calculated_succeeded = 0
    calculated_failed = 0
    calculated_complete = 0
    calculated_with_issues = 0

    if calculate and created_reports:
        step = max(1, int(calc_batch_size))
        total = len(created_reports)
        for offset in range(0, total, step):
            chunk = created_reports[offset : offset + step]
            source_reads = ReportSourceReads(chunk)
            computed_at = dj_timezone.now()
            for report in chunk:
                try:
                    computed = calculate_report(report, source_reads=source_reads)
                except (OperationalError, InterfaceError):
                    raise
                except Exception:
                    report.calculation_status = "FAILED"
                    report.error_code = "CALCULATION_FAILED"
                    calculated_failed += 1
                else:
                    report.result = computed
                    report.calculation_version = report.desired_version
                    report.calculation_status = "SUCCEEDED"
                    report.computed_at = computed_at
                    report.error_code = ""
                    calculated_succeeded += 1
                    if _is_report_complete(report):
                        calculated_complete += 1
                    else:
                        calculated_with_issues += 1
                report.updated_at = computed_at
            OperatingWeeklyReport.objects.bulk_update(
                chunk,
                [
                    "result",
                    "calculation_version",
                    "calculation_status",
                    "computed_at",
                    "error_code",
                    "updated_at",
                ],
                batch_size=step,
            )
            if progress_cb:
                progress_cb("calculate", min(offset + len(chunk), total), total)

    if sync_all_work_items:
        reconciled_done = 0
        reconciled_open = 0
        staffing_done = 0
        for report in created_reports:
            item = sync_operating_work_item(report)
            if item.status == "DONE":
                reconciled_done += 1
            else:
                reconciled_open += 1
            if report.staffing_plan.strip():
                staffing_done += 1
    else:
        reconciled_done, reconciled_open, staffing_done = _reconcile_existing_work_items(
            created_reports, now=now
        )

    result_payload = {
        **plan.summary(),
        "batch_id": batch.pk,
        "created_reports": len(created_reports),
        "created_events": len(events_to_create),
        "unchanged_live": unchanged_live,
        "skipped_concurrent_existing": skipped_concurrent,
        "calculated_succeeded": calculated_succeeded,
        "calculated_failed": calculated_failed,
        "calculated_complete": calculated_complete,
        "calculated_with_issues": calculated_with_issues,
        "reconciled_work_items_done": reconciled_done,
        "reconciled_work_items_open": reconciled_open,
        "reconciled_staffing_done": staffing_done,
        "sync_all_work_items": sync_all_work_items,
    }
    batch.result = result_payload
    batch.save(update_fields=["result"])

    record_business_operation(
        actor=actor,
        action="historical_weekly_import.confirmed",
        object_type="historical_weekly_import_batch",
        object_id=batch.pk,
        before={},
        after={
            "projects": len({r.project_id for r in created_reports}),
            "created_reports": len(created_reports),
            "created_events": len(events_to_create),
            "calculated_succeeded": calculated_succeeded,
            "calculated_failed": calculated_failed,
            "reconciled_work_items_done": reconciled_done,
            "fingerprint": plan.fingerprint,
        },
        reason="从 MMOS v1.0 飞书周报表批量导入历史经营周报",
    )

    return {
        "replayed": False,
        "batch_id": batch.pk,
        "result": result_payload,
    }
