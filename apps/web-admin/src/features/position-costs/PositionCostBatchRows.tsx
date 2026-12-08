import { Input, Select, Table } from 'antd';
import type { Schema } from '../projects/api';
import { operationLabel } from './labels';
export function PositionCostBatchRows({ commands, disabled, onChange, names = {} }: { commands: Schema['PositionCostEnvelopeCommand'][]; disabled: boolean; onChange: (index: number, command: Schema['PositionCostEnvelopeCommand']) => void; names?: Record<number, string> }) {
  return <Table rowKey={row => `${row.position_id}-${row.month}`} size="small" pagination={false} scroll={{ x: 700 }} dataSource={commands} columns={[
    { title: '岗位', dataIndex: 'position_id', render: id => names[id] ?? `岗位 ${id}` }, { title: '月份', dataIndex: 'month' }, { title: '操作', dataIndex: 'operation', render: operationLabel },
    { title: '日成本', render: (_, row, index) => <Input aria-label={`岗位${row.position_id} ${row.month} 日成本`} disabled={disabled} value={row.daily_cost ?? ''} onChange={event => onChange(index, { ...row, daily_cost: event.target.value })} /> },
    { title: '调整方式', render: (_, row, index) => <Select aria-label={`岗位${row.position_id} ${row.month} 调整方式`} disabled={disabled} value={row.mode || undefined} style={{ width: '100%' }} onChange={mode => onChange(index, { ...row, mode })} options={[{ value: 'FORWARD', label: '从某月起调整' }, { value: 'MONTH_ONLY', label: '仅调整某个月' }]} /> },
  ]} />;
}
