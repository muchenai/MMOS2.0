"""Bounded source evidence for sync diagnosis, independent of fact acceptance."""

import json
from collections import Counter

from modules.integration import services as integration

from .output_normalization import (
    NUMBERS,
    RowError,
    is_non_data_output_note,
    json_value,
    numeric_value,
    project_row_matches,
    text,
    trial_row_matches,
    work_date,
    work_type_text,
)
from .output_source_validation import OUTPUT_REQUIRED_COLUMNS, SOURCE_ERROR_MESSAGES
from .output_work_types import WORK_TYPE_RENAMES

ISSUES = {
    "invalid_date": ("date", "日期", "有效日期，如 2026-10-10", "修正日期格式后重新同步"),
    "invalid_number": (
        "number",
        "",
        "有限数字，绝对值小于 10^18，最多六位小数",
        "填写数字或留空，移除单位和错误公式",
    ),
    "person_not_found": (
        "identity",
        "工号",
        "人员主数据中已存在的工号",
        "核对工号，必要时先维护人员主数据",
    ),
    "unidentified_person": (
        "identity",
        "工号",
        "内部人员工号，或外部人员的人员类型及姓名或标识",
        "补齐可识别的人员信息",
    ),
    "person_type_unknown": (
        "identity",
        "人员类型",
        "已配置的人员类型或别名",
        "修正来源人员类型或维护人员类型配置",
    ),
    "person_type_disabled": (
        "identity",
        "人员类型",
        "当前启用的人员类型",
        "核对来源类型或由管理员启用相应类型",
    ),
    "identity_type_conflict": (
        "identity",
        "人员类型",
        "与人员身份一致的类型",
        "核对工号及人员类型",
    ),
    "missing_project_name": ("project", "项目名称", "当前项目名称", "补齐项目名称"),
    "invalid_project_name": (
        "project",
        "项目名称",
        "单个项目名称文本",
        "将项目名称修正为单个文本值",
    ),
    "project_mismatch": (
        "project",
        "项目标识",
        "当前项目编号或 ID",
        "核对项目标识与项目名称是否一致",
    ),
    "subproject_mismatch": (
        "project",
        "子项目标识",
        "当前项目下的子项目编号或 ID",
        "核对子项目归属和编号",
    ),
    "ambiguous_subproject": (
        "project",
        "子项目标识",
        "唯一子项目标识",
        "使用能够唯一定位的子项目 ID",
    ),
    "duplicate_business_key": (
        "structure",
        "",
        "可唯一识别的业务记录",
        "检查重复记录、人员、日期、工作类型及汇总行",
    ),
    "missing_record_key": ("structure", "", "多维表格记录 ID", "检查来源记录是否完整返回"),
    "unknown_hierarchy": ("structure", "", "明细或项目汇总记录", "检查记录层级和人员类型"),
    "invalid_text": ("text", "", "可识别的文本值", "将对应字段修正为文本"),
    "text_too_long": ("text", "", "字段允许长度内的文本", "缩短对应字段文本"),
    "missing_person_name": ("identity", "姓名", "非空姓名", "补齐姓名"),
    "missing_work_type": ("text", "工作类型", "文档规定的工作类型", "补齐或修正工作类型"),
    "invalid_work_type": ("text", "工作类型", "文档规定的工作类型", "修正工作类型"),
    "missing_attendance_hours": (
        "number",
        "出勤工时",
        "大于 0 的数字",
        "补齐出勤工时",
    ),
    "non_positive_attendance_hours": (
        "number",
        "出勤工时",
        "大于 0 的数字",
        "将出勤工时修正为大于 0 的数字",
    ),
}


def issue(code, raw, *, field=None, historical=False):
    category, default_field, expected, advice = ISSUES.get(
        code, ("other", "", "符合来源字段规范的数据", "核对来源数据后重新同步")
    )
    field = "" if historical else default_field if field is None else field
    value = raw.get(field) if field else None
    if code == "invalid_work_type" and (full_name := WORK_TYPE_RENAMES.get(work_type_text(value))):
        expected = full_name
        advice = f"请在原表中改填「{full_name}」后重新同步"
    rendered = (
        "" if value is None else json.dumps(json_value(value), ensure_ascii=False, default=str)
    )
    if isinstance(value, str):
        rendered = value
    return dict(
        code=code,
        category=category,
        field=field,
        source_value=rendered[:300],
        expected=expected,
        advice=advice,
    )


def row_diagnostics(row, code, kind):
    """Collect independently verifiable problems without changing acceptance rules."""
    raw = {key: value for key, value in row.values.items() if key in integration.OUTPUT_COLUMNS}
    issues = []
    try:
        work_date(raw.get("日期"), source_kind=kind)
    except RowError:
        issues.append(issue("invalid_date", raw))
    for column in NUMBERS:
        if column not in raw:
            continue
        try:
            numeric_value(raw[column], column=column)
        except RowError:
            issues.append(issue("invalid_number", raw, field=column))
    lengths = {
        "工号": 64,
        "姓名": 128,
        "人员类型": 128,
        "工作类型": 128,
        "子项目标识": 128,
        "确认状态": 32,
    }
    for column, value in raw.items():
        if column in NUMBERS or column in {"日期", "项目名称"}:
            continue
        if column in {"是否审核", "优秀绩效"} and isinstance(value, bool):
            continue
        try:
            rendered = work_type_text(value) if column == "工作类型" else text(value)
        except RowError:
            if column == "姓名" and raw.get("工号"):
                continue
            issues.append(issue("invalid_text", raw, field=column))
        else:
            if column in lengths and len(rendered) > lengths[column]:
                detail = issue("text_too_long", raw, field=column)
                detail["expected"] = f"不超过 {lengths[column]} 个字符"
                issues.append(detail)
    if not any(item["code"] == code for item in issues):
        issues.insert(0, issue(code, raw))
    return dict(
        location_kind="BASE_RECORD"
        if kind == "BASE"
        else "SHEET_ROW"
        if row.source_row is not None
        else "UNKNOWN",
        source_row=row.source_row if kind != "BASE" else None,
        source_record_id=row.record_key if kind == "BASE" else "",
        issues=issues,
    )


def empty_diagnostics(status="NOT_READ"):
    return dict(
        evidence_status=status,
        source_row_count=None,
        candidate_row_count=None,
        accepted_row_count=None,
        failed_row_count=None,
        skipped_row_count=None,
        issue_count=None,
        categories=[],
        skip_reasons=[],
    )


def summarize_rows(job, snapshot, valid, errors, details):
    skips = Counter()
    for row in snapshot.rows:
        try:
            if set(row.original_nonempty_columns or ()) == {"日期"} and is_non_data_output_note(
                row.values, source_kind=job.frozen_source["locator"]["kind"]
            ):
                skips["non_data_note"] += 1
            elif not project_row_matches(job.project, row):
                skips["other_project"] += 1
            elif not trial_row_matches(job.project, row):
                skips["outside_trial_scope"] += 1
            else:
                day = work_date(
                    row.values.get("日期"), source_kind=job.frozen_source["locator"]["kind"]
                )
                if not job.date_from <= day <= job.date_to:
                    skips["outside_date_range"] += 1
        except RowError:
            # The publisher excludes identifiable dates outside this job's window,
            # including rows whose project/type validation failed earlier.
            try:
                day = work_date(
                    row.values.get("日期"), source_kind=job.frozen_source["locator"]["kind"]
                )
            except RowError:
                continue
            if not job.date_from <= day <= job.date_to:
                skips["outside_date_range"] += 1
    accepted = sum(job.date_from <= fields["work_date"] <= job.date_to for _, _, _, fields in valid)
    categories = Counter(item["category"] for detail in details for item in detail["issues"])
    return dict(
        evidence_status="CAPTURED",
        source_row_count=len(snapshot.rows),
        candidate_row_count=accepted + len(errors),
        accepted_row_count=accepted,
        failed_row_count=len(errors),
        skipped_row_count=sum(skips.values()),
        issue_count=sum(categories.values()),
        categories=[dict(category=key, count=value) for key, value in sorted(categories.items())],
        skip_reasons=[dict(code=key, count=value) for key, value in sorted(skips.items())],
    )


def job_error_message(job):
    code = job.error_code
    if not code:
        if job.status in {"FAILED", "PARTIAL"}:
            return "历史任务未记录具体失败原因，请查看已有行问题或重新同步以获取诊断"
        return ""
    if code in {
        "invalid_output_headers",
        "missing_project_name_column",
        "missing_work_type_column",
    }:
        attempts = job.schema_attempts
        columns = attempts[-1].get("mapped_columns") if attempts else None
        if columns is not None:
            missing = [column for column in OUTPUT_REQUIRED_COLUMNS if column not in columns]
            if not {"工号", "人员类型"}.intersection(columns):
                missing.append("工号或人员类型（至少一列）")
            if missing:
                return f"来源缺少必需字段 {'、'.join(missing)}，请检查表头及字段映射后重新同步"
    if code == "project_name_not_found":
        return (
            f"来源中未找到与项目“{job.project.project_name[:128]}”名称一致的记录，"
            "请核对项目名称及字段映射"
        )
    if code == "row_errors":
        labels = {
            "date": "日期",
            "number": "数字",
            "identity": "人员身份",
            "project": "项目",
            "structure": "记录结构",
            "text": "文本",
            "other": "其他",
        }
        categories = job.diagnostics.get("categories", [])
        summary = "、".join(
            f"{labels.get(item['category'], '其他')} {item['count']} 项" for item in categories
        )
        suffix = f"，涉及{summary}" if summary else ""
        return f"{job.error_count} 行数据校验未通过{suffix}，请查看逐行问题并修正来源"
    return SOURCE_ERROR_MESSAGES.get(
        code,
        {
            "upstream_invalid": "飞书返回数据结构无效，请重试或联系管理员检查接口兼容性",
            "file_unavailable": "来源文件不可用，请核对文件状态并重新上传或配置来源",
            "source_too_large": "来源数据超过单次读取限制，请缩小来源范围后重试",
            "incomplete_pagination": "来源分页未完整返回，请检查来源访问权限并重新同步",
            "invalid_record_batch": "来源记录批次不完整或结构无效，请重新同步并核对来源记录",
            "row_reconciliation_unverified": "多行记录无法安全对应，请核对重复记录后重新同步",
            "external_identity_reconciliation_required": (
                "外部人员历史身份需要核对，请先完成人员身份协调后重新同步"
            ),
            "incomplete_source": "来源读取不完整，请核对分页、来源范围和读取权限后重试",
            "source_unavailable": "来源无法读取，请核对来源链接、访问权限和服务状态",
            "sync_failed": "同步执行失败，系统将按重试计划再次尝试，持续失败时请联系管理员",
            "source_changed": "来源配置已变更，请针对当前来源重新同步",
            "retry_exhausted": "同步已达到重试上限，请排查来源或服务状态后重新同步",
        }.get(code, "同步未完成，请依据错误代码核对来源或联系管理员"),
    )
