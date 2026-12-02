import type { AmountPermissions } from './amountVisibility';
import type { Schema } from '../projects/api';
import type { WeeklyReport } from './reportApi';

export type CalculationMetric = Schema['OperatingCalculationMetric'];
export type CalculationRow = Schema['OperatingCalculationRow'];
export type CalculationDetail = Schema['OperatingCalculationDetail'];
export type CalculatedReport = Pick<WeeklyReport, 'automatic_quantity' | 'output_value' | 'total_cost' | 'profit' | 'profit_margin' | 'calculation_detail'> & { amount_permissions?: AmountPermissions };
export const calculationDetail = (report: CalculatedReport) => report.calculation_detail;
export const managerPeriodSubtotal = (report: Pick<WeeklyReport, 'issues'>) =>
  report.issues.find(issue => issue.code === 'manager_period_subtotal')?.message;

export function formatWeeklyNumber(value: string | null | undefined, kind: 'money' | 'quantity' | 'percent' = 'money') {
  if (value === null || value === undefined || value.trim() === '') return '—';
  const number = Number(value);
  if (!Number.isFinite(number)) return '—';
  if (kind === 'percent') return `${(number * 100).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}%`;
  return number.toLocaleString('zh-CN', { minimumFractionDigits: kind === 'money' ? 2 : 0, maximumFractionDigits: kind === 'money' ? 2 : 4 });
}
