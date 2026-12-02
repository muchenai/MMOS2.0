import { fullFinanceAccess } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { App } from '../../app/App';
import { AppProviders } from '../../app/AppProviders';
import type { Schema } from '../projects/api';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get }, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));
// The real App, workbench, dashboard, filters and tables remain mounted; only chart layout is omitted in jsdom.
vi.mock('./OperatingChart', () => ({ OperatingChart: () => null }));

const metric = (value: string): Schema['OperatingMetric'] => ({ permitted: true, value, complete: true, confirmed: true, issues: [], missing_project_count: 0, subtotal: value });
const totals: Schema['OperatingTotals'] = { value: metric('12345'), cost: metric('2345'), profit: metric('10000'), margin: metric('0.81') };
const period = { start: '2026-10-23', end: '2026-10-29' };
const summary: Schema['OperatingSummaryOut'] = { source_issue_project_count: 0, totals, period, project_count: 1, quick: { day: totals, week: totals, month: totals }, computed_at: null, issues: [], incomplete_project_count: 0, unconfirmed_project_count: 0, unconfirmed_week_count: 0 };
const periods: Schema['OperatingPeriodComparisonOut'] = { excluded_source_project_count: 0, current: totals, previous: totals, metrics: {}, periods: { current_range: period, previous_range: null, query_range: period, comparison_status: 'waiting', is_fallback: false, through_yesterday: false, reason: null } };
const baseCaps: Schema['OperatingCapabilities'] = { can_view_bank_accounts: false, finance_access: true, finance_fields: { cash: fullFinanceAccess('cash'), cash_overview: fullFinanceAccess('cash_overview') }, can_view: true, can_view_cash_balance: false, can_view_cash: false, can_manage_cash: false, can_create_cash: false, can_allocate_cash: false, can_manage_external_rates: false, can_manage_month_days: false, can_manage_calendar: false, can_manage_sources: false, can_submit: false, can_comment: false, can_supervise: false, is_finance: true, scope: 'all', current_week_start: period.start, current_week_end: period.end };
const projects: Schema['OperatingProject'][] = [
  { id: 1, name: '项目甲', code: 'P1', pm_id: 10, pm_name: '经理', can_submit: true },
  { id: 2, name: '授权项目乙', code: 'P2', pm_id: 10, pm_name: '经理', can_submit: true },
];
const dashboard = { summary, periods, trend: { points: [], project_ids: [] }, comparison: { items: [], project_ids: [], mode: 'default' }, margin_comparison: { items: [], project_ids: [], mode: 'default' } };
const ok = (data: unknown) => ({ response: new Response(), data });
function deferred() {
  let resolve!: (response: ReturnType<typeof ok>) => void;
  const promise = new Promise<ReturnType<typeof ok>>(done => { resolve = done; });
  return { promise, resolve };
}
let caps = baseCaps;
let denyScope = false;
let pendingCaps: ReturnType<typeof deferred> | undefined;
let pendingSummary: ReturnType<typeof deferred> | undefined;
const calls = (endpoint: string) => get.mock.calls.filter(([path]) => path === `/api/v1/annotation-projects/operations/${endpoint}`);

// Preload the lazily imported workbench and its finance home tab so the first render is not timed against module loading.
beforeAll(async () => { await Promise.all([import('./OperationsWorkbench'), import('../finance-home/FinanceHomePage')]); });
beforeEach(() => {
  sessionStorage.clear();
  window.history.replaceState({}, '', '/?tab=dashboard&project=1');
  caps = { ...baseCaps }; denyScope = false; pendingCaps = undefined; pendingSummary = undefined;
  get.mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/v1/iam/session') return ok({ authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: '测试员工', employee_no: 'E001', permissions: [] } });
    if (path === '/api/v1/annotation-projects/capabilities') return ok(EMPTY_CAPABILITIES);
    if (path === '/api/v1/approvals/todos/count') return ok({ count: 0 });
    if (path.endsWith('/operations/capabilities')) return pendingCaps?.promise ?? ok(caps);
    if (path.endsWith('/operations/projects')) return ok({ items: projects, total: 2 });
    if (path.endsWith('/operations/comparison')) return ok(dashboard.comparison);
    if (path.endsWith('/operations/dashboard/read')) return pendingSummary?.promise ?? (denyScope ? { response: new Response(null, { status: 403 }), error: { detail: '所选项目范围已撤权' } } : ok(dashboard));
    throw new Error(`Unexpected HTTP read: ${path}`);
  });
});
afterEach(() => vi.useRealTimers());

const financeReads = () => get.mock.calls.filter(([path]) => /\/(cash-journal|cash-journal\/summary|cash-overview|bank-balances)$/.test(path)).map(([path]) => path);

it('sends the former /finance address of a bank-only finance account to the workbench finance tab without cash-journal reads', async () => {
  caps = { ...baseCaps, can_view: false, can_view_bank_accounts: true };
  window.history.replaceState({}, '', '/finance');
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path === '/api/v1/annotation-projects/capabilities'
    ? ok({ ...EMPTY_CAPABILITIES, finance_access: true, can_view_bank_accounts: true, operations: { 'annotation.view_bank_accounts': true } })
    : path.endsWith('/bank-balances') ? ok({ account_mode_active: true, items: [], field_access: fullFinanceAccess('bank') }) : originalGet(path, options));
  render(<AppProviders><App /></AppProviders>);
  const home = await screen.findByRole('region', { name: '财务首页' }, { timeout: 10000 });
  expect(window.location.pathname).toBe('/');
  expect(new URLSearchParams(window.location.search).get('tab')).toBe('finance');
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['财务首页']);
  expect(await within(home).findByText('账户总余额')).toBeVisible();
  expect(get.mock.calls.some(([path]) => path.endsWith('/cash-journal') || path.endsWith('/cash-overview'))).toBe(false);
});

it('defaults a combined operations and finance account to the operations dashboard with the finance tab unopened', async () => {
  caps = { ...baseCaps, can_view_cash: true, can_view_bank_accounts: true };
  window.history.replaceState({}, '', '/');
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path === '/api/v1/annotation-projects/capabilities'
    ? ok({ ...EMPTY_CAPABILITIES, finance_access: true, can_view_bank_accounts: true, operations: { 'annotation.view_cash_journal': true, 'annotation.view_bank_accounts': true } })
    : originalGet(path, options));
  render(<AppProviders><App /></AppProviders>);
  expect(await screen.findByRole('table', { name: '当日当周当月经营概览' }, { timeout: 10000 })).toBeVisible();
  expect(screen.getByRole('tab', { name: '财务首页' })).toHaveAttribute('aria-selected', 'false');
  expect(screen.getByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
  // The unopened finance tab is not rendered, so the dashboard landing reads no finance ledger.
  expect(financeReads()).toEqual([]);
});

it('pauses dashboard polling on the finance tab and reads once with the retained filters on return', async () => {
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] });
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path === '/api/v1/annotation-projects/capabilities'
    ? ok({ ...EMPTY_CAPABILITIES, finance_access: true, can_view_bank_accounts: true, operations: { 'annotation.view_bank_accounts': true } })
    : path.endsWith('/bank-balances') ? ok({ account_mode_active: true, items: [], field_access: fullFinanceAccess('bank') }) : originalGet(path, options));
  render(<AppProviders><App /></AppProviders>);
  await screen.findByRole('table', { name: '当日当周当月经营概览' });
  const amountModes = within(screen.getByRole('radiogroup', { name: '项目金额对比模式' }));
  await act(async () => { fireEvent.click(amountModes.getByRole('radio', { name: '仅正值' })); });
  fireEvent.click(screen.getByRole('tab', { name: '财务首页' }));
  await screen.findByRole('region', { name: '财务首页' });
  expect(calls('dashboard/read')).toHaveLength(1);
  await act(async () => { await vi.advanceTimersByTimeAsync(45000); window.dispatchEvent(new Event('focus')); });
  expect(calls('dashboard/read')).toHaveLength(1);
  await act(async () => { fireEvent.click(screen.getByRole('tab', { name: '经营看板' })); });
  expect(calls('dashboard/read')).toHaveLength(2);
  expect(calls('dashboard/read')[1][1].params.query).toMatchObject({ project_ids: '1', mode: 'positive' });
  await act(async () => { await vi.advanceTimersByTimeAsync(15000); });
  expect(calls('dashboard/read')).toHaveLength(3);
});

it.each(['retry', 'filter'])('does not remount or revive a scoped 403 during capability refresh; permits explicit %s', async recovery => {
  render(<AppProviders><App /></AppProviders>);
  expect(await screen.findByRole('table', { name: '当日当周当月经营概览' }, { timeout: 10000 })).toBeVisible();
  vi.useFakeTimers();
  const amountModes = () => within(screen.getByRole('radiogroup', { name: '项目金额对比模式' }));
  await act(async () => { fireEvent.click(amountModes().getByRole('radio', { name: '仅正值' })); });
  expect(calls('comparison')).toHaveLength(1);
  expect(calls('comparison')[0][1].params.query.mode).toBe('positive');
  expect(calls('dashboard/read')).toHaveLength(1);
  denyScope = true;
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  expect(calls('dashboard/read')).toHaveLength(2);
  expect(calls('capabilities')).toHaveLength(2);
  // Ant Design assigns the same test-only radio name across groups in jsdom;
  // assert its selected visual state and the outgoing filter contract instead.
  expect(amountModes().getByRole('radio', { name: '仅正值' }).closest('label')).toHaveClass('ant-segmented-item-selected');
  expect(calls('dashboard/read').at(-1)![1].params.query).toMatchObject({ mode: 'positive', margin_mode: 'default' });
  expect(screen.getByText('所选项目范围已撤权')).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); window.dispatchEvent(new Event('focus')); });
  expect(calls('dashboard/read')).toHaveLength(2);

  // A fresh capability payload may change actions without granting this denied query.
  caps = { ...caps, can_submit: true };
  denyScope = false;
  await act(async () => { window.dispatchEvent(new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: 'access-denied' } })); });
  expect(screen.getByRole('button', { name: '填写本周周报' })).toBeVisible();
  expect(calls('dashboard/read')).toHaveLength(2);
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  if (recovery === 'retry') {
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /重\s*试/ })); });
  } else {
    fireEvent.mouseDown(screen.getByRole('combobox', { name: '经营项目' }));
    await act(async () => { fireEvent.click(within(screen.getByRole('tree')).getByText('P2 · 授权项目乙')); });
    expect(calls('dashboard/read').at(-1)![1].params.query.project_ids).toBe('2');
  }
  expect(calls('dashboard/read')).toHaveLength(3);
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.queryByText('所选项目范围已撤权')).not.toBeInTheDocument();
});

it('clears data immediately for explicit permission changes, applies revoked capability and recovers when authorized again', async () => {
  render(<AppProviders><App /></AppProviders>);
  expect(await screen.findByRole('table', { name: '当日当周当月经营概览' }, { timeout: 10000 })).toBeVisible();
  vi.useFakeTimers();
  pendingCaps = deferred(); pendingSummary = deferred();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  await act(async () => { pendingCaps!.resolve(ok({ ...caps, can_view: false })); });
  expect(screen.getByText('对象不存在或当前账号无权访问')).toBeVisible();
  await act(async () => { pendingSummary!.resolve(ok(dashboard)); });
  expect(screen.queryByRole('table', { name: '当日当周当月经营概览' })).not.toBeInTheDocument();
  pendingCaps = undefined; pendingSummary = undefined;
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(screen.getByRole('table', { name: '当日当周当月经营概览' })).toBeVisible();
  expect(screen.queryByText('对象不存在或当前账号无权访问')).not.toBeInTheDocument();
});
