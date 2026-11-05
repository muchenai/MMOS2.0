"""Strict, local-only conversion of documented native Bitable record values.

This module does not establish application visibility or perform source reads.
"""

import hashlib
import json
from decimal import Decimal

from ..use_cases.contract_fields import (
    CONTRACT_FIELD_TYPES,
    EXCLUDED_MONTHLY_FIELDS,
    ContractFieldError,
    filter_contract_fields,
    validate_contract_mapping,
)

# Official native type identifiers; unsupported types fail closed.
_COMPATIBLE = {
    "text": {1, 3, 1005},
    "number": {2},
    "date": {5, 1001, 1002},
    "boolean": {7},
    "users": {11, 1003},
    "attachments": {17},
    "url": {15},
    "lookup_urls": {19},
    "formula": {20},
}


def validate_metadata(mapping, metadata):
    mapping = validate_contract_mapping(mapping)
    if not mapping or type(metadata) is not list or len(metadata) > 10000:
        raise ValueError("contract_metadata_invalid")
    matched = {}
    all_names = []
    wanted = set(mapping.values())
    for field in metadata:
        if type(field) is not dict:
            raise ValueError("contract_metadata_invalid")
        fid = field.get("field_id")
        if not isinstance(fid, str):
            raise ValueError("contract_metadata_invalid")
        name = field.get("field_name")
        if not isinstance(name, str):
            raise ValueError("contract_metadata_invalid")
        all_names.append(name)
        if fid not in wanted:
            continue
        if name in EXCLUDED_MONTHLY_FIELDS:
            raise ValueError("contract_metadata_invalid")
        fid, name, kind = field["field_id"], field.get("field_name"), field.get("type")
        if (
            fid in matched
            or not isinstance(name, str)
            or not name
            or len(name) > 256
            or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in name)
            or type(kind) is not int
        ):
            raise ValueError("contract_metadata_invalid")
        prop = field.get("property")
        if prop is not None and type(prop) is not dict:
            raise ValueError("contract_metadata_invalid")
        prop = prop or {}
        ui_type = field.get("ui_type")
        if kind == 19 and ui_type != "Lookup":
            raise ValueError("contract_metadata_invalid")
        if kind == 11 and prop.get("multiple") not in (None, False):
            raise ValueError("contract_metadata_invalid")
        result_type = prop.get("type") if kind == 20 else None
        if type(result_type) is dict:
            # Native Bitable metadata wraps formula results in property.type.
            result_type = result_type.get("data_type")
            if type(result_type) is not int:
                raise ValueError("contract_metadata_invalid")
        if result_type is not None and type(result_type) is not int:
            raise ValueError("contract_metadata_invalid")
        matched[fid] = {"name": name, "type": kind, "result_type": result_type}
    if set(matched) != wanted or len({m["name"] for m in matched.values()}) != len(matched):
        raise ValueError("contract_metadata_invalid")
    if any(all_names.count(item["name"]) != 1 for item in matched.values()):
        raise ValueError("contract_metadata_invalid")
    for canonical, fid in mapping.items():
        if matched[fid]["type"] not in _COMPATIBLE[CONTRACT_FIELD_TYPES[canonical]]:
            raise ValueError("contract_metadata_invalid")
    return matched


def metadata_digest(schema):
    encoded = json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


def _url(value):
    if type(value) is not dict or "link" not in value:
        raise ValueError
    result = {"url": value["link"]}
    if "text" in value:
        result["text"] = value["text"]
    return result


def _text(value):
    if isinstance(value, str):
        return value
    if type(value) is not list or len(value) > 100:
        raise ValueError
    segments = []
    for segment in value:
        if (
            type(segment) is not dict
            or segment.get("type") not in {"text", "url"}
            or not isinstance(segment.get("text"), str)
            or (
                segment.get("type") == "url"
                and (not isinstance(segment.get("link"), str) or not segment["link"])
            )
        ):
            raise ValueError
        # Contract text fields keep displayed text, never fetch/render link markup.
        segments.append(segment["text"])
    return "".join(segments)


def _convert(kind, value):
    if value is None:
        return None
    if kind == "text":
        return _text(value)
    if kind == "url":
        return _url(value)
    if kind == "lookup_urls":
        if (
            type(value) is not dict
            or value.get("type") != 15
            or type(value.get("value")) is not list
            or len(value["value"]) > 100
        ):
            raise ValueError
        return [_url(item) for item in value["value"]]
    if kind == "formula":
        if (
            type(value) is not dict
            or type(value.get("type")) is not int
            or type(value.get("value")) is not list
            or len(value["value"]) > 100
        ):
            raise ValueError
        native_type = value["type"]
        if native_type == 1:
            return _text(value["value"])
        if native_type == 2 and all(type(item) in (int, float, Decimal) for item in value["value"]):
            return value["value"]
        if native_type == 3 and all(isinstance(item, str) for item in value["value"]):
            return value["value"]
        if native_type == 5 and all(type(item) is int for item in value["value"]):
            return value["value"]
        if native_type == 7 and all(type(item) is bool for item in value["value"]):
            return value["value"]
        raise ValueError
    return value


def normalize_record(mapping, schema, fields):
    mapping = validate_contract_mapping(mapping)
    if type(fields) is not dict:
        raise ContractFieldError("contract_row_invalid")
    raw = {}
    for canonical, fid in mapping.items():
        name = schema[fid]["name"]
        if name not in fields:
            continue
        invalid = False
        try:
            value = fields[name]
            result_type = schema[fid].get("result_type")
            if (
                result_type is not None
                and value is not None
                and (type(value) is not dict or value.get("type") != result_type)
            ):
                raise ValueError
            raw[fid] = _convert(CONTRACT_FIELD_TYPES[canonical], value)
        except (ValueError, TypeError, KeyError):
            invalid = True
        if invalid:
            raise ContractFieldError("contract_value_invalid", field=canonical)
    return filter_contract_fields(raw, mapping)
