import hashlib
import json
from collections import defaultdict
from decimal import Decimal

from django.db import migrations

REMOVED_COLUMNS = frozenset({"子任务名称", "外部人员类型", "质检通过量"})

CANONICAL_COLUMNS = (
    "工号",
    "日期",
    "姓名",
    "人员类型",
    "项目标识",
    "子项目标识",
    "项目名称",
    "子项目名称",
    "项目角色",
    "工作类型",
    "备注",
    "特殊人员备注",
    "出勤工时",
    "项目结算工时",
    "目标产量",
    "产出量",
    "有效产出量",
    "被抽检量",
    "返修量",
    "准确率",
    "是否审核",
    "优秀绩效",
    "试标成本",
    "确认状态",
)

IDENTITY_COLUMNS = frozenset(
    {"日期", "姓名", "工号", "项目名称", "项目标识", "子项目标识", "工作类型"}
)
NUMERIC_COLUMNS = frozenset(
    {
        "出勤工时",
        "项目结算工时",
        "目标产量",
        "产出量",
        "有效产出量",
        "被抽检量",
        "返修量",
        "准确率",
        "试标成本",
    }
)
QUANTITY_COLUMNS = frozenset({"产出量", "有效产出量"})


def _clean_mapping(value):
    if not isinstance(value, dict):
        return value, False
    cleaned = {k: v for k, v in value.items() if k not in REMOVED_COLUMNS}
    return cleaned, len(cleaned) != len(value)


def _clean_list(value, excluded=REMOVED_COLUMNS):
    if not isinstance(value, list):
        return value, False
    cleaned = [item for item in value if item not in excluded]
    return cleaned, len(cleaned) != len(value)


def _clean_source_columns(field_mapping, present_columns, missing_columns):
    mapping, map_changed = _clean_mapping(field_mapping)
    referenced_sources = (
        {v for v in mapping.values() if isinstance(v, str)} if isinstance(mapping, dict) else set()
    )
    present, present_changed = _clean_list(present_columns, REMOVED_COLUMNS - referenced_sources)
    missing, missing_changed = _clean_list(missing_columns)
    return (
        mapping,
        map_changed,
        present,
        present_changed,
        missing,
        missing_changed,
    )


def _is_blank_quantity(column, value):
    return column in QUANTITY_COLUMNS and (
        value is None or isinstance(value, str) and not value.strip()
    )


def _record_fingerprint(business_key, parent_record_key, normalized_fields, raw_fields):
    content = []
    for column in CANONICAL_COLUMNS:
        if column in IDENTITY_COLUMNS:
            continue
        value = normalized_fields.get(column)
        if column in NUMERIC_COLUMNS:
            if _is_blank_quantity(column, raw_fields.get(column)):
                value = None
            value = format(Decimal(str(value)).normalize(), "f") if value not in (None, "") else ""
            if value == "-0":
                value = "0"
        content.append((column, "" if value is None else value))
    return hashlib.sha256(
        json.dumps(
            [business_key, parent_record_key, content],
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def remove_legacy_output_columns(apps, schema_editor):
    ProjectOutputConfiguration = apps.get_model("annotation", "ProjectOutputConfiguration")
    ProjectOutputSyncJob = apps.get_model("annotation", "ProjectOutputSyncJob")
    ProjectOutputFact = apps.get_model("annotation", "ProjectOutputFact")
    ProjectOutputError = apps.get_model("annotation", "ProjectOutputError")

    for config in ProjectOutputConfiguration.objects.iterator(chunk_size=200):
        (
            mapping,
            map_changed,
            present,
            present_changed,
            missing,
            missing_changed,
        ) = _clean_source_columns(
            config.field_mapping, config.present_columns, config.missing_columns
        )
        updates = []
        if map_changed:
            config.field_mapping = mapping
            updates.append("field_mapping")
        if present_changed:
            config.present_columns = present
            updates.append("present_columns")
        if missing_changed:
            config.missing_columns = missing
            updates.append("missing_columns")
        if updates:
            config.save(update_fields=updates)

    for job in ProjectOutputSyncJob.objects.filter(
        status__in=["QUEUED", "PENDING_APPROVAL"]
    ).iterator(chunk_size=200):
        frozen = job.frozen_source
        if not isinstance(frozen, dict):
            continue
        (
            mapping,
            map_changed,
            present,
            present_changed,
            missing,
            missing_changed,
        ) = _clean_source_columns(
            frozen.get("field_mapping"),
            frozen.get("present_columns"),
            frozen.get("missing_columns"),
        )
        if map_changed or present_changed or missing_changed:
            updated = dict(frozen)
            if map_changed:
                updated["field_mapping"] = mapping
            if present_changed:
                updated["present_columns"] = present
            if missing_changed:
                updated["missing_columns"] = missing
            job.frozen_source = updated
            job.save(update_fields=["frozen_source"])

    multiline_groups = defaultdict(list)
    for fact in ProjectOutputFact.objects.order_by("pk").iterator(chunk_size=500):
        normalized, norm_changed = _clean_mapping(fact.normalized_fields)
        raw, raw_changed = _clean_mapping(fact.raw_fields)
        missing, missing_changed = _clean_list(fact.missing_columns)
        updates = []
        if norm_changed:
            fact.normalized_fields = normalized
            updates.append("normalized_fields")
        if raw_changed:
            fact.raw_fields = raw
            updates.append("raw_fields")
        if missing_changed:
            fact.missing_columns = missing
            updates.append("missing_columns")
        if updates:
            fact.save(update_fields=updates)
        if fact.source_record_key.startswith("m2:"):
            new_key = "m2:" + _record_fingerprint(
                fact.business_key,
                fact.parent_record_key,
                normalized if isinstance(normalized, dict) else {},
                raw if isinstance(raw, dict) else {},
            )
            if new_key != fact.source_record_key:
                multiline_groups[(fact.project_id, fact.logical_source_id)].append(
                    (fact.pk, fact.source_record_key, new_key)
                )

    for (project_id, logical_source_id), items in multiline_groups.items():
        seen = {}
        collisions = []
        for pk, _old_key, new_key in items:
            if new_key in seen:
                collisions.append((seen[new_key], pk))
            else:
                seen[new_key] = pk
        if collisions:
            raise RuntimeError(
                f"Multiline fingerprint collision after removing legacy output columns "
                f"(project_id={project_id}, logical_source_id={logical_source_id}, "
                f"fact_pairs={collisions})"
            )
        changing_pks = {pk for pk, _, _ in items}
        existing_conflicts = list(
            ProjectOutputFact.objects.filter(
                project_id=project_id,
                logical_source_id=logical_source_id,
                source_record_key__in=list(seen),
            )
            .exclude(pk__in=changing_pks)
            .values_list("pk", "source_record_key")
        )
        if existing_conflicts:
            raise RuntimeError(
                f"Multiline fingerprint conflicts with existing facts after removing legacy "
                f"output columns (project_id={project_id}, logical_source_id={logical_source_id}, "
                f"conflicts={existing_conflicts})"
            )
        for pk, _old_key, _new_key in items:
            ProjectOutputFact.objects.filter(pk=pk).update(source_record_key=f"m2-mig:{pk}")
        for pk, _old_key, new_key in items:
            ProjectOutputFact.objects.filter(pk=pk).update(source_record_key=new_key)

    for error in ProjectOutputError.objects.iterator(chunk_size=500):
        raw, raw_changed = _clean_mapping(error.raw_fields)
        missing, missing_changed = _clean_list(error.missing_columns)
        updates = []
        if raw_changed:
            error.raw_fields = raw
            updates.append("raw_fields")
        if missing_changed:
            error.missing_columns = missing
            updates.append("missing_columns")
        if updates:
            error.save(update_fields=updates)


class Migration(migrations.Migration):
    dependencies = [
        ("annotation", "0173_project_lifecycle_219"),
    ]

    operations = [
        migrations.RunPython(remove_legacy_output_columns, migrations.RunPython.noop),
    ]
