import { Button, Descriptions, Space, Table } from 'antd';
import { EnumTag } from '../../shared/presentation/EnumTag';
import type { SyncSchema } from './api';

type Item = SyncSchema['SyncItemOut'];
export function SyncItemTable({ items, total, page, loading, review, onPage, decide, navigate }: { items: Item[]; total: number; page: number; loading: boolean; review: boolean; onPage: (page: number) => void; decide: (item: Item, decision: 'APPLY' | 'KEEP' | 'SKIP') => void; navigate: (path: string) => void }) {
  return <Table bordered rowKey="id" dataSource={items} loading={loading} scroll={{ x: 960 }} expandable={{ rowExpandable: row => !!row.before_values || !!row.proposed_values, expandedRowRender: row => <Descriptions bordered size="small" column={2} items={(['name', 'employee_no', 'department_id', 'position_id', 'parent_id'] as const).flatMap(key => [
      { key: `before:${key}`, label: `原${({ name: '名称', employee_no: '员工编号', department_id: '部门 ID', position_id: '职位 ID', parent_id: '上级 ID' })[key]}`, children: row.before_values?.[key] ?? '—' },
      { key: `after:${key}`, label: `拟变更${({ name: '名称', employee_no: '员工编号', department_id: '部门 ID', position_id: '职位 ID', parent_id: '上级 ID' })[key]}`, children: row.proposed_values?.[key] ?? '—' },
    ])} /> }} pagination={{ current: page, pageSize: 20, total, showSizeChanger: false, onChange: onPage }} columns={[
    { title: '类型', dataIndex: 'entity_kind', render: value => ({ PERSON: '人员', DEPARTMENT: '部门', POSITION: '职位' })[value as 'PERSON' | 'DEPARTMENT' | 'POSITION'] ?? value },
    { title: '姓名 / 名称', render: (_, row) => row.target_name ?? row.proposed_values?.name ?? '范围受限' },
    { title: '员工编号', render: (_, row) => row.employee_no ?? row.proposed_values?.employee_no ?? '—' },
    { title: '分类', dataIndex: 'classification', render: value => <EnumTag domain="directoryClassification" value={value} /> },
    { title: '处理', dataIndex: 'decision', render: value => value ? <EnumTag domain="directoryDecision" value={value} /> : '未决策' },
    { title: '状态', dataIndex: 'status' }, { title: '错误提示', dataIndex: 'error_code' },
    { title: '操作', render: (_, row) => <Space wrap>{review && !row.decision && ['READY', 'CONFLICT'].includes(row.status) && <>
      {['NEW', 'CHANGED'].includes(row.classification ?? '') && row.status === 'READY' && <Button type="link" onClick={() => decide(row, 'APPLY')}>接受变更</Button>}
      {row.status !== 'CONFLICT' && <Button type="link" onClick={() => decide(row, 'KEEP')}>保留主库</Button>}
      <Button type="link" onClick={() => decide(row, 'SKIP')}>跳过</Button>
    </>}{row.target_id && <Button type="link" onClick={() => navigate(row.entity_kind === 'PERSON' ? `/people?search=${encodeURIComponent(row.employee_no ?? '')}` : '/organization')}>维护主库</Button>}</Space> },
  ]} />;
}
