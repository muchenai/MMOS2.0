import { useCallback } from 'react';
import { Table, Tooltip } from 'antd';
import { readPersonValues, type ValueSource } from './personMoneyApi';
import type { LoadMoneyRows } from './personMoney';
import { operatingAmount } from '../operations/amountDisplay';
import { PersonMoneyTable } from './PersonMoneyTable';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';

function ValueTable({ rows }: { rows: ValueSource[] }) {
  const piecework = (row: ValueSource) => ['计件', 'PIECEWORK'].includes(row.method);
  const timeBased = (row: ValueSource) => ['计时', '包时', '包天', '包月', 'HOURLY', 'DAILY', 'MONTHLY'].includes(row.method);
  return <Table rowKey="source_id" size="small" dataSource={rows} pagination={{ pageSize: 10, hideOnSinglePage: true }}
    locale={{ emptyText: '该日期范围内暂无逐行产值明细' }} columns={[
      { title: '日期', dataIndex: 'date', width: 104 },
      { title: '工作类型', dataIndex: 'work_type', width: 112 },
      { title: '有效产量', width: 84, hidden: !rows.some(piecework), render: (_, row) => piecework(row) ? row.quantity ?? '—' : '—' },
      { title: '结算工时', width: 84, hidden: !rows.some(timeBased), render: (_, row) => timeBased(row) ? row.settlement_hours ?? '—' : '—' },
      { title: <Tooltip title="含税单价" mouseEnterDelay={0.5} trigger={['hover', 'focus']}><span tabIndex={0}>计价单价（元）</span></Tooltip>,
        dataIndex: 'unit_price', width: 120, render: value => value == null ? '—' : Number(value).toFixed(3) },
      { title: <Tooltip title="不含税行产值" mouseEnterDelay={0.5} trigger={['hover', 'focus']}><span tabIndex={0}>行产值（元）</span></Tooltip>,
        dataIndex: 'value', render: value => operatingAmount(value) },
    ]} />;
}

type PeriodProps = { projectId: number; from: string; to: string; loadOther?: LoadMoneyRows };


export function ProjectPersonValueDetails({ projectId, from, to, loadOther }: PeriodProps) {
  const state = useResource(useCallback((signal: AbortSignal) => readPersonValues(projectId, from, to, signal), [projectId, from, to]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    {state.data.adjusted > 0 && <p>所选期间有 {state.data.adjusted} 个业务周按核对有效量计算产值。周级金额未分摊到个人，人员金额仅汇总可归属的行产值。</p>}
    {state.data.unavailable > 0 && <p>{state.data.unavailable} 个业务周缺少可用明细，人员汇总仅覆盖已返回的记录。</p>}
    <PersonMoneyTable loadOther={loadOther} rows={state.data.rows} metric="产值" details={rows => <ValueTable rows={rows} />} />
  </>;
}
