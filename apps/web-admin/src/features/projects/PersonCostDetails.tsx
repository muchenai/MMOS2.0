import { Table } from 'antd';
import type { readPersonCosts } from './personMoneyApi';
import type { LoadMoneyRows } from './personMoney';
import { operatingAmount } from '../operations/amountDisplay';
import { operatingIssueLabel } from '../operations/issueLabels';
import { CostMethod, CostUnitPrice } from '../operations/costBasisPresentation';
import { formatWeeklyNumber } from '../operations/weeklyCalculationModel';
import type { Schema } from './api';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';
import { PersonMoneyTable } from './PersonMoneyTable';

type Line = Schema['ProjectCostLine'];

export function PersonCostDetails({ load, loadOther }: { load: () => ReturnType<typeof readPersonCosts>; loadOther?: LoadMoneyRows }) {
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <PersonMoneyTable loadOther={loadOther} rows={state.data} metric="成本" details={rows => <Table<Line> size="small" rowKey="id" dataSource={rows}
    pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[
        { title: '日期', dataIndex: 'work_date', width: 94 },
        { title: '成本金额（元）', dataIndex: 'amount', width: 102, render: operatingAmount },
        { title: '公司职位', dataIndex: 'position_name', width: 92, render: value => value || '—' },
        { title: '成本标签', dataIndex: 'cost_label', width: 94, hidden: !rows.some(row => row.cost_label || row.issues.includes('missing:monthly_cost_label') || row.issues.includes('missing:monthly_cost_rate')), render: value => value || '—' },
        { title: '类别', dataIndex: 'source_kind', width: 56, render: value => value === 'internal' ? '内部' : value === 'external' ? '外部' : '未明确' },
        { title: '成本结算方式', key: 'cost_method', width: 96, render: (_, row) => <CostMethod row={row} /> },
        { title: '出勤工时', dataIndex: 'attendance_hours', width: 76, render: (hours: Line['attendance_hours']) => {
          const value = formatWeeklyNumber(hours, 'quantity');
          return value === '—' ? value : value + ' 小时';
        } },
        { title: '成本单价', key: 'cost_unit_price', width: 120, render: (_, row) => <CostUnitPrice row={row} /> },
        { title: '成本生效月份', dataIndex: 'cost_month', width: 96, render: value => value || '—' },
        { title: '附加试标费用（已含）', dataIndex: 'additional_trial_cost', hidden: !rows.some(row => Number(row.additional_trial_cost)), render: operatingAmount },
        { title: '来源', key: 'source', width: 114, render: (_, row) => <span>产出记录 #{row.id}</span> },
        { title: '核对情况', dataIndex: 'issues', minWidth: 84, render: (issues: string[]) => issues.length ? issues.map(operatingIssueLabel).join('；') : '无缺项' },
      ]} /> } />;
}
