import { useCallback, useEffect, useMemo, useState } from 'react';
import { Alert, Button, DatePicker, Select, Space, Tabs, Typography } from 'antd';
import dayjs from 'dayjs';
import { PageState } from '@mmos/ui';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { dashboardApi, type DashboardQuery } from './dashboardApi';
import { OperatingDashboard } from './OperatingDashboard';
import WeeklyReportList from './WeeklyReportList';
import WeeklyReportDetail from './WeeklyReportDetail';
import WeeklyReportPreview from './WeeklyReportPreview';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import { CashOverview } from './CashOverview';
import { CashJournalPage } from './CashJournalPage';
import { lazy, Suspense } from 'react';
import type { Schema } from '../projects/api';
import './operations.css';

const OperatingSourcesPage = lazy(() => import('./OperatingSourcesPage').then(module => ({ default: module.OperatingSourcesPage })));
const today = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai' }).format(new Date());
function locationPeriod(params: URLSearchParams) {
  const savedKind = params.get('kind');
  return {
    kind: savedKind && ['day', 'week', 'month', 'custom'].includes(savedKind) ? savedKind : params.get('start') && params.get('end') ? 'custom' : 'week',
    anchor: params.get('date') || params.get('start') || today(),
    end: params.get('end') || today(),
  };
}

export default function OperationsWorkbench({ path, navigate }: { path: string; navigate: (url: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => dashboardApi.capabilities(signal), []), { refreshOnPermissionsChanged: true });
  const go = (url: string) => { navigate(url); window.dispatchEvent(new PopStateEvent('popstate')); };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const caps = state.data;
  if (path === '/workbench/cash') return caps.can_view_cash ? <CashJournalPage canManage={caps.can_manage_cash} navigate={go} /> : <PageState state="forbidden" />;
  if (path === '/workbench/sources') return caps.can_manage_sources ? <Suspense fallback={<PageState state="loading" />}><OperatingSourcesPage canManage={caps.can_manage_sources} navigate={go} /></Suspense> : <PageState state="forbidden" />;
  const match = /^\/workbench\/reports\/(\d+)$/.exec(path);
  if (match) return caps.can_view ? <WeeklyReportDetail id={Number(match[1])} navigate={go} /> : <PageState state="forbidden" />;
  const preview = /^\/workbench\/projects\/(\d+)\/weeks\/(\d{4}-\d{2}-\d{2})$/.exec(path);
  if (preview) return caps.can_view ? <WeeklyReportPreview projectId={Number(preview[1])} weekStart={preview[2]} navigate={go} /> : <PageState state="forbidden" />;
  if (!caps.can_view && !caps.can_view_cash) return <PageState state="forbidden" />;
  return <section className="operations-workbench">
    <div className="operating-heading"><Typography.Title level={2}>工作台</Typography.Title><Space wrap>{caps.can_manage_sources && <Button onClick={() => go('/workbench/sources')}>经营数据配置</Button>}<Button onClick={() => go('/todos')}>查看待办</Button></Space></div>
    {caps.can_view_cash ? <Tabs defaultActiveKey={new URLSearchParams(window.location.search).get('tab') === 'reports' ? 'operating' : 'cash'} destroyOnHidden items={[{ key: 'cash', label: '财务概览', children: <CashOverview canManage={caps.can_manage_cash} navigate={go} /> }, ...(caps.can_view ? [{ key: 'operating', label: '经营看板', children: <BusinessWorkbench caps={caps} navigate={go} /> }] : [])]} /> : <BusinessWorkbench caps={caps} navigate={go} />}
  </section>;
}

function BusinessWorkbench({ caps, navigate }: { caps: Schema['OperatingCapabilities']; navigate: (url: string) => void }) {
  const initial = () => new URLSearchParams(window.location.search);
  const [tab, setTab] = useState(initial().get('tab') === 'reports' ? 'reports' : 'dashboard');
  const [project, setProject] = useState<number | undefined>(() => Number(initial().get('project')) || undefined);
  const [pm, setPm] = useState<number | undefined>(() => Number(initial().get('pm')) || undefined);
  const [kind, setKind] = useState(locationPeriod(initial()).kind);
  const [anchor, setAnchor] = useState(locationPeriod(initial()).anchor);
  const [end, setEnd] = useState(locationPeriod(initial()).end);
  const [creating, setCreating] = useState(false);
  const [reportCount, setReportCount] = useState<number>();
  const projects = useResource(useCallback((signal: AbortSignal) => dashboardApi.projects(signal), []), { refreshOnPermissionsChanged: true });
  useEffect(() => {
    const change = () => { const params = new URLSearchParams(window.location.search); const period = locationPeriod(params); setTab(params.get('tab') === 'reports' ? 'reports' : 'dashboard'); setProject(Number(params.get('project')) || undefined); setPm(Number(params.get('pm')) || undefined); setKind(period.kind); setAnchor(period.anchor); setEnd(period.end); };
    const revoke = () => setCreating(false);
    window.addEventListener('popstate', change); window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => { window.removeEventListener('popstate', change); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); };
  }, []);
  const query = useMemo<DashboardQuery>(() => ({ kind, selected_date: anchor, custom_end: kind === 'custom' ? end : undefined, project_ids: project ? String(project) : undefined, pm_id: pm }), [kind, anchor, end, project, pm]);
  const choices = projects.data ?? [];
  const selected = choices.find(p => p.id === project);
  const range = useMemo(() => {
    const date = dayjs(anchor); const start = kind === 'month' ? date.startOf('month') : kind === 'week' ? date.subtract((date.day() + 2) % 7, 'day') : date;
    return { start: start.format('YYYY-MM-DD'), end: kind === 'month' ? date.endOf('month').format('YYYY-MM-DD') : kind === 'week' ? start.add(6, 'day').format('YYYY-MM-DD') : kind === 'custom' ? end : anchor };
  }, [kind, anchor, end]);
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    params.set('tab', tab); params.set('kind', kind); params.set('date', anchor);
    params.set('start', range.start); params.set('end', range.end);
    if (project) params.set('project', String(project)); else params.delete('project');
    if (pm) params.set('pm', String(pm)); else params.delete('pm');
    window.history.replaceState(window.history.state, '', `${window.location.pathname}?${params}${window.location.hash}`);
  }, [tab, kind, anchor, range, project, pm]);
  return <>
    <div className="operating-filters">
      <Select aria-label="经营统计周期" value={kind} onChange={setKind} options={[{ value: 'day', label: '自然日' }, { value: 'week', label: '业务周（周五至周四）' }, { value: 'month', label: '自然月' }, { value: 'custom', label: '自定义' }]} style={{ minWidth: 190 }} />
      <DatePicker aria-label="经营统计日期" value={dayjs(anchor)} allowClear={false} onChange={value => value && setAnchor(value.format('YYYY-MM-DD'))} />
      {kind === 'custom' && <DatePicker aria-label="经营结束日期" value={dayjs(end)} allowClear={false} disabledDate={value => value.format('YYYY-MM-DD') < anchor} onChange={value => value && setEnd(value.format('YYYY-MM-DD'))} />}
      <Select aria-label="经营项目" placeholder="全部授权项目" value={project} allowClear showSearch optionFilterProp="label" onChange={setProject} options={choices.map(p => ({ value: p.id, label: `${p.code} · ${p.name}` }))} style={{ minWidth: 230 }} />
      {caps.scope !== 'self' && <Select aria-label="经营项目经理" placeholder="全部项目经理" value={pm} allowClear showSearch optionFilterProp="label" onChange={setPm} options={[...new Map(choices.map(p => [p.pm_id, { value: p.pm_id, label: p.pm_name }])).values()]} style={{ minWidth: 150 }} />}
      {caps.can_submit && <Button type="primary" disabled={!selected?.can_submit} onClick={() => setCreating(true)}>填写本周周报</Button>}
    </div>
    {projects.error && <Alert type="error" title={projects.error.message} action={<Button onClick={projects.reload}>重试项目列表</Button>} />}
    <Tabs activeKey={tab} onChange={setTab} items={[{ key: 'dashboard', label: '经营看板', children: <OperatingDashboard query={query} projects={choices} isFinance={caps.is_finance} navigate={navigate} /> }, { key: 'reports', label: `详细周报（${reportCount ?? '—'}）`, children: <WeeklyReportList onCountChanged={setReportCount} navigate={navigate} projectId={project} pmId={pm} start={range.start} end={range.end} /> }]} />
    {creating && selected && <WeeklySupplementDrawer projectId={selected.id} projectName={selected.name} onClose={() => setCreating(false)} onSaved={report => { setCreating(false); navigate(`/workbench/reports/${report.id}`); }} />}
  </>;
}
