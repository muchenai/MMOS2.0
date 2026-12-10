import { amountAllowed } from './amountVisibility';
import { useCallback, useContext, useEffect, useMemo, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from 'react';
import { RightOutlined } from '@ant-design/icons';
import { useStickyStack } from '@mmos/ui';
import { Button, Checkbox, ConfigProvider, Dropdown, Input, Segmented, Space, Table, Tooltip, Typography, type TableColumnsType } from 'antd';
import { PilotNavigationContext } from '../../shared/navigation/pilotNavigation';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import WeeklyGroupTotals from './WeeklyGroupTotals';
import { reportApi, type WeeklyReport } from './reportApi';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { previewApi, type UnsubmittedReport } from './previewApi';
import { WeeklyAmount, WeeklyReportStatus } from './WeeklyCalculation';
import { managerPeriodSubtotal } from './weeklyCalculationModel';
import { WeeklyBillingHeading, WeeklyCheckedQuantity, WeeklySystemQuantity } from './WeeklyBillingQuantities';

const RETURN_KEY = 'mmos:operating-report-return';
const COLUMN_KEY = 'mmos:operating-report-columns';
const weeklyCostLabel = '理论成本（元）';
const optionalColumns = [
  ['status', '状态'], ['automatic_quantity', '系统产值计费量'], ['checked_quantity', '核对有效量'],
  ['output_value', '产值（元）'], ['total_cost', weeklyCostLabel], ['profit', '利润（元）'],
  ['profit_margin', '利润率'], ['deviation', '关键偏差'], ['subsidy', '项目补贴（元）'],
  ['extra_cost', '额外成本（元）'], ['measures', '应对措施'], ['plan_quantity', '下周计划完成量'],
  ['staffing_plan', '下周上人计划'], ['remarks', '补充备注'], ['pmo_comment', 'PMO批注'],
];
const defaultColumns = optionalColumns.slice(0, 8).map(([key]) => key);

function normalizeColumns(raw: unknown, fallback: string[]): string[] {
  if (Array.isArray(raw) && raw.every(item => typeof item === 'string')) {
    return raw.filter(key => optionalColumns.some(([allowed]) => allowed === key));
  }
  return fallback;
}

function savedColumns(): string[] {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(COLUMN_KEY) ?? 'null');
    return normalizeColumns(value, defaultColumns);
  } catch { /* Column preferences are optional. */ }
  return defaultColumns;
}

function savedState(scope: string): { offset: number; search: string; expandedProjects: number[] } {
  try {
    const raw: unknown = JSON.parse(sessionStorage.getItem(RETURN_KEY) ?? '{}');
    if (raw && typeof raw === 'object' && 'scope' in raw && raw.scope === scope && 'offset' in raw && typeof raw.offset === 'number' && raw.offset >= 0 && 'search' in raw && typeof raw.search === 'string') return {
      offset: raw.offset, search: raw.search,
      expandedProjects: 'expandedProjects' in raw && Array.isArray(raw.expandedProjects) ? raw.expandedProjects.filter((id): id is number => typeof id === 'number') : [],
    };
  } catch { /* Optional navigation state is not needed to read the report. */ }
  return { offset: 0, search: '', expandedProjects: [] };
}

type ListProps = { groupId?: number; navigate: (path: string) => void; projectId?: number; pmId?: number; start?: string; end?: string; onCountChanged?: (count: number | undefined) => void };
type Mode = 'ALL' | 'CONFIRMED' | 'UNSUBMITTED' | 'FAILED';
type ReportView = 'records' | 'groups';
type PersistedReportsState = {
  view: ReportView;
  scope: string;
  mode: Mode;
  search: string;
  offset: number;
  expandedProjects: number[];
};

const VALID_MODES: readonly Mode[] = ['ALL', 'CONFIRMED', 'UNSUBMITTED', 'FAILED'];
const INITIAL_PERSISTED_REPORTS: PersistedReportsState = {
  view: 'records',
  scope: '',
  mode: 'ALL',
  search: '',
  offset: 0,
  expandedProjects: [],
};

function isMode(value: unknown): value is Mode {
  return typeof value === 'string' && (VALID_MODES as readonly string[]).includes(value);
}

function normalizePersistedReports(raw: unknown, fallback: PersistedReportsState): PersistedReportsState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Record<string, unknown>;
  const view: ReportView = candidate.view === 'records' || candidate.view === 'groups' ? candidate.view : fallback.view;
  const scope = typeof candidate.scope === 'string' ? candidate.scope : fallback.scope;
  const mode: Mode = isMode(candidate.mode) ? candidate.mode : fallback.mode;
  const search = typeof candidate.search === 'string' ? candidate.search : fallback.search;
  const offset = typeof candidate.offset === 'number' && Number.isSafeInteger(candidate.offset) && candidate.offset >= 0 ? candidate.offset : fallback.offset;
  const expandedProjects = Array.isArray(candidate.expandedProjects)
    ? candidate.expandedProjects.filter((id): id is number => typeof id === 'number' && Number.isSafeInteger(id) && id > 0)
    : fallback.expandedProjects;
  return { view, scope, mode, search, offset, expandedProjects };
}

function writeReportStatusParam(nextMode: Mode) {
  if (typeof window === 'undefined') return;
  const params = new URLSearchParams(window.location.search);
  if (nextMode === 'ALL') params.delete('reportStatus');
  else params.set('reportStatus', nextMode);
  const query = params.toString();
  const nextUrl = `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`;
  const currentUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
  if (nextUrl !== currentUrl) {
    window.history.replaceState(window.history.state, '', nextUrl);
  }
}

type ReportRow = WeeklyReport | UnsubmittedReport;
const reportRowKey = (row: ReportRow) => row.id != null ? `report-${row.id}` : `preview-${row.project_id}-${row.week_start}`;
type DisplayRow = ReportRow & { history?: DisplayRow[]; historicalPm?: 'same' | 'different' };

function isUnsubmitted(row: ReportRow) {
  return row.id == null && row.confirmation_status === 'UNSUBMITTED';
}

function sameBusinessWeek(start?: string, end?: string) {
  if (!start || !end) return false;
  // 1970-01-02 was a Friday, the first day of an MMOS business week.
  const week = (date: string) => Math.floor((Date.parse(date) / 86_400_000 - 1) / 7);
  return week(start) === week(end);
}

async function readReportPages<T>(read: (offset: number, limit: number) => Promise<{ items: T[]; total: number }>, signal: AbortSignal) {
  const rows: T[] = [];
  const limit = 100;
  while (true) {
    signal.throwIfAborted();
    const page = await read(rows.length, limit);
    rows.push(...page.items);
    if (rows.length >= page.total || page.items.length < limit) return rows;
  }
}

function arrangeWeeks(rows: ReportRow[], group: boolean): DisplayRow[] {
  const sorted = [...rows].sort((a, b) => b.week_start.localeCompare(a.week_start) || Number(isUnsubmitted(b)) - Number(isUnsubmitted(a)) || a.project_id - b.project_id);
  if (!group) return sorted;
  const projects = new Map<number, DisplayRow>();
  for (const row of sorted) {
    const latest = projects.get(row.project_id);
    if (!latest) projects.set(row.project_id, { ...row });
    else {
      const samePm = latest.pm_id != null && row.pm_id != null
        ? latest.pm_id === row.pm_id
        : latest.pm_name.trim() === row.pm_name.trim();
      (latest.history ??= []).push({ ...row, historicalPm: samePm ? 'same' : 'different' });
    }
  }
  return [...projects.values()];
}

const pageSize = 20;
const statusLayers = [':scope > .weekly-list-controls'];
const queryLayers = [':scope > .weekly-report-toolbar'];

const businessWeekColumn = {
  title: '业务周',
  key: 'week',
  width: 128,
  render: (_: unknown, { week_start, week_end }: Pick<WeeklyReport, 'week_start' | 'week_end'>) => (
    <span className="weekly-number"><time dateTime={week_start}>{week_start}</time> 至<br /><time dateTime={week_end}>{week_end}</time></span>
  ),
};

function renderOptionalText(value: string | null | undefined) {
  return <Typography.Text style={{ maxWidth: '100%' }} ellipsis={{ tooltip: value }}>{value ?? '—'}</Typography.Text>;
}

function ReportListSection({ label, children }: { label: string; children: ReactNode }) {
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, queryLayers);
  return <section ref={root} className="weekly-report-list" aria-label={label}>{children}</section>;
}

export default function WeeklyReportList(props: ListProps) {
  const scope = JSON.stringify([props.projectId, props.pmId, props.start, props.end]);
  const [persisted, setPersisted] = usePersistedState<PersistedReportsState>('workbench.reports', INITIAL_PERSISTED_REPORTS, { normalize: normalizePersistedReports });
  const setView = useCallback((nextView: ReportView) => setPersisted(prev => ({ ...prev, view: nextView })), [setPersisted]);
  const grouped = props.groupId != null || persisted.view === 'groups';
  return <ConfigProvider tooltip={{ mouseEnterDelay: 0.5 }}>
    <Segmented<ReportView> aria-label="周报视图" value={grouped ? 'groups' : 'records'} onChange={setView} options={[{ value: 'records', label: '周报明细', disabled: props.groupId != null }, { value: 'groups', label: '按周合计' }]} />
    {grouped && <p className="weekly-note">项目成本按所选期间汇总。失败试标期间由公司承担的内部成本从项目成本中扣除。</p>}
    {grouped ? <WeeklyGroupTotals key={`${scope}:${props.groupId}`} {...props} /> : <ReportLists key={scope} {...props} scope={scope} persisted={persisted} setPersisted={setPersisted} />}
  </ConfigProvider>;
}

function ReportLists(props: ListProps & { scope: string; persisted: PersistedReportsState; setPersisted: Dispatch<SetStateAction<PersistedReportsState>> }) {
  const pilotContext = useContext(PilotNavigationContext);
  const inPilot = pilotContext !== null;
  const root = useRef<HTMLDivElement>(null);
  useStickyStack(root, statusLayers);
  const { navigate, projectId, pmId, start, end, scope, onCountChanged, persisted, setPersisted } = props;
  const [mode, setMode] = useState<Mode>(() => {
    const value = new URLSearchParams(window.location.search).get('reportStatus');
    if (value === 'CONFIRMED' || value === 'UNSUBMITTED' || value === 'FAILED') return value;
    return inPilot ? persisted.mode : 'ALL';
  });
  const [offset, setOffset] = useState(() => (inPilot ? (persisted.scope === scope ? persisted.offset : 0) : savedState(scope).offset));
  const [search, setSearch] = useState(() => (inPilot ? (persisted.scope === scope ? persisted.search : '') : savedState(scope).search).trim());
  const [searchDraft, setSearchDraft] = useState(search);
  const [editing, setEditing] = useState<ReportRow>();
  const [expandedProjects, setExpandedProjects] = useState<number[]>(() => (inPilot ? (persisted.scope === scope ? persisted.expandedProjects : []) : savedState(scope).expandedProjects));
  const singleWeek = sameBusinessWeek(start, end);
  const groupWeeks = !singleWeek && (mode === 'ALL' || mode === 'CONFIRMED');
  const [persistedColumns, setPersistedColumns] = usePersistedState<string[]>('workbench.reports.columns', defaultColumns, { normalize: normalizeColumns });
  const [legacyColumns, setLegacyColumns] = useState<string[]>(savedColumns);
  const selectedColumns = inPilot ? persistedColumns : legacyColumns;
  function changeColumns(values: string[]) {
    if (inPilot) {
      setPersistedColumns(values);
    } else {
      setLegacyColumns(values);
      try { sessionStorage.setItem(COLUMN_KEY, JSON.stringify(values)); } catch { /* Keep in-memory preferences when storage is unavailable. */ }
    }
  }
  useEffect(() => {
    if (!inPilot) return;
    writeReportStatusParam(mode);
  }, [inPilot, mode]);
  const changeMode = (value: Mode) => {
    setMode(value);
    setExpandedProjects([]);
    setOffset(0);
    setEditing(undefined);
    writeReportStatusParam(value);
    setPersisted(prev => ({ ...prev, scope, mode: value, search, offset: 0, expandedProjects: [] }));
  };
  const commitSearch = useCallback((rawValue: string) => {
    const trimmed = rawValue.trim();
    if (trimmed === search) return;
    setSearch(trimmed);
    setExpandedProjects([]);
    setOffset(0);
    setPersisted(prev => ({ ...prev, scope, mode, search: trimmed, offset: 0, expandedProjects: [] }));
  }, [mode, scope, search, setPersisted]);
  useEffect(() => {
    const trimmed = searchDraft.trim();
    if (trimmed === search) return;
    const timer = window.setTimeout(() => commitSearch(trimmed), 300);
    return () => window.clearTimeout(timer);
  }, [searchDraft, search, commitSearch]);
  const changeOffset = useCallback((nextOffset: number) => {
    setOffset(nextOffset);
    setPersisted(prev => ({ ...prev, scope, offset: nextOffset }));
  }, [scope, setPersisted]);
  const toggleExpanded = (projectKey: number, currentlyExpanded: boolean) => {
    setExpandedProjects(ids => {
      const next = currentlyExpanded ? ids.filter(id => id !== projectKey) : [...ids, projectKey];
      setPersisted(prev => ({ ...prev, scope, mode, search, offset, expandedProjects: next }));
      return next;
    });
  };
  const clearFilters = () => {
    setMode('ALL');
    setSearchDraft('');
    setSearch('');
    setExpandedProjects([]);
    setOffset(0);
    setEditing(undefined);
    writeReportStatusParam('ALL');
    setPersisted(prev => ({ ...prev, scope, mode: 'ALL', search: '', offset: 0, expandedProjects: [] }));
  };
  const serverOffset = singleWeek ? offset : 0;
  const state = useWeeklyResource(useCallback(async (signal: AbortSignal): Promise<{ items: ReportRow[]; total: number }> => {
    const filters = { project_id: projectId, pm_id: pmId, start, end, search };
    const submitted = (skip: number, limit: number) => reportApi.list({ ...filters, has_issues: mode === 'FAILED' ? true : undefined, offset: skip, limit }, signal);
    const previews = (skip: number, limit: number) => previewApi.list({ ...filters, offset: skip, limit }, signal);
    if (!singleWeek) {
      // A project's latest and earlier weeks may fall on different API pages.
      const [confirmed, pending] = await Promise.all([
        mode === 'UNSUBMITTED' ? [] : readReportPages(submitted, signal),
        mode === 'UNSUBMITTED' || mode === 'ALL' ? readReportPages(previews, signal) : [],
      ]);
      const items = [...confirmed, ...pending];
      return { items, total: items.length };
    }
    if (mode === 'UNSUBMITTED') return previews(serverOffset, pageSize);
    if (mode !== 'ALL') return submitted(serverOffset, pageSize);
    const pending = await previews(serverOffset, pageSize);
    const slots = pageSize - pending.items.length;
    const confirmed = await submitted(Math.max(0, serverOffset - pending.total), Math.max(1, slots));
    return { items: [...pending.items, ...confirmed.items.slice(0, slots)], total: pending.total + confirmed.total };
  }, [projectId, pmId, start, end, search, serverOffset, mode, singleWeek]));
  const { data, reload } = state;
  const rows = useMemo(() => singleWeek ? (data?.items ?? []) as DisplayRow[] : arrangeWeeks(data?.items ?? [], groupWeeks), [data, singleWeek, groupWeeks]);
  const hasHistory = rows.some(row => row.history?.length);
  const total = singleWeek ? data?.total ?? 0 : rows.length;
  const rawPage = Math.floor(offset / pageSize) + 1;
  const currentPage = Math.min(rawPage, Math.max(1, Math.ceil(total / pageSize)));
  const clampToPage = useCallback((nextPage: number) => changeOffset((nextPage - 1) * pageSize), [changeOffset]);
  useClampPage(data ? total : undefined, rawPage, pageSize, clampToPage, data !== undefined);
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
  function open(row: ReportRow) {
    if (inPilot) {
      setPersisted(prev => ({ ...prev, scope, mode, search, offset, expandedProjects }));
    } else {
      try {
        const query = new URLSearchParams(window.location.search); query.set('tab', 'reports');
        if (projectId) query.set('project', String(projectId)); else query.delete('project');
        if (pmId) query.set('pm', String(pmId)); else query.delete('pm');
        if (start) query.set('start', start); else query.delete('start');
        if (end) query.set('end', end); else query.delete('end');
        query.set('reportStatus', mode);
        sessionStorage.setItem(RETURN_KEY, JSON.stringify({ scope, offset, search, expandedProjects, query: `?${query}` }));
      } catch { /* Storage is an optional navigation convenience. */ }
    }
    navigate(row.id != null ? `/workbench/reports/${row.id}` : `/workbench/projects/${row.project_id}/weeks/${row.week_start}`);
  }
  const hasActiveFilters = mode !== 'ALL' || search !== '';
  const columns: TableColumnsType<DisplayRow> = [
      { title: '项目 / PM', key: 'project', fixed: 'left', width: 220, render: (_, row) => {
        if (row.historicalPm === 'same') return null;
        if (row.historicalPm === 'different') return <span className="weekly-history-pm">当周 PM：{row.pm_name || '未指定'}</span>;
        const expanded = expandedProjects.includes(row.project_id);
        const pending = row.history?.filter(isUnsubmitted).length ?? 0;
        return <>
          <Tooltip title={row.project_name} trigger={['hover', 'focus']}>
            <Button className="weekly-project-link" type="link" onClick={() => open(row)}><span>{row.project_name}</span></Button>
          </Tooltip>
          <div className="weekly-note">{row.pm_name || '未指定PM'} · {row.project_code}</div>
          {row.history && <button className="weekly-history-toggle" type="button" aria-expanded={expanded} onClick={() => toggleExpanded(row.project_id, expanded)}>
            <RightOutlined aria-hidden="true" rotate={expanded ? 90 : 0} />历史 {row.history.length} 周{pending > 0 && <span> · {pending} 份未提交</span>}
          </button>}
        </>;
      } },
      businessWeekColumn,
      { title: '状态', key: 'status', width: 124, render: (_, row) => <WeeklyReportStatus report={row} submitted={row.id != null} inclusionReasons={row.id == null ? row.inclusion_reasons : undefined} /> },
      { title: <WeeklyBillingHeading />, key: 'automatic_quantity', width: 136, align: 'left', render: (_, row) => <WeeklySystemQuantity hoverNote report={row} /> },
      { title: <WeeklyBillingHeading manual />, key: 'checked_quantity', dataIndex: 'checked_quantity', width: 120, align: 'left', render: (_, row) => <WeeklyCheckedQuantity hoverNote report={row} /> },
      { title: '产值（元）', key: 'output_value', width: 140, align: 'left', render: (_, row) => <WeeklyAmount report={row} metricKey="value" /> },
      { title: weeklyCostLabel, key: 'total_cost', width: 168, align: 'left', render: (_, row) => <><WeeklyAmount report={row} metricKey="cost" /><div className="weekly-note">{managerPeriodSubtotal(row) ?? (row.id != null ? '原单整周成本' : '整周预估成本')}</div></> },
      { title: '利润（元）', key: 'profit', width: 140, align: 'left', render: (_, row) => <WeeklyAmount report={row} metricKey="profit" /> },
      { title: '利润率', key: 'profit_margin', width: 120, align: 'left', render: (_, row) => <WeeklyAmount report={row} metricKey="margin" /> },
      { title: '关键偏差', key: 'deviation', dataIndex: 'deviation', width: 180, ellipsis: { showTitle: false }, render: value => <Tooltip title={value}>{value || '—'}</Tooltip> },
      { title: '项目补贴（元）', key: 'subsidy', dataIndex: 'subsidy', width: 160, ellipsis: { showTitle: false }, render: (value, row) => renderOptionalText(amountAllowed(row, 'cost') ? value : '无权限') },
      { title: '额外成本（元）', key: 'extra_cost', dataIndex: 'extra_cost', width: 160, ellipsis: { showTitle: false }, render: (value, row) => renderOptionalText(amountAllowed(row, 'cost') ? value : '无权限') },
      { title: '应对措施', key: 'measures', dataIndex: 'measures', width: 180, ellipsis: { showTitle: false }, render: renderOptionalText },
      { title: '下周计划完成量', key: 'plan_quantity', dataIndex: 'plan_quantity', width: 160, ellipsis: { showTitle: false }, render: renderOptionalText },
      { title: '下周上人计划', key: 'staffing_plan', dataIndex: 'staffing_plan', width: 180, ellipsis: { showTitle: false }, render: renderOptionalText },
      { title: '补充备注', key: 'remarks', dataIndex: 'remarks', width: 180, ellipsis: { showTitle: false }, render: renderOptionalText },
      { title: 'PMO批注', key: 'pmo_comment', dataIndex: 'pmo_comment', width: 180, ellipsis: { showTitle: false }, render: renderOptionalText },
      { title: '操作', key: 'actions', fixed: 'right', width: 136, render: (_, row) => <Space size={12}>
        <Button type="link" onClick={() => open(row)}>详情</Button>
        {(row.id != null ? row.can_edit : row.confirmation_status === 'UNSUBMITTED' && row.can_create) &&
          <Button type="link" onClick={() => setEditing(row)}>{row.id != null ? '修改周报' : '填写周报'}</Button>}
      </Space> },
    ];
  const visibleColumns = columns.filter(column => ['project', 'week', 'actions'].includes(String(column.key)) || selectedColumns.includes(String(column.key)));
  const scrollX = visibleColumns.reduce((sum, column) => sum + (typeof column.width === 'number' ? column.width : 150), 0);
  return <div ref={root} className="weekly-report-groups"><div className="weekly-list-controls"><Segmented<Mode> aria-label="周报状态" value={mode} onChange={changeMode} options={[{ value: 'ALL', label: '全部' }, { value: 'CONFIRMED', label: '已提交' }, { value: 'UNSUBMITTED', label: '未提交' }, { value: 'FAILED', label: '数据或计算异常' }]} /></div>
    <ReportListSection label="详细周报">
    <div className="weekly-report-toolbar"><Space wrap><div className="weekly-list-title"><h3>{{ ALL: '全部周报', CONFIRMED: '已提交周报', UNSUBMITTED: '未提交周报', FAILED: '数据或计算异常周报' }[mode]}</h3><span>共 {state.data?.total ?? '—'} 份周报</span></div><Input aria-label="搜索周报项目" placeholder="项目、经理、业务周或#编号" allowClear value={searchDraft} onChange={event => setSearchDraft(event.target.value)} onClear={() => { setSearchDraft(''); commitSearch(''); }} onPressEnter={() => { const trimmed = searchDraft.trim(); setSearchDraft(trimmed); commitSearch(trimmed); }} />{hasActiveFilters && <Button onClick={clearFilters}>清除条件</Button>}</Space><Space><Dropdown trigger={['click']} popupRender={() => <div className="weekly-column-picker"><p>项目、业务周和操作始终显示</p><Checkbox.Group options={optionalColumns.map(([value, label]) => ({ value, label }))} value={selectedColumns} onChange={changeColumns} /></div>}><Button>显示列</Button></Dropdown><Button onClick={state.reload}>刷新周报</Button></Space></div>
    {state.data && <WeeklyRefreshWarning error={state.error} />}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<DisplayRow> sticky rowKey={reportRowKey} dataSource={rows}
      expandable={{ childrenColumnName: 'history', expandIcon: () => null, indentSize: 0,
        expandedRowKeys: rows.filter(row => expandedProjects.includes(row.project_id)).map(reportRowKey) }}
      rowClassName={row => row.historicalPm ? 'weekly-history-row' : ''} loading={state.loading} scroll={{ x: scrollX }} size="small" pagination={{ current: currentPage, pageSize, total, showSizeChanger: false, onChange: page => changeOffset((page - 1) * pageSize), showTotal: total => hasHistory ? `共 ${total} 个项目` : `共 ${total} 份` }} columns={visibleColumns} />}
    {editing && <WeeklySupplementDrawer
      projectId={editing.project_id} projectName={editing.project_name}
      {...(editing.id != null ? { report: editing } : { preview: editing })}
      onClose={() => setEditing(undefined)}
      onSaved={() => {
        setEditing(undefined);
        if (singleWeek && editing.id == null && mode === 'UNSUBMITTED' && offset > 0 && data?.items.length === 1) changeOffset(offset - pageSize);
        else state.reload();
      }}
    />}
    </ReportListSection>
  </div>;
}
