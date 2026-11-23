"""Validate mapped output sources before treating any read as authoritative."""

from modules.integration import services as integration

from .output_trial_scope import is_trial_project

OUTPUT_REQUIRED_COLUMNS = ("日期", "姓名", "项目名称", "工作类型", "出勤工时")
OUTPUT_IDENTITY_COLUMNS = ("工号", "人员类型")
OUTPUT_WORK_TYPES = frozenset(
    {
        "标注",
        "质检",
        "试标",
        "培训",
        "返修",
        "项目经理",
        "有产值质检",
        "经理",
        "助理",
        "检查",
        "管理",
        "爬坡",
        "内部质检",
    }
)

SOURCE_ERROR_MESSAGES = {
    "feishu_app_not_configured": "项目应用未配置，请联系管理员补齐同步服务配置后重新同步",
    "feishu_credentials_invalid": "项目应用凭据无效，请联系管理员核对应用配置后重新同步",
    "feishu_rate_limited": "飞书请求受到限流，系统将按重试计划再次尝试",
    "source_validation_failed": "来源暂时无法完成校验，请检查访问权限和表格结构",
    "invalid_field_mapping": "字段映射无效，请检查来源列和标准字段映射；原有数据已保留",
    "feishu_rejected": "飞书拒绝读取，请检查应用权限、表格访问授权和应用配置",
    "feishu_unavailable": "飞书服务暂时不可用，请稍后重试",
    "unsupported_source": "此知识库节点不支持接入，请选择电子表格或多维表格",
    "sheet_not_found": "找不到指定子表，请重新打开子表并复制准确链接",
    "table_not_found": "找不到指定数据表，请重新打开数据表并复制准确链接",
    "view_not_found": "找不到指定视图，请重新打开视图并复制准确链接",
    "source_selection_required": "请选择子表或视图",
    "no_source_options": "未找到可选择的子表或视图",
    "ambiguous_source": "无法确定唯一子表，请打开具体子表后复制链接",
    "worksheet_selection_required": "文件包含多个工作表，请填写工作表名称",
    "worksheet_not_found": "找不到指定工作表，请检查工作表名称",
    "permission_denied": "当前操作或来源访问权限不足，请核对系统权限与来源授权",
    "source_permission_denied": "飞书来源无访问权限，请为项目应用授予表格读取权限",
    "invalid_source_url": "请填写有效的飞书表格 HTTPS 链接",
    "invalid_headers": "未读到有效表头或列名重复，请检查表头；历史数据已保留",
    "output_headers_not_found": (
        "前100行未找到可识别的产出表头，请将表头移入前100行"
        "并检查标准字段或已确认映射；历史数据已保留"
    ),
    "ambiguous_output_headers": (
        "表头位置不明确，前100行存在多个同等有效的表头，请保留唯一表头；历史数据已保留"
    ),
    "empty_output_file": "文件为空，未找到有效表头",
    "invalid_output_headers": "缺少产出必填字段，请检查表头及字段映射；原有数据已保留",
    "missing_project_name_column": "缺少项目名称列，请检查表头及字段映射；原有数据已保留",
    "project_name_not_found": (
        "未找到项目名称与当前项目一致的记录，请核对表格及项目名称；原有数据已保留"
    ),
    "missing_work_type_column": "试标项目必须提供工作类型列，请检查表头及字段映射",
    "project_output_scope_changed": "同步期间项目已进入或离开试标阶段，请重新同步；历史数据已保留",
    "project_name_changed": "同步期间项目名称已变更，请重新同步；原有数据已保留",
    "unsupported_source_formula": (
        "此表包含跨表引用或数组公式，计算结果兼容读取未启用，请联系管理员；历史数据已保留"
    ),
    "source_formula_not_expanded": "来源公式未返回有效计算结果，已停止同步并保留历史数据",
    "calculated_source_incomplete": "公式计算结果未完整返回，已停止同步并保留历史数据",
    "calculated_source_changed": "读取期间公式计算结果发生变化，请稍后重试；历史数据已保留",
}

FORMULA_ERRORS = frozenset(
    {"#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#N/A", "#NUM!", "#ERROR!", "#SPILL!"}
)


def missing_output_required_columns(headers):
    available = set(headers)
    missing = [column for column in OUTPUT_REQUIRED_COLUMNS if column not in available]
    if not available.intersection(OUTPUT_IDENTITY_COLUMNS):
        missing.extend(OUTPUT_IDENTITY_COLUMNS)
    return missing


def validate_output_headers(headers):
    missing = missing_output_required_columns(headers)
    if missing:
        code = (
            "missing_project_name_column"
            if "项目名称" not in headers
            and "日期" in headers
            and {"工号", "人员类型"}.intersection(headers)
            else "invalid_output_headers"
        )
        raise integration.ProjectTableSourceError(code, missing_columns=missing)


def validate_output_snapshot(snapshot, kind, *, project=None):
    if is_trial_project(project) and "工作类型" not in snapshot.headers:
        raise integration.ProjectTableSourceError("missing_work_type_column")
    validate_output_headers(snapshot.headers)
    if kind != "SHEETS":
        return
    for row in snapshot.rows:
        if project is not None:
            from .output_normalization import RowError, project_row_matches, trial_row_matches

            try:
                if not project_row_matches(project, row) or not trial_row_matches(project, row):
                    continue
            except RowError:
                # The per-row normalizer records an actionable project-name error.
                continue
        for column, value in row.values.items():
            if column not in integration.OUTPUT_COLUMNS or not isinstance(value, str):
                continue
            value = value.strip()
            if value in FORMULA_ERRORS or integration.is_project_table_formula(value):
                raise integration.ProjectTableSourceError("source_formula_not_expanded")
