"""Idempotent, auditable historical internal/external output import from Feishu Bitable."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import time as time_mod
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict, deque
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone as dj_timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person, Resignation
from modules.integration import services as integration

from ..models import (
    ExternalSourceIdentity,
    ExternalWorkSubject,
    HistoricalProjectImportBatch,
    Project,
    ProjectOutputConfiguration,
    ProjectOutputFact,
    ProjectOutputParticipation,
    ProjectOutputSyncJob,
)
from ..project_names import NAME_WHITESPACE
from .feishu_historical_import import extract_text, parse_date
from .output_normalization import digest, json_value
from .output_participation import _combine_review_states, _relation_review_state
from .output_person_type_registry import registry_snapshot, resolve_type
from .output_person_types import build_person_type_snapshot, external_category
from .output_trial_scope import is_trial_project, is_trial_work
from .output_work_types import (
    WORK_TYPE_RENAMES,
    has_work_type_conflict,
    merged_work_types,
    retained_work_types,
    work_type_group,
)

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_APP_TOKEN = "UvQjbxGtSaTvf9sNUppcunlEnyg"
DEFAULT_INTERNAL_TABLE_ID = "tblklYzPfP8dZCs3"
DEFAULT_INTERNAL_VIEW_ID = "vew3MG2mM8"
DEFAULT_EXTERNAL_TABLE_ID = "tblC9JSNRNBvCsMD"
DEFAULT_EXTERNAL_VIEW_ID = "vewuBn13Xc"

DEFAULT_INTERNAL_SOURCE_URL = (
    "https://zx6w57w0j34.feishu.cn/wiki/TypPwbGZYi9veXkd1pBchLl3nCm"
    f"?table={DEFAULT_INTERNAL_TABLE_ID}&view={DEFAULT_INTERNAL_VIEW_ID}"
)
DEFAULT_EXTERNAL_SOURCE_URL = (
    "https://zx6w57w0j34.feishu.cn/wiki/TypPwbGZYi9veXkd1pBchLl3nCm"
    f"?table={DEFAULT_EXTERNAL_TABLE_ID}&view={DEFAULT_EXTERNAL_VIEW_ID}"
)

HISTORICAL_LOGICAL_SOURCE_ID = "historical-feishu-output"
HISTORICAL_EXTERNAL_SOURCE_SYSTEM = "HISTORICAL_FEISHU_OUTPUT"

INTERNAL_FIELD_NAMES: tuple[str, ...] = (
    "项目编号",
    "日期",
    "姓名",
    "员工编号",
    "编号",
    "项目名称",
    "子项目（如有填写）",
    "目标产量",
    "产出量（实际）",
    "被抽检量",
    "错误量",
    "返修量",
    "有效产出量",
    "准确率",
    "出勤工时",
    "项目结算工时",
    "工作类型",
    "优秀绩效",
    "正确率",
    "备注",
    "补贴",
)

EXTERNAL_FIELD_NAMES: tuple[str, ...] = (
    "项目编号",
    "日期",
    "姓名",
    "人员类型",
    "项目名称",
    "子项目（如有填写）",
    "目标产量",
    "产出量",
    "被抽检量",
    "错误量",
    "返修量",
    "质检通过量",
    "出勤工时",
    "项目结算工时",
    "工作类型",
    "试标成本",
    "备注",
    "补贴",
)

INTERNAL_PRESENT_COLUMNS: tuple[str, ...] = (
    "工号",
    "日期",
    "姓名",
    "人员类型",
    "项目标识",
    "子项目标识",
    "项目名称",
    "工作类型",
    "备注",
    "出勤工时",
    "项目结算工时",
    "目标产量",
    "产出量",
    "有效产出量",
    "被抽检量",
    "返修量",
    "准确率",
    "优秀绩效",
    "确认状态",
)

EXTERNAL_PRESENT_COLUMNS: tuple[str, ...] = (
    "日期",
    "姓名",
    "人员类型",
    "项目标识",
    "子项目标识",
    "项目名称",
    "工作类型",
    "备注",
    "出勤工时",
    "项目结算工时",
    "目标产量",
    "产出量",
    "有效产出量",
    "被抽检量",
    "返修量",
    "试标成本",
    "确认状态",
)

INTERNAL_MISSING_COLUMNS: tuple[str, ...] = tuple(
    c for c in integration.OUTPUT_COLUMNS if c not in INTERNAL_PRESENT_COLUMNS
)
EXTERNAL_MISSING_COLUMNS: tuple[str, ...] = tuple(
    c for c in integration.OUTPUT_COLUMNS if c not in EXTERNAL_PRESENT_COLUMNS
)

QUANT_6 = Decimal("0.000001")
MAX_ABS_NUM = Decimal("1e18")
SUBTASK_PLACEHOLDERS = frozenset({"", "无", "-", "—", "/"})
EMP_NO_TOKEN_RE = re.compile(r"[A-Za-z]{2,8}\d{4,12}")


def _normalize_key(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE).lower()


def parse_output_decimal(value: Any) -> tuple[Decimal | None, bool]:
    """Parse numeric field to Decimal(<=6 dp, finite, <1e18). Returns (value, valid)."""
    if value is None or value == "" or value == []:
        return None, True
    if isinstance(value, bool):
        return None, False
    if isinstance(value, list):
        if len(value) != 1:
            return None, False
        return parse_output_decimal(value[0])
    if isinstance(value, dict):
        if "value" in value:
            return parse_output_decimal(value["value"])
        if "text" in value:
            return parse_output_decimal(value["text"])
        return None, False
    raw = str(value).strip()
    if not raw:
        return None, True
    try:
        dec = Decimal(raw)
    except InvalidOperation:
        return None, False
    if not dec.is_finite() or abs(dec) >= MAX_ABS_NUM:
        return None, False
    if dec.as_tuple().exponent < -6:
        dec = dec.quantize(QUANT_6, rounding=ROUND_HALF_UP)
        if abs(dec) >= MAX_ABS_NUM:
            return None, False
    if dec == 0:
        return Decimal("0"), True
    return dec.normalize(), True


def format_decimal(value: Decimal | None) -> str | None:
    if value is None:
        return None
    if value == 0:
        return "0"
    rendered = format(value.normalize(), "f")
    return "0" if rendered == "-0" else rendered


def output_snapshot_fingerprint(snapshot: dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "internal_records": snapshot.get("internal_records", []),
            "external_records": snapshot.get("external_records", []),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _feishu_request_with_retry(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    token: str | None = None,
    timeout: int = 60,
    max_attempts: int = 4,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None

    last_error: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            code = data.get("code", 0)
            if code == 0:
                return data
            if code in {99991400, 99991403, 1254290, 1254291} and attempt < max_attempts:
                time_mod.sleep(min(2**attempt, 16))
                continue
            raise RuntimeError(f"Feishu API error {code}: {data.get('msg') or 'unknown error'}")
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in {429, 500, 502, 503, 504} and attempt < max_attempts:
                time_mod.sleep(min(2**attempt, 16))
                continue
            raise RuntimeError(f"Feishu HTTP error {exc.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < max_attempts:
                time_mod.sleep(min(2**attempt, 16))
                continue
            raise RuntimeError(f"Feishu network error after {max_attempts} attempts") from None
    raise RuntimeError(f"Feishu request failed: {type(last_error).__name__}")


def _fetch_bitable_search(
    token: str,
    app_token: str,
    table_id: str,
    *,
    field_names: tuple[str, ...],
    progress_cb=None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_token: str | None = None
    page = 0
    while True:
        page += 1
        url = (
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}"
            f"/tables/{table_id}/records/search"
        )
        if page_token:
            url += f"?{urllib.parse.urlencode({'page_token': page_token})}"
        body = {"page_size": 500, "field_names": list(field_names)}
        data = (
            _feishu_request_with_retry(url, method="POST", payload=body, token=token).get("data")
            or {}
        )
        batch = data.get("items") or []
        items.extend(batch)
        if progress_cb and (page % 5 == 0 or not data.get("has_more")):
            progress_cb(table_id, page, len(items), data.get("total"))
        if not data.get("has_more"):
            break
        page_token = data.get("page_token")
    return items


def fetch_feishu_output_snapshot(
    *,
    app_token: str = DEFAULT_APP_TOKEN,
    internal_table_id: str = DEFAULT_INTERNAL_TABLE_ID,
    external_table_id: str = DEFAULT_EXTERNAL_TABLE_ID,
    internal_source_url: str = DEFAULT_INTERNAL_SOURCE_URL,
    external_source_url: str = DEFAULT_EXTERNAL_SOURCE_URL,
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
    internal_records = _fetch_bitable_search(
        tenant_token,
        app_token,
        internal_table_id,
        field_names=INTERNAL_FIELD_NAMES,
        progress_cb=progress_cb,
    )
    external_records = _fetch_bitable_search(
        tenant_token,
        app_token,
        external_table_id,
        field_names=EXTERNAL_FIELD_NAMES,
        progress_cb=progress_cb,
    )
    snapshot = {
        "schema_version": 1,
        "fetched_at": dj_timezone.now().isoformat(),
        "app_token": app_token,
        "internal_table_id": internal_table_id,
        "external_table_id": external_table_id,
        "internal_source_url": internal_source_url,
        "external_source_url": external_source_url,
        "internal_records": internal_records,
        "external_records": external_records,
    }
    snapshot["fingerprint"] = output_snapshot_fingerprint(snapshot)
    return snapshot


class InternalPersonResolver:
    """Resolve internal output rows strictly to hr.Person (INTERNAL)."""

    def __init__(self) -> None:
        self.by_emp_no: dict[str, Person] = {}
        self.by_name: dict[str, list[Person]] = defaultdict(list)
        for person in Person.objects.only(
            "person_id", "employee_no", "name", "person_type", "employment_status"
        ).iterator():
            emp_no = (person.employee_no or "").strip().upper()
            if emp_no:
                self.by_emp_no[emp_no] = person
            name = (person.name or "").strip()
            if name:
                self.by_name[name].append(person)

    @staticmethod
    def _extract_lookup_tokens(value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, dict) and "value" in value:
            return InternalPersonResolver._extract_lookup_tokens(value["value"])
        if isinstance(value, list):
            tokens: list[str] = []
            for item in value:
                text_val = extract_text(item).strip()
                if not text_val:
                    continue
                found = EMP_NO_TOKEN_RE.findall(text_val)
                if found:
                    tokens.extend(tok.upper() for tok in found)
                else:
                    tokens.append(text_val.upper())
            return tokens
        text_val = extract_text(value).strip()
        if not text_val:
            return []
        found = EMP_NO_TOKEN_RE.findall(text_val)
        return [tok.upper() for tok in found] if found else [text_val.upper()]

    def resolve(
        self,
        *,
        raw_emp_no: Any,
        raw_lookup_no: Any,
        raw_name: str,
    ) -> tuple[str, Person | None]:
        emp_text = extract_text(raw_emp_no).strip().upper()
        if emp_text and emp_text != "0":
            matched = self.by_emp_no.get(emp_text)
            if matched is not None:
                if matched.person_type != "INTERNAL":
                    return "non_internal_person", None
                return "ok_emp_no", matched

        lookup_tokens = list(dict.fromkeys(self._extract_lookup_tokens(raw_lookup_no)))
        if len(lookup_tokens) > 1:
            return "ambiguous_person_lookup", None
        if len(lookup_tokens) == 1 and lookup_tokens[0] != "0":
            matched = self.by_emp_no.get(lookup_tokens[0])
            if matched is not None:
                if matched.person_type != "INTERNAL":
                    return "non_internal_person", None
                return "ok_lookup_no", matched

        if raw_name:
            matches = [p for p in self.by_name.get(raw_name, []) if p.person_type == "INTERNAL"]
            # Only fall back to unique name if no explicit conflicting employee_no was provided.
            if len(matches) == 1 and matches[0].employee_no and (not emp_text or emp_text == "0"):
                return "ok_unique_name", matches[0]
            if len(matches) > 1:
                return "ambiguous_person_name", None

        reason = "unmatched_person" if (emp_text or lookup_tokens or raw_name) else "missing_person"
        return reason, None


@dataclass
class PlannedFact:
    source_kind: str  # "internal" | "external"
    project_id: int
    project_code: str
    project_name: str
    source_record_key: str
    business_key: str
    person_id: int | None
    employee_no: str
    person_name: str
    person_type: str
    person_key: str
    person_type_snapshot: dict[str, Any]
    work_date: date
    work_type: str
    subproject_identifier: str
    confirmation_status: str
    raw_fields: dict[str, Any]
    normalized_fields: dict[str, Any]
    missing_columns: list[str]
    attendance_hours: Decimal | None
    settlement_hours: Decimal | None
    target_quantity: Decimal | None
    output_quantity: Decimal | None
    effective_quantity: Decimal | None
    inspected_quantity: Decimal | None
    rework_quantity: Decimal | None
    accuracy: Decimal | None
    trial_cost: Decimal | None
    external_source_identity_key: str = ""
    qc_backfilled_output: bool = False
    internal_match_status: str = ""
    trial_hidden: bool = False


@dataclass
class HistoricalOutputImportPlan:
    fingerprint: str
    app_token: str
    internal_table_id: str
    external_table_id: str
    internal_source_url: str
    external_source_url: str
    total_internal_rows: int
    total_external_rows: int
    facts: list[PlannedFact]
    unmatched_project_rows: list[dict[str, Any]]
    skipped_rows: list[dict[str, Any]]
    protected_projects: list[dict[str, Any]]
    work_type_conflicts: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        internal_planned = sum(1 for f in self.facts if f.source_kind == "internal")
        external_planned = sum(1 for f in self.facts if f.source_kind == "external")
        qc_backfilled = sum(1 for f in self.facts if f.qc_backfilled_output)
        external_identities = {
            (f.project_id, f.external_source_identity_key)
            for f in self.facts
            if f.source_kind == "external" and f.external_source_identity_key
        }
        internal_projects = {f.project_id for f in self.facts if f.source_kind == "internal"}
        external_projects = {f.project_id for f in self.facts if f.source_kind == "external"}
        unmatched_by_project = Counter(
            (row["source_kind"], row["project_code"], row["project_name"])
            for row in self.unmatched_project_rows
        )
        skipped_by_reason = Counter(
            (row["source_kind"], row["reason"]) for row in self.skipped_rows
        )
        person_matches = Counter(
            f.internal_match_status for f in self.facts if f.internal_match_status
        )
        trial_hidden = Counter(f.source_kind for f in self.facts if f.trial_hidden)
        dates = [f.work_date for f in self.facts]
        return {
            "fingerprint": self.fingerprint,
            "logical_source_id": HISTORICAL_LOGICAL_SOURCE_ID,
            "source_rows": {
                "internal": self.total_internal_rows,
                "external": self.total_external_rows,
                "total": self.total_internal_rows + self.total_external_rows,
            },
            "planned_facts": {
                "internal": internal_planned,
                "external": external_planned,
                "total": len(self.facts),
                "external_qc_backfilled_output": qc_backfilled,
                "date_from": min(dates).isoformat() if dates else None,
                "date_to": max(dates).isoformat() if dates else None,
            },
            "projects": {
                "internal": len(internal_projects),
                "external": len(external_projects),
                "both": len(internal_projects & external_projects),
                "union": len(internal_projects | external_projects),
                "protected_existing_live_config": len(self.protected_projects),
            },
            "identities": {
                "internal_match_breakdown": dict(sorted(person_matches.items())),
                "external_project_identities": len(external_identities),
            },
            "trial_non_trial_rows_retained": dict(trial_hidden),
            "work_type_conflicts": self.work_type_conflicts,
            "unmatched_project_rows": {
                "total": len(self.unmatched_project_rows),
                "by_project": [
                    {
                        "source_kind": k[0],
                        "project_code": k[1],
                        "project_name": k[2],
                        "count": count,
                    }
                    for k, count in unmatched_by_project.most_common()
                ],
            },
            "skipped_rows": {
                "total": len(self.skipped_rows),
                "by_reason": [
                    {"source_kind": k[0], "reason": k[1], "count": count}
                    for k, count in skipped_by_reason.most_common()
                ],
            },
        }


def _resolve_subproject(
    parent_id: int,
    raw_sub: str,
    children_by_parent: dict[int, dict[str, list[int]]],
) -> str:
    if not raw_sub or raw_sub in SUBTASK_PLACEHOLDERS:
        return ""
    lookup = children_by_parent.get(parent_id)
    if not lookup:
        return ""
    matches = lookup.get(_normalize_key(raw_sub), [])
    return str(matches[0]) if len(matches) == 1 else ""


def _historical_work_type(fields: dict[str, Any]) -> str:
    original = extract_text(fields.get("工作类型")).strip()
    return WORK_TYPE_RENAMES.get(original, original)[:128]


def _skip_work_type_conflicts(plan: HistoricalOutputImportPlan) -> None:
    """Compare the proposed state by source ID, including siblings omitted from a replay."""
    candidates = [f for f in plan.facts if f.work_type in WORK_TYPE_RENAMES.values()]
    if not candidates:
        return
    groups = defaultdict(list)
    for item in candidates:
        groups[work_type_group(item)].append(item)
    incoming = {(item.project_id, item.source_record_key): item for item in plan.facts}
    stored = ProjectOutputFact.objects.filter(
        project_id__in={f.project_id for f in candidates},
        logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        record_kind="DETAIL",
        work_date__range=(
            min(f.work_date for f in candidates),
            max(f.work_date for f in candidates),
        ),
        work_type__in=(*WORK_TYPE_RENAMES, *WORK_TYPE_RENAMES.values()),
    )
    renamed = set()
    displaced = {}
    for saved in stored.iterator():
        key = work_type_group(saved)
        if key not in groups:
            continue
        if saved.work_type in WORK_TYPE_RENAMES:
            renamed.add(key)
        source = (saved.project_id, saved.source_record_key)
        proposed = incoming.get(source)
        if proposed is None:
            groups[key].append(saved)
        elif proposed.work_type in WORK_TYPE_RENAMES.values() and work_type_group(proposed) != key:
            displaced[source] = saved

    rejected = set()
    pending = deque(groups)
    queued = set(groups)
    while pending:
        key = pending.popleft()
        queued.remove(key)
        rows = groups[key]
        if len(rows) < 2:
            continue
        if key not in renamed and not any(
            extract_text(row.raw_fields.get("工作类型")).strip() in WORK_TYPE_RENAMES
            for row in rows
        ):
            continue
        if not has_work_type_conflict(rows):
            continue
        # Reject the whole group once. A blocked move leaves its previous row in
        # place, which may in turn block a move into that group on another day.
        del groups[key]
        first = rows[0]  # Incoming records were added first.
        for row in rows:
            source_kind, _, record_id = row.source_record_key.partition(":")
            detail = {
                "group": first.business_key,
                "source_kind": source_kind,
                "record_id": record_id,
                "project_code": first.project_code,
                "work_date": row.work_date.isoformat(),
                "work_type": extract_text(row.raw_fields.get("工作类型")) or row.work_type,
                "target_work_type": first.work_type,
                "reason": "work_type_conflict",
            }
            plan.work_type_conflicts.append(detail)
            if isinstance(row, PlannedFact):
                source = (row.project_id, row.source_record_key)
                rejected.add(source)
                plan.skipped_rows.append(detail)
                previous = displaced.get(source)
                if previous is None:
                    continue
                previous_key = work_type_group(previous)
                if previous_key in groups:
                    groups[previous_key].append(previous)
                    if previous_key not in queued:
                        pending.append(previous_key)
                        queued.add(previous_key)
    if rejected:
        plan.facts = [f for f in plan.facts if (f.project_id, f.source_record_key) not in rejected]


def build_historical_output_plan(snapshot: dict[str, Any]) -> HistoricalOutputImportPlan:
    raw_internal: list[dict[str, Any]] = list(snapshot.get("internal_records") or [])
    raw_external: list[dict[str, Any]] = list(snapshot.get("external_records") or [])
    fingerprint = output_snapshot_fingerprint(snapshot)
    app_token = str(snapshot.get("app_token") or DEFAULT_APP_TOKEN)
    internal_table_id = str(snapshot.get("internal_table_id") or DEFAULT_INTERNAL_TABLE_ID)
    external_table_id = str(snapshot.get("external_table_id") or DEFAULT_EXTERNAL_TABLE_ID)
    internal_source_url = str(snapshot.get("internal_source_url") or DEFAULT_INTERNAL_SOURCE_URL)
    external_source_url = str(snapshot.get("external_source_url") or DEFAULT_EXTERNAL_SOURCE_URL)

    projects_by_code: dict[str, Project] = {}
    children_by_parent: dict[int, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
    for proj in Project.objects.only(
        "project_id", "project_code", "project_name", "status", "parent_id"
    ).iterator():
        projects_by_code[proj.project_code.strip()] = proj
        if proj.parent_id is not None:
            children_by_parent[proj.parent_id][_normalize_key(proj.project_name)].append(proj.pk)
            children_by_parent[proj.parent_id][proj.project_code.strip().lower()].append(proj.pk)

    # Protect projects that already have a validated non-historical live configuration.
    protected_map: dict[int, ProjectOutputConfiguration] = {
        cfg.project_id: cfg
        for cfg in ProjectOutputConfiguration.objects.filter(
            source_status="CONFIGURED", validated_at__isnull=False
        ).exclude(logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID)
    }

    person_resolver = InternalPersonResolver()
    registry = registry_snapshot()

    facts: list[PlannedFact] = []
    seen_record_keys: set[tuple[int, str]] = set()
    unmatched_project_rows: list[dict[str, Any]] = []
    skipped_rows: list[dict[str, Any]] = []
    protected_seen: dict[int, dict[str, Any]] = {}

    # 1. Internal output records
    for record in raw_internal:
        rid = str(record.get("record_id") or "").strip()
        fields = record.get("fields") or {}
        proj_code = extract_text(fields.get("项目编号")).strip()
        proj_name = extract_text(fields.get("项目名称")).strip()
        raw_name = extract_text(fields.get("姓名")).strip()
        day = parse_date(fields.get("日期"))

        if not rid:
            skipped_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": "",
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat() if day else "",
                    "person_name": raw_name,
                    "employee_no": extract_text(fields.get("员工编号")),
                    "person_type": "内部",
                    "reason": "missing_record_id",
                }
            )
            continue

        project = projects_by_code.get(proj_code) if proj_code else None
        if project is None:
            unmatched_project_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat() if day else "",
                    "person_name": raw_name,
                    "employee_no": extract_text(fields.get("员工编号")),
                    "work_type": extract_text(fields.get("工作类型")),
                    "attendance_hours": extract_text(fields.get("出勤工时")),
                    "output_quantity": extract_text(fields.get("产出量（实际）")),
                    "effective_quantity": extract_text(fields.get("有效产出量")),
                }
            )
            continue

        if project.pk in protected_map:
            cfg = protected_map[project.pk]
            protected_seen.setdefault(
                project.pk,
                {
                    "project_id": project.pk,
                    "project_code": project.project_code,
                    "project_name": project.project_name,
                    "existing_logical_source_id": cfg.logical_source_id,
                    "skipped_rows": 0,
                },
            )["skipped_rows"] += 1
            continue

        if day is None:
            skipped_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": "",
                    "person_name": raw_name,
                    "employee_no": extract_text(fields.get("员工编号")),
                    "person_type": "内部",
                    "reason": "invalid_or_missing_date",
                }
            )
            continue

        source_record_key = f"internal:{rid}"[:128]
        if (project.pk, source_record_key) in seen_record_keys:
            skipped_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name,
                    "employee_no": extract_text(fields.get("员工编号")),
                    "person_type": "内部",
                    "reason": "duplicate_record_id",
                }
            )
            continue

        match_status, person = person_resolver.resolve(
            raw_emp_no=fields.get("员工编号"),
            raw_lookup_no=fields.get("编号"),
            raw_name=raw_name,
        )
        if person is None:
            skipped_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name,
                    "employee_no": extract_text(fields.get("员工编号"))
                    or extract_text(fields.get("编号")),
                    "person_type": "内部",
                    "reason": match_status,
                }
            )
            continue

        numeric_results: dict[str, Decimal | None] = {}
        bad_num_col = ""
        for src_col, attr in (
            ("出勤工时", "attendance_hours"),
            ("项目结算工时", "settlement_hours"),
            ("目标产量", "target_quantity"),
            ("产出量（实际）", "output_quantity"),
            ("有效产出量", "effective_quantity"),
            ("被抽检量", "inspected_quantity"),
            ("返修量", "rework_quantity"),
            ("准确率", "accuracy"),
        ):
            parsed, ok = parse_output_decimal(fields.get(src_col))
            if not ok:
                bad_num_col = src_col
                break
            if parsed is None and attr in {"output_quantity", "effective_quantity"}:
                parsed = Decimal(0)
            numeric_results[attr] = parsed

        if bad_num_col:
            skipped_rows.append(
                {
                    "source_kind": "internal",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name or person.name,
                    "employee_no": person.employee_no,
                    "person_type": "内部",
                    "reason": f"invalid_number:{bad_num_col}",
                }
            )
            continue

        work_type = _historical_work_type(fields)
        raw_sub = extract_text(fields.get("子项目（如有填写）")).strip()
        subproject_id = _resolve_subproject(project.pk, raw_sub, children_by_parent)
        remark = extract_text(fields.get("备注")).strip()
        perf_dec, perf_ok = parse_output_decimal(fields.get("优秀绩效"))
        perf_val = format_decimal(perf_dec) if perf_ok else extract_text(fields.get("优秀绩效"))

        employee_no = person.employee_no.strip()
        person_name = (raw_name or person.name).strip()[:128]
        person_key = digest(["employee", employee_no])
        business_key = digest(
            [project.pk, subproject_id, person_key, work_type, day.isoformat(), "DETAIL"]
        )

        normalized = {
            "工号": employee_no,
            "日期": day.isoformat(),
            "姓名": person_name,
            "人员类型": "内部",
            "项目标识": project.project_code,
            "子项目标识": subproject_id,
            "项目名称": project.project_name,
            "工作类型": work_type,
            "备注": remark,
            "出勤工时": format_decimal(numeric_results["attendance_hours"]),
            "项目结算工时": format_decimal(numeric_results["settlement_hours"]),
            "目标产量": format_decimal(numeric_results["target_quantity"]),
            "产出量": format_decimal(numeric_results["output_quantity"]),
            "有效产出量": format_decimal(numeric_results["effective_quantity"]),
            "被抽检量": format_decimal(numeric_results["inspected_quantity"]),
            "返修量": format_decimal(numeric_results["rework_quantity"]),
            "准确率": format_decimal(numeric_results["accuracy"]),
            "优秀绩效": perf_val if perf_val is not None else "",
            "确认状态": "已确认",
        }
        raw_json = json_value(fields)
        snapshot_candidate = SimpleNamespace(
            person_id=person.pk,
            employee_no=employee_no,
            person_name=person_name,
            person_type="内部",
            normalized_fields=normalized,
            raw_fields=raw_json,
            missing_columns=list(INTERNAL_MISSING_COLUMNS),
        )
        type_snapshot = build_person_type_snapshot(
            snapshot_candidate, registry, verified_person_type=person.person_type
        )

        seen_record_keys.add((project.pk, source_record_key))
        facts.append(
            PlannedFact(
                source_kind="internal",
                internal_match_status=match_status,
                trial_hidden=is_trial_project(project) and not is_trial_work(work_type),
                project_id=project.pk,
                project_code=project.project_code,
                project_name=project.project_name,
                source_record_key=source_record_key,
                business_key=business_key,
                person_id=person.pk,
                employee_no=employee_no[:64],
                person_name=person_name,
                person_type="内部",
                person_key=person_key,
                person_type_snapshot=type_snapshot,
                work_date=day,
                work_type=work_type,
                subproject_identifier=subproject_id[:128],
                confirmation_status="已确认",
                raw_fields=raw_json,
                normalized_fields=normalized,
                missing_columns=list(INTERNAL_MISSING_COLUMNS),
                attendance_hours=numeric_results["attendance_hours"],
                settlement_hours=numeric_results["settlement_hours"],
                target_quantity=numeric_results["target_quantity"],
                output_quantity=numeric_results["output_quantity"],
                effective_quantity=numeric_results["effective_quantity"],
                inspected_quantity=numeric_results["inspected_quantity"],
                rework_quantity=numeric_results["rework_quantity"],
                accuracy=numeric_results["accuracy"],
                trial_cost=None,
            )
        )

    # 2. External output records
    for record in raw_external:
        rid = str(record.get("record_id") or "").strip()
        fields = record.get("fields") or {}
        proj_code = extract_text(fields.get("项目编号")).strip()
        proj_name = extract_text(fields.get("项目名称")).strip()
        raw_name = extract_text(fields.get("姓名")).strip()
        raw_person_type = extract_text(fields.get("人员类型")).strip()
        day = parse_date(fields.get("日期"))

        if not rid:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": "",
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat() if day else "",
                    "person_name": raw_name,
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": "missing_record_id",
                }
            )
            continue

        project = projects_by_code.get(proj_code) if proj_code else None
        if project is None:
            unmatched_project_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat() if day else "",
                    "person_name": raw_name,
                    "employee_no": "",
                    "work_type": extract_text(fields.get("工作类型")),
                    "attendance_hours": extract_text(fields.get("出勤工时")),
                    "output_quantity": extract_text(fields.get("产出量")),
                    "effective_quantity": extract_text(fields.get("质检通过量")),
                }
            )
            continue

        if project.pk in protected_map:
            cfg = protected_map[project.pk]
            protected_seen.setdefault(
                project.pk,
                {
                    "project_id": project.pk,
                    "project_code": project.project_code,
                    "project_name": project.project_name,
                    "existing_logical_source_id": cfg.logical_source_id,
                    "skipped_rows": 0,
                },
            )["skipped_rows"] += 1
            continue

        if day is None:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": "",
                    "person_name": raw_name,
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": "invalid_or_missing_date",
                }
            )
            continue

        if not raw_name:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": "",
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": "missing_person_name",
                }
            )
            continue

        if not raw_person_type:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name,
                    "employee_no": "",
                    "person_type": "",
                    "reason": "missing_external_person_type",
                }
            )
            continue

        resolved_type = resolve_type(raw_person_type, registry, include_disabled=True)
        if resolved_type is None:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name,
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": f"unregistered_external_person_type:{raw_person_type}",
                }
            )
            continue

        numeric_results = {}
        bad_num_col = ""
        for src_col, attr in (
            ("出勤工时", "attendance_hours"),
            ("项目结算工时", "settlement_hours"),
            ("目标产量", "target_quantity"),
            ("产出量", "raw_output_quantity"),
            ("质检通过量", "qc_passed_quantity"),
            ("被抽检量", "inspected_quantity"),
            ("返修量", "rework_quantity"),
            ("试标成本", "trial_cost"),
        ):
            parsed, ok = parse_output_decimal(fields.get(src_col))
            if not ok:
                bad_num_col = src_col
                break
            numeric_results[attr] = parsed

        if bad_num_col:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": raw_name,
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": f"invalid_number:{bad_num_col}",
                }
            )
            continue

        # Confirmed Plan A: preserve raw_fields['产出量'] verbatim (including None),
        # map 质检通过量 -> effective_quantity & normalized_fields['有效产出量'],
        # and backfill output_quantity from 质检通过量 only when 产出量 is None.
        raw_output_qty = numeric_results["raw_output_quantity"]
        qc_passed_qty = numeric_results["qc_passed_quantity"]
        qc_backfilled = raw_output_qty is None and qc_passed_qty is not None
        effective_qty = qc_passed_qty if qc_passed_qty is not None else Decimal(0)
        output_qty = raw_output_qty if raw_output_qty is not None else effective_qty

        work_type = _historical_work_type(fields)
        raw_sub = extract_text(fields.get("子项目（如有填写）")).strip()
        subproject_id = _resolve_subproject(project.pk, raw_sub, children_by_parent)
        remark = extract_text(fields.get("备注")).strip()

        person_name = raw_name[:128]
        category = external_category(raw_person_type)
        person_key = digest(["external", project.pk, category, "name", person_name])
        src_identity_key = digest([category, "name", person_name])
        business_key = digest(
            [project.pk, subproject_id, person_key, work_type, day.isoformat(), "DETAIL"]
        )

        normalized = {
            "日期": day.isoformat(),
            "姓名": person_name,
            "人员类型": raw_person_type[:128],
            "项目标识": project.project_code,
            "子项目标识": subproject_id,
            "项目名称": project.project_name,
            "工作类型": work_type,
            "备注": remark,
            "出勤工时": format_decimal(numeric_results["attendance_hours"]),
            "项目结算工时": format_decimal(numeric_results["settlement_hours"]),
            "目标产量": format_decimal(numeric_results["target_quantity"]),
            "产出量": format_decimal(output_qty),
            "有效产出量": format_decimal(effective_qty),
            "被抽检量": format_decimal(numeric_results["inspected_quantity"]),
            "返修量": format_decimal(numeric_results["rework_quantity"]),
            "试标成本": format_decimal(numeric_results["trial_cost"]),
            "确认状态": "已确认",
        }
        raw_json = json_value(fields)
        snapshot_candidate = SimpleNamespace(
            person_id=None,
            employee_no="",
            person_name=person_name,
            person_type=raw_person_type[:128],
            normalized_fields=normalized,
            raw_fields=raw_json,
            missing_columns=list(EXTERNAL_MISSING_COLUMNS),
        )
        type_snapshot = build_person_type_snapshot(snapshot_candidate, registry)

        source_record_key = f"external:{rid}"[:128]
        if (project.pk, source_record_key) in seen_record_keys:
            skipped_rows.append(
                {
                    "source_kind": "external",
                    "record_id": rid,
                    "project_code": proj_code,
                    "project_name": proj_name,
                    "work_date": day.isoformat(),
                    "person_name": person_name,
                    "employee_no": "",
                    "person_type": raw_person_type,
                    "reason": "duplicate_record_id",
                }
            )
            continue
        seen_record_keys.add((project.pk, source_record_key))
        facts.append(
            PlannedFact(
                source_kind="external",
                trial_hidden=is_trial_project(project) and not is_trial_work(work_type),
                project_id=project.pk,
                project_code=project.project_code,
                project_name=project.project_name,
                source_record_key=source_record_key,
                business_key=business_key,
                person_id=None,
                employee_no="",
                person_name=person_name,
                person_type=raw_person_type[:128],
                person_key=person_key,
                person_type_snapshot=type_snapshot,
                work_date=day,
                work_type=work_type,
                subproject_identifier=subproject_id[:128],
                confirmation_status="已确认",
                raw_fields=raw_json,
                normalized_fields=normalized,
                missing_columns=list(EXTERNAL_MISSING_COLUMNS),
                attendance_hours=numeric_results["attendance_hours"],
                settlement_hours=numeric_results["settlement_hours"],
                target_quantity=numeric_results["target_quantity"],
                output_quantity=output_qty,
                effective_quantity=effective_qty,
                inspected_quantity=numeric_results["inspected_quantity"],
                rework_quantity=numeric_results["rework_quantity"],
                accuracy=None,
                trial_cost=numeric_results["trial_cost"],
                external_source_identity_key=src_identity_key,
                qc_backfilled_output=qc_backfilled,
            )
        )

    plan = HistoricalOutputImportPlan(
        fingerprint=fingerprint,
        app_token=app_token,
        internal_table_id=internal_table_id,
        external_table_id=external_table_id,
        internal_source_url=internal_source_url,
        external_source_url=external_source_url,
        total_internal_rows=len(raw_internal),
        total_external_rows=len(raw_external),
        facts=facts,
        unmatched_project_rows=unmatched_project_rows,
        skipped_rows=skipped_rows,
        protected_projects=list(protected_seen.values()),
    )
    _skip_work_type_conflicts(plan)
    return plan


def write_historical_output_reports(
    plan: HistoricalOutputImportPlan, report_dir: Path
) -> dict[str, str]:
    report_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}

    summary_path = report_dir / "preview_summary.json"
    summary_path.write_text(
        json.dumps(plan.summary(), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    written["preview_summary"] = str(summary_path)

    def _write_csv(name: str, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
        path = report_dir / name
        with path.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fieldnames)
            writer.writeheader()
            for item in rows:
                writer.writerow({k: item.get(k, "") for k in fieldnames})
        written[name.removesuffix(".csv")] = str(path)

    _write_csv(
        "unmatched_project_rows.csv",
        [
            "source_kind",
            "record_id",
            "project_code",
            "project_name",
            "work_date",
            "person_name",
            "employee_no",
            "work_type",
            "attendance_hours",
            "output_quantity",
            "effective_quantity",
        ],
        plan.unmatched_project_rows,
    )
    _write_csv(
        "skipped_rows.csv",
        [
            "source_kind",
            "record_id",
            "project_code",
            "project_name",
            "work_date",
            "person_name",
            "employee_no",
            "person_type",
            "reason",
        ],
        plan.skipped_rows,
    )
    _write_csv(
        "work_type_conflicts.csv",
        [
            "group",
            "source_kind",
            "record_id",
            "project_code",
            "work_date",
            "work_type",
            "target_work_type",
            "reason",
        ],
        plan.work_type_conflicts,
    )
    _write_csv(
        "protected_projects.csv",
        [
            "project_id",
            "project_code",
            "project_name",
            "existing_logical_source_id",
            "skipped_rows",
        ],
        plan.protected_projects,
    )
    return written


def _project_columns(sources: set[str]) -> tuple[list[str], list[str]]:
    present_set: set[str] = set()
    if "internal" in sources:
        present_set.update(INTERNAL_PRESENT_COLUMNS)
    if "external" in sources:
        present_set.update(EXTERNAL_PRESENT_COLUMNS)
    present = [c for c in integration.OUTPUT_COLUMNS if c in present_set]
    missing = [c for c in integration.OUTPUT_COLUMNS if c not in present_set]
    return present, missing


def _project_locator(
    plan: HistoricalOutputImportPlan, sources: set[str]
) -> tuple[str, dict[str, Any]]:
    has_internal = "internal" in sources
    table_url = plan.internal_source_url if has_internal else plan.external_source_url
    table_id = plan.internal_table_id if has_internal else plan.external_table_id
    view_id = DEFAULT_INTERNAL_VIEW_ID if has_internal else DEFAULT_EXTERNAL_VIEW_ID
    locator = {
        "kind": "BASE",
        "document_id": plan.app_token,
        "table_id": table_id,
        "view_id": view_id,
        "historical_import": True,
        "sources": sorted(sources),
    }
    return table_url, locator


@transaction.atomic
def apply_historical_output_plan(
    plan: HistoricalOutputImportPlan,
    *,
    actor,
    idempotency_key: str,
) -> dict[str, Any]:
    if not actor or not actor.is_active:
        raise ValueError("Actor must be an active IAM user")
    if not idempotency_key or len(idempotency_key) > 128:
        raise ValueError("idempotency_key must be non-empty and <= 128 characters")

    existing_batch = HistoricalProjectImportBatch.objects.filter(
        actor=actor, idempotency_key=idempotency_key
    ).first()
    if existing_batch is not None:
        if existing_batch.fingerprint != plan.fingerprint:
            raise ValueError(
                f"Idempotency key {idempotency_key!r} already used with different fingerprint"
            )
        return {
            "replayed": True,
            "batch_id": existing_batch.pk,
            "result": existing_batch.result,
        }

    now = dj_timezone.now()
    batch = HistoricalProjectImportBatch.objects.create(
        actor=actor,
        idempotency_key=idempotency_key,
        fingerprint=plan.fingerprint,
        result={},
    )

    projects_by_id = {
        p.pk: p
        for p in Project.objects.select_for_update(no_key=True)
        .filter(pk__in={f.project_id for f in plan.facts})
        .order_by("pk")
        .only("project_id", "project_code", "project_name", "status")
    }
    # A different import may have committed since preview. Recheck before any project writes.
    _skip_work_type_conflicts(plan)
    facts_by_project: dict[int, list[PlannedFact]] = defaultdict(list)
    for item in plan.facts:
        facts_by_project[item.project_id].append(item)
    project_ids = sorted(facts_by_project)

    # 1. Upsert ProjectOutputConfiguration (kind='FEISHU', validated_at=None -> no scheduled sync).
    existing_configs = {
        cfg.project_id: cfg
        for cfg in ProjectOutputConfiguration.objects.filter(project_id__in=project_ids)
    }
    configs_to_create: list[ProjectOutputConfiguration] = []
    configs_to_update: list[ProjectOutputConfiguration] = []
    configs_by_project: dict[int, ProjectOutputConfiguration] = {}

    for pid in project_ids:
        sources = {f.source_kind for f in facts_by_project[pid]}
        present_cols, missing_cols = _project_columns(sources)
        table_url, locator = _project_locator(plan, sources)
        existing_cfg = existing_configs.get(pid)
        if existing_cfg is None:
            cfg = ProjectOutputConfiguration(
                project_id=pid,
                table_url=table_url,
                version=1,
                quantity_basis="OUTPUT",
                metric_version=1,
                updated_by=actor,
                kind="FEISHU",
                source_status="CONFIGURED",
                logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                locator=locator,
                field_mapping={},
                present_columns=present_cols,
                missing_columns=missing_cols,
                validated_at=None,
            )
            configs_to_create.append(cfg)
            configs_by_project[pid] = cfg
        else:
            # Guard: only update if already our historical config or unconfigured/unvalidated.
            if (
                existing_cfg.source_status == "CONFIGURED"
                and existing_cfg.validated_at is not None
                and existing_cfg.logical_source_id != HISTORICAL_LOGICAL_SOURCE_ID
            ):
                raise ValueError(
                    f"Project {pid} already has a validated live output config; re-plan first."
                )
            existing_cfg.table_url = table_url
            existing_cfg.kind = "FEISHU"
            existing_cfg.source_status = "CONFIGURED"
            existing_cfg.logical_source_id = HISTORICAL_LOGICAL_SOURCE_ID
            existing_cfg.locator = locator
            existing_cfg.present_columns = present_cols
            existing_cfg.missing_columns = missing_cols
            existing_cfg.validated_at = None
            existing_cfg.updated_by = actor
            existing_cfg.updated_at = now
            configs_to_update.append(existing_cfg)
            configs_by_project[pid] = existing_cfg

    if configs_to_create:
        ProjectOutputConfiguration.objects.bulk_create(configs_to_create, batch_size=500)
    if configs_to_update:
        ProjectOutputConfiguration.objects.bulk_update(
            configs_to_update,
            [
                "table_url",
                "kind",
                "source_status",
                "logical_source_id",
                "locator",
                "present_columns",
                "missing_columns",
                "validated_at",
                "updated_by",
                "updated_at",
            ],
            batch_size=500,
        )

    # 2. Bulk-create one succeeded ProjectOutputSyncJob per project.
    jobs_to_create: list[ProjectOutputSyncJob] = []
    for pid in project_ids:
        proj_facts = facts_by_project[pid]
        cfg = configs_by_project[pid]
        d_from = min(f.work_date for f in proj_facts)
        d_to = max(f.work_date for f in proj_facts)
        frozen_source = {
            "version": cfg.version,
            "kind": cfg.kind,
            "status": cfg.source_status,
            "logical_source_id": cfg.logical_source_id,
            "table_url": cfg.table_url,
            "locator": cfg.locator,
            "field_mapping": {},
            "present_columns": cfg.present_columns,
            "missing_columns": cfg.missing_columns,
            "validated_at": None,
        }
        job_key = uuid5(
            NAMESPACE_URL,
            f"mmos:historical-output:{batch.pk}:{pid}:{plan.fingerprint}",
        )
        jobs_to_create.append(
            ProjectOutputSyncJob(
                project_id=pid,
                actor=actor,
                trigger="BACKFILL",
                status="SUCCEEDED",
                date_from=d_from,
                date_to=d_to,
                source_version=cfg.version,
                logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                frozen_source=frozen_source,
                schema_attempts=[
                    {
                        "attempt": 1,
                        "started_at": now.isoformat(),
                        "status": "VALIDATED",
                        "field_mapping": {},
                        "actual_columns": cfg.present_columns,
                        "mapped_columns": cfg.present_columns,
                        "missing_columns": cfg.missing_columns,
                        "error_code": "",
                    }
                ],
                diagnostics={
                    "evidence_status": "CAPTURED",
                    "historical_import_batch_id": batch.pk,
                    "source_row_count": len(proj_facts),
                    "accepted_row_count": len(proj_facts),
                },
                idempotency_key=job_key,
                request_intent={
                    "kind": "historical_feishu_output_import",
                    "batch_id": batch.pk,
                    "idempotency_key": idempotency_key,
                },
                authority_mode="SYSTEM",
                dispatch_attempt=1,
                dispatched_at=now,
                dispatch_status="SENT",
                notification_status="SENT",
                attempt=1,
                version=1,
                processed_count=len(proj_facts),
                error_count=0,
                updated_count=len(proj_facts),
                deleted_count=0,
                error_code="",
                deletion_status="VERIFIED",
                deletion_evidence={"historical_import": True, "batch_id": batch.pk},
                started_at=now,
                finished_at=now,
            )
        )

    ProjectOutputSyncJob.objects.bulk_create(jobs_to_create, batch_size=500)
    jobs_by_project = {job.project_id: job for job in jobs_to_create}

    # 3. Resolve / bulk-create ExternalWorkSubject + ExternalSourceIdentity per project identity.
    external_needed: dict[tuple[int, str], str] = {}
    for item in plan.facts:
        if item.source_kind == "external" and item.external_source_identity_key:
            external_needed.setdefault(
                (item.project_id, item.external_source_identity_key),
                item.person_name,
            )

    existing_ext_identities: dict[tuple[int, str], ExternalSourceIdentity] = {}
    if external_needed:
        for identity in ExternalSourceIdentity.objects.filter(
            project_id__in=project_ids,
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        ).only("id", "project_id", "source_identity_key", "external_subject_id"):
            if identity.source_identity_key:
                existing_ext_identities[(identity.project_id, identity.source_identity_key)] = (
                    identity
                )

    missing_ext_keys = [
        (key, name) for key, name in external_needed.items() if key not in existing_ext_identities
    ]
    created_ext_subjects = 0
    created_ext_identities = 0
    if missing_ext_keys:
        new_subjects = [
            ExternalWorkSubject(
                subject_code=f"EXT-PENDING-{uuid4().hex}",
                subject_type=ExternalWorkSubject.SubjectType.UNKNOWN_EXTERNAL_PERSON,
                display_name=name[:128],
                identity_status=ExternalWorkSubject.IdentityStatus.UNVERIFIED,
                source_system=HISTORICAL_EXTERNAL_SOURCE_SYSTEM,
                is_active=True,
                version=1,
            )
            for _key, name in missing_ext_keys
        ]
        ExternalWorkSubject.objects.bulk_create(new_subjects, batch_size=500)
        for subject in new_subjects:
            subject.subject_code = f"EXT{subject.pk:010d}"
        ExternalWorkSubject.objects.bulk_update(new_subjects, ["subject_code"], batch_size=500)
        created_ext_subjects = len(new_subjects)

        new_identities = [
            ExternalSourceIdentity(
                project_id=pid,
                logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                source_name=name[:128],
                source_identity_key=id_key,
                external_subject=subject,
                version=1,
            )
            for ((pid, id_key), name), subject in zip(missing_ext_keys, new_subjects, strict=True)
        ]
        ExternalSourceIdentity.objects.bulk_create(new_identities, batch_size=500)
        created_ext_identities = len(new_identities)
        for identity in new_identities:
            existing_ext_identities[(identity.project_id, identity.source_identity_key)] = identity

    # 4. Bulk upsert ProjectOutputFact.
    existing_facts: dict[tuple[int, str], ProjectOutputFact] = {
        (f.project_id, f.source_record_key): f
        for f in ProjectOutputFact.objects.filter(
            project_id__in=project_ids,
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        ).only("id", "project_id", "source_record_key")
    }

    facts_to_create: list[ProjectOutputFact] = []
    facts_to_update: list[ProjectOutputFact] = []

    for item in plan.facts:
        cfg = configs_by_project[item.project_id]
        job = jobs_by_project[item.project_id]
        ext_identity = (
            existing_ext_identities.get((item.project_id, item.external_source_identity_key))
            if item.source_kind == "external"
            else None
        )
        ext_identity_id = ext_identity.pk if ext_identity else None
        ext_subject_id = ext_identity.external_subject_id if ext_identity else None

        existing_fact = existing_facts.get((item.project_id, item.source_record_key))
        if existing_fact is None:
            facts_to_create.append(
                ProjectOutputFact(
                    project_id=item.project_id,
                    logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                    source_record_key=item.source_record_key,
                    business_key=item.business_key,
                    source_version=cfg.version,
                    last_job=job,
                    person_id=item.person_id,
                    external_subject_id=ext_subject_id,
                    external_identity_id=ext_identity_id,
                    person_key=item.person_key,
                    employee_no=item.employee_no,
                    person_name=item.person_name,
                    person_type=item.person_type,
                    person_type_snapshot=item.person_type_snapshot,
                    work_date=item.work_date,
                    work_type=item.work_type,
                    subproject_identifier=item.subproject_identifier,
                    parent_record_key="",
                    record_kind="DETAIL",
                    confirmation_status=item.confirmation_status,
                    raw_fields=item.raw_fields,
                    missing_columns=item.missing_columns,
                    normalized_fields=item.normalized_fields,
                    attendance_hours=item.attendance_hours,
                    settlement_hours=item.settlement_hours,
                    target_quantity=item.target_quantity,
                    output_quantity=item.output_quantity,
                    effective_quantity=item.effective_quantity,
                    inspected_quantity=item.inspected_quantity,
                    rework_quantity=item.rework_quantity,
                    accuracy=item.accuracy,
                    trial_cost=item.trial_cost,
                )
            )
        else:
            existing_fact.business_key = item.business_key
            existing_fact.source_version = cfg.version
            existing_fact.last_job = job
            existing_fact.person_id = item.person_id
            existing_fact.external_subject_id = ext_subject_id
            existing_fact.external_identity_id = ext_identity_id
            existing_fact.person_key = item.person_key
            existing_fact.employee_no = item.employee_no
            existing_fact.person_name = item.person_name
            existing_fact.person_type = item.person_type
            existing_fact.person_type_snapshot = item.person_type_snapshot
            existing_fact.work_date = item.work_date
            existing_fact.work_type = item.work_type
            existing_fact.subproject_identifier = item.subproject_identifier
            existing_fact.confirmation_status = item.confirmation_status
            existing_fact.raw_fields = item.raw_fields
            existing_fact.missing_columns = item.missing_columns
            existing_fact.normalized_fields = item.normalized_fields
            existing_fact.attendance_hours = item.attendance_hours
            existing_fact.settlement_hours = item.settlement_hours
            existing_fact.target_quantity = item.target_quantity
            existing_fact.output_quantity = item.output_quantity
            existing_fact.effective_quantity = item.effective_quantity
            existing_fact.inspected_quantity = item.inspected_quantity
            existing_fact.rework_quantity = item.rework_quantity
            existing_fact.accuracy = item.accuracy
            existing_fact.trial_cost = item.trial_cost
            existing_fact.updated_at = now
            facts_to_update.append(existing_fact)

    if facts_to_create:
        ProjectOutputFact.objects.bulk_create(facts_to_create, batch_size=1000)
    if facts_to_update:
        ProjectOutputFact.objects.bulk_update(
            facts_to_update,
            [
                "business_key",
                "source_version",
                "last_job",
                "person_id",
                "external_subject_id",
                "external_identity_id",
                "person_key",
                "employee_no",
                "person_name",
                "person_type",
                "person_type_snapshot",
                "work_date",
                "work_type",
                "subproject_identifier",
                "confirmation_status",
                "raw_fields",
                "missing_columns",
                "normalized_fields",
                "attendance_hours",
                "settlement_hours",
                "target_quantity",
                "output_quantity",
                "effective_quantity",
                "inspected_quantity",
                "rework_quantity",
                "accuracy",
                "trial_cost",
                "updated_at",
            ],
            batch_size=1000,
        )

    # 5. Bulk upsert ProjectOutputParticipation (respecting trial filter; no ProjectMember).
    internal_part: dict[tuple[int, int], dict[str, Any]] = {}
    external_part: dict[tuple[int, int], dict[str, Any]] = {}

    for item in plan.facts:
        project = projects_by_id[item.project_id]
        if is_trial_project(project) and not is_trial_work(item.work_type):
            continue
        job = jobs_by_project[item.project_id]
        if item.source_kind == "internal" and item.person_id is not None:
            key = (item.project_id, item.person_id)
            bucket = internal_part.setdefault(
                key,
                {
                    "first": item.work_date,
                    "last": item.work_date,
                    "types": set(),
                    "job": job,
                },
            )
        elif item.source_kind == "external" and item.external_source_identity_key:
            ext_identity = existing_ext_identities.get(
                (item.project_id, item.external_source_identity_key)
            )
            if ext_identity is None:
                continue
            key = (item.project_id, ext_identity.external_subject_id)
            bucket = external_part.setdefault(
                key,
                {
                    "first": item.work_date,
                    "last": item.work_date,
                    "types": set(),
                    "job": job,
                },
            )
        else:
            continue
        bucket["first"] = min(bucket["first"], item.work_date)
        bucket["last"] = max(bucket["last"], item.work_date)
        if item.work_type:
            bucket["types"].add(item.work_type)

    resignation_dates: dict[int, datetime] = {}
    internal_person_ids = {pid for _, pid in internal_part}
    if internal_person_ids:
        for person_id, effective_at in (
            Resignation.objects.filter(
                person_id__in=internal_person_ids,
                status="APPLIED",
                change__effective_at__isnull=False,
            )
            .order_by("person_id", "-change__effective_at")
            .values_list("person_id", "change__effective_at")
        ):
            resignation_dates.setdefault(person_id, effective_at)

    existing_internal_part = {
        (row.project_id, row.person_id): row
        for row in ProjectOutputParticipation.objects.filter(
            project_id__in=project_ids,
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
            person_id__isnull=False,
        )
    }
    existing_external_part = {
        (row.project_id, row.external_subject_id): row
        for row in ProjectOutputParticipation.objects.filter(
            project_id__in=project_ids,
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
            external_subject_id__isnull=False,
        )
    }

    part_to_create: list[ProjectOutputParticipation] = []
    part_to_update: list[ProjectOutputParticipation] = []

    retained_aliases = retained_work_types(
        ProjectOutputFact.objects.filter(
            project_id__in=project_ids,
            logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
        )
    )

    for (proj_id, person_id), agg in internal_part.items():
        review_state = _relation_review_state(
            effective_at=resignation_dates.get(person_id),
            last_work_date=agg["last"],
        )
        row = existing_internal_part.get((proj_id, person_id))
        if row is None:
            part_to_create.append(
                ProjectOutputParticipation(
                    project_id=proj_id,
                    person_id=person_id,
                    external_subject_id=None,
                    logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                    first_work_date=agg["first"],
                    last_work_date=agg["last"],
                    work_types=sorted(agg["types"]),
                    relation_review_state=review_state,
                    first_job=agg["job"],
                    last_job=agg["job"],
                )
            )
        else:
            row.first_work_date = min(row.first_work_date, agg["first"])
            row.last_work_date = max(row.last_work_date, agg["last"])
            row.work_types = merged_work_types(row, agg["types"], retained_aliases)
            row.relation_review_state = _combine_review_states(
                row.relation_review_state, review_state
            )
            row.last_job = agg["job"]
            row.updated_at = now
            part_to_update.append(row)

    for (proj_id, subject_id), agg in external_part.items():
        row = existing_external_part.get((proj_id, subject_id))
        if row is None:
            part_to_create.append(
                ProjectOutputParticipation(
                    project_id=proj_id,
                    person_id=None,
                    external_subject_id=subject_id,
                    logical_source_id=HISTORICAL_LOGICAL_SOURCE_ID,
                    first_work_date=agg["first"],
                    last_work_date=agg["last"],
                    work_types=sorted(agg["types"]),
                    relation_review_state=ProjectOutputParticipation.RelationReviewState.NORMAL,
                    first_job=agg["job"],
                    last_job=agg["job"],
                )
            )
        else:
            row.first_work_date = min(row.first_work_date, agg["first"])
            row.last_work_date = max(row.last_work_date, agg["last"])
            row.work_types = merged_work_types(row, agg["types"], retained_aliases)
            row.last_job = agg["job"]
            row.updated_at = now
            part_to_update.append(row)

    if part_to_create:
        ProjectOutputParticipation.objects.bulk_create(part_to_create, batch_size=1000)
    if part_to_update:
        ProjectOutputParticipation.objects.bulk_update(
            part_to_update,
            [
                "first_work_date",
                "last_work_date",
                "work_types",
                "relation_review_state",
                "last_job",
                "updated_at",
            ],
            batch_size=1000,
        )

    result_payload = {
        **plan.summary(),
        "batch_id": batch.pk,
        "created_configs": len(configs_to_create),
        "updated_configs": len(configs_to_update),
        "created_jobs": len(jobs_to_create),
        "created_external_subjects": created_ext_subjects,
        "created_external_identities": created_ext_identities,
        "created_facts": len(facts_to_create),
        "updated_facts": len(facts_to_update),
        "created_participations": len(part_to_create),
        "updated_participations": len(part_to_update),
        "created_project_members": 0,
    }
    batch.result = result_payload
    batch.save(update_fields=["result"])

    record_business_operation(
        actor=actor,
        action="historical_output_import.confirmed",
        object_type="historical_output_import_batch",
        object_id=batch.pk,
        before={},
        after={
            "projects": len(project_ids),
            "created_facts": len(facts_to_create),
            "updated_facts": len(facts_to_update),
            "created_external_subjects": created_ext_subjects,
            "created_participations": len(part_to_create),
            "fingerprint": plan.fingerprint,
        },
        reason="从 MMOS v1.0 飞书内外部产出表批量导入历史产出记录",
    )

    return {
        "replayed": False,
        "batch_id": batch.pk,
        "result": result_payload,
    }
