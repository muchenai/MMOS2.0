"""Explicit per-source aliases. Only canonical output fields can cross this boundary."""

from dataclasses import replace

from ninja.errors import HttpError

from modules.integration import services as integration

from .output_source_validation import (
    OUTPUT_REQUIRED_COLUMNS,
    missing_output_required_columns,
)

ALIASES = {
    "产出量": ("实际产量", "产出量（实际）"),
    "有效产出量": ("有效产量",),
    "项目结算工时": ("结算工时",),
    "项目角色": ("职务",),
    "被抽检量": ("被抽检量（质检填写）",),
}


def validate_mapping(headers, mapping):
    if not isinstance(mapping, dict) or len(mapping) > len(integration.OUTPUT_COLUMNS):
        raise HttpError(422, "字段映射无效")
    if len(headers) != len(set(headers)):
        raise HttpError(422, "来源列名重复，无法确定映射")
    used = []
    for target, source in mapping.items():
        if (
            target not in integration.OUTPUT_COLUMNS
            or not isinstance(source, str)
            or source not in headers
        ):
            raise HttpError(422, "字段映射包含不存在的列或不支持的目标")
        if target in headers and source != target:
            raise HttpError(422, "来源已包含标准列，请使用原字段")
    for target in integration.OUTPUT_COLUMNS:
        source = mapping.get(target, target)
        if source in headers:
            used.append(source)
    if len(used) != len(set(used)):
        raise HttpError(422, "同一来源列不能映射到多个目标")
    return dict(mapping)


def preview_mapping(headers, mapping):
    mapping = validate_mapping(headers, mapping)
    available = [
        target for target in integration.OUTPUT_COLUMNS if mapping.get(target, target) in headers
    ]
    used = {mapping.get(target, target) for target in available}
    suggestions = {}
    for target, aliases in ALIASES.items():
        candidates = [source for source in aliases if source in headers]
        if (
            target not in headers
            and target not in mapping
            and len(candidates) == 1
            and candidates[0] not in used
        ):
            suggestions[target] = candidates[0]
    return dict(
        actual_columns=list(headers),
        canonical_columns=list(integration.OUTPUT_COLUMNS),
        missing_columns=[c for c in integration.OUTPUT_COLUMNS if c not in available],
        required_columns=list(OUTPUT_REQUIRED_COLUMNS),
        missing_required_columns=missing_output_required_columns(available),
        field_mapping=mapping,
        suggested_mapping=suggestions,
        mapped_columns=available,
    )


def map_snapshot(snapshot, mapping):
    if not mapping:
        return snapshot
    try:
        validate_mapping(snapshot.headers, mapping)
    except HttpError:
        raise integration.ProjectTableSourceError("invalid_field_mapping") from None
    headers = tuple(c for c in integration.OUTPUT_COLUMNS if mapping.get(c, c) in snapshot.headers)
    rows = tuple(
        replace(
            row,
            values={
                target: row.values[source]
                for target in headers
                if (source := mapping.get(target, target)) in row.values
            },
        )
        for row in snapshot.rows
    )
    return replace(snapshot, headers=headers, rows=rows)
