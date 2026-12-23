"""Read-only preflight for the confirmed Feishu personnel master view."""

import re
from types import SimpleNamespace

from django.conf import settings

from ..feishu.apps import business_app
from ..feishu.contract_client import BitableViewReader, ContractClientError

IDENTIFIER = re.compile(r"[A-Za-z0-9_-]{1,128}\Z", re.ASCII)

# Minimum identity and lifecycle fields required before wider mapping work.
ANCHOR_TYPES = {
    "employee_no": 1005,
    "recruitment_number": 1,
    "personnel_stage": 3,
    "employment_status": 3,
    "attendance_status": 3,
    "feishu_user": 11,
    "personal_feishu_account": 19,
    "id_card": 1,
}
SOURCE_KEYS = {"tenant_key", "base_id", "table_id", "view_id", "anchor_fields"}
EXPECTED_MAPPED_FIELD_COUNT = 108


class PersonnelFieldsNotVerified(ValueError):
    """飞书人员主库的列与配置对不上。problems 只含列名和问题，属于表结构信息，不含人员数据。

    field_ids 与 problems 一一对应，记下问题所在列的字段 ID（与具体列无关时为 None），
    用于合并同一列在锚点和映射里的重复提示。
    """

    def __init__(self, problems, field_ids=None):
        super().__init__("personnel_fields_not_verified")
        self.problems = tuple(problems)
        self.field_ids = tuple(field_ids) if field_ids is not None else (None,) * len(self.problems)


def _valid_id(value):
    return isinstance(value, str) and IDENTIFIER.fullmatch(value) is not None


def _source(config):
    if (
        not isinstance(config, dict)
        or not SOURCE_KEYS.issubset(config)
        or set(config) - SOURCE_KEYS - {"fields"}
    ):
        raise ValueError("personnel_source_configuration_invalid")
    if not all(_valid_id(config[key]) for key in SOURCE_KEYS - {"anchor_fields"}):
        raise ValueError("personnel_source_configuration_invalid")
    mapping = config["anchor_fields"]
    if (
        not isinstance(mapping, dict)
        or set(mapping) != set(ANCHOR_TYPES)
        or not all(_valid_id(value) for value in mapping.values())
        or len(set(mapping.values())) != len(ANCHOR_TYPES)
    ):
        raise ValueError("personnel_source_mapping_invalid")
    fields = config.get("fields")
    if fields is not None and (
        not isinstance(fields, dict)
        or len(fields) != EXPECTED_MAPPED_FIELD_COUNT
        or not all(isinstance(name, str) and name.strip() for name in fields)
        or not all(_valid_id(value) for value in fields.values())
        or len(set(fields.values())) != EXPECTED_MAPPED_FIELD_COUNT
        or not set(mapping.values()).issubset(set(fields.values()))
    ):
        raise ValueError("personnel_source_mapping_invalid")
    return SimpleNamespace(**config, app_id=business_app("hr").app_id)


def _field_names(columns, mapping):
    columns = [
        column
        for column in columns
        if isinstance(column, dict)
        and isinstance(column.get("field_id"), str)
        and isinstance(column.get("field_name"), str)
    ]
    by_id = {column["field_id"]: column for column in columns}
    ids = {field_id: 0 for field_id in mapping.values()}
    for column in columns:
        if column["field_id"] in ids:
            ids[column["field_id"]] += 1
    names = {}
    problems = []
    field_ids = []
    for key, field_id in mapping.items():
        column = by_id.get(field_id)
        if ids[field_id] != 1 or not column or not column.get("field_name"):
            problems.append(f"锚点列找不到或重复：{key}")
            field_ids.append(field_id)
        elif column.get("type") != ANCHOR_TYPES[key]:
            problems.append(
                f"锚点列类型变了：{column['field_name']}"
                f"（应为 {ANCHOR_TYPES[key]}，现为 {column.get('type')}）"
            )
            field_ids.append(None)
        else:
            names[key] = column["field_name"]
    if problems:
        raise PersonnelFieldsNotVerified(problems, field_ids)
    if len(set(names.values())) != len(names):
        raise PersonnelFieldsNotVerified(["锚点列重名"])
    return names


def _sample_count(page):
    if not isinstance(page, list):
        raise ValueError("personnel_source_record_invalid")
    seen = set()
    for item in page:
        record_id = item.get("record_id") if isinstance(item, dict) else None
        if (
            not _valid_id(record_id)
            or record_id in seen
            or not isinstance(item.get("fields"), dict)
        ):
            raise ValueError("personnel_source_record_invalid")
        seen.add(record_id)
    return len(seen)


def _mapped_field_names(columns, mapping):
    by_id = {column.get("field_id"): column for column in columns if isinstance(column, dict)}
    counts = {}
    for column in columns:
        if isinstance(column, dict):
            field_id = column.get("field_id")
            counts[field_id] = counts.get(field_id, 0) + 1
    problems = []
    field_ids = []
    for field_name, field_id in mapping.items():
        column = by_id.get(field_id)
        if counts.get(field_id) != 1 or not column:
            problems.append(f"列找不到或重复：{field_name}")
            field_ids.append(field_id)
        elif column.get("field_name") != field_name:
            problems.append(f"列改名：{field_name} → {column.get('field_name')}")
            field_ids.append(field_id)
    if problems:
        raise PersonnelFieldsNotVerified(problems, field_ids)
    return list(mapping)


def _verified_column_names(columns, anchors, mapping):
    """同时核对锚点列和映射列，一次给出全部对不上的列，便于按表结构修复。"""
    anchor_problems = mapped_problems = ()
    anchor_names = names = None
    try:
        anchor_names = _field_names(columns, anchors)
    except PersonnelFieldsNotVerified as exc:
        anchor_problems = tuple(zip(exc.problems, exc.field_ids, strict=True))
    try:
        names = _mapped_field_names(columns, mapping)
    except PersonnelFieldsNotVerified as exc:
        mapped_problems = tuple(zip(exc.problems, exc.field_ids, strict=True))
    # 锚点列也都在映射列里：同一列找不到时只按映射列报一次（带列名），锚点类型变化照常报。
    mapped_ids = {field_id for _, field_id in mapped_problems}
    problems = [
        text for text, field_id in anchor_problems if field_id is None or field_id not in mapped_ids
    ] + [text for text, _ in mapped_problems]
    if problems:
        raise PersonnelFieldsNotVerified(problems)
    return anchor_names, names


def _employee_filter_value(employee_no, columns, field_id):
    field = next(column for column in columns if column.get("field_id") == field_id)
    if field.get("type") != 1005:
        return employee_no.strip()
    match = re.search(r"(\d+)\Z", employee_no.strip())
    if not match:
        raise ValueError("personnel_employee_no_filter_invalid")
    return match.group(1)


def check_personnel_source(*, transport=None):
    """Validate live personnel metadata and read one bounded records page."""

    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config:
        return {"state": "unconfigured"}
    source = _source(config)
    try:
        reader = BitableViewReader(source, app_profile="hr", transport=transport)
        fields = reader.fields()
        mapping = getattr(source, "fields", None)
        if mapping:
            _, names = _verified_column_names(fields, source.anchor_fields, mapping)
        else:
            names = list(_field_names(fields, source.anchor_fields).values())
        page = next(reader.record_pages(names), [])
        sample_records = _sample_count(page)
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "personnel_", 1)) from None
    result = {
        "state": "validated",
        "field_count": len(fields),
        "anchor_fields": len(source.anchor_fields),
        "sample_records": sample_records,
    }
    if mapping:
        result["mapped_fields"] = len(mapping)
    return result


def read_personnel_record(employee_no, *, transport=None, only_fields=None):
    """Read one personnel record by its stable employee number without writing."""

    if not isinstance(employee_no, str) or not employee_no.strip() or len(employee_no) > 128:
        raise ValueError("personnel_employee_no_invalid")
    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config:
        raise ValueError("personnel_source_unconfigured")
    source = _source(config)
    mapping = getattr(source, "fields", None)
    if not mapping:
        raise ValueError("personnel_source_mapping_unconfigured")
    try:
        reader = BitableViewReader(source, app_profile="hr", transport=transport)
        fields = reader.fields()
        anchor_names, names = _verified_column_names(fields, source.anchor_fields, mapping)
        if only_fields is not None:
            missing = [name for name in only_fields if name not in names]
            if missing:
                raise PersonnelFieldsNotVerified([f"列未映射：{name}" for name in missing])
            names = [anchor_names["employee_no"], *only_fields]
        filter_value = _employee_filter_value(
            employee_no, fields, source.anchor_fields["employee_no"]
        )
        condition = {
            "conjunction": "and",
            "conditions": [
                {
                    "field_name": anchor_names["employee_no"],
                    "operator": "is",
                    "value": [filter_value],
                }
            ],
        }
        rows = [item for page in reader.record_pages(names, filter=condition) for item in page]
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "personnel_", 1)) from None
    if not rows:
        raise ValueError("personnel_record_not_found")
    if len(rows) > 1:
        raise ValueError("personnel_record_ambiguous")
    row = rows[0]
    record_id = row.get("record_id") if isinstance(row, dict) else None
    values = row.get("fields") if isinstance(row, dict) else None
    if not _valid_id(record_id) or not isinstance(values, dict):
        raise ValueError("personnel_source_record_invalid")
    employee_value = values.get(anchor_names["employee_no"])
    if not isinstance(employee_value, (str, int)):
        raise ValueError("personnel_source_record_invalid")
    actual_employee_no = str(employee_value).strip()
    if actual_employee_no not in {employee_no.strip(), filter_value}:
        raise ValueError("personnel_source_record_invalid")
    return {"source_record_id": record_id, "fields": values, "mapped_fields": len(mapping)}


def read_all_personnel_records(*, transport=None):
    """Read all personnel records in bounded pages for batch snapshot sync without writing."""

    config = settings.FEISHU_PERSONNEL_SOURCE
    if not config:
        raise ValueError("personnel_source_unconfigured")
    source = _source(config)
    mapping = getattr(source, "fields", None)
    if not mapping:
        raise ValueError("personnel_source_mapping_unconfigured")
    try:
        reader = BitableViewReader(source, app_profile="hr", transport=transport)
        fields = reader.fields()
        anchor_names, names = _verified_column_names(fields, source.anchor_fields, mapping)
        employee_field = next(
            column
            for column in fields
            if column.get("field_id") == source.anchor_fields["employee_no"]
        )
        is_auto_number = employee_field.get("type") == 1005
        employee_col = anchor_names["employee_no"]
        exact_records = {}
        exact_ambiguous = set()
        numeric_records = {}
        numeric_ambiguous = set()
        total_records = 0
        for page in reader.record_pages(names):
            for item in page:
                total_records += 1
                if not isinstance(item, dict):
                    continue
                record_id = item.get("record_id")
                values = item.get("fields")
                if not _valid_id(record_id) or not isinstance(values, dict):
                    continue
                employee_value = values.get(employee_col)
                if not isinstance(employee_value, (str, int)):
                    continue
                key = str(employee_value).strip()
                if not key:
                    continue
                payload = {"source_record_id": record_id, "fields": values}
                if key in exact_records:
                    exact_ambiguous.add(key)
                else:
                    exact_records[key] = payload
                if is_auto_number:
                    match = re.search(r"(\d+)\Z", key)
                    if match:
                        num = match.group(1)
                        if num in numeric_records:
                            numeric_ambiguous.add(num)
                        else:
                            numeric_records[num] = payload
    except ContractClientError as exc:
        raise ValueError(str(exc).replace("contract_", "personnel_", 1)) from None
    return {
        "exact_records": exact_records,
        "exact_ambiguous": exact_ambiguous,
        "numeric_records": numeric_records,
        "numeric_ambiguous": numeric_ambiguous,
        "is_auto_number": is_auto_number,
        "mapped_fields": len(mapping),
        "total_records": total_records,
    }
