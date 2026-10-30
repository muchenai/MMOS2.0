import type { Schema } from '../projects/api';

export type ExplanationRow = Schema['OperatingExplanationItem'];
export type ExplanationReason = Schema['OperatingExplanationReason'];
type Topic = 'sync' | 'source' | 'pricing' | 'people' | 'calculation' | 'other';
export type ReasonGroup = { key: string; topic: Topic; label: string; title: string; advice: string; reasons: ExplanationReason[]; jobId?: number };
const topics: Record<Topic, { label: string; advice: string }> = {
  sync: { label: '同步异常', advice: '核对同步任务中的异常记录，修正源表后重新同步。' },
  source: { label: '产出来源', advice: '核对产出表绑定、字段和对应日期的记录。' },
  pricing: { label: '报价计价', advice: '在来源核对中确认有效报价、计价方式和单价。' },
  people: { label: '人员与成本', advice: '核对人员身份、岗位及对应成本标准。' },
  calculation: { label: '计算依据', advice: '查看计算详情，核对缺失的计算依据或失败原因。' },
  other: { label: '其他问题', advice: '进入来源核对，查看具体业务记录。' },
};
const titles: Record<string, string> = {
  'missing:configured_output_source': '尚未配置产出表',
  'missing:approved_quote': '缺少有效报价',
  'missing:formula_unit_price': '缺少计算单价',
  'missing:unit_price': '缺少报价单价',
  'missing:pricing_method': '未设置计价方式',
  'unknown:source_kind': '人员内外部身份未明确或存在冲突',
  'unknown:external_person_type': '外部人员计费类别未明确',
  'missing:current_role': '人员岗位未配置',
  'missing:hourly_cost': '岗位小时成本未配置',
  'missing:external_rate': '外部人员单价未配置',
  'ambiguous:external_rate': '外部人员费率存在冲突',
  'invalid:external_pricing_method': '外部成本方式无效',
  'missing:company_calendar': '公司工作日历不完整',
  'missing:monthly_days': '客户月度要求天数未配置',
  'calculation:pending': '正在计算最新数据',
  'calculation:failed': '最新数据计算失败',
  'detail:unavailable': '缺少具体原因，需要查看来源核对',
  'missing:automatic_quantity': '缺少系统产值计费量',
};
const syncErrors: Record<string, string> = {
  missing_project_name: '项目名称未填写', project_name_not_found: '项目名称不匹配',
  missing_project_name_column: '缺少项目名称列', invalid_output_headers: '表头无法识别',
  invalid_numeric_value: '数值格式异常', invalid_number: '数值格式异常',
  invalid_date: '日期格式异常', person_not_found: '工号未匹配人员主库',
  feishu_rejected: '源表访问被拒绝', feishu_unavailable: '源表暂时无法读取',
  duplicate_business_key: '存在重复或冲突记录',
};
export function reasonTopic(code: string): Topic {
  if (code === 'source_state_unverified') return 'source';
  if (['incomplete:output_date_coverage', 'incomplete:latest_output_sync'].includes(code)) return 'sync';
  const field = code.split(':')[1];
  if (['approved_quote', 'formula_unit_price', 'unit_price', 'pricing_method', 'source_quantity'].includes(field)) return 'pricing';
  if (['source_kind', 'external_person_type', 'external_pricing_method', 'current_role', 'hourly_cost', 'external_rate', 'internal_cost', 'external_cost', 'scheme_two'].includes(field)) return 'people';
  if (['configured_output_source', 'source_mapping', 'output_columns', 'output_fact', 'output_date_coverage', 'source_state_unverified'].includes(field) || code.startsWith('missing_column:')) return 'source';
  if (code.startsWith('calculation:') || ['value', 'cost', 'profit', 'margin', 'daily_value', 'daily_cost', 'daily_profit', 'automatic_quantity'].includes(field)) return 'calculation';
  return 'other';
}
export function groupReasons(reasons: ExplanationReason[]): ReasonGroup[] {
  const groups = new Map<string, ReasonGroup>();
  for (const reason of reasons) {
    if (reason.code === 'report:unsubmitted') continue;
    const topic = reasonTopic(reason.code);
    // Only combine sync failures when the API identifies the same task.
    const key = topic === 'sync' ? `sync:${reason.job_id ?? reason.code}` : topic;
    const group = groups.get(key) ?? { key, topic, ...topics[topic], title: '', reasons: [], jobId: topic === 'sync' && reason.job_id ? reason.job_id : undefined };
    group.reasons.push(reason);
    groups.set(key, group);
  }
  return [...groups.values()].map(group => {
    if (group.topic === 'calculation' && group.reasons.some(reason => reason.code.startsWith('calculation:'))) group.label = '计算状态';
    const labels = [...new Set(group.reasons.map(reason => titles[reason.code] || reason.message))];
    if (group.topic === 'sync') {
      const errors = [...new Set(group.reasons.flatMap(reason => reason.job_errors.map(error => syncErrors[error.code] || '存在异常记录')))];
      group.title = `产出同步未全部成功${errors.length ? `；任务中${errors.slice(0, 2).join('、')}${errors.length > 2 ? '等问题' : ''}` : ''}`;
    } else {
      group.title = labels.slice(0, 2).join('；') + (labels.length > 2 ? `等 ${labels.length} 项` : '');
    }
    return group;
  }).sort((a, b) => Object.keys(topics).indexOf(a.topic) - Object.keys(topics).indexOf(b.topic));
}

export function explanationJobs(reasons: ExplanationReason[]) {
  const jobs = new Map<number, { id: number; status: string | null; canView: boolean; errors: Map<string, number> }>();
  for (const reason of reasons) {
    if (!reason.job_id || reason.code === 'report:unsubmitted') continue;
    const job = jobs.get(reason.job_id) ?? { id: reason.job_id, status: reason.job_status, canView: reason.can_view_job, errors: new Map<string, number>() };
    job.canView = job.canView && reason.can_view_job;
    for (const error of reason.job_errors) job.errors.set(error.code, Math.max(job.errors.get(error.code) ?? 0, error.count));
    jobs.set(job.id, job);
  }
  return [...jobs.values()];
}
