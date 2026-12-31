import { financeAllowed } from "../../shared/finance/fieldAccess";
import { lazy, Suspense, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, DatePicker, Modal, Select, Tabs, Tooltip, TreeSelect } from 'antd';
import dayjs from 'dayjs';
import { PageState, useStickyStack } from '@mmos/ui';
import { PilotNavigationContext } from '../../shared/navigation/pilotNavigation';
import { readPersistedSlot, useUrlSyncedPersistedState } from '../../shared/navigation/usePersistedState';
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
import { previewApi } from './previewApi';
import { useWeeklyResource } from './useWeeklyResource';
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
const VALID_KINDS = ['day', 'week', 'month', 'custom'] as const;
const WORKBENCH_OWNED_PARAMS = ['tab', 'kind', 'date', 'start', 'end', 'project', 'group', 'pm'] as const;
const WORKBENCH_SCOPE_PARAMS = ['kind', 'date', 'start', 'end', 'project', 'group', 'pm'] as const;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const primaryLayers = ['.operating-primary-tabs > .ant-tabs-nav', '[role="tabpanel"]:not([aria-hidden="true"]) > .operating-filters'];
const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai' }).format(new Date());

function validIsoDate(value: string | null | undefined): string | undefined {
  return value && ISO_DATE.test(value) && dayjs(value).isValid() ? value : undefined;
}

function positiveIntParam(value: string | null | undefined): number | undefined {
  return value && /^[1-9]\d*$/.test(value) ? Number(value) : undefined;
}

function positiveIntValue(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

function computeRange(kind: string, anchor: string, end: string) {
  const date = dayjs(anchor);
  const start = kind === 'month' ? date.startOf('month') : kind === 'week' ? date.subtract((date.day() + 2) % 7, 'day') : date;
  return {
    start: start.format('YYYY-MM-DD'),
    end: kind === 'month' ? date.endOf('month').format('YYYY-MM-DD') : kind === 'week' ? start.add(6, 'day').format('YYYY-MM-DD') : kind === 'custom' ? end : anchor,
  };
}

function locationPeriod(params: URLSearchParams) {
  const savedKind = params.get('kind');
  const kind = savedKind && (VALID_KINDS as readonly string[]).includes(savedKind) ? savedKind : params.get('start') && params.get('end') ? 'custom' : 'week';
  const now = today();
  if (kind !== 'custom') {
    return { kind, anchor: now, end: now, reversed: false };
  }
  const rawAnchor = validIsoDate(params.get('start')) || validIsoDate(params.get('date')) || now;
  const rawEnd = validIsoDate(params.get('end')) || now;
  if (rawAnchor > rawEnd) {
    return { kind, anchor: rawEnd, end: rawAnchor, reversed: true };
  }
  return { kind, anchor: rawAnchor, end: rawEnd, reversed: false };
}

type WorkbenchNavigate = (url: string, options?: { replace?: boolean }) => void;

type WorkbenchState = {
  tab: string;
  kind: string;
  anchor: string;
  end: string;
  project?: number;
  group?: number;
  pm?: number;
};

function normalizeWorkbenchState(raw: unknown, fallback: WorkbenchState, allowed: readonly string[]): WorkbenchState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Record<string, unknown>;
  const rawTab = candidate.tab === 'cash' ? 'finance' : candidate.tab;
  const tab = typeof rawTab === 'string' && allowed.includes(rawTab) ? rawTab : fallback.tab;
  const kind = typeof candidate.kind === 'string' && (VALID_KINDS as readonly string[]).includes(candidate.kind) ? candidate.kind : fallback.kind;
  const now = today();
  const rawAnchor = kind === 'custom' ? validIsoDate(typeof candidate.anchor === 'string' ? candidate.anchor : undefined) ?? now : now;
  const rawEnd = kind === 'custom' ? validIsoDate(typeof candidate.end === 'string' ? candidate.end : undefined) ?? now : now;
  const [anchor, end] = kind === 'custom' && rawAnchor > rawEnd ? [rawEnd, rawAnchor] : [rawAnchor, rawEnd];
  return {
    tab,
    kind,
    anchor,
    end,
    project: positiveIntValue(candidate.project),
    group: positiveIntValue(candidate.group),
    pm: positiveIntValue(candidate.pm),
  };
}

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
  const go: WorkbenchNavigate = (url, options) => {
    const previousPath = window.location.pathname;
    if (options) navigate(url, options);
    else navigate(url);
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
  if (match) return caps.can_view ? <WeeklyReportDetail key={match[1]} id={Number(match[1])} navigate={go} /> : <PageState state="forbidden" />;
  const preview = /^\/workbench\/projects\/(\d+)\/weeks\/(\d{4}-\d{2}-\d{2})$/.exec(path);
  if (preview) return caps.can_view ? <WeeklyReportPreview key={`${preview[1]}:${preview[2]}`} projectId={Number(preview[1])} weekStart={preview[2]} navigate={go} /> : <PageState state="forbidden" />;
  // /finance and the former finance tab (?tab=cash) open the finance home tab; wait for
  // global capabilities before falling back from such a link or forbidding the workbench.
  const requestedTab = new URLSearchParams(window.location.search).get('tab');
  if (homeAccess === null && (requestedTab === 'finance' || requestedTab === 'cash')) return <OperationsWorkbenchLoadingState />;
  if (!caps.can_view && !canViewPeopleDashboard && !canViewFinanceHome) {
    return peopleAccess === null || homeAccess === null ? <OperationsWorkbenchLoadingState /> : <PageState state="forbidden" />;
  }
  const financeTab: WorkbenchTab | undefined = financeCapabilities && { key: 'finance', label: '财务首页', children: <Suspense fallback={<PageState state="loading" />}><FinanceHomePage capabilities={financeCapabilities} navigate={go} /></Suspense> };
  return <section ref={root} className="operations-workbench erp-sticky-list">
    {caps.can_view ? <BusinessWorkbench caps={caps} navigate={go} canViewPeopleDashboard={canViewPeopleDashboard} financeTab={financeTab} /> : <OverviewWorkbench canViewPeopleDashboard={canViewPeopleDashboard} financeTab={financeTab} />}
  </section>;
}

const landingTab = (tabs: string[]) => LANDING_TABS.find(tab => tabs.includes(tab)) ?? tabs[0];

// Users without operating-report access reach the workbench for the finance home and/or the people dashboard.
function OverviewWorkbench({ canViewPeopleDashboard, financeTab }: { canViewPeopleDashboard: boolean; financeTab?: WorkbenchTab }) {
  const tabs = [...(financeTab ? [financeTab] : []), ...(canViewPeopleDashboard ? [peopleTab] : [])];
  const allowed = tabs.map(item => item.key);
  const fallbackTab = landingTab(allowed);
  const [tab, setTab] = useUrlSyncedPersistedState<string>({
    slotKey: 'workbench.overview.tab',
    defaultValue: fallbackTab,
    ownedParams: ['tab'],
    readFromUrl: (params, fallback) => {
      const requested = params.get('tab') === 'cash' ? 'finance' : params.get('tab');
      return requested && allowed.includes(requested) ? requested : fallback;
    },
    writeToUrl: (value, params) => {
      params.set('tab', allowed.includes(value) ? value : landingTab(allowed));
    },
    normalize: (raw, fallback) => (typeof raw === 'string' && allowed.includes(raw) ? raw : fallback),
  });
  const current = allowed.includes(tab) ? tab : fallbackTab;
  return <Tabs className="operating-primary-tabs erp-control-tabs" activeKey={current} onChange={setTab} items={tabs} />;
}

function BusinessWorkbench({ caps, navigate, canViewPeopleDashboard, financeTab }: { caps: Schema['OperatingCapabilities']; navigate: WorkbenchNavigate; canViewPeopleDashboard: boolean; financeTab?: WorkbenchTab }) {
  const pilotContext = useContext(PilotNavigationContext);
  const store = pilotContext?.store ?? null;
  const allowed = [...(financeTab ? ['finance'] : []), 'dashboard', 'reports', ...(canViewPeopleDashboard ? ['people'] : [])];
  const now = today();
  const defaultState: WorkbenchState = {
    tab: landingTab(allowed),
    kind: 'week',
    anchor: now,
    end: now,
    project: undefined,
    group: undefined,
    pm: undefined,
  };
  const [workbench, setWorkbench] = useUrlSyncedPersistedState<WorkbenchState>({
    slotKey: 'workbench.root',
    defaultValue: defaultState,
    ownedParams: WORKBENCH_OWNED_PARAMS,
    readFromUrl: (params, fallback) => {
      const rawTab = params.get('tab') === 'cash' ? 'finance' : params.get('tab');
      const hasScope = WORKBENCH_SCOPE_PARAMS.some(key => params.has(key));
      const base = hasScope
        ? fallback
        : readPersistedSlot(store, 'workbench.root', fallback, (raw, fb) => normalizeWorkbenchState(raw, fb, allowed));
      const tab = rawTab && allowed.includes(rawTab) ? rawTab : fallback.tab;
      if (!hasScope) return { ...base, tab };
      const period = locationPeriod(params);
      return {
        tab,
        kind: period.kind,
        anchor: period.anchor,
        end: period.end,
        project: positiveIntParam(params.get('project')),
        group: positiveIntParam(params.get('group')),
        pm: positiveIntParam(params.get('pm')),
      };
    },
    writeToUrl: (value, params) => {
      const resolvedTab = allowed.includes(value.tab) ? value.tab : landingTab(allowed);
      params.set('tab', resolvedTab);
      if (resolvedTab !== 'reports') params.delete('reportStatus');
      if (resolvedTab === 'finance' || resolvedTab === 'people') return;
      const nextRange = computeRange(value.kind, value.anchor, value.end);
      params.set('kind', value.kind);
      params.set('date', value.anchor);
      params.set('start', nextRange.start);
      params.set('end', nextRange.end);
      if (value.project) params.set('project', String(value.project));
      if (value.group) params.set('group', String(value.group));
      if (value.pm) params.set('pm', String(value.pm));
    },
    normalize: (raw, fallback) => normalizeWorkbenchState(raw, fallback, allowed),
  });
  const [reversedDateNotice, setReversedDateNotice] = useState(() =>
    typeof window !== 'undefined' && locationPeriod(new URLSearchParams(window.location.search)).reversed,
  );
  useEffect(() => {
    const onPopState = () => {
      if (locationPeriod(new URLSearchParams(window.location.search)).reversed) {
        setReversedDateNotice(true);
      }
    };
    window.addEventListener('popstate', onPopState);
    return () => window.removeEventListener('popstate', onPopState);
  }, []);
  const tab = allowed.includes(workbench.tab) ? workbench.tab : landingTab(allowed);
  const { kind, anchor, end, project, group, pm } = workbench;
  const setTab = useCallback((nextTab: string) => setWorkbench(prev => ({ ...prev, tab: nextTab })), [setWorkbench]);
  const [creating, setCreating] = useState(false);
  useEffect(() => {
    const revoke = () => setCreating(false);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
  }, []);
  const query = useMemo<DashboardQuery>(() => ({ kind, selected_date: anchor, custom_end: kind === 'custom' ? end : undefined, project_ids: project ? String(project) : undefined, group_ids: group ? String(group) : undefined, pm_id: pm }), [kind, anchor, end, project, group, pm]);
  const range = useMemo(() => computeRange(kind, anchor, end), [kind, anchor, end]);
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
    setReversedDateNotice(false);
    const currentToday = today();
    setWorkbench(prev => ({
      ...prev,
      kind: value,
      anchor: value === 'custom' ? range.start : currentToday,
      end: value === 'custom' ? range.end : currentToday,
    }));
  };
  const submitDisabledReason = selected?.can_submit
    ? undefined
    : !selected
      ? '请先在左侧「项目范围」中选择单个项目后再填写本周周报'
      : '当前所选项目暂无本周周报填报权限或本周无需填报';
  const filters = <>
    <div className="operating-filters">
      <div className="operating-filter-field"><span>统计周期</span><Select aria-label="经营统计周期" value={kind} onChange={changeKind} options={[{ value: 'day', label: '当日' }, { value: 'week', label: '当周' }, { value: 'month', label: '当月' }, { value: 'custom', label: '自定义' }]} /></div>
      <div className="operating-filter-field operating-filter-range"><span>{kind === 'custom' ? '自定义日期范围' : kind === 'week' ? '本周范围（周五至周四）' : kind === 'month' ? '本月范围' : '今日范围'}</span>
        {kind === 'custom' ? <DatePicker.RangePicker placeholder={['开始日期', '结束日期']} value={[dayjs(anchor), dayjs(end)]} allowClear={false} onChange={values => {
          if (values?.[0] && values[1]) {
            const first = values[0].format('YYYY-MM-DD');
            const second = values[1].format('YYYY-MM-DD');
            setReversedDateNotice(false);
            setWorkbench(prev => ({ ...prev, anchor: first <= second ? first : second, end: first <= second ? second : first }));
          }
        }} />
          : <span className="operating-period-range" aria-label="实际统计范围">{range.start} 至 {range.end}</span>}
      </div>
      <div className="operating-filter-field operating-filter-project"><span>项目范围</span><TreeSelect<string> aria-label="经营项目" placeholder="全部授权项目" value={group ? `g:${group}` : project ? `p:${project}` : undefined} allowClear showSearch treeNodeFilterProp="title" treeData={tree} onChange={v => { const [type, id] = (v ?? '').split(':'); setWorkbench(prev => ({ ...prev, group: type === 'g' ? Number(id) : undefined, project: type === 'p' ? Number(id) : undefined })); }} /></div>
      {caps.scope !== 'self' && <div className="operating-filter-field"><span>项目经理</span><Select aria-label="经营项目经理" placeholder="全部项目经理" value={pm} allowClear showSearch optionFilterProp="label" onChange={value => setWorkbench(prev => ({ ...prev, pm: value }))} options={managerOptions(choices)} /></div>}
      {caps.can_submit && (
        <div className="operating-filter-action">
          <Tooltip title={submitDisabledReason}>
            <span>
              <Button type="primary" disabled={!selected?.can_submit} onClick={() => setCreating(true)}>填写本周周报</Button>
            </span>
          </Tooltip>
        </div>
      )}
    </div>
    {reversedDateNotice && (
      <Alert
        type="warning"
        showIcon
        closable
        style={{ marginBottom: 16 }}
        title="自定义日期区间有误，开始日期不能晚于结束日期，已自动调整为有效统计范围。"
        onClose={() => setReversedDateNotice(false)}
      />
    )}
    {projects.error && <Alert type="error" title={projects.error.message} action={<Button onClick={projects.reload}>重试项目列表</Button>} />}
  </>;
  return <div className="operating-business">
    <Tabs className="operating-primary-tabs erp-control-tabs" activeKey={tab} onChange={setTab} items={[
      ...(financeTab ? [financeTab] : []),
      { key: 'dashboard', label: '经营看板', children: <>{filters}<OperatingDashboard active={tab === 'dashboard'} query={query} projects={choices} isFinance={caps.is_finance} navigate={navigate} /></> },
      { key: 'reports', label: '详细周报', children: <>{filters}<WeeklyReportList navigate={navigate} groupId={group} projectId={project} pmId={pm} start={range.start} end={range.end} /></> },
      ...(canViewPeopleDashboard ? [peopleTab] : []),
    ]} />
    {creating && selected?.can_submit && <CurrentWeekReport
      key={`${selected.id}:${caps.current_week_start}`}
      projectId={selected.id} weekStart={caps.current_week_start}
      onClose={() => setCreating(false)}
      onSaved={id => { setCreating(false); navigate(`/workbench/reports/${id}`); }}
    />}
  </div>;
}

function CurrentWeekReport({ projectId, weekStart, onClose, onSaved }: {
  projectId: number; weekStart: string; onClose: () => void; onSaved: (id: number) => void;
}) {
  const { data, error, reload } = useWeeklyResource(
    useCallback((signal: AbortSignal) => previewApi.detail(projectId, weekStart, signal), [projectId, weekStart]),
  );
  if (data?.can_create && data.confirmation_status === 'UNSUBMITTED') {
    return <WeeklySupplementDrawer projectId={projectId} projectName={data.project_name} preview={data}
      onClose={onClose} onSaved={report => onSaved(report.id)} />;
  }
  return <Modal open centered title="填写周报" onCancel={onClose} footer={<Button onClick={onClose}>关闭</Button>}>
    {!data ? <ResourceState error={error} reload={reload} /> : <Alert type="info" showIcon title={
      data.confirmation_status === 'RECONCILIATION_REQUIRED' ? '请先核对产出来源'
        : data.confirmation_status === 'NOT_REQUIRED' ? '本周无需填报' : '当前无填报权限'
    } />}
  </Modal>;
}
