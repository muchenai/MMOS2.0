import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ApiError } from '../projects/api';
import { OperatingIssues } from './OperatingTodoPanels';
import { TodoList } from './TodoList';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { TODO_CHANGED } from './api';

const api = vi.hoisted(() => ({ capabilities: vi.fn(), issues: vi.fn(), managers: vi.fn(), supervision: vi.fn() }));
vi.mock('./operatingTodoApi', () => ({ operatingTodoApi: api }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: vi.fn(async () => ({ data: { count: 0, items: [] }, response: new Response() })) } }));
const caps = { can_view: true, can_submit: true, can_comment: true, is_finance: false, can_supervise: true };
const issue = { id: 1, project_id: 7, project_name: '经营项目', pm_id: 3, pm_name: '张经理', kind: 'OPERATING_RECONCILE', title: '核对经营数据', week_start: '2025-01-03', report_id: null, created_at: '2025-01-03T08:00:00Z', can_create: false, target_url: '/projects/7', issues: [{ code: 'HISTORICAL_UNSUBMITTED', message: '历史周尚未提交，目前仅支持修改已有历史周报' }] };
beforeEach(() => {
  vi.resetAllMocks();
  sessionStorage.clear();
  api.capabilities.mockResolvedValue(caps);
  api.issues.mockResolvedValue({ count: 1, items: [issue] });
  api.managers.mockResolvedValue({ items: [{ pm_id: 3, pm_name: '张经理' }] });
  api.supervision.mockResolvedValue({ count: 1, items: [{ id: '3:8', task_id: 8, pm_id: 3, pm_name: '张经理', title: '报价待办', type: 'PROJECT_QUOTATION', status: 'PENDING', created_at: '2026-10-23T01:00:00Z', can_review: false }] });
});
function mount(navigate = vi.fn()) { return render(<AppProviders><TodoList navigate={navigate} /></AppProviders>); }
afterEach(() => vi.useRealTimers());

it.each([false, true])('does not interrupt a slow operating issue refresh (compact=%s)', async compact => {
  vi.useFakeTimers();
  let finish!: (value: { count: number; items: typeof issue[] }) => void;
  const pending = new Promise<{ count: number; items: typeof issue[] }>(resolve => { finish = resolve; });
  api.issues.mockResolvedValueOnce({ count: 1, items: [issue] }).mockReturnValueOnce(pending).mockResolvedValue({ count: 1, items: [{ ...issue, project_name: '最新经营项目' }] });
  render(<AppProviders><OperatingIssues navigate={vi.fn()} compact={compact} /></AppProviders>);
  await act(async () => {});
  expect(screen.getByText('经营项目')).toBeVisible();
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  const signal = api.issues.mock.calls[1][1] as AbortSignal;
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); window.dispatchEvent(new Event('focus')); });
  expect(signal.aborted).toBe(false);
  expect(api.issues).toHaveBeenCalledTimes(2);
  if (compact) expect(screen.getByText('经营项目')).toBeVisible();
  await act(async () => { finish({ count: 1, items: [{ ...issue, project_name: '最新经营项目' }] }); });
  expect(screen.getByText('最新经营项目')).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); });
  expect(api.issues).toHaveBeenCalledTimes(3);
});

it('still refreshes explicit todo changes and clears denied items on permission invalidation', async () => {
  vi.useFakeTimers();
  api.issues.mockResolvedValueOnce({ count: 1, items: [issue] }).mockReturnValueOnce(new Promise(() => {})).mockResolvedValueOnce({ count: 1, items: [{ ...issue, project_name: '变更后的经营项目' }] }).mockRejectedValue(new ApiError(403, '已撤权'));
  render(<AppProviders><OperatingIssues navigate={vi.fn()} compact /></AppProviders>);
  await act(async () => {});
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  const signal = api.issues.mock.calls[1][1] as AbortSignal;
  await act(async () => { window.dispatchEvent(new Event(TODO_CHANGED)); });
  expect(signal.aborted).toBe(true);
  expect(screen.getByText('变更后的经营项目')).toBeVisible();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByText('变更后的经营项目')).not.toBeInTheDocument();
  await act(async () => {});
  expect(screen.getByText('当前无权访问或记录不存在，已清除页面资料。')).toBeVisible();
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); window.dispatchEvent(new Event('focus')); });
  expect(api.issues).toHaveBeenCalledTimes(4);
});

it('does not let polling replace a pending pagination request', async () => {
  vi.useFakeTimers();
  let finish!: (value: { count: number; items: typeof issue[] }) => void;
  api.issues.mockResolvedValueOnce({ count: 21, items: [issue] }).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
  render(<AppProviders><OperatingIssues navigate={vi.fn()} /></AppProviders>);
  await act(async () => {});
  fireEvent.click(screen.getByTitle('2'));
  const signal = api.issues.mock.calls[1][1] as AbortSignal;
  await act(async () => { await vi.advanceTimersByTimeAsync(60000); window.dispatchEvent(new Event('focus')); });
  expect(signal.aborted).toBe(false);
  expect(api.issues).toHaveBeenCalledTimes(2);
  expect(api.issues.mock.calls[1][0]).toEqual({ scope: 'mine', offset: 20, limit: 20, pm_id: undefined });
  await act(async () => { finish({ count: 21, items: [{ ...issue, project_name: '第二页项目' }] }); });
  expect(screen.getByText('第二页项目')).toBeVisible();
});
it('shows PMO mine and manager views with read-only original approval supervision', async () => {
  mount();
  await screen.findByRole('radio', { name: '项目经理督办' });
  expect(screen.getByRole('tab', { name: '待我处理' })).toBeVisible();
  fireEvent.click(screen.getByRole('radio', { name: '项目经理督办' }));
  fireEvent.click(await screen.findByRole('tab', { name: '业务待办' }));
  await screen.findByText('报价待办');
  expect(screen.queryByRole('button', { name: /审核通过|通过并立项|退回申请/ })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '待我处理' })).not.toBeInTheDocument();
});
it('keeps historical unresolved items on their original project and week', async () => {
  const navigate = vi.fn(); render(<AppProviders><OperatingIssues navigate={navigate} /></AppProviders>);
  await screen.findByText('2025-01-03');
  fireEvent.click(screen.getByRole('button', { name: '查看项目' }));
  expect(navigate).toHaveBeenCalledWith('/projects/7');
  expect(screen.getByText(/历史周尚未提交/)).toBeInTheDocument();
});
it('shows original-creator applications and assigned business work without action buttons', async () => {
  api.supervision.mockResolvedValue({ count: 2, items: [
    { id: 'application:1', task_id: null, pm_id: 3, pm_name: '张经理', title: '待提交立项', type: 'PROJECT_INITIATION', source: 'APPLICATION', owner_basis: 'ORIGINAL_CREATOR', status: 'EDITING', created_at: '2026-10-23T01:00:00Z', can_review: false },
    { id: 'work-item:2', task_id: null, pm_id: 3, pm_name: '张经理', title: '提交产出表链接', type: 'STARTUP_OUTPUT', source: 'WORK_ITEM', owner_basis: 'ASSIGNEE', status: 'OPEN', created_at: '2026-10-23T01:00:00Z', can_review: false },
  ] });
  const navigate = vi.fn(); mount(navigate);
  fireEvent.click(await screen.findByRole('radio', { name: '项目经理督办' }));
  fireEvent.click(await screen.findByRole('tab', { name: '业务待办' }));
  await screen.findByText('提交产出表链接');
  expect(screen.getByText('原创建人')).toBeVisible();
  expect(screen.getByText('原业务负责人')).toBeVisible();
  expect(screen.getByText('编辑中')).toBeVisible();
  expect(screen.queryByRole('button', { name: /提交立项|审核通过|退回申请/ })).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
});
it('does not show operating queues or supervisor tabs to finance-only capability', async () => {
  api.capabilities.mockResolvedValue({ ...caps, can_submit: false, can_comment: false, can_supervise: false, is_finance: true });
  mount();
  await waitFor(() => expect(api.capabilities).toHaveBeenCalled());
  expect(screen.getByRole('tab', { name: '待我处理' })).toBeVisible();
  expect(api.issues).not.toHaveBeenCalled();
  expect(api.supervision).not.toHaveBeenCalled();
});
it('preserves original approvals on forbidden operating capability lookup', async () => {
  api.capabilities.mockRejectedValue(new ApiError(403, '禁止'));
  mount();
  await waitFor(() => expect(api.capabilities).toHaveBeenCalled());
  expect(screen.getByRole('tab', { name: '待我处理' })).toBeVisible();
  expect(api.issues).not.toHaveBeenCalled();
});

it('preserves the existing todo selection when operating capabilities arrive late', async () => {
  let resolveCapabilities!: (value: typeof caps) => void;
  api.capabilities.mockReturnValue(new Promise<typeof caps>(resolve => { resolveCapabilities = resolve; }));
  mount();
  fireEvent.click(screen.getByRole('tab', { name: '我已处理' }));
  await act(async () => { resolveCapabilities(caps); });
  await screen.findByRole('radio', { name: '项目经理督办' });
  expect(screen.getByRole('tab', { name: '我已处理' })).toHaveAttribute('aria-selected', 'true');
});

it('navigates from manager business todos, maps all approval types, and distinguishes historical week actions', async () => {
  api.supervision.mockResolvedValue({
    count: 2,
    items: [
      { id: 'application:11', task_id: null, pm_id: 3, pm_name: '张经理', title: '子项目立项', type: 'PROJECT_SUBPROJECT', source: 'APPLICATION', owner_basis: 'ORIGINAL_CREATOR', status: 'EDITING', created_at: '2026-10-23T01:00:00Z', can_review: false, target_url: '/applications/11' },
      { id: '3:12', task_id: 12, pm_id: 3, pm_name: '张经理', title: '入职跟进：张三', type: 'HR_ONBOARDING_FOLLOWUP', source: 'APPROVAL', owner_basis: 'TASK_ASSIGNEE', status: 'PENDING', created_at: '2026-10-23T02:00:00Z', can_review: false, target_url: '/todos/12' },
    ],
  });
  const navigate = vi.fn();
  mount(navigate);
  fireEvent.click(await screen.findByRole('radio', { name: '项目经理督办' }));
  fireEvent.click(await screen.findByRole('tab', { name: '业务待办' }));
  expect(await screen.findByText('子项目立项审核')).toBeVisible();
  expect(screen.getByText('入职跟进')).toBeVisible();
  fireEvent.click(screen.getAllByRole('button', { name: '查看详情' })[0]);
  expect(navigate).toHaveBeenCalledWith('/applications/11');

  api.issues.mockResolvedValue({
    count: 2,
    items: [
      { ...issue, id: 2, week_start: '2025-01-03', can_create: true, target_url: '/workbench/projects/7/weeks/2025-01-03' },
      { ...issue, id: 3, week_start: '2025-01-10', can_create: false, target_url: '/workbench/projects/7/weeks/2025-01-10' },
    ],
  });
  const issueNav = vi.fn();
  render(<AppProviders><OperatingIssues navigate={issueNav} /></AppProviders>);
  expect(await screen.findByRole('button', { name: '补填该周' })).toBeVisible();
  expect(screen.getByRole('button', { name: '查看周报预览' })).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '查看周报预览' }));
  expect(issueNav).toHaveBeenCalledWith('/workbench/projects/7/weeks/2025-01-10');
});

it('does not self-trigger a duplicate issues fetch when count changes', async () => {
  api.issues.mockResolvedValueOnce({ count: 1, items: [issue] }).mockResolvedValueOnce({ count: 2, items: [issue, { ...issue, id: 2 }] });
  render(<AppProviders><OperatingIssues navigate={vi.fn()} /></AppProviders>);
  await screen.findByText('经营项目');
  expect(api.issues).toHaveBeenCalledTimes(1);
  fireEvent.click(screen.getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(api.issues).toHaveBeenCalledTimes(2));
  await new Promise(resolve => setTimeout(resolve, 20));
  expect(api.issues).toHaveBeenCalledTimes(2);
});
