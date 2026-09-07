import { Table } from 'antd';

type Boundary = {
  component: string;
  owns: string;
  forbidden: string;
};

const rows: Boundary[] = [
  { component: '领域模块', owns: '业务规则、事务、权限和权威数据', forbidden: '不得跨模块直接保存对方模型' },
  { component: 'approval', owns: '固定审批实例、任务、动作和流转记录', forbidden: '不得替代领域服务改变业务状态' },
  { component: 'assistant', owns: '基于真实用户上下文编排查询和受控操作', forbidden: '不得绕过服务、权限或审计直接写库' },
  { component: 'integration', owns: '飞书、TOS和外部系统适配', forbidden: '不得承载领域规则' },
];

const columns = [
  { dataIndex: 'component', title: '组件' },
  { dataIndex: 'owns', title: '负责' },
  { dataIndex: 'forbidden', title: '禁止' },
];

export function SystemBoundaryTable() {
  return <Table<Boundary> pagination={false} rowKey="component" dataSource={rows} columns={columns} />;
}
