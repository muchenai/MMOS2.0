"""Idempotent, auditable historical customer and project import from Feishu Bitable."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.utils import timezone as dj_timezone

from modules.audit.services import record_business_operation
from modules.hr.models import Person

from ..customer_names import customer_name_key
from ..models import (
    Customer,
    CustomerNumberSequence,
    HistoricalProjectImportBatch,
    Project,
    ProjectOrigin,
    ProjectQuote,
    ProjectQuoteEvent,
    ProjectRoleAssignment,
    ProjectSigning,
    ProjectStatusHistory,
    ProjectType,
)
from ..pricing import PricingMethod
from ..project_names import NAME_WHITESPACE, project_name_key
from ..project_status import ProjectStatus

SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

DEFAULT_APP_TOKEN = "UvQjbxGtSaTvf9sNUppcunlEnyg"
DEFAULT_CUSTOMER_TABLE_ID = "tblH52uhX3DFUXWA"
DEFAULT_PROJECT_TABLE_ID = "tbl4JSVcE1olorFI"
DEFAULT_SOURCE_URL = (
    "https://zx6w57w0j34.feishu.cn/wiki/TypPwbGZYi9veXkd1pBchLl3nCm"
    "?table=tbl4JSVcE1olorFI&view=vewTWcV9DT"
)
DEFAULT_SOURCE_LABEL = "MMOS v1.0 项目主库"

CUSTOMER_NAME_ALIASES: dict[str, str] = {
    "整数智能": "整数",
    "逸目": "上海逸目(项目）",
}

SIGNING_REQUIRED_CUSTOMER_NAMES: frozenset[str] = frozenset({"字节"})

STATUS_MAP: dict[str, str] = {
    "已验收": ProjectStatus.CLOSED,
    "内定标": ProjectStatus.CLOSED,
    "试标结束": ProjectStatus.ENDED,
    "放弃入项": ProjectStatus.CANCELLED,
    "废单": ProjectStatus.VOIDED,
    "已立项": ProjectStatus.OPERATING,
    "阶段验收": ProjectStatus.STAGE_DELIVERED,
    "已暂停": ProjectStatus.PAUSED,
    "试标中": ProjectStatus.TRIAL,
    "已交付": ProjectStatus.FINAL_DELIVERED,
    "报价中": ProjectStatus.QUOTING,
}

STARTED_STATUSES: frozenset[str] = frozenset(
    {
        ProjectStatus.OPERATING,
        ProjectStatus.PAUSED,
        ProjectStatus.STAGE_DELIVERED,
        ProjectStatus.FINAL_DELIVERED,
        ProjectStatus.CLOSED,
    }
)

VALID_PRICING_METHODS: frozenset[str] = frozenset(item.value for item in PricingMethod)
VALID_CONFIDENTIALITY_LEVELS: frozenset[str] = frozenset({"L1", "L2", "L3", "L4"})
URL_VALIDATOR = URLValidator(schemes=["http", "https"])
PRICE_QUANT = Decimal("0.000001")
MAX_PRICE = Decimal("999999999999.999999")


def normalize_key(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE).lower()


def clean_name(value: str | None) -> str:
    return (value or "").strip(NAME_WHITESPACE)


def extract_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, dict):
        if value.get("link"):
            return str(value["link"]).strip()
        if "text" in value and value["text"] is not None:
            return str(value["text"]).strip()
        if "value" in value:
            return extract_text(value["value"])
        if value.get("name"):
            return str(value["name"]).strip()
        return ""
    if isinstance(value, list):
        if not value:
            return ""
        if all(isinstance(item, dict) and item.get("type") == "text" for item in value):
            return "".join(str(item.get("text") or "") for item in value).strip()
        parts = [extract_text(item) for item in value]
        return ", ".join(part for part in parts if part)
    return str(value).strip()


def extract_url(value: Any) -> tuple[str, str]:
    """Return (valid_url, raw_invalid_value)."""
    candidate = ""
    if isinstance(value, dict):
        candidate = str(value.get("link") or value.get("text") or "").strip()
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, dict) and item.get("link"):
                candidate = str(item["link"]).strip()
                break
        if not candidate:
            candidate = extract_text(value)
    else:
        candidate = extract_text(value)
    if not candidate:
        return "", ""
    if len(candidate) > 2000:
        return "", candidate[:200]
    try:
        URL_VALIDATOR(candidate)
    except ValidationError:
        return "", candidate[:200]
    return candidate, ""


def extract_people_tokens(value: Any) -> list[tuple[str | None, str]]:
    if not value:
        return []
    items = value if isinstance(value, list) else [value]
    result: list[tuple[str | None, str]] = []
    for item in items:
        if isinstance(item, dict):
            oid = str(item.get("id") or "").strip() or None
            name = str(item.get("name") or item.get("text") or "").strip()
            if oid or name:
                result.append((oid, name))
        elif isinstance(item, str):
            name = item.strip()
            if name:
                result.append((None, name))
    return result


def parse_date(value: Any) -> date | None:
    if value in (None, "", []):
        return None
    if isinstance(value, list):
        value = value[0] if value else None
        if value in (None, ""):
            return None
    if isinstance(value, dict):
        value = value.get("value") or value.get("text")
        if value in (None, ""):
            return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=SHANGHAI_TZ).date()
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        ts = float(text)
        if ts > 1e11:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=SHANGHAI_TZ).date()
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def parse_nonneg_int(value: Any) -> int | None:
    if value in (None, "", []):
        return None
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("value") or value.get("text")
    if value in (None, ""):
        return None
    try:
        parsed = int(Decimal(str(value).strip()))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed >= 0 else None


def parse_price(value: Any) -> Decimal | None:
    if value in (None, "", []):
        return None
    if isinstance(value, list):
        value = value[0] if value else None
    if isinstance(value, dict):
        value = value.get("value") or value.get("text")
    if value in (None, ""):
        return None
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    dec = dec.quantize(PRICE_QUANT, rounding=ROUND_HALF_UP)
    if dec > MAX_PRICE:
        return None
    return dec


def clean_optional_placeholder(value: str, *, max_length: int) -> str:
    cleaned = value.strip()
    if cleaned in {"/", "-", "—", "无", "暂无"}:
        return ""
    return cleaned[:max_length]


def snapshot_fingerprint(snapshot: dict[str, Any]) -> str:
    canonical = json.dumps(
        {
            "customers": snapshot.get("customers", []),
            "projects": snapshot.get("projects", []),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _feishu_json_request(
    url: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    token: str | None = None,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read().decode("utf-8"))
    if data.get("code", 0) != 0:
        raise RuntimeError(
            f"Feishu API error {data.get('code')}: {data.get('msg') or 'unknown error'}"
        )
    return data


def _fetch_bitable_records(token: str, app_token: str, table_id: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page_token: str | None = None
    while True:
        query = {"page_size": "500"}
        if page_token:
            query["page_token"] = page_token
        url = (
            f"https://open.feishu.cn/open-apis/bitable/v1/apps/{app_token}"
            f"/tables/{table_id}/records?{urllib.parse.urlencode(query)}"
        )
        data = _feishu_json_request(url, token=token).get("data") or {}
        items.extend(data.get("items") or [])
        if not data.get("has_more"):
            break
        page_token = data.get("page_token")
    return items


def fetch_feishu_snapshot(
    *,
    app_token: str = DEFAULT_APP_TOKEN,
    customer_table_id: str = DEFAULT_CUSTOMER_TABLE_ID,
    project_table_id: str = DEFAULT_PROJECT_TABLE_ID,
    source_url: str = DEFAULT_SOURCE_URL,
    source_label: str = DEFAULT_SOURCE_LABEL,
) -> dict[str, Any]:
    app_id = os.environ.get("FEISHU_HR_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_HR_APP_SECRET", "").strip()
    if not app_id or not app_secret:
        raise RuntimeError("Missing FEISHU_HR_APP_ID / FEISHU_HR_APP_SECRET environment variables")
    token_data = _feishu_json_request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        method="POST",
        payload={"app_id": app_id, "app_secret": app_secret},
    )
    tenant_token = token_data["tenant_access_token"]
    customers = _fetch_bitable_records(tenant_token, app_token, customer_table_id)
    projects = _fetch_bitable_records(tenant_token, app_token, project_table_id)
    snapshot = {
        "schema_version": 1,
        "fetched_at": dj_timezone.now().isoformat(),
        "app_token": app_token,
        "customer_table_id": customer_table_id,
        "project_table_id": project_table_id,
        "source_url": source_url,
        "source_label": source_label,
        "customers": customers,
        "projects": projects,
    }
    snapshot["fingerprint"] = snapshot_fingerprint(snapshot)
    return snapshot


class PersonResolver:
    """Resolve Feishu user tokens to hr.Person via HR snapshot open_id first, then unique name."""

    def __init__(self) -> None:
        self.by_open_id: dict[str, Person] = {}
        self.by_name: dict[str, list[Person]] = defaultdict(list)

        people = {person.pk: person for person in Person.objects.all()}
        for person in people.values():
            key = person.name.strip()
            if key:
                self.by_name[key].append(person)

        try:
            snap_model = apps.get_model("integration", "FeishuPersonnelSourceSnapshot")
        except LookupError:
            snap_model = None
        if snap_model is not None:
            for row in snap_model.objects.only("person_id", "snapshot").iterator():
                person = people.get(row.person_id)
                if person is None:
                    continue
                payload = row.snapshot if isinstance(row.snapshot, dict) else {}
                work_field = payload.get("工作号")
                entries = (
                    work_field
                    if isinstance(work_field, list)
                    else [work_field]
                    if isinstance(work_field, dict)
                    else []
                )
                for entry in entries:
                    if isinstance(entry, dict):
                        oid = str(entry.get("id") or "").strip()
                        if oid and oid not in self.by_open_id:
                            self.by_open_id[oid] = person

    def resolve_one(self, value: Any) -> tuple[str, Person | None, str]:
        tokens = extract_people_tokens(value)
        if not tokens:
            return "MISSING", None, ""
        oid, name = tokens[0]
        if oid and oid in self.by_open_id:
            return "OK_OID", self.by_open_id[oid], name
        if name:
            matches = self.by_name.get(name, [])
            if len(matches) == 1:
                return "OK_NAME", matches[0], name
            if len(matches) > 1:
                return "AMBIGUOUS", None, name
        return "UNMATCHED", None, name or (oid or "")

    def resolve_many(self, value: Any) -> tuple[list[Person], list[str]]:
        matched: list[Person] = []
        seen_ids: set[int] = set()
        unmatched: list[str] = []
        for oid, name in extract_people_tokens(value):
            person = self.by_open_id.get(oid) if oid else None
            if person is None and name:
                candidates = self.by_name.get(name, [])
                if len(candidates) == 1:
                    person = candidates[0]
            if person is None:
                unmatched.append(name or (oid or "unknown"))
            elif person.pk not in seen_ids:
                seen_ids.add(person.pk)
                matched.append(person)
        return matched, unmatched


@dataclass
class PlannedCustomer:
    record_id: str
    customer_name: str
    name_key: str
    customer_full_name: str
    project_prefix: str | None
    payment_terms_days: int | None
    requires_quotation_signing: bool
    synthesized_from_projects: bool = False
    existing_customer_id: int | None = None


@dataclass
class PlannedProject:
    record_id: str
    project_code: str
    project_name: str
    name_key: str
    main_project_name: str
    main_key: str
    customer_name: str
    customer_key: str
    status: str
    raw_status: str
    pm: Person
    deputy_pm: Person | None
    mentor_pm: Person | None
    pa_people: list[Person]
    qa_people: list[Person]
    started_on: date | None
    ended_on: date | None
    business_type: str
    confidentiality_level: str
    risk_level: str | None
    project_tag: str
    terminal: str
    customer_manager: str
    key_progress: str
    remarks: str
    management_document_url: str
    aidp_project_id: str
    aidp_subproject_id: str
    pricing_method: str
    unit_price: Decimal | None
    raw_pricing_method: str
    raw_unit_price: str
    project_type: str = ProjectType.ORDINARY
    parent_name_key: str | None = None


@dataclass
class ImportPlan:
    fingerprint: str
    source_url: str
    source_label: str
    total_customer_rows: int
    total_project_rows: int
    customers: list[PlannedCustomer]
    ordinary_projects: list[PlannedProject]
    subprojects: list[PlannedProject]
    exceptions: list[dict[str, Any]]
    rebind_pending: list[dict[str, Any]]
    orphan_main_groups: list[dict[str, Any]]
    incomplete_pricing: list[dict[str, Any]]
    warnings: list[dict[str, Any]]
    notes: dict[str, Any]

    def summary(self) -> dict[str, Any]:
        all_valid = self.ordinary_projects + self.subprojects
        status_counts = Counter(row.status for row in all_valid)
        raw_status_counts = Counter(row.raw_status for row in all_valid)
        exception_reasons = Counter()
        for exc in self.exceptions:
            for reason in exc["reasons"]:
                exception_reasons[reason.split(":", 1)[0]] += 1
        quote_count = sum(1 for row in all_valid if row.pricing_method and row.unit_price)
        aidp_proj_count = sum(1 for row in all_valid if row.aidp_project_id)
        aidp_sub_count = sum(1 for row in all_valid if row.aidp_subproject_id)
        signing_required_count = sum(
            1 for row in all_valid if row.customer_name in SIGNING_REQUIRED_CUSTOMER_NAMES
        )
        return {
            "fingerprint": self.fingerprint,
            "source_url": self.source_url,
            "source_label": self.source_label,
            "customers": {
                "source_rows": self.total_customer_rows,
                "planned_total": len(self.customers),
                "to_create": sum(1 for c in self.customers if c.existing_customer_id is None),
                "existing_reused": sum(
                    1 for c in self.customers if c.existing_customer_id is not None
                ),
                "synthesized_missing": [
                    c.customer_name for c in self.customers if c.synthesized_from_projects
                ],
            },
            "projects": {
                "source_rows": self.total_project_rows,
                "planned_total": len(all_valid),
                "ordinary_total": len(self.ordinary_projects),
                "subproject_total": len(self.subprojects),
                "skipped_exceptions": len(self.exceptions),
                "rebind_pending_count": len(self.rebind_pending),
                "orphan_main_rows": len(self.orphan_main_groups),
                "orphan_main_group_count": len(
                    {item["main_project_name"] for item in self.orphan_main_groups}
                ),
                "status_counts": dict(sorted(status_counts.items())),
                "raw_status_counts": dict(sorted(raw_status_counts.items())),
                "exception_reason_counts": dict(sorted(exception_reasons.items())),
            },
            "signing": {
                "total": len(all_valid),
                "historical_required": signing_required_count,
                "not_required": len(all_valid) - signing_required_count,
                "aidp_project_id_filled": aidp_proj_count,
                "aidp_subproject_id_filled": aidp_sub_count,
                "pmo_todos_created": 0,
            },
            "quotes": {
                "planned_succeeded": quote_count,
                "incomplete_skipped": len(self.incomplete_pricing),
                "without_pricing": len(all_valid) - quote_count - len(self.incomplete_pricing),
            },
            "warnings_count": len(self.warnings),
            "notes": self.notes,
        }


def _canonical_customer_name(raw: str) -> str:
    cleaned = clean_name(raw)
    if not cleaned:
        return ""
    return CUSTOMER_NAME_ALIASES.get(cleaned, cleaned)


def build_import_plan(snapshot: dict[str, Any]) -> ImportPlan:
    raw_customers: list[dict[str, Any]] = list(snapshot.get("customers") or [])
    raw_projects: list[dict[str, Any]] = list(snapshot.get("projects") or [])
    fingerprint = snapshot_fingerprint(snapshot)
    source_url = str(snapshot.get("source_url") or DEFAULT_SOURCE_URL)
    source_label = str(snapshot.get("source_label") or DEFAULT_SOURCE_LABEL)

    resolver = PersonResolver()
    warnings: list[dict[str, Any]] = []

    existing_customers_by_key = {
        row["name_key"]: row["customer_id"]
        for row in Customer.objects.annotate(name_key=customer_name_key("customer_name")).values(
            "customer_id", "name_key"
        )
    }
    existing_customer_prefixes = {
        prefix.upper()
        for prefix in Customer.objects.exclude(project_prefix__isnull=True)
        .exclude(project_prefix="")
        .values_list("project_prefix", flat=True)
    }
    existing_project_codes = set(Project.objects.values_list("project_code", flat=True))
    existing_project_name_keys = set(
        Project.objects.annotate(name_key=project_name_key("project_name")).values_list(
            "name_key", flat=True
        )
    )

    # First pass over raw projects: collect duplicates and validate every row.
    pre_rows: list[dict[str, Any]] = []
    for record in raw_projects:
        fields = record.get("fields") or {}
        rid = str(record.get("record_id") or "").strip()
        code = extract_text(fields.get("项目编号"))
        name = clean_name(extract_text(fields.get("项目名称")))
        main_name = clean_name(extract_text(fields.get("主项目名称")))
        raw_cust = extract_text(fields.get("客户"))
        cust_name = _canonical_customer_name(raw_cust)
        raw_status = extract_text(fields.get("项目状态"))
        pm_state, pm_person, pm_raw = resolver.resolve_one(fields.get("PM"))
        pre_rows.append(
            {
                "record_id": rid,
                "fields": fields,
                "code": code,
                "name": name,
                "name_key": normalize_key(name),
                "main_name": main_name,
                "main_key": normalize_key(main_name),
                "raw_customer": raw_cust,
                "customer_name": cust_name,
                "customer_key": normalize_key(cust_name),
                "raw_status": raw_status,
                "pm_state": pm_state,
                "pm": pm_person,
                "pm_raw": pm_raw,
            }
        )

    code_counts = Counter(row["code"] for row in pre_rows if row["code"])
    name_counts = Counter(row["name_key"] for row in pre_rows if row["name_key"])

    all_by_name_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in pre_rows:
        if row["name_key"]:
            all_by_name_key[row["name_key"]].append(row)

    exceptions: list[dict[str, Any]] = []
    exception_by_rid: dict[str, list[str]] = {}
    valid_planned: list[PlannedProject] = []
    incomplete_pricing: list[dict[str, Any]] = []

    for row in pre_rows:
        reasons: list[str] = []
        if not row["customer_name"]:
            reasons.append("missing_customer")
        if not row["code"]:
            reasons.append("missing_code")
        elif len(row["code"]) > 64:
            reasons.append(f"code_too_long:{len(row['code'])}")
        if not row["name_key"]:
            reasons.append("missing_name")
        elif len(row["name"]) > 200:
            reasons.append(f"name_too_long:{len(row['name'])}")
        if not row["raw_status"]:
            reasons.append("missing_status")
        elif row["raw_status"] not in STATUS_MAP:
            reasons.append(f"unknown_status:{row['raw_status']}")
        if row["pm_state"] == "MISSING":
            reasons.append("missing_pm")
        elif row["pm_state"] in {"UNMATCHED", "AMBIGUOUS"}:
            reasons.append(f"unmatched_pm:{row['pm_raw']}")
        if row["code"] and code_counts[row["code"]] > 1:
            reasons.append(f"dup_code:{row['code']}")
        if row["code"] and row["code"] in existing_project_codes:
            reasons.append(f"existing_code:{row['code']}")
        if row["name_key"] and name_counts[row["name_key"]] > 1:
            reasons.append(f"dup_name:{row['name']}")
        if row["name_key"] and row["name_key"] in existing_project_name_keys:
            reasons.append(f"existing_name:{row['name']}")

        if reasons:
            exception_by_rid[row["record_id"]] = reasons
            exceptions.append(
                {
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "project_name": row["name"],
                    "main_project_name": row["main_name"],
                    "customer": row["raw_customer"],
                    "raw_status": row["raw_status"],
                    "pm": row["pm_raw"],
                    "reasons": reasons,
                }
            )
            continue

        fields = row["fields"]
        deputy_state, deputy_pm, deputy_raw = resolver.resolve_one(fields.get("代理PM"))
        if deputy_state in {"UNMATCHED", "AMBIGUOUS"}:
            warnings.append(
                {
                    "kind": "unmatched_deputy_pm",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": deputy_raw,
                }
            )
        mentor_state, mentor_pm, mentor_raw = resolver.resolve_one(fields.get("带教PM"))
        if mentor_state in {"UNMATCHED", "AMBIGUOUS"}:
            warnings.append(
                {
                    "kind": "unmatched_mentor_pm",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": mentor_raw,
                }
            )
        pa_people, pa_unmatched = resolver.resolve_many(fields.get("PA"))
        for missing_name in pa_unmatched:
            warnings.append(
                {
                    "kind": "unmatched_pa",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": missing_name,
                }
            )
        qa_people, qa_unmatched = resolver.resolve_many(fields.get("QA负责人"))
        for missing_name in qa_unmatched:
            warnings.append(
                {
                    "kind": "unmatched_qa",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": missing_name,
                }
            )

        started_on = parse_date(fields.get("起始日期"))
        ended_on = parse_date(fields.get("结束日期"))
        if started_on and ended_on and ended_on < started_on:
            warnings.append(
                {
                    "kind": "ended_before_started",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": f"{started_on.isoformat()} > {ended_on.isoformat()}",
                }
            )
            ended_on = None

        doc_url, bad_url = extract_url(fields.get("管理文档"))
        if bad_url:
            warnings.append(
                {
                    "kind": "invalid_management_document_url",
                    "record_id": row["record_id"],
                    "project_code": row["code"],
                    "value": bad_url,
                }
            )

        raw_conf = extract_text(fields.get("密级")).upper()
        if raw_conf in VALID_CONFIDENTIALITY_LEVELS:
            confidentiality_level = raw_conf
        else:
            confidentiality_level = ""
            if raw_conf:
                warnings.append(
                    {
                        "kind": "invalid_confidentiality_level",
                        "record_id": row["record_id"],
                        "project_code": row["code"],
                        "value": raw_conf,
                    }
                )

        raw_risk = clean_optional_placeholder(extract_text(fields.get("风险等级")), max_length=100)
        risk_level = raw_risk or None

        raw_pricing_method = extract_text(fields.get("计价方式"))
        raw_unit_price_text = extract_text(fields.get("单价"))
        parsed_price = parse_price(fields.get("单价"))
        has_valid_method = raw_pricing_method in VALID_PRICING_METHODS
        has_pos_price = parsed_price is not None and parsed_price > 0

        if has_valid_method and has_pos_price:
            pricing_method = raw_pricing_method
            unit_price = parsed_price
        else:
            pricing_method = ""
            unit_price = None
            if raw_pricing_method or raw_unit_price_text:
                incomplete_pricing.append(
                    {
                        "record_id": row["record_id"],
                        "project_code": row["code"],
                        "project_name": row["name"],
                        "customer": row["customer_name"],
                        "raw_status": row["raw_status"],
                        "raw_pricing_method": raw_pricing_method,
                        "raw_unit_price": raw_unit_price_text,
                        "reason": (
                            "missing_pricing_method"
                            if has_pos_price and not has_valid_method
                            else "missing_or_nonpositive_unit_price"
                            if has_valid_method
                            else "invalid_pricing_method_and_price"
                        ),
                    }
                )

        valid_planned.append(
            PlannedProject(
                record_id=row["record_id"],
                project_code=row["code"],
                project_name=row["name"],
                name_key=row["name_key"],
                main_project_name=row["main_name"],
                main_key=row["main_key"],
                customer_name=row["customer_name"],
                customer_key=row["customer_key"],
                status=STATUS_MAP[row["raw_status"]],
                raw_status=row["raw_status"],
                pm=row["pm"],
                deputy_pm=deputy_pm,
                mentor_pm=mentor_pm,
                pa_people=pa_people,
                qa_people=qa_people,
                started_on=started_on,
                ended_on=ended_on,
                business_type=extract_text(fields.get("任务类型"))[:100],
                confidentiality_level=confidentiality_level,
                risk_level=risk_level,
                project_tag=extract_text(fields.get("项目标记"))[:1000],
                terminal=clean_optional_placeholder(
                    extract_text(fields.get("终端")), max_length=200
                ),
                customer_manager=clean_optional_placeholder(
                    extract_text(fields.get("客户经理")), max_length=200
                ),
                key_progress=extract_text(fields.get("关键进展"))[:4000],
                remarks=extract_text(fields.get("备注"))[:4000],
                management_document_url=doc_url,
                aidp_project_id=clean_optional_placeholder(
                    extract_text(fields.get("项目ID")), max_length=200
                ),
                aidp_subproject_id=clean_optional_placeholder(
                    extract_text(fields.get("子项目ID")), max_length=200
                ),
                pricing_method=pricing_method,
                unit_price=unit_price,
                raw_pricing_method=raw_pricing_method,
                raw_unit_price=raw_unit_price_text,
            )
        )

    # Resolve hierarchy on valid projects.
    valid_by_name_key = {row.name_key: row for row in valid_planned}
    ordinary_projects: list[PlannedProject] = []
    subprojects: list[PlannedProject] = []
    rebind_pending: list[dict[str, Any]] = []
    orphan_main_groups: list[dict[str, Any]] = []
    flattened_nested: list[dict[str, str]] = []
    cross_customer_subs: list[dict[str, str]] = []

    for row in valid_planned:
        if not row.main_key or row.main_key == row.name_key:
            row.project_type = ProjectType.ORDINARY
            row.parent_name_key = None
            ordinary_projects.append(row)
            continue

        if row.main_key in valid_by_name_key:
            # Flatten multi-level chains to the root ORDINARY parent (1-level invariant).
            curr = valid_by_name_key[row.main_key]
            seen = {row.name_key}
            hops = 0
            while (
                curr.main_key
                and curr.main_key != curr.name_key
                and curr.main_key in valid_by_name_key
                and curr.main_key not in seen
            ):
                seen.add(curr.name_key)
                curr = valid_by_name_key[curr.main_key]
                hops += 1

            if curr.name_key == row.name_key:
                row.project_type = ProjectType.ORDINARY
                row.parent_name_key = None
                ordinary_projects.append(row)
            else:
                row.project_type = ProjectType.SUBPROJECT
                row.parent_name_key = curr.name_key
                subprojects.append(row)
                if hops > 0:
                    flattened_nested.append(
                        {
                            "project_code": row.project_code,
                            "project_name": row.project_name,
                            "declared_main": row.main_project_name,
                            "bound_root_code": curr.project_code,
                            "bound_root_name": curr.project_name,
                        }
                    )
                if curr.customer_key != row.customer_key:
                    cross_customer_subs.append(
                        {
                            "project_code": row.project_code,
                            "project_name": row.project_name,
                            "child_customer": row.customer_name,
                            "parent_code": curr.project_code,
                            "parent_name": curr.project_name,
                            "parent_customer": curr.customer_name,
                        }
                    )
        elif row.main_key in all_by_name_key:
            skipped_parents = all_by_name_key[row.main_key]
            row.project_type = ProjectType.ORDINARY
            row.parent_name_key = None
            ordinary_projects.append(row)
            rebind_pending.append(
                {
                    "record_id": row.record_id,
                    "project_code": row.project_code,
                    "project_name": row.project_name,
                    "customer": row.customer_name,
                    "target_main_project_name": row.main_project_name,
                    "skipped_parent_records": "; ".join(
                        f"{parent['record_id']}({parent['code']}:"
                        f"{','.join(exception_by_rid.get(parent['record_id'], []))})"
                        for parent in skipped_parents
                    ),
                }
            )
        else:
            row.project_type = ProjectType.ORDINARY
            row.parent_name_key = None
            ordinary_projects.append(row)
            orphan_main_groups.append(
                {
                    "record_id": row.record_id,
                    "project_code": row.project_code,
                    "project_name": row.project_name,
                    "customer": row.customer_name,
                    "raw_status": row.raw_status,
                    "main_project_name": row.main_project_name,
                }
            )

    # Plan customers (master table + missing referenced customers + prefix conflict resolution).
    customer_usage = Counter(row.customer_key for row in valid_planned)
    customers_by_key: dict[str, PlannedCustomer] = {}
    prefix_candidates: dict[str, list[PlannedCustomer]] = defaultdict(list)

    for record in raw_customers:
        fields = record.get("fields") or {}
        rid = str(record.get("record_id") or "").strip()
        cname = clean_name(extract_text(fields.get("客户名称")))
        if not cname:
            continue
        ckey = normalize_key(cname)
        if ckey in customers_by_key:
            warnings.append(
                {
                    "kind": "duplicate_customer_master_row",
                    "record_id": rid,
                    "project_code": "",
                    "value": cname,
                }
            )
            continue
        full_name = clean_name(extract_text(fields.get("全称")))[:200]
        raw_prefix = extract_text(fields.get("缩写")).upper()[:16]
        prefix = raw_prefix or None
        terms = parse_nonneg_int(fields.get("账期"))
        planned_cust = PlannedCustomer(
            record_id=rid,
            customer_name=cname[:200],
            name_key=ckey,
            customer_full_name=full_name,
            project_prefix=prefix,
            payment_terms_days=terms,
            requires_quotation_signing=cname in SIGNING_REQUIRED_CUSTOMER_NAMES,
            existing_customer_id=existing_customers_by_key.get(ckey),
        )
        customers_by_key[ckey] = planned_cust
        if prefix and planned_cust.existing_customer_id is None:
            prefix_candidates[prefix].append(planned_cust)

    # Synthesize any referenced customers missing from the customer master table.
    referenced_names: dict[str, str] = {}
    for row in valid_planned:
        if row.customer_key not in customers_by_key and row.customer_key not in referenced_names:
            referenced_names[row.customer_key] = row.customer_name
    for ckey, cname in sorted(referenced_names.items()):
        customers_by_key[ckey] = PlannedCustomer(
            record_id="",
            customer_name=cname[:200],
            name_key=ckey,
            customer_full_name="",
            project_prefix=None,
            payment_terms_days=None,
            requires_quotation_signing=cname in SIGNING_REQUIRED_CUSTOMER_NAMES,
            synthesized_from_projects=True,
            existing_customer_id=existing_customers_by_key.get(ckey),
        )

    # Resolve project_prefix collisions deterministically by project usage count.
    prefix_resolutions: list[dict[str, Any]] = []
    for prefix, candidates in sorted(prefix_candidates.items()):
        if prefix in existing_customer_prefixes:
            for cust in candidates:
                cust.project_prefix = None
                prefix_resolutions.append(
                    {
                        "prefix": prefix,
                        "cleared_customer": cust.customer_name,
                        "reason": "already_exists_in_db",
                    }
                )
            continue
        if len(candidates) <= 1:
            continue
        candidates.sort(
            key=lambda c: (-customer_usage.get(c.name_key, 0), c.record_id, c.customer_name)
        )
        winner = candidates[0]
        for loser in candidates[1:]:
            loser.project_prefix = None
            prefix_resolutions.append(
                {
                    "prefix": prefix,
                    "kept_customer": winner.customer_name,
                    "kept_projects": customer_usage.get(winner.name_key, 0),
                    "cleared_customer": loser.customer_name,
                    "cleared_projects": customer_usage.get(loser.name_key, 0),
                }
            )

    notes = {
        "flattened_nested_subprojects": flattened_nested,
        "cross_customer_subprojects": cross_customer_subs,
        "prefix_conflict_resolutions": prefix_resolutions,
    }

    return ImportPlan(
        fingerprint=fingerprint,
        source_url=source_url,
        source_label=source_label,
        total_customer_rows=len(raw_customers),
        total_project_rows=len(raw_projects),
        customers=list(customers_by_key.values()),
        ordinary_projects=ordinary_projects,
        subprojects=subprojects,
        exceptions=exceptions,
        rebind_pending=rebind_pending,
        orphan_main_groups=orphan_main_groups,
        incomplete_pricing=incomplete_pricing,
        warnings=warnings,
        notes=notes,
    )


def write_plan_reports(plan: ImportPlan, report_dir: Path) -> dict[str, str]:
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
                formatted = {
                    k: "; ".join(v) if isinstance(v, list) else v
                    for k, v in item.items()
                    if k in fieldnames
                }
                writer.writerow(formatted)
        written[name.removesuffix(".csv")] = str(path)

    _write_csv(
        "exceptions.csv",
        [
            "record_id",
            "project_code",
            "project_name",
            "main_project_name",
            "customer",
            "raw_status",
            "pm",
            "reasons",
        ],
        plan.exceptions,
    )
    _write_csv(
        "rebind_pending.csv",
        [
            "record_id",
            "project_code",
            "project_name",
            "customer",
            "target_main_project_name",
            "skipped_parent_records",
        ],
        plan.rebind_pending,
    )
    _write_csv(
        "orphan_main_groups.csv",
        [
            "record_id",
            "project_code",
            "project_name",
            "customer",
            "raw_status",
            "main_project_name",
        ],
        plan.orphan_main_groups,
    )
    _write_csv(
        "incomplete_pricing.csv",
        [
            "record_id",
            "project_code",
            "project_name",
            "customer",
            "raw_status",
            "raw_pricing_method",
            "raw_unit_price",
            "reason",
        ],
        plan.incomplete_pricing,
    )
    _write_csv(
        "warnings.csv",
        ["kind", "record_id", "project_code", "value"],
        plan.warnings,
    )
    return written


def _project_first_started_at(row: PlannedProject) -> datetime | None:
    if row.started_on is None or row.status not in STARTED_STATUSES:
        return None
    return datetime.combine(row.started_on, time.min, tzinfo=SHANGHAI_TZ).astimezone(UTC)


def _quote_submitted_at(row: PlannedProject, fallback_now: datetime) -> datetime:
    if row.started_on is not None:
        return datetime.combine(row.started_on, time.min, tzinfo=SHANGHAI_TZ).astimezone(UTC)
    return fallback_now


def _build_quote_source(project: Project, customer: Customer, pm: Person) -> dict[str, Any]:
    return {
        "project_type": project.project_type,
        "project_id": project.pk,
        "project_code": project.project_code,
        "project_name": project.project_name,
        "customer_id": customer.pk,
        "customer_name": customer.customer_name,
        "requirement_id": None,
        "requirement_name": "",
        "requirement_code": None,
        "requirement_pricing_method": "",
        "initiation_id": None,
        "initiation_status": None,
        "pm_id": pm.pk,
        "pm_name": pm.name,
        "trial_id": None,
        "trial_result": "",
        "trial_status": "",
        "trial_result_revision_id": None,
        "trial_result_revision": None,
    }


@transaction.atomic
def apply_import_plan(
    plan: ImportPlan,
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

    # 1. Create / resolve Customers and advance CustomerNumberSequence.
    sequence, _ = CustomerNumberSequence.objects.get_or_create(key="customer")
    sequence = CustomerNumberSequence.objects.select_for_update().get(pk=sequence.pk)

    customers_by_key: dict[str, Customer] = {}
    existing_ids = [c.existing_customer_id for c in plan.customers if c.existing_customer_id]
    existing_map = {cust.pk: cust for cust in Customer.objects.filter(pk__in=existing_ids)}
    created_customers = 0

    for planned in plan.customers:
        if planned.existing_customer_id is not None:
            customers_by_key[planned.name_key] = existing_map[planned.existing_customer_id]
            continue
        while True:
            sequence.customer_code_value += 1
            code = f"KH{sequence.customer_code_value:06d}"
            if not Customer.objects.filter(customer_code=code).exists():
                break
        customer = Customer.objects.create(
            customer_code=code,
            customer_name=planned.customer_name,
            customer_full_name=planned.customer_full_name,
            payment_terms_days=planned.payment_terms_days,
            requires_quotation_signing=planned.requires_quotation_signing,
            project_prefix=planned.project_prefix,
            status="ACTIVE",
            version=1,
        )
        customers_by_key[planned.name_key] = customer
        created_customers += 1
        record_business_operation(
            actor=actor,
            action="customer.created",
            object_type="customer",
            object_id=customer.pk,
            before={},
            after={
                "customer_code": customer.customer_code,
                "customer_name": customer.customer_name,
                "project_prefix": customer.project_prefix,
                "requires_quotation_signing": customer.requires_quotation_signing,
                "status": customer.status,
            },
            reason="从 MMOS v1.0 飞书客户主库批量导入",
        )
    sequence.save(update_fields=["customer_code_value"])

    # 2. Create HistoricalProjectImportBatch first to get batch.pk for metadata.
    batch = HistoricalProjectImportBatch.objects.create(
        actor=actor,
        idempotency_key=idempotency_key,
        fingerprint=plan.fingerprint,
        result={},
    )

    def _make_project_model(row: PlannedProject, *, parent: Project | None) -> Project:
        return Project(
            project_code=row.project_code,
            project_name=row.project_name,
            project_origin=ProjectOrigin.HISTORICAL_IMPORT,
            historical_import_metadata={
                "batch_id": batch.pk,
                "row_key": row.record_id,
                "source_url": plan.source_url,
                "source_label": plan.source_label,
                "original_project_code": row.project_code,
            },
            project_type=row.project_type,
            customer=customers_by_key[row.customer_key],
            status=row.status,
            started_on=row.started_on,
            ended_on=row.ended_on,
            pm=row.pm,
            parent=parent,
            remarks=row.remarks,
            management_document_url=row.management_document_url,
            key_progress=row.key_progress,
            business_type=row.business_type,
            confidentiality_level=row.confidentiality_level,
            risk_level=row.risk_level,
            version=1,
            is_legacy=False,
            commercial_workflow_version=2,
            flow_revision=7,
            first_started_at=_project_first_started_at(row),
            terminal=row.terminal,
            customer_manager=row.customer_manager,
            project_tag=row.project_tag,
            deputy_pm=row.deputy_pm,
            mentor_pm=row.mentor_pm,
        )

    # 3. Bulk-create ORDINARY projects first, then SUBPROJECTs pointing to their parents.
    ordinary_models = [_make_project_model(row, parent=None) for row in plan.ordinary_projects]
    Project.objects.bulk_create(ordinary_models, batch_size=500)
    project_by_name_key: dict[str, Project] = {
        row.name_key: model
        for row, model in zip(plan.ordinary_projects, ordinary_models, strict=True)
    }

    sub_models: list[Project] = []
    for row in plan.subprojects:
        assert row.parent_name_key is not None
        parent_model = project_by_name_key[row.parent_name_key]
        sub_models.append(_make_project_model(row, parent=parent_model))
    Project.objects.bulk_create(sub_models, batch_size=500)
    for row, model in zip(plan.subprojects, sub_models, strict=True):
        project_by_name_key[row.name_key] = model

    all_pairs = list(zip(plan.ordinary_projects, ordinary_models, strict=True)) + list(
        zip(plan.subprojects, sub_models, strict=True)
    )

    # 4. Bulk-create ProjectSigning (no _sync_work call -> zero PMO signing todos).
    signing_models: list[ProjectSigning] = []
    role_models: list[ProjectRoleAssignment] = []
    history_models: list[ProjectStatusHistory] = []
    quote_pairs: list[tuple[PlannedProject, Project, ProjectQuote]] = []

    for row, project in all_pairs:
        customer = customers_by_key[row.customer_key]
        required = customer.requires_quotation_signing
        signing_models.append(
            ProjectSigning(
                project=project,
                required=required,
                state="HISTORICAL" if required else "NOT_REQUIRED",
                version=1,
                aidp_project_id=row.aidp_project_id,
                aidp_subproject_id=row.aidp_subproject_id,
                updated_by=actor,
            )
        )
        for pa in row.pa_people:
            role_models.append(
                ProjectRoleAssignment(project=project, person=pa, role="PA", created_by=actor)
            )
        for qa in row.qa_people:
            role_models.append(
                ProjectRoleAssignment(project=project, person=qa, role="QA", created_by=actor)
            )
        history_models.append(
            ProjectStatusHistory(
                project=project,
                from_status="",
                to_status=project.status,
                changed_by_id=actor.pk,
                reason="从 MMOS v1.0 飞书项目主库批量导入",
            )
        )
        if row.pricing_method and row.unit_price is not None and row.unit_price > 0:
            submitted_at = _quote_submitted_at(row, now)
            quote = ProjectQuote(
                project=project,
                source="HISTORICAL_IMPORT",
                source_application=None,
                trial_result_revision=None,
                round=1,
                status="SUCCEEDED",
                pricing_method=row.pricing_method,
                unit_price=row.unit_price,
                currency="CNY",
                aidp_project_id=row.aidp_project_id,
                aidp_subproject_id=row.aidp_subproject_id,
                version=1,
                submitted_at=submitted_at,
                submitted_by=actor,
                created_by=actor,
                updated_by=actor,
                idempotency_key=f"hist:{batch.pk}:{row.record_id}"[:128],
                submit_idempotency_key=f"hist-sub:{batch.pk}:{row.record_id}"[:128],
                is_legacy=False,
                details={"source": _build_quote_source(project, customer, row.pm)},
            )
            quote_pairs.append((row, project, quote))

    ProjectSigning.objects.bulk_create(signing_models, batch_size=500)
    ProjectRoleAssignment.objects.bulk_create(role_models, batch_size=500)
    ProjectStatusHistory.objects.bulk_create(history_models, batch_size=500)
    ProjectQuote.objects.bulk_create([q for _, _, q in quote_pairs], batch_size=500)

    # 5. Create immutable ProjectQuoteEvents and BusinessOperation audit records.
    # Ensure modules.annotation.services initializes before quotations to avoid circular import.
    from .. import services as _annotation_services  # noqa: F401
    from .access import project_snapshot
    from .quotations import quote_snapshot

    for _, _, quote in quote_pairs:
        ProjectQuoteEvent.objects.create(
            quote=quote,
            action="APPROVE",
            actor=actor,
            before={},
            after=quote_snapshot(quote),
            reason="从 MMOS v1.0 飞书项目主库导入历史报价",
        )

    for row, project in all_pairs:
        project._prefetched_objects_cache = {
            "role_assignments": [
                ProjectRoleAssignment(project=project, person=pa, role="PA") for pa in row.pa_people
            ]
            + [ProjectRoleAssignment(project=project, person=qa, role="QA") for qa in row.qa_people]
        }
        snapshot_after = project_snapshot(project)
        snapshot_after["project_origin"] = project.project_origin
        snapshot_after["historical_import_metadata"] = project.historical_import_metadata
        record_business_operation(
            actor=actor,
            action="project.historical_imported",
            object_type="project",
            object_id=project.pk,
            before={},
            after=snapshot_after,
            reason=f"历史项目批量导入批次 #{batch.pk}",
        )

    result_payload = {
        **plan.summary(),
        "batch_id": batch.pk,
        "created_customers": created_customers,
        "created_projects": len(all_pairs),
        "created_ordinary_projects": len(ordinary_models),
        "created_subprojects": len(sub_models),
        "created_signings": len(signing_models),
        "created_quotes": len(quote_pairs),
        "created_role_assignments": len(role_models),
    }
    batch.result = result_payload
    batch.save(update_fields=["result"])

    record_business_operation(
        actor=actor,
        action="historical_project_import.confirmed",
        object_type="historical_project_import_batch",
        object_id=batch.pk,
        before={},
        after={
            "created_count": len(all_pairs),
            "fingerprint": plan.fingerprint,
        },
        reason="从 MMOS v1.0 飞书项目主库批量导入完成",
    )

    return {
        "replayed": False,
        "batch_id": batch.pk,
        "result": result_payload,
    }
