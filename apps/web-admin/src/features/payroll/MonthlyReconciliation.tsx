import { useCallback } from 'react';
import { Alert, Button, Modal, Space, Table } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { monthlyTrialApi } from './monthlyTrialApi';
import { trialColumns } from './monthlyTrialColumns';
import { type OnPayrollDenied, usePayrollRead } from './monthlyTrialRequests';

const states = { NOT_SEALED: '考勤尚未确认锁定', EMPTY: '没有可对账的人员', INCOMPLETE: '有资料待补充或金额不一致', BALANCED: '全月核对一致' };

export function MonthlyReconciliation({ month, onDenied, onClose }: { month: string; onDenied: OnPayrollDenied; onClose: () => void }) {
  const result = usePayrollRead(useCallback((signal: AbortSignal) => monthlyTrialApi.reconciliation(month, signal), [month]), onDenied);
  const data = result.data;
  const rows = data ? [{ ...data.company, key: 'company' }, ...data.entities.map(group => ({ ...group, key: `entity-${group.entity_id ?? 'unassigned'}` }))] : [];
  return <Modal open title={`整月汇总核对 · ${month}`} width={1040} onCancel={onClose}
    footer={<Space><Button onClick={result.reload} disabled={result.loading}>刷新</Button><Button onClick={onClose}>关闭</Button></Space>}>
    {result.error || !data ? <ResourceState error={result.error} reload={result.reload} /> : <Space orientation="vertical" style={{ width: '100%' }}>
      <Alert type={data.state === 'BALANCED' ? 'success' : 'info'} showIcon title={states[data.state]}
        description="按整个工资月核对，不受员工编号筛选或分页影响。资料齐全后显示小计和差额。" />
      {data.notes?.map(note => <div key={note}>{note}</div>)}
      <Table size="small" rowKey="key" pagination={false} dataSource={rows} scroll={{ x: 900 }} columns={[
        { title: '核对范围', dataIndex: 'name' }, { title: '人数', dataIndex: 'people' }, { title: '资料齐全人数', dataIndex: 'ready_people' },
        { title: '待补人数', key: 'pending', render: (_, group) => group.people - group.ready_people },
        ...['AU', 'AS', 'BA', 'BB'].map(code => ({ title: trialColumns[code], key: code,
          render: (_: unknown, group: (typeof rows)[number]) => group.totals?.[code] ?? '—' })),
        { title: '核对差额', key: 'difference', render: (_, group) => group.difference ?? '—' },
      ]} />
    </Space>}
  </Modal>;
}
