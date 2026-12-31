import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import OperationsWorkbench from './OperationsWorkbench';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';

vi.mock('./OperatingDashboard', () => ({ OperatingDashboard: ({ navigate }: { navigate: (url: string) => void }) => <><button onClick={() => navigate('/workbench?tab=reports')}>same-path</button><button onClick={() => navigate('/workbench/reports/1')}>cross-path</button></> }));
vi.mock('./CashOverview', () => ({ CashOverview: () => null }));
vi.mock('../hr/PeopleDashboardPage', () => ({ PeopleDashboardPage: () => <div>people-dashboard-content</div> }));
vi.mock('../finance-home/FinanceHomePage', () => ({ FinanceHomePage: ({ navigate }: { navigate: (url: string) => void }) => <div>finance-home-content<button onClick={() => navigate('/workbench/cash')}>finance-card</button></div> }));
const financeCapabilities = { ...EMPTY_CAPABILITIES, finance_access: true };
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((nextResolve) => { resolve = nextResolve; });
  return { promise, resolve };
}
function ok<T>(data: T) {
  return { response: new Response(), data };
}
beforeEach(() => {
  sessionStorage.clear();
  vi.useFakeTimers({ toFake: ['Date'] });
  vi.setSystemTime(new Date('2026-10-30T04:00:00Z'));
  window.history.replaceState({}, '', '/workbench');
  get.mockImplementation(async (path: string) => ({ response: new Response(), data: path.endsWith('capabilities')
    ? { can_view: true, can_view_cash: false, scope: 'self', can_submit: false }
    : { total: 0, items: [] } }));
});
afterEach(() => vi.useRealTimers());

it('uses automatic periods without a date picker and displays the actual range', async () => {
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  await screen.findByRole('combobox', { name: '经营统计周期' });
  expect(screen.queryByLabelText('经营统计日期')).not.toBeInTheDocument();
  expect(screen.queryByPlaceholderText('开始日期')).not.toBeInTheDocument();
  expect(screen.getByText(/周五至周四/)).toBeVisible();
  expect(screen.getByLabelText('实际统计范围')).toHaveTextContent('2026-10-30 至 2026-11-05');
});

it('requests projects for the selected dates and offers managers from every returned page', async () => {
  window.history.replaceState({}, '', '/workbench?kind=custom&start=2026-10-01&end=2026-10-29');
  const projectsPath = '/api/v1/annotation-projects/operations/projects';
  get.mockImplementation(async (path: string, options: { params?: { query: { offset: number } } }) => {
    if (path !== projectsPath) return ok({ can_view: true, scope: 'all', can_submit: false });
    const id = options.params?.query.offset === 0 ? 1 : 2;
    return ok({ total: 2, items: [{ id, name: `项目${id}`, code: `P${id}`, pm_id: 9, pm_name: '现任经理', managers: [{ id, name: `期间经理${id}` }] }] });
  });
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  await waitFor(() => expect(get).toHaveBeenCalledWith(projectsPath, expect.objectContaining({
    params: { query: { start: '2026-10-01', end: '2026-10-29', offset: 1, limit: 100 } },
  })));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '经营项目经理' }));
  expect(await screen.findByText('期间经理1', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
  fireEvent.click(screen.getByText('期间经理2', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('pm')).toBe('2'));
});

it('keeps the workbench loading frame stable until capabilities arrive', async () => {
  const capabilitiesResponse = {
    can_view: true,
    can_view_cash: false,
    scope: 'self' as const,
    can_submit: false,
  };
  const pending = deferred<{ response: Response; data: typeof capabilitiesResponse }>();
  get.mockImplementation((path: string) =>
    path.endsWith('operations/capabilities')
      ? pending.promise
      : Promise.resolve(ok({ items: [] })),
  );

  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  expect(screen.getByRole('region', { name: '工作台正在加载' })).toBeVisible();
  expect(screen.queryByText('经营看板')).not.toBeInTheDocument();

  await act(async () => pending.resolve(ok(capabilitiesResponse)));
  expect(await screen.findByRole('tab', { name: '经营看板' })).toBeVisible();
});

it('includes the active business filters in the sticky stack below the primary tabs', async () => {
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  const period = await screen.findByRole('combobox', { name: '经营统计周期' });
  const workbench = period.closest('.operations-workbench');
  expect(workbench).toHaveClass('erp-sticky-list');
  expect(screen.getByRole('tablist')).toHaveAttribute('data-sticky-layer');
  const dashboardFilters = period.closest('.operating-filters');
  expect(dashboardFilters).toHaveAttribute('data-sticky-layer');
  fireEvent.click(screen.getByRole('tab', { name: '详细周报' }));
  await waitFor(() => {
    expect(dashboardFilters).not.toHaveAttribute('data-sticky-layer');
    expect(screen.getByRole('combobox', { name: '经营统计周期' }).closest('.operating-filters')).toHaveAttribute('data-sticky-layer');
  });
});

it('uses this month after a saved preset URL and preserves project and manager filters', async () => {
  window.history.replaceState({}, '', '/workbench?kind=month&date=2025-01-01&project=7&pm=9');
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  expect(await screen.findByLabelText('实际统计范围')).toHaveTextContent('2026-10-01 至 2026-10-31');
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('date')).toBe('2026-10-30'));
  expect(new URLSearchParams(window.location.search).get('project')).toBe('7');
  expect(new URLSearchParams(window.location.search).get('pm')).toBe('9');
});

it('shows a range only for custom and resets its anchor when switching to day', async () => {
  window.history.replaceState({}, '', '/workbench?kind=custom&start=2026-01-01&end=2026-01-31');
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  expect(await screen.findByPlaceholderText('开始日期')).toHaveValue('2026-01-01');
  expect(screen.getByPlaceholderText('结束日期')).toHaveValue('2026-01-31');
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '经营统计周期' }));
  fireEvent.click(await screen.findByText('当日', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('kind')).toBe('day'));
  const now = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai' }).format(new Date());
  expect(new URLSearchParams(window.location.search).get('date')).toBe(now);
  expect(screen.queryByPlaceholderText('开始日期')).not.toBeInTheDocument();
  expect(screen.queryByPlaceholderText('结束日期')).not.toBeInTheDocument();
});

const tabNames = () => screen.getAllByRole('tab').map(tab => tab.textContent);
const tabParam = () => new URLSearchParams(window.location.search).get('tab');

it('puts the finance home tab first yet keeps combined accounts on the operations dashboard', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: true, can_view_cash: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const navigate = vi.fn();
  const { unmount } = render(<OperationsWorkbench path="/workbench" navigate={navigate} capabilities={financeCapabilities} canViewPeopleDashboard canViewFinanceHome />);
  await screen.findByRole('tab', { name: '经营看板' });
  expect(tabNames()).toEqual(['财务首页', '经营看板', '详细周报', '人事看板']);
  expect(screen.getByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
  // Inactive tabs stay unrendered, so the dashboard landing issues no finance reads.
  expect(screen.queryByText('finance-home-content')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '财务首页' }));
  expect(await screen.findByText('finance-home-content')).toBeVisible();
  await waitFor(() => expect(tabParam()).toBe('finance'));
  fireEvent.click(screen.getByRole('button', { name: 'finance-card' }));
  expect(navigate).toHaveBeenCalledWith('/workbench/cash');
  fireEvent.click(screen.getByRole('tab', { name: '人事看板' }));
  expect(await screen.findByText('people-dashboard-content')).toBeVisible();
  await waitFor(() => expect(tabParam()).toBe('people'));
  unmount();

  window.history.replaceState({}, '', '/workbench?tab=people');
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} capabilities={financeCapabilities} canViewPeopleDashboard={false} canViewFinanceHome={false} />);
  await screen.findByRole('tab', { name: '经营看板' });
  expect(tabNames()).toEqual(['经营看板', '详细周报']);
  expect(screen.getByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
});

it('opens finance-only accounts on the finance home tab and forbids the workbench without it', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: false, can_view_cash: true, can_view_bank_accounts: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const navigate = vi.fn();
  const { unmount } = render(<OperationsWorkbench path="/" navigate={navigate} capabilities={financeCapabilities} canViewFinanceHome />);
  expect(await screen.findByText('finance-home-content')).toBeVisible();
  expect(tabNames()).toEqual(['财务首页']);
  await waitFor(() => expect(tabParam()).toBe('finance'));
  expect(navigate).not.toHaveBeenCalled();
  unmount();

  // Balance-only or ledger-less finance capabilities do not open an empty finance tab.
  render(<OperationsWorkbench path="/" navigate={vi.fn()} capabilities={financeCapabilities} canViewFinanceHome={false} />);
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeVisible();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
});

it('lands accounts without operating reports on the people tab beside the finance home tab', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: false, can_view_cash: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  render(<OperationsWorkbench path="/" navigate={vi.fn()} capabilities={financeCapabilities} canViewPeopleDashboard canViewFinanceHome />);
  expect(await screen.findByText('people-dashboard-content')).toBeVisible();
  expect(tabNames()).toEqual(['财务首页', '人事看板']);
  expect(screen.getByRole('tab', { name: '人事看板' })).toHaveAttribute('aria-selected', 'true');
  fireEvent.click(screen.getByRole('tab', { name: '财务首页' }));
  expect(await screen.findByText('finance-home-content')).toBeVisible();
  await waitFor(() => expect(tabParam()).toBe('finance'));
});

it.each(['finance', 'cash'])('waits for global capabilities before resolving ?tab=%s', async requested => {
  window.history.replaceState({}, '', `/workbench?tab=${requested}`);
  const { rerender, unmount } = render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} canViewFinanceHome={null} />);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/capabilities', expect.anything()));
  await act(async () => {});
  expect(screen.getByRole('region', { name: '工作台正在加载' })).toBeVisible();
  expect(tabParam()).toBe(requested);
  rerender(<OperationsWorkbench path="/workbench" navigate={vi.fn()} capabilities={financeCapabilities} canViewFinanceHome />);
  expect(await screen.findByText('finance-home-content')).toBeVisible();
  expect(screen.getByRole('tab', { name: '财务首页' })).toHaveAttribute('aria-selected', 'true');
  // The former finance tab key is rewritten to the finance home tab.
  await waitFor(() => expect(tabParam()).toBe('finance'));
  unmount();

  // Without the finance home the link falls back to the account's landing tab.
  window.history.replaceState({}, '', `/workbench?tab=${requested}`);
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} canViewFinanceHome={false} />);
  expect(await screen.findByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
  await waitFor(() => expect(tabParam()).toBe('dashboard'));
});

it('opens the workbench for HR-only users with just the people dashboard tab', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: false, can_view_cash: false, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const { unmount } = render(<OperationsWorkbench path="/" navigate={vi.fn()} canViewPeopleDashboard />);
  expect(await screen.findByText('people-dashboard-content')).toBeVisible();
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['人事看板']);
  unmount();

  render(<OperationsWorkbench path="/" navigate={vi.fn()} canViewPeopleDashboard={null} />);
  expect(await screen.findByRole('region', { name: '工作台正在加载' })).toBeVisible();
});

it('notifies mounted workbench only for same-path query navigation', async () => {
  const popstate = vi.fn();
  const navigate = vi.fn((url: string) => window.history.pushState({}, '', url));
  window.addEventListener('popstate', popstate);
  try {
    render(<OperationsWorkbench path="/workbench" navigate={navigate} />);
    await screen.findByRole('button', { name: 'same-path' });
    fireEvent.click(screen.getByRole('button', { name: 'cross-path' }));
    expect(popstate).toHaveBeenCalledTimes(0);
    window.history.replaceState({}, '', '/workbench');
    fireEvent.click(screen.getByRole('button', { name: 'same-path' }));
    expect(popstate).toHaveBeenCalledTimes(1);
  } finally {
    window.removeEventListener('popstate', popstate);
  }
});

it('avoids operating URL pollution on finance/people tabs and restores tab & operating scope on bare return', async () => {
  window.history.replaceState({}, '', '/?tab=dashboard&kind=custom&start=2026-10-01&end=2026-10-29&project=7&pm=9');
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: true, can_view_cash: true, finance_access: true, scope: 'all', can_submit: false }
    : { total: 0, items: [] }));
  const view = render(
    <PilotNavigationProvider userId={1} path="/">
      <OperationsWorkbench path="/" navigate={vi.fn()} capabilities={financeCapabilities} canViewPeopleDashboard canViewFinanceHome />
    </PilotNavigationProvider>,
  );
  await screen.findByPlaceholderText('开始日期');
  fireEvent.click(screen.getByRole('tab', { name: '财务首页' }));
  await screen.findByText('finance-home-content');
  await waitFor(() => expect(window.location.search).toBe('?tab=finance'));

  fireEvent.click(screen.getByRole('tab', { name: '经营看板' }));
  await screen.findByPlaceholderText('开始日期');
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('project')).toBe('7'));
  expect(new URLSearchParams(window.location.search).get('pm')).toBe('9');
  expect(new URLSearchParams(window.location.search).get('start')).toBe('2026-10-01');
  view.unmount();

  // Returning to bare "/" restores persisted operating filters.
  window.history.replaceState({}, '', '/');
  render(
    <PilotNavigationProvider userId={1} path="/">
      <OperationsWorkbench path="/" navigate={vi.fn()} capabilities={financeCapabilities} canViewPeopleDashboard canViewFinanceHome />
    </PilotNavigationProvider>,
  );
  expect(await screen.findByPlaceholderText('开始日期')).toHaveValue('2026-10-01');
  expect(screen.getByPlaceholderText('结束日期')).toHaveValue('2026-10-29');
  expect(new URLSearchParams(window.location.search).get('project')).toBe('7');
  expect(new URLSearchParams(window.location.search).get('pm')).toBe('9');
});

function mockCurrentWeek(week: { quantity_unit: string | null; can_create: boolean }) {
  window.history.replaceState({}, '', '/workbench?kind=custom&start=2026-10-01&end=2026-10-12&project=7');
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('capabilities')) return ok({ can_view: true, scope: 'self', can_submit: true, current_week_start: '2026-10-30' });
    if (path.endsWith('/projects')) return ok({ total: 1, items: [{ id: 7, name: '甲项目', code: 'P07', can_submit: true }] });
    return ok({
      project_id: 7, project_name: '甲项目', week_start: '2026-10-30', week_end: '2026-11-05',
      confirmation_status: week.can_create ? 'UNSUBMITTED' : 'NOT_REQUIRED',
      reference_unit: '小时', issues: [], warnings: [], metrics: [], automatic_quantity: '8', ...week,
    });
  });
}

it.each(['小时', '人月', '件'])('uses the current week checked unit %s even when browsing an older period', async unit => {
  mockCurrentWeek({ quantity_unit: unit, can_create: true });
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  const create = await screen.findByRole('button', { name: '填写本周周报' });
  await waitFor(() => expect(create).toBeEnabled());
  fireEvent.click(create);
  const quantity = await screen.findByLabelText('核对有效量（选填）');
  expect(quantity.parentElement).toHaveTextContent(unit);
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/projects/{project_id}/weeks/{week_start}',
    expect.objectContaining({ params: { path: { project_id: 7, week_start: '2026-10-30' } } }));
});

it('does not submit when the project week no longer requires a report', async () => {
  mockCurrentWeek({ quantity_unit: null, can_create: false });
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  const create = await screen.findByRole('button', { name: '填写本周周报' });
  await waitFor(() => expect(create).toBeEnabled());
  fireEvent.click(create);
  expect(await screen.findByText('本周无需填报')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '提交周报' })).not.toBeInTheDocument();
});

it('calibrates reversed custom URL dates without firing invalid requests and explains disabled submit button', async () => {
  window.history.replaceState({}, '', '/workbench?kind=custom&start=2026-10-31&end=2026-10-01');
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: true, can_view_cash: false, scope: 'all', can_submit: true, current_week_start: '2026-10-30' }
    : { total: 0, items: [] }));
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  expect(await screen.findByText(/开始日期不能晚于结束日期/)).toBeVisible();
  expect(screen.getByPlaceholderText('开始日期')).toHaveValue('2026-10-01');
  expect(screen.getByPlaceholderText('结束日期')).toHaveValue('2026-10-31');
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    '/api/v1/annotation-projects/operations/projects',
    expect.objectContaining({ params: { query: expect.objectContaining({ start: '2026-10-01', end: '2026-10-31' }) } }),
  ));
  expect(get.mock.calls.some(([, options]) => options?.params?.query?.start === '2026-10-31')).toBe(false);
  const submitBtn = screen.getByRole('button', { name: '填写本周周报' });
  expect(submitBtn).toBeDisabled();
  fireEvent.mouseEnter(submitBtn.parentElement!);
  expect(await screen.findByText(/请先在左侧「项目范围」中选择单个项目/)).toBeInTheDocument();
});
