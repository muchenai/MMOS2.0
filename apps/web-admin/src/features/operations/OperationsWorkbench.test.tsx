import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import OperationsWorkbench from './OperationsWorkbench';

vi.mock('./OperatingDashboard', () => ({ OperatingDashboard: ({ navigate }: { navigate: (url: string) => void }) => <><button onClick={() => navigate('/workbench?tab=reports')}>same-path</button><button onClick={() => navigate('/workbench/reports/1')}>cross-path</button></> }));
vi.mock('./CashOverview', () => ({ CashOverview: () => null }));
vi.mock('../hr/PeopleDashboardPage', () => ({ PeopleDashboardPage: () => <div>people-dashboard-content</div> }));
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

it('keeps the dashboard query in normal flow below the primary tab bar', async () => {
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} />);
  const period = await screen.findByRole('combobox', { name: '经营统计周期' });
  expect(screen.getByRole('tablist')).toHaveAttribute('data-sticky-layer');
  expect(period.closest('[data-sticky-layer]')).toBeNull();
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

it('links to the finance home instead of a finance tab and adds the people tab only with HR dashboard access', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: true, can_view_cash: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const navigate = vi.fn();
  const { unmount } = render(<OperationsWorkbench path="/workbench" navigate={navigate} canViewPeopleDashboard canViewFinanceHome />);
  await screen.findByRole('tab', { name: '经营看板' });
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['经营看板', '详细周报', '人事看板']);
  fireEvent.click(screen.getByRole('button', { name: '财务首页' }));
  expect(navigate).toHaveBeenCalledWith('/finance');
  fireEvent.click(screen.getByRole('tab', { name: '人事看板' }));
  expect(await screen.findByText('people-dashboard-content')).toBeVisible();
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('tab')).toBe('people'));
  unmount();

  window.history.replaceState({}, '', '/workbench?tab=people');
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} canViewPeopleDashboard={false} canViewFinanceHome={false} />);
  await screen.findByRole('tab', { name: '经营看板' });
  expect(screen.queryByRole('tab', { name: '人事看板' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '财务首页' })).not.toBeInTheDocument();
  expect(screen.getByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
});

it('sends finance-only accounts to the finance home and forbids them without it', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: false, can_view_cash: true, can_view_bank_accounts: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const navigate = vi.fn();
  const { unmount } = render(<OperationsWorkbench path="/" navigate={navigate} canViewFinanceHome />);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/finance', { replace: true }));
  expect(screen.getByRole('region', { name: '工作台正在加载' })).toBeVisible();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  unmount();

  // Balance-only or ledger-less finance capabilities no longer open an empty finance tab.
  render(<OperationsWorkbench path="/" navigate={vi.fn()} canViewFinanceHome={false} />);
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeVisible();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
});

it('keeps the people tab beside the finance home link for accounts without operating reports', async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith('capabilities')
    ? { can_view: false, can_view_cash: true, finance_access: true, scope: 'self', can_submit: false }
    : { total: 0, items: [] }));
  const navigate = vi.fn();
  render(<OperationsWorkbench path="/" navigate={navigate} canViewPeopleDashboard canViewFinanceHome />);
  expect(await screen.findByText('people-dashboard-content')).toBeVisible();
  expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['人事看板']);
  fireEvent.click(screen.getByRole('button', { name: '财务首页' }));
  expect(navigate).toHaveBeenCalledWith('/finance');
  expect(navigate).not.toHaveBeenCalledWith('/finance', { replace: true });
});

it('replaces the old finance tab link with the finance home once global capabilities allow it', async () => {
  window.history.replaceState({}, '', '/workbench?tab=cash');
  const navigate = vi.fn();
  const { rerender, unmount } = render(<OperationsWorkbench path="/workbench" navigate={navigate} canViewFinanceHome={null} />);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/capabilities', expect.anything()));
  await act(async () => {});
  expect(screen.getByRole('region', { name: '工作台正在加载' })).toBeVisible();
  expect(navigate).not.toHaveBeenCalled();
  rerender(<OperationsWorkbench path="/workbench" navigate={navigate} canViewFinanceHome />);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/finance', { replace: true }));
  unmount();

  // Without the finance home the old tab falls back to the first workbench tab.
  render(<OperationsWorkbench path="/workbench" navigate={vi.fn()} canViewFinanceHome={false} />);
  expect(await screen.findByRole('tab', { name: '经营看板' })).toHaveAttribute('aria-selected', 'true');
  await waitFor(() => expect(new URLSearchParams(window.location.search).get('tab')).toBe('dashboard'));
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
