import { Button, Descriptions, Space, Table, Tag } from 'antd';
import { EnumTag } from '../../shared/presentation/EnumTag';
import type { SyncSchema } from './api';

type Item = SyncSchema['SyncItemOut'];
export function SyncItemTable({ items, total, page, loading, review, onPage, decide, navigate }: { items: Item[]; total: number; page: number; loading: boolean; review: boolean; onPage: (page: number) => void; decide: (item: Item, decision: 'APPLY' | 'KEEP' | 'SKIP') => void; navigate: (path: string) => void }) {
  const priority = (row: Item) => {
    if (row.status === 'FAILED' || row.status === 'CONFLICT') return 0;
    if (!row.decision && ['NEW', 'CHANGED'].includes(row.classification ?? '')) return 1;
    return 2;
  };
  const problems: Record<string, string> = {
    employee_no_missing: '缺少工号',
    employee_no_duplicate: '工号重复',
    identity_conflict: '身份冲突',
    person_mapping_required: '人员待关联',
    department_mapping_required: '部门待关联',
    position_mapping_required: '职位待关联',
    target_invalid: '主库关联目标无效或不属于当前公司',
    primary_department_ambiguous: '飞书主部门归属不唯一',
    position_mapping_ambiguous: '职位映射存在多个重复目标',
    external_inactive: '飞书账号或人员已停用',
    approval_retry_exhausted: '重试次数已耗尽，请手动核验',
  };
  return <Table sticky bordered rowKey="id" dataSource={[...items].sort((a, b) => priority(a) - priority(b))} loading={loading} scroll={{ x: 640 }} expandable={{ rowExpandable: row => !!row.before_values || !!row.proposed_values, expandedRowRender: row => <Descriptions bordered size="small" column={2} items={(['name', 'employee_no', 'department_id', 'position_id', 'parent_id'] as const).flatMap(key => [
      { key: `before:${key}`, label: `原${({ name: '名称', employee_no: '员工编号', department_id: '部门 ID', position_id: '职位 ID', parent_id: '上级 ID' })[key]}`, children: row.before_values?.[key] ?? '—' },
      { key: `after:${key}`, label: `拟变更${({ name: '名称', employee_no: '员工编号', department_id: '部门 ID', position_id: '职位 ID', parent_id: '上级 ID' })[key]}`, children: row.proposed_values?.[key] ?? '—' },
    ])} /> }} pagination={{ showTotal: count => `共 ${count} 项`, current: page, pageSize: 20, total, showSizeChanger: false, onChange: onPage }} columns={[
    { title: '类型', dataIndex: 'entity_kind', render: value => ({ PERSON: '人员', DEPARTMENT: '部门', POSITION: '职位' })[value as 'PERSON' | 'DEPARTMENT' | 'POSITION'] ?? value },
    { title: '名称', render: (_, row) => row.target_name ?? row.proposed_values?.name ?? '范围受限' },
    { title: '员工编号', render: (_, row) => row.employee_no ?? row.proposed_values?.employee_no ?? '—' },
    { title: '差异', render: (_, row) => row.error_code
      ? <Tag color="error">{problems[row.error_code] ?? '同步校验未通过，待核对'}</Tag>
      : <EnumTag domain="directoryClassification" value={row.classification} /> },
    { title: '处理结果', render: (_, row) => {
      if (row.status === 'SUCCEEDED') return '导入成功';
      if (row.status === 'FAILED') return '导入失败';
      if (row.decision) return <EnumTag domain="directoryDecision" value={row.decision} />;
      return ({ PROCESSING: '处理中', SKIPPED: '已跳过', UNKNOWN_RESULT: '结果待核实', PENDING: '等待处理', CONFLICT: '待核对' })[row.status as string] ??
        (row.classification === 'UNCHANGED' ? '无需变更' : '待核对');
    } },
    { title: '操作', render: (_, row) => <Space wrap>{review && !row.decision && ['READY', 'CONFLICT'].includes(row.status) && <>
      {['NEW', 'CHANGED'].includes(row.classification ?? '') && row.status === 'READY' && <Button type="link" onClick={() => decide(row, 'APPLY')}>接受变更</Button>}
      {row.status !== 'CONFLICT' && <Button type="link" onClick={() => decide(row, 'KEEP')}>保留主库</Button>}
      <Button type="link" onClick={() => decide(row, 'SKIP')}>跳过</Button>
    </>}{row.target_id && <Button type="link" onClick={() => navigate(row.entity_kind === 'PERSON' ? `/people?search=${encodeURIComponent(row.employee_no ?? '')}` : '/organization')}>维护主库</Button>}</Space> },
  ]} />;
}
