import { metricPermitted } from '../operations/amountVisibility';
import type { Schema } from './api';

type Metric = Schema['ProjectCostMetric'];
export type CostCompositionSlice = {
  key: string;
  label: string;
  value: number;
  percentage: number;
  color: string;
};

export const costCategories = [
  { key: 'internal_cost', label: '内部出勤成本', color: '#3579F6', basis: '2026 年 12 月起，按人员成本级别和业务当月有效日价核算；此前按岗位取价。培训按培训人天成本计算。' },
  { key: 'external_cost', label: '外部成本', color: '#24A6AE', basis: '外部产出对应的计时或计件成本' },
  { key: 'subsidy', label: '项目补贴', color: '#7A6DD0', basis: '来自经营周报；非整周期间按公司工作日分摊' },
  { key: 'extra_cost', label: '额外成本', color: '#D59A32', basis: '来自经营周报；非整周期间按公司工作日分摊' },
];

function cents(metric: Metric | undefined) {
  if (!metric?.complete || !metricPermitted(metric) || metric.value == null || !/^\d+(?:\.\d{1,2})?$/.test(metric.value)) return null;
  const value = Math.round(Number(metric.value) * 100);
  return Number.isSafeInteger(value) ? value : null;
}

/** Only additive, fully known amounts can produce a reliable share. */
export function costComposition(total?: Metric, components?: Record<string, Metric | undefined>): CostCompositionSlice[] {
  const totalCents = cents(total);
  const values = costCategories.map(category => cents(components?.[category.key]));
  if (totalCents == null || totalCents <= 0 || values.some(value => value == null)) return [];
  const sum = values.reduce<number>((amount, value) => amount + (value ?? 0), 0);
  if (sum !== totalCents) return [];
  return costCategories.map((category, index) => ({
    ...category,
    value: values[index]! / 100,
    percentage: values[index]! / totalCents * 100,
  }));
}
