"""Read a configured Feishu candidate view and preview the batch without writing."""

import re
from collections import Counter
from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone

from modules.hr import services as hr_services

from ..feishu.apps import business_app
from ..feishu.contract_client import BitableViewReader, ContractClientError

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}", re.ASCII)
FIELD_TYPES = {
    "recruitment_number": 1,
    "arrival_date": 5,
    "role": 3,
    "first_day_status": 3,
}
SOURCE_KEYS = {"tenant_key", "base_id", "table_id", "view_id", "fields"}
BUSINESS_TZ = ZoneInfo("Asia/Shanghai")


def _valid_id(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _source(config):
    if (
        set(config) != SOURCE_KEYS
        or not all(_valid_id(config[key]) for key in SOURCE_KEYS - {"fields"})
        or not isinstance(config["fields"], dict)
        or set(config["fields"]) != set(FIELD_TYPES)
        or not all(_valid_id(value) for value in config["fields"].values())
        or len(set(config["fields"].values())) != len(FIELD_TYPES)
    ):
        raise ValueError("candidate_source_configuration_invalid")
    return SimpleNamespace(**config, app_id=business_app("hr").app_id)


def _field_names(fields, mapping):
    columns = [
        field
        for field in fields
        if isinstance(field, dict)
        and isinstance(field.get("field_id"), str)
        and isinstance(field.get("field_name"), str)
    ]
    ids = Counter(field["field_id"] for field in columns)
    by_id = {field["field_id"]: field for field in columns}
    names = {}
    for key, field_id in mapping.items():
        column = by_id.get(field_id, {})
        name = column.get("field_name")
        if (
            ids[field_id] != 1
            or column.get("type") != FIELD_TYPES[key]
            or not isinstance(name, str)
            or not name
        ):
            raise ValueError("candidate_fields_not_verified")
        names[key] = name
    all_names = Counter(field["field_name"] for field in columns)
    if any(all_names[name] != 1 for name in names.values()):
        raise ValueError("candidate_fields_not_verified")
    properties = by_id[mapping["role"]].get("property")
    options = properties.get("options") if isinstance(properties, dict) else None
    if not isinstance(options, list):
        raise ValueError("candidate_roles_not_verified")
    role_names = {
        option["name"].strip()
        for option in options
        if isinstance(option, dict)
        and isinstance(option.get("name"), str)
        and option["name"].strip()
    }
    if not role_names:
        raise ValueError("candidate_roles_not_verified")
    return names, role_names


def _text(value):
    # 1.0 表格的部分文本字段被切换成 URL 类型（段内 type 为 "url" 且带 link），
    # 其 text 内容仍是有效文本，按文本提取，避免整条记录被判无效。
    if (
        isinstance(value, list)
        and value
        and all(
            isinstance(part, dict)
            and part.get("type") in ("text", "url")
            and isinstance(part.get("text"), str)
            for part in value
        )
    ):
        value = "".join(part["text"] for part in value)
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _arrival_date(value):
    if type(value) is not int:
        return None
    try:
        return datetime.fromtimestamp(value / 1000, tz=BUSINESS_TZ).date()
    except (OverflowError, OSError, ValueError):
        return None


def check_onboarding_candidate_source(*, transport=None, started_at=None):
    config = settings.FEISHU_ONBOARDING_CANDIDATE_SOURCE
    if not config:
        return {"state": "unconfigured"}
    started_at = started_at or timezone.now()
    source = _source(config)
    rows = {}
    try:
        reader = BitableViewReader(source, app_profile="hr", transport=transport)
        names, roles = _field_names(reader.fields(), source.fields)
        for page in reader.record_pages(list(names.values())):
            for item in page:
                record_id = item.get("record_id") if isinstance(item, dict) else None
                if (
                    not _valid_id(record_id)
                    or record_id in rows
                    or not isinstance(item.get("fields"), dict)
                ):
                    raise ValueError("candidate_source_record_invalid")
                fields = item["fields"]
                role = _text(fields.get(names["role"]))
                rows[record_id] = {
                    "source_record_id": record_id,
                    "recruitment_number": _text(fields.get(names["recruitment_number"])),
                    "arrival_date": _arrival_date(fields.get(names["arrival_date"])),
                    "first_day_status": _text(fields.get(names["first_day_status"])),
                    "is_part_time": role == "兼职" if role in roles else None,
                }
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "candidate_", 1)) from None
    return {
        "state": "validated",
        **hr_services.preview_candidate_source(rows.values(), started_at=started_at),
    }
