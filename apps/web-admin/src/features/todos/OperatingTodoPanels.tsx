import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Button, Select, Space, Table, Tabs } from 'antd';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { operatingTodoApi } from './operatingTodoApi';
import { TODO_CHANGED, refreshTodos } from './api';
import { formatDateTime } from '../../shared/presentation/dateTime';

export function OperatingTodoPanels({ navigate, children }: { navigate: (path: string) => void; children: ReactNode }) {
  const state = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  const caps = state.data;
  const [tab, setTab] = useState('mine');
  const showOperating = !!caps?.can_view && !(caps.is_finance && !(caps.can_submit || caps.can_comment));
  return <>
    {showOperating && (caps?.can_supervise ? <Tabs activeKey={tab} onChange={setTab} items={[
      { key: 'mine', label: '我的待办', children: <OperatingIssues navigate={navigate} /> },
      { key: 'managers', label: '项目经理待办列表', children: <ManagerTodos navigate={navigate} /> },
    ]} /> : <OperatingIssues navigate={navigate} />)}
    <div hidden={showOperating && caps?.can_supervise && tab === 'managers'}>{children}</div>
  </>;
}

function useRefresh(reload: () => void) {
  useEffect(() => {
    const visible = () => { if (!document.hidden) reload(); };
    window.addEventListener(TODO_CHANGED, visible);
    window.addEventListener('focus', visible);
    const interval = window.setInterval(visible, 30000);
    return () => { window.removeEventListener(TODO_CHANGED, visible); window.removeEventListener('focus', visible); window.clearInterval(interval); };
  }, [reload]);
}

export function OperatingIssues({ navigate, pmId }: { navigate: (path: string) => void; pmId?: number }) {
  return <IssueList key={pmId ?? 'all'} navigate={navigate} pmId={pmId} />;
}

function IssueList({ navigate, pmId }: { navigate: (path: string) => void; pmId?: number }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.issues({ pm_id: pmId, offset: (page - 1) * 20, limit: 20 }, signal), [pmId, page]), { refreshOnPermissionsChanged: true });
  useRefresh(state.reload);
  const previousCount = useRef<number | undefined>(undefined);
  const count = state.data?.count;
  useEffect(() => {
    if (count === undefined) return;
    const previous = previousCount.current; previousCount.current = count;
    if (previous !== undefined && previous !== count) refreshTodos();
  }, [count]);
  return <section aria-label="经营待核对事项" style={{ marginBottom: 24, minWidth: 0 }}>
    <Space wrap style={{ marginBottom: 12 }}><h3 style={{ margin: 0 }}>经营待核对事项{state.data ? `（${state.data.count}）` : ''}</h3><Button size="small" onClick={state.reload}>刷新事项</Button></Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey="id" size="small" scroll={{ x: 760 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: '项目', dataIndex: 'project_name' }, { title: '项目经理', dataIndex: 'pm_name' }, { title: '业务周起始', dataIndex: 'week_start' },
      { title: '事项', dataIndex: 'title' }, { title: '核对原因', key: 'issues', render: (_, row) => row.issues.map(issue => issue.message).join('；') || '等待最新有效计算结果' },
      { title: '操作', key: 'action', render: (_, row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.report_id ? '查看周报' : row.can_create ? '填写本周' : '查看项目'}</Button> },
    ]} />}
  </section>;
}

function ManagerTodos({ navigate }: { navigate: (path: string) => void }) {
  const managers = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.managers(signal), []), { refreshOnPermissionsChanged: true });
  const [pmId, setPmId] = useState<number>();
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.supervision({ pm_id: pmId, offset: (page - 1) * 20, limit: 20 }, signal), [pmId, page]), { refreshOnPermissionsChanged: true });
  useRefresh(state.reload);
  return <section aria-label="项目经理待办督办">
    <Space wrap style={{ marginBottom: 16 }}><label htmlFor="operating-todo-pm">项目经理</label><Select id="operating-todo-pm" aria-label="项目经理" placeholder="全部经理" allowClear style={{ width: 220 }} loading={managers.loading} value={pmId} options={managers.data?.items.map(item => ({ value: item.pm_id, label: item.pm_name }))} onChange={value => { setPmId(value); setPage(1); }} /></Space>
    {managers.error && <ResourceState error={managers.error} reload={managers.reload} />}
    <OperatingIssues navigate={navigate} pmId={pmId} />
    <h3>项目经理业务待办</h3><p className="weekly-note">立项按原创建人、业务事项按原负责人、其他审批按当前审核归属展示。督办视图只读，操作仍须进入原业务并通过原权限校验。</p>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey="id" dataSource={state.data.items} size="small" scroll={{ x: 650 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: '项目经理', dataIndex: 'pm_name' }, { title: '事项', dataIndex: 'title' },
      { title: '类型', dataIndex: 'type', render: (value: string) => todoTypes[value] ?? '业务事项' },
      { title: '归属依据', dataIndex: 'owner_basis', render: (value: string) => ownerLabels[value] ?? '审核归属' },
      { title: '状态', dataIndex: 'status', render: (value: string) => statusLabels[value] ?? '待处理' },
      { title: '创建时间', dataIndex: 'created_at', render: formatDateTime },
    ]} />}
  </section>;
}

const ownerLabels: Record<string, string> = { ORIGINAL_CREATOR: '原创建人', ASSIGNEE: '原业务负责人', REVIEWER: '审核归属' };
const statusLabels: Record<string, string> = { EDITING: '编辑中', RETURNED: '已退回', WITHDRAWN: '已撤回待修改', SUBMITTED: '待审核', PENDING: '待审核', OPEN: '待处理' };
const todoTypes: Record<string, string> = { PROJECT_INITIATION: '立项申请', PROJECT_QUOTATION: '项目报价', PROJECT_QUOTATION_AMENDMENT: '报价变更', PROJECT_ACCEPTANCE: '项目验收', PROJECT_OUTPUT_BACKFILL: '产出补采', PROJECT_MONTHLY_ATTENDANCE: '月度出勤', STARTUP_OUTPUT: '启动产出表', STARTUP_MANAGEMENT: '启动管理表', TRIAL_REVIEW: '试标核对' };
