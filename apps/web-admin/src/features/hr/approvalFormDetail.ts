import type { Schema } from '../projects/api';
import { formatDateTime } from '../../shared/presentation/dateTime';

// 后端 feishu/attendance_forms.py 归一出的键；未知键按原样展示，不丢信息。
export type ApprovalFormDetail = NonNullable<Schema['ApprovalDisplayEntry']['form_detail']>;

const unitLabels: Record<string, string> = { HOUR: '小时', DAY: '天', HALF_DAY: '半天' };

const fieldLabels: Record<string, string> = {
  leave_type: '假期类型',
  overtime_type: '加班类型',
  start_at: '开始时间',
  end_at: '结束时间',
  duration: '时长',
  duration_unit: '时长单位',
  reason: '事由',
  attachment_count: '证明材料',
  detail_count: '明细段数',
  worker_count: '加班人数',
};

const countUnits: Record<string, string> = { attachment_count: '个', detail_count: '段', worker_count: '人' };

const fieldOrder = [
  'leave_type',
  'overtime_type',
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
  return detail.leave_type ?? detail.overtime_type ?? null;
}

export function formSummary(detail: ApprovalFormDetail): { kind: string; span: string } {
  const kind = [formKind(detail), formDuration(detail)].filter(Boolean).join(' · ') || '已读取申请内容';
  const start = formatDateTime(detail.start_at);
  const end = formatDateTime(detail.end_at);
  return { kind, span: start === '—' && end === '—' ? '' : `${start} ~ ${end}` };
}

export function formDetailRows(detail: ApprovalFormDetail) {
  const keys = [
    ...fieldOrder.filter(key => key in detail),
    ...Object.keys(detail).filter(key => !fieldOrder.includes(key)).sort(),
  ];
  return keys.map(key => {
    const value = key === 'duration' ? formDuration(detail) ?? detail.duration
      : key === 'duration_unit' ? unitLabels[detail[key]] ?? detail[key]
      : key === 'start_at' || key === 'end_at' ? formatDateTime(detail[key])
      : key in countUnits ? `${detail[key]} ${countUnits[key]}`
      : detail[key];
    return { key, label: formDetailLabel(key), value };
  });
}
