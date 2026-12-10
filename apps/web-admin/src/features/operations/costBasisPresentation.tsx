import { Tooltip } from 'antd';
import { formatWeeklyNumber } from './weeklyCalculationModel';

type CostBasis = {
  cost_pricing_method?: string | null;
  cost_quantity_field?: string | null;
  cost_quantity?: string | null;
  cost_quantity_unit?: string | null;
  cost_unit_price?: string | null;
};

export function CostMethod({ row }: { row: CostBasis }) {
  if (row.cost_quantity_field === 'training_days') return <>按培训人天</>;
  if (row.cost_quantity_field === 'project_payment') return <>按项目归集</>;
  if (row.cost_quantity_field === 'trial_cost') return <>按来源表试标成本</>;
  const method = row.cost_pricing_method;
  if (method === null) return <>未配置，待核对</>;
  return <>{method ? ['包天', '包月'].includes(method) ? `${method}（历史小时单价）` : method : '未记录，待重算'}</>;
}

const quantitySources: Record<string, string> = {
  project_payment: '项目付款',
  trial_cost: '来源表试标成本',
  output_quantity: '产出量',
  attendance_hours: '出勤工时',
  training_days: '出勤工时',
};

export function CostQuantitySource({ row }: { row: CostBasis }) {
  return <>{quantitySources[row.cost_quantity_field ?? ''] ?? '—'}</>;
}

export function CostQuantity({ row }: { row: CostBasis }) {
  const formatted = formatWeeklyNumber(row.cost_quantity, row.cost_quantity_field === 'trial_cost' ? 'money' : 'quantity');
  return <span className="weekly-number">{formatted}{formatted !== '—' && row.cost_quantity_unit ? ` ${row.cost_quantity_unit}` : ''}</span>;
}

export function CostUnitPrice({ row }: { row: CostBasis }) {
  if (['trial_cost', 'project_payment'].includes(row.cost_quantity_field ?? '')) return <>不适用</>;
  if (row.cost_unit_price === null || row.cost_unit_price === undefined) return <>—</>;
  const unit = row.cost_quantity_unit ? ` 元/${row.cost_quantity_unit}` : ' 元';
  return <Tooltip title={`计算使用原始精度：${row.cost_unit_price}${unit}`}><span className="weekly-number">{formatWeeklyNumber(row.cost_unit_price)}{unit}</span></Tooltip>;
}
