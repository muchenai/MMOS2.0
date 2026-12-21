import { Tooltip } from 'antd';
import type { ReactNode } from 'react';
import { billingQuantityContext, hasCheckedQuantity, type BillingReport } from './billingQuantityModel';
import { WeeklyAmount } from './WeeklyCalculation';
import { formatWeeklyNumber } from './weeklyCalculationModel';

type QuantityProps = { report: BillingReport; hoverNote?: boolean };

function QuantityDisplay({ children, className, note, hoverNote }: { children: ReactNode; className: string; note: string; hoverNote?: boolean }) {
  const value = <span className={className} tabIndex={hoverNote ? 0 : undefined}>{children}</span>;
  if (hoverNote) return <Tooltip title={note} trigger={['hover', 'focus']}>{value}</Tooltip>;
  return <div>{value}<div className="weekly-note">{note}</div></div>;
}

export function WeeklySystemQuantity({ report, hoverNote }: QuantityProps) {
  const { referenceUnitLabel, source, trial, costOnly, deferred } = billingQuantityContext(report);
  const automaticMetric = report.calculation_detail?.metrics.find(metric => metric.key === 'automatic_quantity');
  const rawValue = automaticMetric ? automaticMetric.value ?? automaticMetric.subtotal : report.automatic_quantity;
  const hasValue = formatWeeklyNumber(rawValue, 'quantity') !== '—';
  const note = `来源：${source}${deferred ? ' · 待补报价' : trial || costOnly ? ' · 产值为0' : ''}`;
  return <QuantityDisplay className="weekly-billing-value" note={note} hoverNote={hoverNote}><WeeklyAmount report={report} metricKey="automatic_quantity" />{hasValue && referenceUnitLabel && ` ${referenceUnitLabel}`}</QuantityDisplay>;
}

export function WeeklyCheckedQuantity({ report, hoverNote }: QuantityProps) {
  const { checkedUnitLabel, trial, costOnly, deferred } = billingQuantityContext(report);
  const checked = hasCheckedQuantity(report.checked_quantity);
  const note = deferred ? '待补报价' : trial ? '试标产值为0' : costOnly ? '尚未报价，产值为0' : checked ? '用于本周产值' : '采用系统统计';
  return <QuantityDisplay className="weekly-number" note={note} hoverNote={hoverNote}>{checked ? `${formatWeeklyNumber(report.checked_quantity, 'quantity')}${checkedUnitLabel ? ` ${checkedUnitLabel}` : ''}` : '未填写'}</QuantityDisplay>;
}

export function WeeklyBillingBasis({ report, checkedQuantity = report.checked_quantity, pending = false }: { report: BillingReport; checkedQuantity?: string | null; pending?: boolean }) {
  const { referenceUnitLabel, checkedUnitLabel, trial, costOnly, deferred } = billingQuantityContext(report);
  const checked = hasCheckedQuantity(checkedQuantity);
  const automaticMetric = report.calculation_detail?.metrics.find(metric => metric.key === 'automatic_quantity');
  const systemValue = automaticMetric ? automaticMetric.value ?? automaticMetric.subtotal : report.automatic_quantity;
  const value = formatWeeklyNumber(checked ? checkedQuantity : systemValue, 'quantity');
  const unit = checked ? checkedUnitLabel : referenceUnitLabel;
  const displayed = value === '—' ? value : `${value}${unit ? ` ${unit}` : ''}`;
  const basis = deferred ? '待补报价（暂未核算产值）' : trial ? '试标产值固定为 0' : costOnly ? '尚未报价，产值为 0' : `${checked ? '人工核定' : '系统统计'} ${displayed}`;
  return <div className="weekly-billing-basis"><strong>本周产值采用：{basis}</strong>{pending && <span className="weekly-note"> · 待重算</span>}<div className="weekly-note">{!checked && automaticMetric && !automaticMetric.complete && '系统统计为已知小计，仍有来源待核对。'}</div></div>;
}

export function WeeklyBillingHeading({ manual = false }: { manual?: boolean }) {
  return <span>{manual ? '核对有效量' : '系统产值计费量'}</span>;
}
