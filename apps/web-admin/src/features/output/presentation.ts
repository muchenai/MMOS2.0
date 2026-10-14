export const outputColumns = ['工号','日期','姓名','人员类型','项目标识','子项目标识','项目名称','子项目名称','项目角色','工作类型','出勤工时','项目结算工时','目标产量','产出量','有效产出量','被抽检量','返修量','准确率','是否审核','优秀绩效','试标成本','确认状态'];
export function outputValue(value: unknown): string { return value == null || value === '' ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value); }
export const jobStatuses: Record<string, string> = { QUEUED: '排队中', PENDING_APPROVAL: '待审核', RUNNING: '同步中', SUCCEEDED: '已完成', PARTIAL: '部分完成', FAILED: '同步失败', REJECTED: '已退回', CANCELED: '已取消' };
const errors: Record<string, string> = { invalid_date: '日期格式无效', missing_person_identity: '缺少人员标识', unknown_internal_employee: '内部工号不存在', duplicate_record: '产出记录重复', invalid_number: '数值格式无效', feishu_unavailable: '来源暂时不可用，请稍后重新同步', feishu_rejected: '来源访问被拒绝，请检查表格授权', retry_exhausted: '多次重试未完成，请检查来源后重新同步', source_changed: '来源已变更，请使用当前来源重新同步', invalid_numeric_value: '数值格式无效', ambiguous_subproject: '子项目标识不唯一', overlapping_summary_scopes: '来源汇总范围重叠' };
export function outputError(code: string): string { return code ? errors[code] || '来源记录无法处理，请核对字段或联系管理员。' : '—'; }

const outputTotalLabels: Record<string, string> = {
  attendance_hours: '出勤工时', settlement_hours: '项目结算工时', target_quantity: '目标产量',
  output_quantity: '产出量', effective_quantity: '有效产出量', inspected_quantity: '被抽检量',
  rework_quantity: '返修量', accuracy: '准确率', trial_cost: '试标成本',
};
export function outputTotalLabel(field: string): string { return outputTotalLabels[field] || '其他汇总'; }
