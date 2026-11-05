import { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Drawer, Select, Space, Table, Tabs } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { operatingTodoApi } from './operatingTodoApi';
import { TODO_CHANGED, refreshTodos } from './api';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useTodoChoice, useTodoPageRange, useTodoPagination } from './useTodoView';
import { isOperatingAuthorityError } from '../operations/useOperatingResource';

function useRefreshingResource<T>(loader: (signal: AbortSignal) => Promise<T>, preserveDataOnReload = false) {
  const active = useRef<AbortSignal | undefined>(undefined);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    active.current = signal;
    try { return await loader(signal); }
    finally { if (active.current === signal) active.current = undefined; }
  }, [loader]), { refreshOnPermissionsChanged: true, preserveDataOnReload });
  const { reload, error } = state;
  useEffect(() => {
    const changed = () => { if (!document.hidden) reload(); };
    const poll = () => { if (!active.current && !isOperatingAuthorityError(error)) changed(); };
    window.addEventListener(TODO_CHANGED, changed);
    window.addEventListener('focus', poll);
    const interval = window.setInterval(poll, 30000);
    return () => { window.removeEventListener(TODO_CHANGED, changed); window.removeEventListener('focus', poll); window.clearInterval(interval); };
  }, [reload, error]);
  return state;
}

export function OperatingIssues({ navigate, pmId, scope = 'mine', compact = false }: { navigate: (path: string) => void; pmId?: number; scope?: 'mine' | 'supervision'; compact?: boolean }) {
  return <IssueList key={`${scope}.${pmId ?? 'all'}`} navigate={navigate} pmId={pmId} scope={scope} compact={compact} />;
}

function IssueList({ navigate, pmId, scope, compact }: { navigate: (path: string) => void; pmId?: number; scope: 'mine' | 'supervision'; compact: boolean }) {
  const [page, setPage] = useState(1);
  const paging = useTodoPagination(`operating.${scope}.${pmId ?? 'all'}`, compact);
  const offset = compact ? paging.offset : (page - 1) * 20;
  const limit = compact ? paging.pageSize : 20;
  const state = useRefreshingResource(useCallback((signal: AbortSignal) => operatingTodoApi.issues({ scope, pm_id: pmId, offset, limit }, signal), [scope, pmId, offset, limit]), compact);
  useTodoPageRange(state.data?.count, paging, compact);
  const [selectedId, setSelectedId] = useState<number>();
  const selected = state.data?.items.find(row => row.id === selectedId);
  const previousCount = useRef<number | undefined>(undefined);
  const count = state.data?.count;
  useEffect(() => {
    if (count === undefined) return;
    const previous = previousCount.current; previousCount.current = count;
    if (previous !== undefined && previous !== count) refreshTodos();
  }, [count]);
  return <section aria-label="经营待核对事项" style={compact ? undefined : { marginBottom: 24, minWidth: 0 }}>
    {compact ? <div className="todo-list-toolbar"><span>经营待核对事项{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span><Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button></div> : <Space wrap style={{ marginBottom: 12 }}><h3 style={{ margin: 0 }}>经营待核对事项{state.data ? `（${state.data.count}）` : ''}</h3><Button size="small" onClick={state.reload}>刷新事项</Button></Space>}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table className={compact ? 'todo-table' : undefined} rowKey="id" size="small" tableLayout={compact ? 'fixed' : undefined} scroll={{ x: 760 }} dataSource={state.data.items} pagination={compact ? { ...paging.pagination, total: state.data.count } : { current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
      { title: '项目', dataIndex: 'project_name', render: (value: string) => compact ? <span className="todo-subject-title" title={value}>{value}</span> : value }, { title: '项目经理', dataIndex: 'pm_name', width: compact ? 110 : undefined }, { title: '业务周起始', dataIndex: 'week_start', width: compact ? 130 : undefined },
      { title: '事项', dataIndex: 'title', width: compact ? 150 : undefined }, { title: '核对原因', key: 'issues', render: (_, row) => compact ? <div><span className="todo-reason-summary">{row.issues[0]?.message || '等待最新有效计算结果'}</span>{row.issues.length > 0 && <Button type="link" className="todo-inline-action" onClick={() => setSelectedId(row.id)}>查看 {row.issues.length} 条原因</Button>}</div> : row.issues.map(issue => issue.message).join('；') || '等待最新有效计算结果' },
      { title: '操作', key: 'action', width: compact ? 108 : undefined, render: (_, row) => <Button type="link" onClick={() => navigate(row.target_url)}>{row.report_id ? '查看周报' : row.can_create ? '填写本周' : '查看项目'}</Button> },
    ]} />}
    {compact && <Drawer title="核对原因" open={!!selected} onClose={() => setSelectedId(undefined)} size={520}><h3>{selected?.project_name}</h3><p className="todo-muted">业务周起始：{selected?.week_start}</p><ul className="todo-reason-list">{selected?.issues.map((issue, index) => <li key={`${issue.code}-${index}`}>{issue.message}</li>)}</ul>{selected && <Button type="primary" onClick={() => navigate(selected.target_url)}>{selected.report_id ? '查看周报' : selected.can_create ? '填写本周' : '查看项目'}</Button>}</Drawer>}
  </section>;
}

export function ManagerTodos({ navigate }: { navigate: (path: string) => void }) {
  const managers = useResource(useCallback((signal: AbortSignal) => operatingTodoApi.managers(signal), []), { refreshOnPermissionsChanged: true });
  if (!managers.data) return <ResourceState error={managers.error} reload={managers.reload} />;
  return <ManagerQueues navigate={navigate} managers={managers.data.items} />;
}

function ManagerQueues({ navigate, managers }: { navigate: (path: string) => void; managers: { pm_id: number; pm_name: string }[] }) {
  const [manager, setManager] = useTodoChoice('manager', '', ['', ...managers.map(item => String(item.pm_id))]);
  const [tab, setTab] = useTodoChoice('supervision', 'operating', ['operating', 'business']);
  const pmId = managers.some(item => String(item.pm_id) === manager) ? Number(manager) : undefined;
  return <section aria-label="项目经理待办督办">
    <Tabs className="todo-primary-tabs" activeKey={tab} onChange={value => setTab(value as typeof tab)} items={[{ key: 'operating', label: '经营核对' }, { key: 'business', label: '业务待办' }]} />
    <div className="todo-manager-filter"><label htmlFor="operating-todo-pm">项目经理</label><Select id="operating-todo-pm" aria-label="项目经理" placeholder="全部经理" allowClear value={pmId ? String(pmId) : undefined} options={managers.map(item => ({ value: String(item.pm_id), label: item.pm_name }))} onChange={value => setManager(value ?? '')} /><span className="todo-muted">只读督办，办理仍遵循原业务权限。</span></div>
    {tab === 'operating' ? <OperatingIssues key={pmId ?? 'all'} navigate={navigate} pmId={pmId} scope="supervision" compact /> : <ManagerBusinessList key={pmId ?? 'all'} pmId={pmId} />}
  </section>;
}

function ManagerBusinessList({ pmId }: { pmId?: number }) {
  const paging = useTodoPagination(`supervision.${pmId ?? 'all'}`);
  const { offset, pageSize, pagination } = paging;
  const state = useRefreshingResource(useCallback((signal: AbortSignal) => operatingTodoApi.supervision({ pm_id: pmId, offset, limit: pageSize }, signal), [pmId, offset, pageSize]));
  useTodoPageRange(state.data?.count, paging);
  return <><div className="todo-list-toolbar"><span>项目经理业务待办{state.data && <span className="todo-total">共 {state.data.count} 项</span>}</span><Button type="text" icon={<ReloadOutlined />} onClick={state.reload} disabled={state.loading}>刷新</Button></div>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table className="todo-table" rowKey="id" dataSource={state.data.items} size="small" scroll={{ x: 650 }} pagination={{ ...pagination, total: state.data.count }} columns={[
      { title: '项目经理', dataIndex: 'pm_name' }, { title: '事项', dataIndex: 'title' },
      { title: '类型', dataIndex: 'type', render: (value: string) => todoTypes[value] ?? '业务事项' },
      { title: '归属依据', dataIndex: 'owner_basis', render: (value: string) => ownerLabels[value] ?? '审核归属' },
      { title: '状态', dataIndex: 'status', render: (value: string) => statusLabels[value] ?? '待处理' },
      { title: '创建时间', dataIndex: 'created_at', render: formatDateTime },
    ]} />}
  </>;
}

const ownerLabels: Record<string, string> = { ORIGINAL_CREATOR: '原创建人', ASSIGNEE: '原业务负责人', REVIEWER: '审核归属' };
const statusLabels: Record<string, string> = { EDITING: '编辑中', RETURNED: '已退回', WITHDRAWN: '已撤回待修改', SUBMITTED: '待审核', PENDING: '待审核', OPEN: '待处理' };
const todoTypes: Record<string, string> = { PROJECT_INITIATION: '立项申请', PROJECT_QUOTATION: '项目报价', PROJECT_QUOTATION_AMENDMENT: '报价变更', PROJECT_ACCEPTANCE: '项目验收', PROJECT_OUTPUT_BACKFILL: '产出补采', PROJECT_MONTHLY_ATTENDANCE: '月度出勤', PM_MONTH_ATTENDANCE: '月度出勤审批', STARTUP_OUTPUT: '启动产出表', STARTUP_MANAGEMENT: '启动管理表', TRIAL_REVIEW: '试标核对' };
