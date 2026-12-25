import type { Schema } from '../projects/api';
import { formatDate, formatDateTime } from '../../shared/presentation/dateTime';

// 后端 feishu/attendance_forms.py 与 feishu/hr_approval_forms.py 归一出的键；
// 未知键按原样展示，不丢信息。
export type ApprovalFormDetail = NonNullable<Schema['ApprovalDisplayEntry']['form_detail']>;

const unitLabels: Record<string, string> = { HOUR: '小时', DAY: '天', HALF_DAY: '半天' };

const fieldLabels: Record<string, string> = {
  // 请假 / 加班 / 居家办公
  leave_type: '假期类型',
  overtime_type: '加班类型',
  outing_type: '申请类型',
  start_at: '开始时间',
  end_at: '结束时间',
  duration: '时长',
  duration_unit: '时长单位',
  reason: '事由',
  attachment_count: '证明材料',
  detail_count: '明细段数',
  worker_count: '加班人数',
  // 出差
  trip_type: '出差类型',
  date_interval: '出差日期',
  departure: '出发地',
  destination: '目的地',
  booking_line: '出行方式',
  // 岗位变动
  application_type: '变动类型',
  location_change_mode: '地点变更方向',
  current_department: '原所在部门',
  current_position: '原职位',
  current_work_location: '原工作地点',
  target_department_raw: '目标部门（飞书原值）',
  target_position_raw: '目标职位（飞书原值）',
  target_work_location: '目标工作地点',
  effective_date: '生效日期',
  work_location_effective_date: '地点变更生效日期',
  salary_effective_date: '薪资变更生效日期',
  grade_suggestion: '定级建议',
  hr_grade_suggestion: '人事定级建议',
  job_level: '评定等级',
  management_level: '管理定级',
  capability_level: '能力定级',
  hr_salary_note: '人事定薪说明',
  // 转正
  organization: '所在部门',
  position: '职位',
  hire_date: '入职日期',
  expected_conversion_date: '预计转正日期',
  conversion_date: '转正日期',
  total_score: '考核总分',
  summary: '工作总结',
  values_statement: '价值观践行',
  career_plan: '职业规划',
  // 离职
  last_workday: '最后工作日',
  handover_count: '交接人',
  // 主库个人信息变更
  change_types: '变更项目',
  school: '毕业院校',
  major: '专业',
  education: '学历',
  graduation_month: '毕业年月',
  enrollment_proof_count: '在读证明',
  emergency_relation: '紧急联系人关系',
  bank_name: '银行名称',
  bank_branch: '开户行信息',
  bank_card_pdf_count: '银行卡扫描件',
  // 薪资变动
  change_kind: '薪资变动类型',
  work_location: '工作地点',
  probation_result: '试用期结果',
  conversion_type: '转正类型',
  hr_note: '人事调薪说明',
};

const countUnits: Record<string, string> = {
  attachment_count: '个',
  detail_count: '段',
  worker_count: '人',
  handover_count: '人',
  enrollment_proof_count: '个',
  bank_card_pdf_count: '个',
};

const dateOnlyKeys = new Set([
  'effective_date',
  'work_location_effective_date',
  'salary_effective_date',
  'hire_date',
  'expected_conversion_date',
  'conversion_date',
  'last_workday',
]);

const dateLikeKeys = new Set([
  'start_at',
  'end_at',
  ...dateOnlyKeys,
  'graduation_month',
]);

const fieldOrder = [
  'application_type',
  'location_change_mode',
  'change_kind',
  'change_types',
  'trip_type',
  'outing_type',
  'leave_type',
  'overtime_type',
  'departure',
  'destination',
  'booking_line',
  'current_department',
  'current_position',
  'current_work_location',
  'organization',
  'position',
  'work_location',
  'target_department_raw',
  'target_position_raw',
  'target_work_location',
  'grade_suggestion',
  'hr_grade_suggestion',
  'job_level',
  'management_level',
  'capability_level',
  'hire_date',
  'expected_conversion_date',
  'conversion_date',
  'last_workday',
  'effective_date',
  'work_location_effective_date',
  'salary_effective_date',
  'probation_result',
  'conversion_type',
  'total_score',
  'summary',
  'values_statement',
  'career_plan',
  'school',
  'major',
  'education',
  'graduation_month',
  'enrollment_proof_count',
  'emergency_relation',
  'bank_name',
  'bank_branch',
  'bank_card_pdf_count',
  'handover_count',
  'date_interval',
  'start_at',
  'end_at',
  'duration',
  'reason',
  'hr_note',
  'hr_salary_note',
  'attachment_count',
  'detail_count',
  'worker_count',
  'duration_unit',
];

export const formDetailLabel = (key: string) => fieldLabels[key] ?? key;

export function formDuration(detail: ApprovalFormDetail): string | null {
  const value = detail.duration?.trim();
  if (!value) return null;
  if (/(小时|分钟|半天|天|h|hr|hrs|hour|hours|d|day|days)$/i.test(value)) {
    return value;
  }
  const unit = detail.duration_unit ? unitLabels[detail.duration_unit] ?? detail.duration_unit : '';
  return `${value}${unit}`;
}

export function formKind(detail: ApprovalFormDetail): string | null {
  return (
    detail.leave_type ??
    detail.overtime_type ??
    detail.trip_type ??
    detail.outing_type ??
    detail.application_type ??
    detail.change_kind ??
    detail.change_types ??
    detail.conversion_type ??
    detail.probation_result ??
    null
  );
}

function formatFieldDate(raw: string, dateOnly = false): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const formatted = dateOnly ? formatDate(raw) : formatDateTime(raw);
  return formatted === '—' ? raw : formatted;
}

export interface ApprovalFormSummary {
  /** 第一行：结构化核心信息（类型、时长、起止城市、去向、起止时间等） */
  headline: string;
  /** 第二行：次要灰色事由/说明预览（列表限制最多 2 行） */
  note: string;
  /** 悬停 Tooltip 完整正文（保留原文换行，支持滚动预览） */
  fullText: string;
  /** 兼容旧字段名 */
  kind: string;
  span: string;
}

export function formSummary(detail: ApprovalFormDetail): ApprovalFormSummary {
  const kindLabel = formKind(detail);
  const modeLabel =
    detail.location_change_mode && detail.location_change_mode !== kindLabel
      ? detail.location_change_mode
      : '';
  const durationLabel = formDuration(detail);
  const route = [detail.departure, detail.destination].filter(Boolean).join(' → ');
  const target = [detail.target_department_raw, detail.target_position_raw, detail.target_work_location]
    .filter(Boolean)
    .join(' · ');
  const currentOrg = [detail.organization, detail.position].filter(Boolean).join(' · ');
  const edu = [detail.school, detail.major, detail.education].filter(Boolean).join(' · ');
  const score = detail.total_score ? `考核 ${detail.total_score}` : '';
  const resignationDay = detail.last_workday ? `最后工作日 ${formatFieldDate(detail.last_workday, true)}` : '';
  const start = detail.start_at ? formatFieldDate(detail.start_at) : '';
  const end = detail.end_at ? formatFieldDate(detail.end_at) : '';
  const dateSpan = start || end ? `${start || '—'} ~ ${end || '—'}` : (detail.date_interval ?? '');

  const structuredParts = [
    kindLabel,
    modeLabel,
    durationLabel,
    route,
    target,
    resignationDay,
    dateSpan,
    edu,
    !route && !target ? currentOrg : '',
    score,
    !edu && detail.bank_name ? detail.bank_name : '',
  ].filter((part): part is string => Boolean(part));

  const uniqueStructured = Array.from(new Set(structuredParts));
  const narrativeRaw = [detail.reason, detail.hr_note, detail.hr_salary_note, detail.summary]
    .map(text => text?.trim() ?? '')
    .filter(Boolean);
  const uniqueNarrative = Array.from(new Set(narrativeRaw));

  const headline = uniqueStructured.join(' · ') || (uniqueNarrative.length > 0 ? '申请事由' : '已读取申请内容');
  const fullNote = uniqueNarrative.join('\n');
  const note = fullNote.replace(/\s+/g, ' ').trim();
  const fullText = [uniqueStructured.join(' · '), fullNote].filter(Boolean).join('\n');

  return {
    headline,
    note,
    fullText,
    kind: headline,
    span: note,
  };
}

export function formDetailRows(detail: ApprovalFormDetail) {
  const hideDurationUnit = Boolean(detail.duration);
  const keys = [
    ...fieldOrder.filter(key => key in detail),
    ...Object.keys(detail).filter(key => !fieldOrder.includes(key)).sort(),
  ].filter(key => !(hideDurationUnit && key === 'duration_unit'));
  return keys.map(key => {
    const value = key === 'duration' ? formDuration(detail) ?? detail.duration
      : key === 'duration_unit' ? unitLabels[detail[key]] ?? detail[key]
      : dateLikeKeys.has(key) ? formatFieldDate(detail[key], dateOnlyKeys.has(key))
      : key in countUnits ? `${detail[key]} ${countUnits[key]}`
      : detail[key];
    return { key, label: formDetailLabel(key), value };
  });
}
