import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { ApiError } from '../projects/api';
import { OperatingIssues } from './OperatingTodoPanels';
import { TodoList } from './TodoList';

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
function mount(navigate = vi.fn()) { return render(<AppProviders><TodoList navigate={navigate} canViewOutputTasks={false} /></AppProviders>); }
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
