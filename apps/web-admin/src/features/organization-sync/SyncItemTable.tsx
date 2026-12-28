import { Alert, Button, Descriptions, Space, Table, Tag, Typography } from 'antd';
import type { DescriptionsProps } from 'antd';
import { EnumTag } from '../../shared/presentation/EnumTag';
import type { SyncSchema } from './api';
import { describeSyncProblem } from './presentation';

type Item = SyncSchema['SyncItemOut'];

function buildExpandedFields(row: Item): NonNullable<DescriptionsProps['items']> {
  if (row.entity_kind === 'DEPARTMENT') {
    const proposedParent =
      row.proposed_display?.parent_name ||
      (row.error_code === 'parent_mapping_required' ? '未关联（缺少上级部门映射）' : '—');
    return [
      { key: 'before:name', label: '原部门名称', children: row.before_values?.name || row.target_name || '—' },
      { key: 'after:name', label: '拟变更部门名称', children: row.proposed_values?.name || '—' },
      { key: 'before:parent', label: '原上级部门', children: row.before_display?.parent_name || '—' },
      { key: 'after:parent', label: '拟变更上级部门', children: proposedParent },
    ];
  }
  if (row.entity_kind === 'POSITION') {
    return [
      { key: 'before:name', label: '原职位名称', children: row.before_values?.name || row.target_name || '—' },
      { key: 'after:name', label: '拟变更职位名称', children: row.proposed_values?.name || '—' },
    ];
  }
  const proposedEmployeeNo =
    row.proposed_values?.employee_no ||
    (row.error_code === 'employee_no_missing' ? '缺失（飞书未填写工号）' : '—');
  const proposedDepartment =
    row.proposed_display?.department_name ||
    (row.error_code === 'department_mapping_required'
      ? '未关联（缺少部门映射）'
      : row.error_code === 'primary_department_ambiguous'
        ? '飞书主部门不唯一'
        : '—');
  const proposedPosition =
    row.proposed_display?.position_name ||
    (row.error_code === 'position_mapping_required'
      ? '未关联（缺少职位映射）'
      : row.error_code === 'position_mapping_ambiguous'
        ? '存在多个重复职位映射'
        : '—');
  return [
    { key: 'before:name', label: '原姓名', children: row.before_values?.name || row.target_name || '—' },
    { key: 'after:name', label: '拟变更姓名', children: row.proposed_values?.name || '—' },
    { key: 'before:employee_no', label: '原员工编号', children: row.before_values?.employee_no || row.employee_no || '—' },
    { key: 'after:employee_no', label: '拟变更员工编号', children: proposedEmployeeNo },
    { key: 'before:department', label: '原所属部门', children: row.before_display?.department_name || '—' },
    { key: 'after:department', label: '拟变更所属部门', children: proposedDepartment },
    { key: 'before:position', label: '原职位', children: row.before_display?.position_name || '—' },
    { key: 'after:position', label: '拟变更职位', children: proposedPosition },
  ];
}

export function SyncItemTable({
  items,
  total,
  page,
  loading,
  review,
  onPage,
  decide,
  navigate,
}: {
  items: Item[];
  total: number;
  page: number;
  loading: boolean;
  review: boolean;
  onPage: (page: number) => void;
  decide: (item: Item, decision: 'APPLY' | 'KEEP' | 'SKIP') => void;
  navigate: (path: string) => void;
}) {
  const priority = (row: Item) => {
    if (row.status === 'FAILED' || row.status === 'CONFLICT') return 0;
    if (!row.decision && ['NEW', 'CHANGED'].includes(row.classification ?? '')) return 1;
    return 2;
  };
  return (
    <Table
      sticky
      bordered
      rowKey="id"
      dataSource={[...items].sort((a, b) => priority(a) - priority(b))}
      loading={loading}
      scroll={{ x: 760 }}
      expandable={{
        rowExpandable: row =>
          Boolean(
            row.error_code ||
              row.before_values ||
              row.proposed_values ||
              row.status === 'CONFLICT' ||
              row.status === 'FAILED',
          ),
        expandedRowRender: row => {
          const hasProblem = Boolean(row.error_code || row.status === 'CONFLICT' || row.status === 'FAILED');
          const problem = hasProblem ? describeSyncProblem(row.error_code, row.entity_kind) : null;
          return (
            <Space orientation="vertical" size="small" style={{ width: '100%' }}>
              {problem && (
                <Alert
                  type="error"
                  showIcon
                  title={`校验未通过：${problem.label}`}
                  description={`涉及字段：${problem.field}。${problem.detail}`}
                />
              )}
              <Descriptions bordered size="small" column={2} items={buildExpandedFields(row)} />
            </Space>
          );
        },
      }}
      pagination={{
        showTotal: count => `共 ${count} 项`,
        current: page,
        pageSize: 20,
        total,
        showSizeChanger: false,
        onChange: onPage,
      }}
      columns={[
        {
          title: '类型',
          dataIndex: 'entity_kind',
          width: 84,
          render: value => ({ PERSON: '人员', DEPARTMENT: '部门', POSITION: '职位' })[value as 'PERSON' | 'DEPARTMENT' | 'POSITION'] ?? value,
        },
        {
          title: '名称',
          width: 150,
          render: (_, row) => row.target_name ?? row.proposed_values?.name ?? '范围受限',
        },
        {
          title: '员工编号',
          width: 130,
          render: (_, row) => (row.entity_kind === 'PERSON' ? row.employee_no ?? row.proposed_values?.employee_no ?? '—' : '—'),
        },
        {
          title: '差异',
          width: 240,
          render: (_, row) => {
            if (row.error_code || row.status === 'CONFLICT' || row.status === 'FAILED') {
              const problem = describeSyncProblem(row.error_code, row.entity_kind);
              return (
                <Space orientation="vertical" size={2}>
                  <Tag color="error">{problem.label}</Tag>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    涉及字段：{problem.field}
                  </Typography.Text>
                </Space>
              );
            }
            return <EnumTag domain="directoryClassification" value={row.classification} />;
          },
        },
        {
          title: '处理结果',
          width: 110,
          render: (_, row) => {
            if (row.status === 'SUCCEEDED') return '导入成功';
            if (row.status === 'FAILED') return '导入失败';
            if (row.decision) return <EnumTag domain="directoryDecision" value={row.decision} />;
            return ({
              PROCESSING: '处理中',
              SKIPPED: '已跳过',
              UNKNOWN_RESULT: '结果待核实',
              PENDING: '等待处理',
              CONFLICT: '待核对',
            })[row.status as string] ?? (row.classification === 'UNCHANGED' ? '无需变更' : '待核对');
          },
        },
        {
          title: '操作',
          width: 180,
          render: (_, row) => (
            <Space wrap>
              {review && !row.decision && ['READY', 'CONFLICT'].includes(row.status) && (
                <>
                  {['NEW', 'CHANGED'].includes(row.classification ?? '') && row.status === 'READY' && (
                    <Button type="link" onClick={() => decide(row, 'APPLY')}>接受变更</Button>
                  )}
                  {row.status !== 'CONFLICT' && (
                    <Button type="link" onClick={() => decide(row, 'KEEP')}>保留主库</Button>
                  )}
                  <Button type="link" onClick={() => decide(row, 'SKIP')}>跳过</Button>
                </>
              )}
              {row.target_id && (
                <Button
                  type="link"
                  onClick={() =>
                    navigate(
                      row.entity_kind === 'PERSON'
                        ? `/people?search=${encodeURIComponent(row.employee_no ?? '')}`
                        : '/organization',
                    )
                  }
                >
                  维护主库
                </Button>
              )}
            </Space>
          ),
        },
      ]}
    />
  );
}
