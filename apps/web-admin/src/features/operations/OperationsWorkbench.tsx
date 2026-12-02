import { financeAllowed } from "../../shared/finance/fieldAccess";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, DatePicker, Select, Tabs, TreeSelect } from 'antd';
import dayjs from 'dayjs';
import { PageState, useStickyStack } from '@mmos/ui';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { dashboardApi, type DashboardQuery } from './dashboardApi';
import { OperatingDashboard } from './OperatingDashboard';
import { managerOptions } from './projectManagers';
import WeeklyReportList from './WeeklyReportList';
import WeeklyReportDetail from './WeeklyReportDetail';
import WeeklyReportPreview from './WeeklyReportPreview';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import { CashJournalPage } from './CashJournalPage';
import { OperationsWorkbenchLoadingState } from './OperationsWorkbenchLoadingState';
import type { Capabilities, Schema } from '../projects/api';

const OperatingSourcesPage = lazy(() => import('./OperatingSourcesPage').then(module => ({ default: module.OperatingSourcesPage })));
const PeopleDashboardPage = lazy(() => import('../hr/PeopleDashboardPage').then(module => ({ default: module.PeopleDashboardPage })));
const FinanceHomePage = lazy(() => import('../finance-home/FinanceHomePage').then(module => ({ default: module.FinanceHomePage })));
type WorkbenchTab = { key: string; label: string; children: ReactNode };
const peopleTab: WorkbenchTab = { key: 'people', label: '人事看板', children: <Suspense fallback={<PageState state="loading" />}><PeopleDashboardPage /></Suspense> };
// The finance home tab comes first, yet without a requested tab each account keeps its
// former landing page: the operations dashboard, else the people dashboard, else the finance home.
const LANDING_TABS = ['dashboard', 'people', 'finance'];
const primaryLayers = ['.operating-primary-tabs > .ant-tabs-nav', '[role="tabpanel"]:not([aria-hidden="true"]) > .operating-filters'];
const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai' }).format(new Date());
function locationPeriod(params: URLSearchParams) {
  const savedKind = params.get('kind');
  const kind = savedKind && ['day', 'week', 'month', 'custom'].includes(savedKind) ? savedKind : params.get('start') && params.get('end') ? 'custom' : 'week';
  return {
    kind,
    anchor: kind === 'custom' ? params.get('start') || params.get('date') || today() : today(),
    end: params.get('end') || today(),
  };
}

type WorkbenchNavigate = (url: string, options?: { replace?: boolean }) => void;

// Both global-capability flags are null while that snapshot is still loading; the finance
// home tab renders from the same snapshot, passed as `capabilities`.
export default function OperationsWorkbench({ path, navigate, capabilities, canViewPeopleDashboard: peopleAccess = false, canViewFinanceHome: homeAccess = false }: { path: string; navigate: WorkbenchNavigate; capabilities?: Capabilities | null; canViewPeopleDashboard?: boolean | null; canViewFinanceHome?: boolean | null }) {
  const canViewPeopleDashboard = peopleAccess === true;
  const financeCapabilities = homeAccess === true ? capabilities ?? undefined : undefined;
  const canViewFinanceHome = Boolean(financeCapabilities);
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, primaryLayers);
  // Preserve the mounted resource owners while rechecking capabilities: a scoped
  // 403 must not reset their terminal denial or chart selections through remount.
  const state = useResource(useCallback((signal: AbortSignal) => dashboardApi.capabilities(signal), []), { preserveDataOnReload: true });
  const reloadCapabilities = state.reload;
  useEffect(() => {
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, reloadCapabilities);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, reloadCapabilities);
  }, [reloadCapabilities]);
  const go = (url: string) => {
    const previousPath = window.location.pathname;
    navigate(url);
    const nextPath = window.location.pathname;
    // Both entry URLs keep BusinessWorkbench mounted, including its current filters.
    const sameWorkbench = ['/', '/workbench'].includes(path) && ['/', '/workbench'].includes(nextPath);
    if (previousPath === nextPath || sameWorkbench) window.dispatchEvent(new PopStateEvent('popstate'));
  };
  if (!state.data) return state.error ? <ResourceState error={state.error} reload={state.reload} /> : <OperationsWorkbenchLoadingState />;
  const caps = { ...state.data, can_view_cash: financeAllowed(state.data) && state.data.can_view_cash };
  if (path === '/workbench/cash') return caps.can_view_cash ? <CashJournalPage
    fieldAccess={caps.finance_fields?.cash} canCreate={caps.can_create_cash} canAllocate={caps.can_allocate_cash}
    canImport={financeAllowed(capabilities) && capabilities?.operations?.['annotation.import_bank_statements'] === true}
    canViewBankAccounts={financeAllowed(capabilities) && capabilities?.operations?.['annotation.view_bank_accounts'] === true}
  /> : <PageState state="forbidden" />;
  if (path === '/workbench/sources') return caps.can_manage_sources ? <Suspense fallback={<PageState state="loading" />}><OperatingSourcesPage canManageCalendar={caps.can_manage_calendar === true} navigate={go} /></Suspense> : <PageState state="forbidden" />;
  const match = /^\/workbench\/reports\/(\d+)$/.exec(path);
  if (match) return caps.can_view ? <WeeklyReportDetail id={Number(match[1])} navigate={go} /> : <PageState state="forbidden" />;
  const preview = /^\/workbench\/projects\/(\d+)\/weeks\/(\d{4}-\d{2}-\d{2})$/.exec(path);
  if (preview) return caps.can_view ? <WeeklyReportPreview projectId={Number(preview[1])} weekStart={preview[2]} navigate={go} /> : <PageState state="forbidden" />;
  // /finance and the former finance tab (?tab=cash) open the finance home tab; wait for
  // global capabilities before falling back from such a link or forbidding the workbench.
  const requestedTab = new URLSearchParams(window.location.search).get('tab');
  if (homeAccess === null && (requestedTab === 'finance' || requestedTab === 'cash')) return <OperationsWorkbenchLoadingState />;
  if (!caps.can_view && !canViewPeopleDashboard && !canViewFinanceHome) {
    return peopleAccess === null || homeAccess === null ? <OperationsWorkbenchLoadingState /> : <PageState state="forbidden" />;
  }
  const financeTab: WorkbenchTab | undefined = financeCapabilities && { key: 'finance', label: '财务首页', children: <Suspense fallback={<PageState state="loading" />}><FinanceHomePage capabilities={financeCapabilities} navigate={go} /></Suspense> };
  return <section ref={root} className="operations-workbench">
    {caps.can_view ? <BusinessWorkbench caps={caps} navigate={go} canViewPeopleDashboard={canViewPeopleDashboard} financeTab={financeTab} /> : <OverviewWorkbench canViewPeopleDashboard={canViewPeopleDashboard} financeTab={financeTab} />}
  </section>;
}

const landingTab = (tabs: string[]) => LANDING_TABS.find(tab => tabs.includes(tab)) ?? tabs[0];

function useWorkbenchTab(allowed: string[]) {
  const key = allowed.join(',');
  const locationTab = useCallback((params: URLSearchParams) => {
    const requested = params.get('tab') === 'cash' ? 'finance' : params.get('tab');
    const tabs = key.split(',');
    return requested && tabs.includes(requested) ? requested : landingTab(tabs);
  }, [key]);
  const [tab, setTab] = useState(() => locationTab(new URLSearchParams(window.location.search)));
  const current = allowed.includes(tab) ? tab : landingTab(allowed);
  return { tab: current, setTab, locationTab };
}

// Users without operating-report access reach the workbench for the finance home and/or the people dashboard.
function OverviewWorkbench({ canViewPeopleDashboard, financeTab }: { canViewPeopleDashboard: boolean; financeTab?: WorkbenchTab }) {
  const tabs = [...(financeTab ? [financeTab] : []), ...(canViewPeopleDashboard ? [peopleTab] : [])];
  const { tab, setTab, locationTab } = useWorkbenchTab(tabs.map(item => item.key));
  useEffect(() => {
    const change = () => setTab(locationTab(new URLSearchParams(window.location.search)));
    window.addEventListener('popstate', change);
    return () => window.removeEventListener('popstate', change);
  }, [locationTab, setTab]);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('tab', tab);
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${params}${window.location.hash}`);
  }, [tab]);
  return <Tabs className="operating-primary-tabs erp-control-tabs" activeKey={tab} onChange={setTab} items={tabs} />;
}

function BusinessWorkbench({ caps, navigate, canViewPeopleDashboard, financeTab }: { caps: Schema['OperatingCapabilities']; navigate: (url: string) => void; canViewPeopleDashboard: boolean; financeTab?: WorkbenchTab }) {
  const initial = () => new URLSearchParams(window.location.search);
  const { tab, setTab, locationTab } = useWorkbenchTab([...(financeTab ? ['finance'] : []), 'dashboard', 'reports', ...(canViewPeopleDashboard ? ['people'] : [])]);
  const [project, setProject] = useState<number | undefined>(() => Number(initial().get('project')) || undefined);
  const [group, setGroup] = useState<number | undefined>(() => Number(initial().get('group')) || undefined);
  const [pm, setPm] = useState<number | undefined>(() => Number(initial().get('pm')) || undefined);
  const [kind, setKind] = useState(locationPeriod(initial()).kind);
  const [anchor, setAnchor] = useState(locationPeriod(initial()).anchor);
  const [end, setEnd] = useState(locationPeriod(initial()).end);
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    const change = () => { const params = new URLSearchParams(window.location.search); const period = locationPeriod(params); setTab(locationTab(params)); setProject(Number(params.get('project')) || undefined); setGroup(Number(params.get('group')) || undefined); setPm(Number(params.get('pm')) || undefined); setKind(period.kind); setAnchor(period.anchor); setEnd(period.end); };
    const revoke = () => setCreating(false);
    window.addEventListener('popstate', change); window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => { window.removeEventListener('popstate', change); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); };
  }, [locationTab, setTab]);
  const query = useMemo<DashboardQuery>(() => ({ kind, selected_date: anchor, custom_end: kind === 'custom' ? end : undefined, project_ids: project ? String(project) : undefined, group_ids: group ? String(group) : undefined, pm_id: pm }), [kind, anchor, end, project, group, pm]);
  const range = useMemo(() => {
    const date = dayjs(anchor); const start = kind === 'month' ? date.startOf('month') : kind === 'week' ? date.subtract((date.day() + 2) % 7, 'day') : date;
    return { start: start.format('YYYY-MM-DD'), end: kind === 'month' ? date.endOf('month').format('YYYY-MM-DD') : kind === 'week' ? start.add(6, 'day').format('YYYY-MM-DD') : kind === 'custom' ? end : anchor };
  }, [kind, anchor, end]);
  const projects = useResource(useCallback((signal: AbortSignal) => dashboardApi.projects(signal, range), [range]), { refreshOnPermissionsChanged: true });
  const choices = projects.data ?? [];
  const selected = choices.find(p => p.id === project);
  const groupKeys = [...new Set(choices.map(p => p.group_id ?? p.id))];
  const tree = groupKeys.map(key => {
    const main = choices.find(p => p.id === key);
    const members = choices.filter(p => (p.group_id ?? p.id) === key);
    const label = (p: typeof choices[number]) => `${p.code} · ${p.name}`;
    if (members.length === 1 && main) return { value: `p:${key}`, title: label(main) };
    return { value: `g:${key}`, title: main ? `${label(main)}（整组）` : '授权成员所在组', children: members.map(p => ({value: `p:${p.id}`, title: label(p)})) };
  });
  const changeKind = (value: string) => {
    if (value === 'custom') { setAnchor(range.start); setEnd(range.end); }
    else { setAnchor(today()); setEnd(today()); }
    setKind(value);
  };
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('tab', tab); params.set('kind', kind); params.set('date', anchor);
    params.set('start', range.start); params.set('end', range.end);
    if (project) params.set('project', String(project)); else params.delete('project');
    if (group) params.set('group', String(group)); else params.delete('group');
    if (pm) params.set('pm', String(pm)); else params.delete('pm');
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${params}${window.location.hash}`);
  }, [tab, kind, anchor, range, project, group, pm]);
  const filters = <>
    <div className="operating-filters">
      <div className="operating-filter-field"><span>统计周期</span><Select aria-label="经营统计周期" value={kind} onChange={changeKind} options={[{ value: 'day', label: '当日' }, { value: 'week', label: '当周' }, { value: 'month', label: '当月' }, { value: 'custom', label: '自定义' }]} /></div>
      <div className="operating-filter-field operating-filter-range"><span>{kind === 'custom' ? '自定义日期范围' : kind === 'week' ? '本周范围（周五至周四）' : kind === 'month' ? '本月范围' : '今日范围'}</span>
        {kind === 'custom' ? <DatePicker.RangePicker placeholder={['开始日期', '结束日期']} value={[dayjs(anchor), dayjs(end)]} allowClear={false} onChange={values => { if (values?.[0] && values[1]) { setAnchor(values[0].format('YYYY-MM-DD')); setEnd(values[1].format('YYYY-MM-DD')); } }} />
          : <span className="operating-period-range" aria-label="实际统计范围">{range.start} 至 {range.end}</span>}
      </div>
      <div className="operating-filter-field operating-filter-project"><span>项目范围</span><TreeSelect<string> aria-label="经营项目" placeholder="全部授权项目" value={group ? `g:${group}` : project ? `p:${project}` : undefined} allowClear showSearch treeNodeFilterProp="title" treeData={tree} onChange={v => { const [type, id] = (v ?? '').split(':'); setGroup(type === 'g' ? Number(id) : undefined); setProject(type === 'p' ? Number(id) : undefined); }} /></div>
      {caps.scope !== 'self' && <div className="operating-filter-field"><span>项目经理</span><Select aria-label="经营项目经理" placeholder="全部项目经理" value={pm} allowClear showSearch optionFilterProp="label" onChange={setPm} options={managerOptions(choices)} /></div>}
      {caps.can_submit && <div className="operating-filter-action"><Button type="primary" disabled={!selected?.can_submit} onClick={() => setCreating(true)}>填写本周周报</Button></div>}
    </div>
    {projects.error && <Alert type="error" title={projects.error.message} action={<Button onClick={projects.reload}>重试项目列表</Button>} />}
  </>;
  return <div className="operating-business">
    <Tabs className="operating-primary-tabs erp-control-tabs" activeKey={tab} onChange={setTab} items={[
      ...(financeTab ? [financeTab] : []),
      { key: 'dashboard', label: '经营看板', children: <>{filters}<OperatingDashboard active={tab === 'dashboard'} query={query} projects={choices} isFinance={caps.is_finance} navigate={navigate} /></> },
      { key: 'reports', label: '详细周报', children: <>{filters}<WeeklyReportList navigate={navigate} groupId={group} projectId={project} pmId={pm} start={range.start} end={range.end} /></> },
      ...(canViewPeopleDashboard ? [peopleTab] : []),
    ]} />
    {creating && selected && <WeeklySupplementDrawer projectId={selected.id} projectName={selected.name} weekStart={caps.current_week_start} amountPermissions={selected.amount_permissions} onClose={() => setCreating(false)} onSaved={report => { setCreating(false); navigate(`/workbench/reports/${report.id}`); }} />}
  </div>;
}
