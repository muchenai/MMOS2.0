import { billingQuantityContext, hasCheckedQuantity, type BillingReport } from './billingQuantityModel';
import { WeeklyAmount } from './WeeklyCalculation';
import { formatWeeklyNumber } from './weeklyCalculationModel';

export function WeeklySystemQuantity({ report }: { report: BillingReport }) {
  const { referenceUnit, source, trial, costOnly } = billingQuantityContext(report);
  return <div><span className="weekly-billing-value"><WeeklyAmount report={report} metricKey="automatic_quantity" />{referenceUnit && ` ${referenceUnit}`}</span><div className="weekly-note">来源：{source}{(trial || costOnly) && ' · 产值为0'}</div></div>;
}

export function WeeklyCheckedQuantity({ report }: { report: BillingReport }) {
  const { checkedUnit, trial, costOnly } = billingQuantityContext(report);
  const checked = hasCheckedQuantity(report.checked_quantity);
  return <div><span className="weekly-number">{checked ? `${formatWeeklyNumber(report.checked_quantity, 'quantity')}${checkedUnit ? ` ${checkedUnit}` : ''}` : '未填写'}</span><div className="weekly-note">{trial ? '试标产值为0' : costOnly ? '尚未报价，产值为0' : checked ? '用于本周产值' : '采用系统统计'}</div></div>;
}

export function WeeklyBillingBasis({ report, checkedQuantity = report.checked_quantity, pending = false }: { report: BillingReport; checkedQuantity?: string | null; pending?: boolean }) {
  const { referenceUnit, checkedUnit, trial, costOnly } = billingQuantityContext(report);
  const checked = hasCheckedQuantity(checkedQuantity);
  const automaticMetric = report.calculation_detail?.metrics.find(metric => metric.key === 'automatic_quantity');
  const systemValue = automaticMetric ? automaticMetric.value ?? automaticMetric.subtotal : report.automatic_quantity;
  const value = formatWeeklyNumber(checked ? checkedQuantity : systemValue, 'quantity');
  const unit = checked ? checkedUnit : referenceUnit;
  const basis = trial ? '试标产值固定为 0' : costOnly ? '尚未报价，产值为 0' : `${checked ? '人工核定' : '系统统计'} ${value}${unit ? ` ${unit}` : ''}`;
  return <div className="weekly-billing-basis"><strong>本周产值采用：{basis}</strong>{pending && <span className="weekly-note"> · 待重算</span>}<div className="weekly-note">{!checked && automaticMetric && !automaticMetric.complete && '系统统计为已知小计，仍有来源待核对。'}</div></div>;
}

export function WeeklyBillingHeading({ manual = false }: { manual?: boolean }) {
  return <span>{manual ? '人工核定计费量' : '系统产值计费量'}</span>;
}
