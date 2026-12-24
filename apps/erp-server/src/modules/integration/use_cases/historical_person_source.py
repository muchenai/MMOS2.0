"""Trusted Feishu read-only verification for pre-launch historical person backfill."""

import logging
import re
from contextlib import suppress
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.conf import settings

from ..feishu.apps import business_app, login_app
from ..feishu.contact_client import FeishuContactClient
from ..feishu.oauth_client import FeishuError
from ..models import FeishuPersonMapping, FeishuSyncConfig
from .person_mapping_store import PersonMappingConflict, upsert_person_mapping
from .personnel_source_preflight import _source, read_personnel_record

logger = logging.getLogger(__name__)
BEIJING = ZoneInfo("Asia/Shanghai")
SOURCE_PREFIX = "feishu-personnel:"
ACCOUNT_PREFIX = "feishu-contact:"
_DATE_RE = re.compile(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})")
_INACTIVE_MARKERS = ("离职", "已离职", "淘汰", "放弃", "停用")
_EMPLOYMENT_TYPE_MAP = (
    ("返聘", "REEMPLOYED"),
    ("退休", "REEMPLOYED"),
    ("兼职", "PART_TIME"),
    ("全职", "FULL_TIME"),
    ("实习", "INTERN"),
    ("正式", "FULL_TIME"),
    ("试用", "FULL_TIME"),
    ("劳动合同", "FULL_TIME"),
)


def historical_person_source_configured() -> bool:
    """Return True only when the Feishu personnel master and HR app credentials are configured."""
    config = getattr(settings, "FEISHU_PERSONNEL_SOURCE", None)
    if not config:
        return False
    try:
        source = _source(config)
        if not getattr(source, "fields", None):
            return False
        business_app("hr").require_credentials()
    except (ValueError, FeishuError):
        return False
    return True


def _extract_text(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, dict):
        for key in ("text", "name", "value"):
            extracted = _extract_text(value.get(key))
            if extracted:
                return extracted
        return None
    if isinstance(value, list):
        parts = [part for item in value if (part := _extract_text(item))]
        return "、".join(parts) if parts else None
    return None


def _extract_date(value) -> date | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.astimezone(BEIJING).date() if value.tzinfo else value.date()
    if isinstance(value, (int, float)):
        seconds = value / 1000.0 if abs(value) > 100_000_000_000 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=BEIJING).date()
        except (OverflowError, OSError, ValueError):
            return None
    text = _extract_text(value)
    if not text:
        return None
    if text.isdigit() and len(text) in (10, 13):
        return _extract_date(int(text))
    match = _DATE_RE.search(text)
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _extract_employment_type(fields: dict) -> str | None:
    for key in ("用工类型", "员工类型", "人员类型", "聘用类型"):
        raw = _extract_text(fields.get(key))
        if not raw:
            continue
        upper = raw.upper()
        if upper in {"FULL_TIME", "PART_TIME", "INTERN", "REEMPLOYED"}:
            return upper
        for marker, code in _EMPLOYMENT_TYPE_MAP:
            if marker in raw:
                return code
    return None


def _anchor_field_name(config: dict, anchor_key: str) -> str | None:
    anchor_fields = config.get("anchor_fields") if isinstance(config, dict) else None
    fields = config.get("fields") if isinstance(config, dict) else None
    if not isinstance(anchor_fields, dict) or not isinstance(fields, dict):
        return None
    target_id = anchor_fields.get(anchor_key)
    if not target_id:
        return None
    for name, field_id in fields.items():
        if field_id == target_id:
            return name
    return None


def _extract_feishu_user_candidates(fields: dict, config: dict) -> list[tuple[str, str | None]]:
    """Extract (identifier, display_name) pairs from the configured Feishu user anchor field."""
    field_names = []
    anchor_name = _anchor_field_name(config, "feishu_user")
    if anchor_name:
        field_names.append(anchor_name)
    for fallback in ("飞书账号", "工作号"):
        if fallback not in field_names:
            field_names.append(fallback)

    candidates: list[tuple[str, str | None]] = []
    seen = set()
    for field_name in field_names:
        raw = fields.get(field_name)
        items = raw if isinstance(raw, list) else [raw] if isinstance(raw, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            for key in ("open_id", "id", "user_id"):
                identifier = item.get(key)
                cleaned = identifier.strip() if isinstance(identifier, str) else ""
                if cleaned and cleaned not in seen:
                    seen.add(cleaned)
                    name = _extract_text(item.get("name"))
                    candidates.append((cleaned, name))
                    break
    return candidates


def _verify_contact(user_id: str, *, transport=None) -> tuple[dict, str]:
    apps = []
    with suppress(FeishuError):
        apps.append(business_app("hr").require_credentials())
    with suppress(FeishuError):
        primary = login_app().require_credentials()
        if all(existing.app_id != primary.app_id for existing in apps):
            apps.append(primary)
    if not apps:
        raise FeishuError("feishu_unavailable")
    last_error = None
    for app in apps:
        try:
            contact = FeishuContactClient(transport=transport, app=app).fetch_contact(user_id)
            return contact, app.app_id
        except FeishuError as exc:
            last_error = exc
    raise last_error or FeishuError("feishu_unavailable")


def _first_text(fields: dict, keys: tuple[str, ...]) -> str | None:
    for key in keys:
        text = _extract_text(fields.get(key))
        if text:
            return text
    return None


def lookup_historical_person_source(employee_no: str, *, transport=None) -> dict:
    """Verify a missing historical employee against Feishu 1.0 personnel master and directory."""
    if not historical_person_source_configured():
        return {"status": "unavailable", "issue": "历史来源尚未接通，暂不能核验"}

    config = settings.FEISHU_PERSONNEL_SOURCE
    try:
        record = read_personnel_record(employee_no, transport=transport)
    except ValueError as exc:
        code = str(exc)
        if code == "personnel_record_not_found":
            return {
                "status": "not_found",
                "issue": "飞书人员主库中未找到该工号记录，暂不能按历史在职补录",
            }
        if code == "personnel_record_ambiguous":
            return {
                "status": "ambiguous",
                "issue": "飞书人员主库中该工号存在多条重复记录，请先在源表核对唯一性",
            }
        return {
            "status": "unavailable",
            "issue": "飞书人员主库暂时不可读，请稍后重试或联系管理员核对配置",
        }

    source_record_id = record["source_record_id"]
    fields = record["fields"]
    source_reference = f"{SOURCE_PREFIX}{source_record_id}"

    status_field = _anchor_field_name(config, "employment_status") or "在职状态"
    employment_status = _extract_text(fields.get(status_field))
    feishu_candidates = _extract_feishu_user_candidates(fields, config)
    fallback_name = feishu_candidates[0][1] if feishu_candidates else None
    name = _first_text(fields, ("姓名", "成员", "员工姓名")) or fallback_name
    hire_date = None
    for key in ("入职日期", "入职时间", "到岗日期"):
        hire_date = _extract_date(fields.get(key))
        if hire_date:
            break
    employment_type = _extract_employment_type(fields)
    company_name = _first_text(fields, ("签约公司", "公司", "所属公司", "主体", "社保单位"))
    department_name = _first_text(fields, ("部门", "所属部门", "一级部门"))
    position_name = _first_text(fields, ("岗位", "职位", "应聘岗位"))

    base = {
        "source_record_id": source_record_id,
        "source_reference": source_reference,
        "account_evidence_reference": None,
        "name": name,
        "hire_date": hire_date,
        "employment_type": employment_type,
        "employment_status": employment_status,
        "company_name": company_name,
        "department_name": department_name,
        "position_name": position_name,
        "feishu_open_id": None,
        "feishu_user_id": None,
        "feishu_union_id": None,
    }

    if employment_status and any(marker in employment_status for marker in _INACTIVE_MARKERS):
        return {
            **base,
            "status": "inactive_in_source",
            "issue": f"飞书人员主库中该人员在职状态为“{employment_status}”，不能按历史在职补录",
        }

    if not feishu_candidates:
        return {
            **base,
            "status": "account_missing",
            "issue": "飞书人员主库中未关联企业飞书账号，无法核验账号依据",
        }

    verified_contact = None
    verified_app_id = None
    for candidate_id, _ in feishu_candidates:
        try:
            verified_contact, verified_app_id = _verify_contact(candidate_id, transport=transport)
            break
        except FeishuError:
            continue

    if not verified_contact:
        return {
            **base,
            "status": "account_unverified",
            "issue": "飞书企业通讯录核验该人员账号失败，请确认账号存在及应用通讯录只读权限",
        }

    contact_emp_no = (verified_contact.get("employee_no") or "").strip()
    if contact_emp_no and contact_emp_no.upper() != employee_no.strip().upper():
        return {
            **base,
            "status": "account_mismatch",
            "issue": (
                f"飞书企业账号记录的工号（{contact_emp_no}）与待补录工号（{employee_no}）不一致，"
                "请先核对"
            ),
        }

    account_id = verified_contact.get("open_id") or verified_contact.get("user_id")
    if not account_id:
        return {
            **base,
            "status": "account_unverified",
            "issue": "飞书企业通讯录未返回有效账号标识，无法确认账号依据",
        }

    return {
        **base,
        "status": "verified",
        "issue": None,
        "account_evidence_reference": f"{ACCOUNT_PREFIX}{account_id}",
        "feishu_app_id": verified_app_id,
        "feishu_open_id": verified_contact.get("open_id"),
        "feishu_user_id": verified_contact.get("user_id"),
        "feishu_union_id": verified_contact.get("union_id"),
    }


def link_verified_feishu_mapping(person, evidence: dict | None, *, actor) -> None:
    """Link FeishuPersonMapping for a backfilled person when sync config & open_id match.

    Conflicts with existing mappings or login identities skip the link, as before, but the
    write itself goes through the shared writer so it is validated, versioned and audited.
    """
    from .avatars import queue_person_avatars

    if not evidence or not evidence.get("feishu_open_id") or not evidence.get("feishu_app_id"):
        return
    config = getattr(settings, "FEISHU_PERSONNEL_SOURCE", None)
    tenant_key = config.get("tenant_key") if isinstance(config, dict) else None
    if not tenant_key:
        return
    sync_config = (
        FeishuSyncConfig.objects.select_related("tenant")
        .filter(
            app_id=evidence["feishu_app_id"],
            tenant__tenant_key=tenant_key,
            company_id=person.company_id,
        )
        .order_by("-read_enabled", "pk")
        .first()
    )
    if not sync_config:
        return
    open_id = evidence["feishu_open_id"]
    user_id = evidence.get("feishu_user_id") or None
    union_id = evidence.get("feishu_union_id") or None
    if FeishuPersonMapping.objects.filter(
        app_id=sync_config.app_id,
        tenant=sync_config.tenant,
        open_id=open_id,
    ).exists():
        return
    if (
        user_id
        and FeishuPersonMapping.objects.filter(
            app_id=sync_config.app_id,
            tenant=sync_config.tenant,
            user_id=user_id,
        ).exists()
    ):
        return
    try:
        upsert_person_mapping(
            actor,
            sync_config,
            person,
            open_id=open_id,
            user_id=user_id,
            union_id=union_id,
            expected_version=None,
            reason="已核验的历史人员补录关联飞书账号",
        )
    except PersonMappingConflict as exc:
        logger.warning(
            "historical person mapping link skipped person_id=%s reason=%s", person.pk, exc.code
        )
        return
    queue_person_avatars([person.pk])
