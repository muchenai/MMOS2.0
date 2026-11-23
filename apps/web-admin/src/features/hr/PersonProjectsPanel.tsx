import { Alert, Descriptions, Table, Tag } from 'antd';
import type { Schema } from '../projects/api';

export function PersonProjectsPanel({ projects = [] }: { projects?: Schema['PersonProjectAssociation'][] }) {
  if (!projects.length) return <Alert type="info" showIcon title="暂无项目关联记录" />;
  return <Table<Schema['PersonProjectAssociation']> size="small" rowKey="project_id" dataSource={projects}
    pagination={false} scroll={{ x: 760 }} expandable={{ expandedRowRender: row => <Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: 'manager', label: '项目负责人', children: row.project_manager ?? '暂无资料' },
      { key: 'line', label: '交付线归属', children: row.delivery_line ?? '待核对' },
      { key: 'source', label: '关联来源', children: row.source },
    ]} /> }} columns={[
      { title: '项目编号', dataIndex: 'project_code' },
      { title: '项目名称', dataIndex: 'project_name' },
      { title: '角色', dataIndex: 'roles', render: roles => roles.join('、') || '项目关联人员' },
      { title: '项目状态', dataIndex: 'project_status' },
      { title: '人员关系', dataIndex: 'membership_status', render: status => status === 'HISTORICAL' ? <Tag>历史参与</Tag> : <Tag color="green">当前关联</Tag> },
    ]} />;
}
