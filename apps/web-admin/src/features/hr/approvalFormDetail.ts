import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';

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
  target_department_raw: '目标部门（飞书原值）',
  target_position_raw: '目标职位（飞书原值）',
  target_work_location: '目标工作地点',
  effective_date: '生效日期',
  work_location_effective_date: '地点变更生效日期',
  // 转正
  organization: '所在部门',
  position: '职位',
  hire_date: '入职日期',
  expected_conversion_date: '预计转正日期',
  conversion_date: '转正日期',
  // 离职
  last_workday: '最后工作日',
  // 主库个人信息变更
  change_types: '变更项目',
  school: '毕业院校',
  major: '专业',
  education: '学历',
  graduation_month: '毕业年月',
  // 薪资变动
  change_kind: '薪资变动类型',
  work_location: '工作地点',
  probation_result: '试用期结果',
  conversion_type: '转正类型',
};

const countUnits: Record<string, string> = { attachment_count: '个', detail_count: '段', worker_count: '人' };

const dateLikeKeys = new Set([
  'start_at',
  'end_at',
  'effective_date',
  'work_location_effective_date',
  'hire_date',
  'expected_conversion_date',
  'conversion_date',
  'last_workday',
]);

const fieldOrder = [
  'application_type',
  'change_kind',
  'change_types',
  'trip_type',
  'outing_type',
  'leave_type',
  'overtime_type',
  'departure',
  'destination',
  'booking_line',
  'organization',
  'position',
  'work_location',
  'target_department_raw',
  'target_position_raw',
  'target_work_location',
  'hire_date',
  'expected_conversion_date',
  'conversion_date',
  'last_workday',
  'effective_date',
  'work_location_effective_date',
  'probation_result',
  'conversion_type',
  'school',
  'major',
  'education',
  'graduation_month',
  'date_interval',
  'start_at',
  'end_at',
  'duration',
  'reason',
  'attachment_count',
  'detail_count',
  'worker_count',
  'duration_unit',
];

export const formDetailLabel = (key: string) => fieldLabels[key] ?? key;

export function formDuration(detail: ApprovalFormDetail): string | null {
  const value = detail.duration;
  if (!value) return null;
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
    null
  );
}

function formatFieldDate(raw: string): string {
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw)) return raw;
  const formatted = formatDateTime(raw);
  return formatted === '—' ? raw : formatted;
}

export function formSummary(detail: ApprovalFormDetail): { kind: string; span: string } {
  const route = [detail.departure, detail.destination].filter(Boolean).join(' → ');
  const target = [detail.target_department_raw, detail.target_position_raw, detail.target_work_location]
    .filter(Boolean)
    .join(' · ');
  const edu = [detail.school, detail.major, detail.education].filter(Boolean).join(' · ');
  const primary = [formKind(detail), formDuration(detail)].filter(Boolean).join(' · ');
  const kind = primary || route || target || edu || detail.position || detail.reason || '已读取申请内容';
  const start = detail.start_at ? formatFieldDate(detail.start_at) : '';
  const end = detail.end_at ? formatFieldDate(detail.end_at) : '';
  const dateSpan = start || end ? `${start || '—'} ~ ${end || '—'}` : (detail.date_interval ?? '');
  const span = [route && route !== kind ? route : '', target && target !== kind ? target : '', dateSpan]
    .filter(Boolean)
    .join(' · ');
  return { kind, span };
}

export function formDetailRows(detail: ApprovalFormDetail) {
  const keys = [
    ...fieldOrder.filter(key => key in detail),
    ...Object.keys(detail).filter(key => !fieldOrder.includes(key)).sort(),
  ];
  return keys.map(key => {
    const value = key === 'duration' ? formDuration(detail) ?? detail.duration
      : key === 'duration_unit' ? unitLabels[detail[key]] ?? detail[key]
      : dateLikeKeys.has(key) ? formatFieldDate(detail[key])
      : key in countUnits ? `${detail[key]} ${countUnits[key]}`
      : detail[key];
    return { key, label: formDetailLabel(key), value };
  });
}
