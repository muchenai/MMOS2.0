import { Alert, Descriptions, Table, Tag } from 'antd';
import type { Schema } from '../projects/api';
import { EnumTag } from '../../shared/presentation/EnumTag';

type ManagerEntry = Schema['PersonProjectManagerEntry'];

const managerStatus = {
  CURRENT: <Tag color="green">当前</Tag>,
  HISTORICAL: <Tag>历史</Tag>,
  UNCONFIRMED: <Tag color="warning">待核实</Tag>,
};

export function PersonManagerHistory({ entries }: { entries: ManagerEntry[] }) {
  if (!entries.length) return <Alert type="info" showIcon title="暂无经理履历" />;
  return <Table<ManagerEntry>
    size="small"
    rowKey={(row, idx) => `${row.manager_name}-${row.starts_on ?? 'none'}-${row.ends_on ?? 'none'}-${row.status}-${idx ?? 0}`}
    dataSource={entries}
    pagination={{ pageSize: 10, hideOnSinglePage: true, showSizeChanger: false }}
    scroll={{ x: 700 }}
    columns={[
      { title: '项目经理', dataIndex: 'manager_name', width: 144 },
      { title: '关联项目', render: (_, row) => row.project_names.join('、') || '未记录' },
      { title: '开始日期', width: 128, render: (_, row) => row.starts_on ?? '未记录' },
      { title: '结束日期', width: 128, render: (_, row) => row.ends_on ?? (row.status === 'CURRENT' ? '至今' : '未记录') },
      { title: '状态', width: 100, render: (_, row) => managerStatus[row.status] },
    ]}
  />;
}

export function PersonProjectsPanel({ projects = [] }: { projects?: Schema['PersonProjectAssociation'][] }) {
  if (!projects.length) return <Alert type="info" showIcon title="暂无项目关联记录" />;
  return <Table<Schema['PersonProjectAssociation']> size="small" rowKey="project_id" dataSource={projects}
    pagination={false} scroll={{ x: 760 }} expandable={{ expandedRowRender: row => <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'manager', label: '项目负责人', children: row.project_manager ?? '暂无资料' },
      { key: 'line', label: '交付线归属', children: row.delivery_line ?? '待核对' },
      { key: 'line-auto', label: '交付线归属（自动）', children: row.delivery_line_auto ?? '待核对' },
      { key: 'line-backup', label: '交付线归属备用', children: row.delivery_line_backup ?? '待核对' },
      { key: 'line-note', label: '交付线归属备注', children: row.delivery_line_note ?? '暂无备注' },
      { key: 'source', label: '关联来源', children: row.source },
    ]} /> }} columns={[
      { title: '项目编号', dataIndex: 'project_code' },
      { title: '项目名称', dataIndex: 'project_name' },
      { title: '角色', dataIndex: 'roles', render: roles => roles.join('、') || '项目关联人员' },
      { title: '项目状态', dataIndex: 'project_status', render: status => status ? <EnumTag domain="project" value={status} /> : '—' },
      { title: '人员关系', dataIndex: 'membership_status', render: status => status === 'HISTORICAL' ? <Tag>历史参与</Tag> : <Tag color="green">当前关联</Tag> },
    ]} />;
}
