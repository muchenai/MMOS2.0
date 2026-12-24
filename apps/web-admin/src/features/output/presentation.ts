import type { Schema } from "../projects/api";
export const outputColumns = ['工号','日期','姓名','人员类型','项目标识','子项目标识','项目名称','子项目名称','项目角色','工作类型','备注','特殊人员备注','出勤工时','项目结算工时','目标产量','产出量','有效产出量','被抽检量','返修量','准确率','是否审核','优秀绩效','试标成本','确认状态'];
export function outputValue(value: unknown): string { return value == null || value === '' ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value); }
export const jobStatuses: Record<string, string> = { QUEUED: '排队中', PENDING_APPROVAL: '待审核', RUNNING: '同步中', SUCCEEDED: '已完成', PARTIAL: '部分完成', FAILED: '同步失败', REJECTED: '已退回', CANCELED: '已取消' };
const errors: Record<string, string> = {
  feishu_app_not_configured: '项目飞书应用未配置，请联系管理员完成配置后重新同步', feishu_credentials_invalid: '项目飞书应用凭据无效，请联系管理员更新凭据后重新同步', permission_denied: '当前操作或来源访问权限不足，请核对系统权限与来源授权', source_permission_denied: '飞书来源授权不足，请检查应用权限与表格授权后重新同步', feishu_rate_limited: '飞书请求频率受限，请等待重试或稍后重新同步',
  invalid_date: '日期格式无效', missing_person_identity: '缺少人员标识', unknown_internal_employee: '内部工号不存在', duplicate_record: '产出记录重复', invalid_number: '数值格式无效', feishu_unavailable: '来源暂时不可用，请稍后重新同步', feishu_rejected: '来源访问被拒绝，请检查表格授权', retry_exhausted: '多次重试未完成，请检查来源后重新同步', source_changed: '来源已变更，请使用当前来源重新同步', invalid_numeric_value: '数值格式无效', ambiguous_subproject: '子项目标识不唯一', overlapping_summary_scopes: '来源汇总范围重叠', source_formula_not_expanded: '公式未返回计算结果，已停止同步并保留历史记录，请检查源表。', invalid_output_headers: '未识别到日期或人员标识列，已停止同步，请检查表头和字段映射。',
  empty_output_file: '文件为空，未找到有效表头',
  output_headers_not_found: '前100行未找到可识别的产出表头，请将表头移入前100行并检查标准字段或已确认映射；历史数据已保留',
  ambiguous_output_headers: '表头位置不明确，前100行存在多个同等有效的表头，请保留唯一表头；历史数据已保留',
  invalid_headers: '未读到有效表头或列名重复，请检查表头；历史数据已保留',
  invalid_field_mapping: '字段映射无效，请检查来源列和标准字段映射；原有数据已保留',
  source_validation_failed: '来源暂时无法完成校验，请检查访问权限和表格结构',
  row_errors: '存在数据行校验异常',
  upstream_timeout: '上游同步响应超时',
  SYNC_FAILED: '同步处理异常',
};

const rowErrors: Record<string, string> = {
  invalid_text: '字段值无法识别为文本',
  text_too_long: '字段文本超过允许长度',
  project_mismatch: '项目标识与当前项目不一致',
  subproject_mismatch: '子项目标识不属于当前项目',
  unknown_hierarchy: '无法识别记录层级',
  missing_record_key: '来源记录缺少多维表格记录 ID',
  person_type_unknown: '人员类型未登记，请核对源表填写值或联系管理员配置人员类型。',
  person_type_disabled: '人员类型已停用，请核对源表填写值或联系管理员确认可用类型。',
  external_identity_reconciliation_required: '已拆分人员的源表明细发生变化，无法自动确定归属；旧产出已保留，请联系外部人员管理员核对后再同步。',
  unsupported_source_formula: '计算结果兼容读取未启用，请联系管理员；历史数据已保留。',
  calculated_source_incomplete: '公式计算结果未完整返回，已停止同步并保留历史记录。',
  calculated_source_changed: '读取期间公式计算结果发生变化，将有限重试；历史记录已保留。',
  missing_project_name_column: '缺少项目名称列，请检查表头和字段映射，历史产出已保留',
  missing_project_name: '项目名称为空，请填写或选择本行所属项目',
  invalid_project_name: '项目名称无法识别，请使用文本或单选项目名称，不支持多选或仅选项编号',
  project_name_not_found: '未找到与当前项目名称一致的记录，请核对绑定的表格和项目名称，历史产出已保留',
  missing_work_type_column: '试标项目必须提供工作类型列，请检查表头和字段映射',
  project_output_scope_changed: '同步期间项目试标阶段已变化，请重新同步，历史产出已保留',
  project_name_changed: '同步期间项目名称已变更，请重新同步，历史产出已保留',
  person_not_found: '工号未匹配人员主库，请核对工号或补齐人员资料',
  unidentified_person: '无法识别人员，请填写工号；外部人员需明确人员类型和姓名',
  missing_person_name: '姓名为空，请补齐姓名',
  missing_work_type: '工作类型为空，请按文档规定补齐工作类型',
  invalid_work_type: '工作类型不在文档规定范围内，请修正工作类型',
  missing_attendance_hours: '出勤工时为空，请补齐大于 0 的出勤工时',
  non_positive_attendance_hours: '出勤工时必须大于 0，请修正出勤工时',
  identity_type_conflict: '人员类型与已有身份冲突，或保留的历史身份无法唯一确定；请核对源表中的工号、姓名及人员类型后重新同步。',
  duplicate_business_key: '同组记录内容完全相同、来源标识冲突或含异常字段，请在源表核对；内容可区分的同人同日多条产出允许同步',
  row_reconciliation_unverified: '无法核实多条明细的新旧替换关系，已停止本次同步并保留旧记录；请核对完整原始来源，若修改过日期，请将新旧日期都纳入同步范围后重试。',
};
export function outputError(code: string): string { return code ? rowErrors[code] || errors[code] || `来源处理异常，请联系管理员核查任务记录（${code}）。` : '—'; }
export function outputSyncErrorLabel(code: string): string {
  const normalized = code.trim();
  if (!normalized) return '';
  return rowErrors[normalized] || errors[normalized] || (/[\u4e00-\u9fa5]/.test(normalized) ? normalized : '同步处理异常');
}

const outputTotalLabels: Record<string, string> = {
  attendance_hours: '出勤工时', settlement_hours: '项目结算工时', target_quantity: '目标产量',
  output_quantity: '产出量', effective_quantity: '有效产出量', inspected_quantity: '被抽检量',
  rework_quantity: '返修量', accuracy: '准确率', trial_cost: '试标成本',
};
export function outputTotalLabel(field: string): string { return outputTotalLabels[field] || '其他汇总'; }

export function outputJobStatus(job: Schema["OutputJobOut"]): string {
  if (["QUEUED", "RUNNING"].includes(job.status)) {
    const waiting: Record<string, string> = { queued: "排队中", retry_wait: "等待重试", dispatch_retry: "等待重新派发", stalled: "执行停滞，等待恢复" };
    if (job.waiting_reason && waiting[job.waiting_reason]) return waiting[job.waiting_reason];
  }
  return jobStatuses[job.status] || job.status;
}
const runtimeIssues: Record<string, string> = {
  worker_unavailable: "同步执行服务不可用，请检查服务运行状态",
  queue_backlog: "同步队列积压，请检查任务消费能力",
  stalled_jobs: "同步任务长时间未推进，请检查执行服务",
  repeated_source_failure: "当前来源连续同步失败，请查看失败任务的具体原因",
  project_app_not_configured: "项目飞书应用未配置，请补齐应用配置",
};
export function outputRuntimeIssues(health?: Schema["OutputRuntimeHealth"] | null): string[] {
  return [...new Map((health?.issues || []).filter(issue => issue.count > 0).map(issue => [issue.code, issue])).values()]
    .map(issue => `${runtimeIssues[issue.code] || `运行异常（${issue.code}）`}（${issue.count}）`);
}

export function outputSourceError(message: string): string { return rowErrors[message] || errors[message] || message; }
