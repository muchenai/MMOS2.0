import { amountAllowed } from './amountVisibility';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { useStickyStack } from '@mmos/ui';
import { Button, Checkbox, Dropdown, Input, Segmented, Space, Table, Tag, Tooltip, type TableColumnsType } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { reportApi, type WeeklyReport } from './reportApi';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { previewApi, type UnsubmittedReport } from './previewApi';
import { WeeklyAmount, WeeklyQuality } from './WeeklyCalculation';
import { WeeklyBillingHeading, WeeklyCheckedQuantity, WeeklySystemQuantity } from './WeeklyBillingQuantities';

const RETURN_KEY = 'mmos:operating-report-return';
const COLUMN_KEY = 'mmos:operating-report-columns';
const optionalColumns = [
  ['status', '状态'], ['automatic_quantity', '系统产值计费量'], ['checked_quantity', '人工核定计费量'],
  ['output_value', '产值（元）'], ['total_cost', '成本（元）'], ['profit', '利润（元）'],
  ['profit_margin', '利润率'], ['deviation', '关键偏差'], ['subsidy', '项目补贴（元）'],
  ['extra_cost', '额外成本（元）'], ['measures', '应对措施'], ['plan_quantity', '下周计划完成量'],
  ['staffing_plan', '下周上人计划'], ['remarks', '补充备注'], ['pmo_comment', 'PMO批注'],
];
function savedColumns(): string[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(COLUMN_KEY) ?? 'null');
    if (Array.isArray(value) && value.every(item => typeof item === 'string')) return value.filter(key => optionalColumns.some(([allowed]) => allowed === key));
  } catch { /* Column preferences are optional. */ }
  return optionalColumns.slice(0, 8).map(([key]) => key);
}
const PREVIEW_RETURN_KEY = 'mmos:operating-preview-page';
const statuses: Record<string, string> = { PENDING: '待重算', RUNNING: '计算中', SUCCEEDED: '已计算', FAILED: '计算失败' };
function savedState(scope: string, key = RETURN_KEY): { offset: number; search: string } {
  try {
    const raw: unknown = JSON.parse(sessionStorage.getItem(key) ?? '{}');
    if (raw && typeof raw === 'object' && 'scope' in raw && raw.scope === scope && 'offset' in raw && typeof raw.offset === 'number' && raw.offset >= 0 && 'search' in raw && typeof raw.search === 'string') return { offset: raw.offset, search: raw.search };
  } catch { /* Optional navigation state is not needed to read the report. */ }
  return { offset: 0, search: '' };
}

type ListProps = { navigate: (path: string) => void; projectId?: number; pmId?: number; start?: string; end?: string; onCountChanged?: (count: number | undefined) => void };
type Mode = 'ALL' | 'CONFIRMED' | 'UNSUBMITTED' | 'FAILED';
const statusLayers = [':scope > .weekly-list-controls'];
const queryLayers = [':scope > .weekly-report-toolbar'];

function ReportListSection({ label, children }: { label: string; children: ReactNode }) {
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, queryLayers);
  return <section ref={root} className="weekly-report-list" aria-label={label}>{children}</section>;
}

export default function WeeklyReportList(props: ListProps) {
  const scope = JSON.stringify([props.projectId, props.pmId, props.start, props.end]);
  return <ReportLists key={scope} {...props} scope={scope} />;
}

function ReportLists(props: ListProps & { scope: string }) {
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, statusLayers);
  const [submittedCount, setSubmittedCount] = useState<number>();
  const [previewCount, setPreviewCount] = useState<number>();
  const [mode, setMode] = useState<Mode>(() => { const value = new URLSearchParams(window.location.search).get('reportStatus'); return value === 'CONFIRMED' || value === 'UNSUBMITTED' || value === 'FAILED' ? value : 'ALL'; });
  const count = mode === 'ALL' ? submittedCount === undefined || previewCount === undefined ? undefined : submittedCount + previewCount : mode === 'UNSUBMITTED' ? previewCount : submittedCount;
  const { onCountChanged } = props;
  useEffect(() => { onCountChanged?.(count); }, [onCountChanged, count]);
  return <div ref={root} className="weekly-report-groups"><div className="weekly-list-controls"><Segmented<Mode> aria-label="周报状态" value={mode} onChange={setMode} options={[{ value: 'ALL', label: '全部' }, { value: 'CONFIRMED', label: '已提交' }, { value: 'UNSUBMITTED', label: '未提交' }, { value: 'FAILED', label: '数据或计算异常' }]} /></div>
    {mode !== 'UNSUBMITTED' && <ReportList key={mode} {...props} mode={mode} onCountChanged={setSubmittedCount} />}
    {(mode === 'ALL' || mode === 'UNSUBMITTED') && <UnsubmittedList {...props} mode={mode} onCountChanged={setPreviewCount} />}
  </div>;
}

function ReportList({ navigate, projectId, pmId, start, end, scope, mode, onCountChanged }: ListProps & { scope: string; mode: Mode }) {
  const [offset, setOffset] = useState(() => savedState(scope).offset);
  const [search, setSearch] = useState(() => savedState(scope).search);
  const [editing, setEditing] = useState<WeeklyReport>();
  const [selectedColumns, setSelectedColumns] = useState(savedColumns);
  function changeColumns(values: string[]) {
    setSelectedColumns(values);
    try { sessionStorage.setItem(COLUMN_KEY, JSON.stringify(values)); } catch { /* Keep in-memory preferences when storage is unavailable. */ }
  }
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => reportApi.list({ project_id: projectId, pm_id: pmId, start, end, search, has_issues: mode === 'FAILED' ? true : undefined, offset, limit: 20 }, signal), [projectId, pmId, start, end, search, offset, mode]));
  const { data, reload } = state;
  useEffect(() => { onCountChanged?.(data?.total); }, [onCountChanged, data?.total]);
  useEffect(() => {
    const close = () => setEditing(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  useEffect(() => {
    if (!data?.items.some(row => ['PENDING', 'RUNNING'].includes(row.calculation_status))) return;
    const timeout = window.setTimeout(() => { if (!document.hidden && !editing) reload(); }, 5000);
    return () => window.clearTimeout(timeout);
  }, [data, reload, editing]);
  function open(row: WeeklyReport) {
    try {
      const query = new URLSearchParams(window.location.search); query.set('tab', 'reports');
      if (projectId) query.set('project', String(projectId)); else query.delete('project');
      if (pmId) query.set('pm', String(pmId)); else query.delete('pm');
      if (start) query.set('start', start); else query.delete('start');
      if (end) query.set('end', end); else query.delete('end');
      query.set('reportStatus', mode);
      sessionStorage.setItem(RETURN_KEY, JSON.stringify({ scope, offset, search, query: `?${query}` }));
    } catch { /* Storage is an optional navigation convenience. */ }
    navigate(`/workbench/reports/${row.id}`);
  }
  const columns: TableColumnsType<WeeklyReport> = [
      { title: '项目 / PM', key: 'project', fixed: 'left', width: 180, render: (_, row) => <><Button type="link" onClick={() => open(row)}>{row.project_name}</Button><div className="weekly-note">{row.project_code} · {row.pm_name || '未指定PM'}</div></> },
      { title: '业务周', key: 'week', width: 190, render: (_, row) => `${row.week_start} 至 ${row.week_end}` },
      { title: '状态', key: 'status', width: 150, render: (_, row) => <Space wrap size={[4, 4]}><Tag color="success">已确认</Tag><Tag color={row.calculation_status === 'FAILED' ? 'error' : 'default'}>{statuses[row.calculation_status] ?? row.calculation_status}</Tag>{row.calculation_detail?.status !== 'COMPLETE' && <WeeklyQuality report={row} issues={row.issues} />}</Space> },
      { title: <WeeklyBillingHeading />, key: 'automatic_quantity', width: 150, align: 'right', render: (_, row) => <WeeklySystemQuantity report={row} /> },
      { title: <WeeklyBillingHeading manual />, key: 'checked_quantity', dataIndex: 'checked_quantity', width: 150, align: 'right', render: (_, row) => <WeeklyCheckedQuantity report={row} /> },
      { title: '产值（元）', key: 'output_value', width: 170, align: 'right', render: (_, row) => <WeeklyAmount report={row} metricKey="value" /> },
      { title: '成本（元）', key: 'total_cost', width: 170, align: 'right', render: (_, row) => <WeeklyAmount report={row} metricKey="cost" /> },
      { title: '利润（元）', key: 'profit', width: 170, align: 'right', render: (_, row) => <WeeklyAmount report={row} metricKey="profit" /> },
      { title: '利润率', key: 'profit_margin', width: 150, align: 'right', render: (_, row) => <WeeklyAmount report={row} metricKey="margin" /> },
      { title: '关键偏差', key: 'deviation', dataIndex: 'deviation', width: 180, ellipsis: true, render: value => <Tooltip title={value}>{value}</Tooltip> },
      { title: '项目补贴（元）', key: 'subsidy', dataIndex: 'subsidy', width: 180, ellipsis: true, render: (value, row) => amountAllowed(row, 'cost') ? value ?? '—' : '无权限' },
      { title: '额外成本（元）', key: 'extra_cost', dataIndex: 'extra_cost', width: 180, ellipsis: true, render: (value, row) => amountAllowed(row, 'cost') ? value ?? '—' : '无权限' },
      { title: '应对措施', key: 'measures', dataIndex: 'measures', width: 180, ellipsis: true, render: value => value ?? '—' },
      { title: '下周计划完成量', key: 'plan_quantity', dataIndex: 'plan_quantity', width: 180, ellipsis: true, render: value => value ?? '—' },
      { title: '下周上人计划', key: 'staffing_plan', dataIndex: 'staffing_plan', width: 180, ellipsis: true, render: value => value ?? '—' },
      { title: '补充备注', key: 'remarks', dataIndex: 'remarks', width: 180, ellipsis: true, render: value => value ?? '—' },
      { title: 'PMO批注', key: 'pmo_comment', dataIndex: 'pmo_comment', width: 180, ellipsis: true, render: value => value ?? '—' },
      { title: '操作', key: 'actions', fixed: 'right', width: 150, render: (_, row) => <Space size={12}><Button type="link" onClick={() => open(row)}>详情</Button>{row.can_edit && <Button type="link" onClick={() => setEditing(row)}>周补充</Button>}</Space> },
    ];
  return <ReportListSection label="详细周报">
    <div className="weekly-report-toolbar"><Space wrap><div className="weekly-list-title"><h3>已提交周报</h3><span>共 {state.data?.total ?? '—'} 份周报</span></div><Input aria-label="搜索周报项目" placeholder="项目、经理、业务周或#编号" allowClear value={search} onChange={event => { setSearch(event.target.value); setOffset(0); }} /></Space><Space><Dropdown trigger={['click']} popupRender={() => <div className="weekly-column-picker"><p>项目、业务周和操作始终显示</p><Checkbox.Group options={optionalColumns.map(([value, label]) => ({ value, label }))} value={selectedColumns} onChange={changeColumns} /></div>}><Button>显示列</Button></Dropdown><Button onClick={state.reload}>刷新周报</Button></Space></div>
    {state.data && <WeeklyRefreshWarning error={state.error} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<WeeklyReport> sticky rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 1600 }} size="small" pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20), showTotal: total => `共 ${total} 份` }} columns={columns.filter(column => ['project', 'week', 'actions'].includes(String(column.key)) || selectedColumns.includes(String(column.key)))} />}
    {editing && <WeeklySupplementDrawer key={editing.id} projectId={editing.project_id} report={editing} onClose={() => setEditing(undefined)} onSaved={() => { setEditing(undefined); state.reload(); }} />}
  </ReportListSection>;
}

function UnsubmittedList({ navigate, projectId, pmId, start, end, scope, mode, onCountChanged }: ListProps & { scope: string; mode: Mode }) {
  const [offset, setOffset] = useState(() => savedState(scope, PREVIEW_RETURN_KEY).offset);
  const [search, setSearch] = useState(() => savedState(scope, PREVIEW_RETURN_KEY).search);
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => previewApi.list({ project_id: projectId, pm_id: pmId, start, end, search, offset, limit: 20 }, signal), [projectId, pmId, start, end, search, offset]));
  useEffect(() => { onCountChanged?.(state.data?.total); }, [onCountChanged, state.data?.total]);
  function open(row: UnsubmittedReport) {
    try {
      const query = new URLSearchParams(window.location.search); query.set('tab', 'reports'); query.set('reportStatus', mode);
      if (projectId) query.set('project', String(projectId)); else query.delete('project');
      if (pmId) query.set('pm', String(pmId)); else query.delete('pm');
      if (start) query.set('start', start); else query.delete('start');
      if (end) query.set('end', end); else query.delete('end');
      sessionStorage.setItem(RETURN_KEY, JSON.stringify({ scope, offset: 0, search: '', query: `?${query}` }));
      sessionStorage.setItem(PREVIEW_RETURN_KEY, JSON.stringify({ scope, offset, search }));
    } catch { /* Optional navigation context never grants access. */ }
    navigate(`/workbench/projects/${row.project_id}/weeks/${row.week_start}`);
  }
  return <ReportListSection label="未提交项目周报">
    <div className="weekly-report-toolbar"><Space wrap><h3 style={{ margin: 0 }}>未提交项目周报</h3><Input aria-label="搜索未提交周报" placeholder="项目、经理或业务周" allowClear value={search} onChange={event => { setSearch(event.target.value); setOffset(0); }} /></Space><Button onClick={state.reload}>刷新未提交周报</Button></div>

    {state.data && <WeeklyRefreshWarning error={state.error} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<UnsubmittedReport> sticky rowKey={row => `${row.project_id}:${row.week_start}`} dataSource={state.data.items} loading={state.loading} size="small" scroll={{ x: 1600 }} pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }} columns={[
      { title: '项目 / PM', key: 'project', width: 180, fixed: 'left', render: (_, row) => <>{row.project_name}<div className="weekly-note">{row.project_code} · {row.pm_name || '未指定PM'}</div></> },
      { title: '业务周', key: 'week', width: 200, render: (_, row) => `${row.week_start} 至 ${row.week_end}` },
      { title: '纳入原因', key: 'inclusion', width: 180, render: (_, row) => <Space wrap>{row.inclusion_reasons?.map(reason => <Tag key={reason}>{reason}</Tag>)}{row.scope_issues?.map(issue => <Tooltip key={issue.code} title={issue.message}><Tag color="warning">需核对</Tag></Tooltip>)}</Space> },
      { title: '状态', key: 'status', width: 150, render: (_, row) => <Space wrap size={[4, 4]}><Tag color="warning">未提交</Tag><Tag>来源预览</Tag>{row.calculation_detail?.status !== 'COMPLETE' && <WeeklyQuality report={row} issues={row.issues} />}</Space> },
      { title: <WeeklyBillingHeading />, key: 'automatic_quantity', align: 'right', width: 150, render: (_, row) => <WeeklySystemQuantity report={row} /> },
      { title: <WeeklyBillingHeading manual />, key: 'checked_quantity', align: 'right', width: 130, render: (_, row) => <WeeklyCheckedQuantity report={{ ...row, checked_quantity: null }} /> },
      { title: '产值预览（元）', key: 'value', align: 'right', width: 170, render: (_, row) => <WeeklyAmount report={row} metricKey="value" /> },
      { title: '成本预览（元）', key: 'cost', align: 'right', width: 170, render: (_, row) => <WeeklyAmount report={row} metricKey="cost" /> },
      { title: '利润预览（元）', key: 'profit', align: 'right', width: 150, render: (_, row) => <WeeklyAmount report={row} metricKey="profit" /> },
      { title: '利润率', key: 'margin', align: 'right', width: 130, render: (_, row) => <WeeklyAmount report={row} metricKey="margin" /> },
      { title: '操作', key: 'action', fixed: 'right', width: 150, render: (_, row) => <Button type="link" onClick={() => open(row)}>查看未提交周报</Button> },
    ]} />}
  </ReportListSection>;
}
