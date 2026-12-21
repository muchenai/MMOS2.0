import type { CalculatedReport } from './weeklyCalculationModel';

export type BillingReport = CalculatedReport & {
  reference_unit?: string | null;
  quantity_unit?: string | null;
  checked_quantity?: string | null;
};

export function billingUnitLabel(unit?: string | null) {
  const label = unit?.trim();
  return label === '件' ? '' : label || undefined;
}

export function billingQuantityContext(report: BillingReport) {
  const detail = report.calculation_detail;
  const trial = detail?.trial_only === true;
  const costOnly = detail?.cost_only === true;
  const deferred = costOnly && detail.issues?.some(issue => issue.code === 'missing:deferred_quote');
  const referenceUnit = report.reference_unit ?? detail?.metrics.find(metric => metric.key === 'automatic_quantity')?.unit ?? '';
  const source = trial ? '试标出勤工时' : costOnly ? '出勤工时' : referenceUnit === '件' ? '有效产量' : referenceUnit === '小时' ? '结算工时' : '计价口径待确认';
  return { trial, costOnly, deferred, source, referenceUnitLabel: billingUnitLabel(referenceUnit), checkedUnitLabel: billingUnitLabel(report.quantity_unit), monthly: report.quantity_unit === '人月' };
}

export function hasCheckedQuantity(value?: string | null): value is string {
  return value !== null && value !== undefined && value.trim() !== '';
}
