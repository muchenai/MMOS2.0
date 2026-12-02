import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { TodoList } from './TodoList';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { pendingApproval } from '../../test/pendingInboxFixture';

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get } }));
const caps = { can_view: true, can_submit: true, can_comment: true, is_finance: false, can_supervise: true };
const issue = { id: 1, project_id: 7, project_name: '经营项目', pm_id: 3, pm_name: '张经理', kind: 'OPERATING_RECONCILE', title: '核对经营数据', week_start: '2025-01-03', report_id: null, created_at: '2025-01-03T08:00:00Z', can_create: false, target_url: '/projects/7', issues: [{ code: 'A', message: '来源同步失败' }, { code: 'B', message: '岗位成本未配置' }] };
const approval = { id: 8, title: '报价审核事项', type: 'PROJECT_QUOTATION', customer_name: '客户', initiator_name: '林清', initiator_department_name: '交付部', round: 1, status: 'PENDING', can_review: true, created_at: '2026-10-29T01:00:00Z', handled_at: null };
const ok = (data: unknown) => ({ data, response: new Response() });
function reply(path: string) {
  if (path.endsWith('/operations/capabilities')) return ok(caps);
  if (path.endsWith('/operations/issues')) return ok({ count: 1, items: [issue] });
  if (path.endsWith('/operations/managers')) return ok({ items: [{ pm_id: 3, pm_name: '张经理' }] });
  if (path.endsWith('/project-manager-todos')) return ok({ count: 1, items: [{ id: '3:8', pm_id: 3, pm_name: '张经理', title: '经理业务事项', type: 'PROJECT_QUOTATION', owner_basis: 'REVIEWER', status: 'PENDING', created_at: '2026-10-23T01:00:00Z' }] });
  if (path.endsWith('/project-work-items')) return ok({ count: 1, items: [{ id: 3, project_id: 7, project_code: 'C007', project_name: '待启动项目', title: '提交产出表链接', status: 'OPEN', created_at: '2026-10-23T10:00:00+08:00', completed_at: null, target_url: '/projects/7/startup/OUTPUT' }] });
  return ok({ count: 21, items: path.endsWith('/pending-inbox') ? [pendingApproval(approval)] : [approval] });
}
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); window.history.replaceState(null, '', '/todos'); get.mockImplementation(async (path: string) => reply(path)); });
function mount() { return render(<AppProviders><TodoList navigate={vi.fn()} /></AppProviders>); }

it('keeps the scope switch on the primary tab bar in both personal and supervision views', async () => {
  mount();
  const managers = await screen.findByRole('radio', { name: '项目经理督办' });
  const personalBar = screen.getByRole('tab', { name: '审批待办' }).closest('.ant-tabs-nav');
  expect.soft(personalBar).toContainElement(managers);
  expect.soft(screen.queryByRole('heading', { name: '待办中心' })).not.toBeInTheDocument();

  fireEvent.click(managers);
  const supervisionBar = (await screen.findByRole('tab', { name: '业务待办' })).closest('.ant-tabs-nav');
  const mine = screen.getByRole('radio', { name: '我的待办' });
  expect(supervisionBar).toContainElement(mine);
  fireEvent.click(mine);
  expect(await screen.findByRole('tab', { name: '审批待办' })).toHaveAttribute('aria-selected', 'true');
});

it('sends separate personal and supervision scopes and returns to personal on switching back', async () => {
  mount();
  fireEvent.click(await screen.findByRole('tab', { name: '经营核对' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/issues', expect.objectContaining({ params: { query: expect.objectContaining({ scope: 'mine' }) } })));
  get.mockClear();
  fireEvent.click(screen.getByRole('radio', { name: '项目经理督办' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/issues', expect.objectContaining({ params: { query: expect.objectContaining({ scope: 'supervision' }) } })));
  fireEvent.click(screen.getByRole('radio', { name: '我的待办' }));
  get.mockClear();
  fireEvent.click(await screen.findByRole('tab', { name: '经营核对' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/operations/issues', expect.objectContaining({ params: { query: expect.objectContaining({ scope: 'mine' }) } })));
});

it('keeps operating and startup queues out of the default approval list and loads them on selection', async () => {
  mount();
  await screen.findByText('报价审核事项');
  expect(await screen.findByRole('tab', { name: '经营核对' })).toBeVisible();
  expect(screen.queryByText('经营项目')).not.toBeInTheDocument();
  expect(screen.queryByText('提交产出表链接')).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => /operations\/issues|project-work-items/.test(path))).toBe(false);
  fireEvent.click(screen.getByRole('tab', { name: '经营核对' }));
  await screen.findByText('经营项目');
  expect(screen.queryByText('报价审核事项')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /查看.*原因/ }));
  expect(await screen.findByText('岗位成本未配置')).toBeVisible();
});

it('restores the approval category and page after visiting a detail', async () => {
  const view = mount();
  await screen.findByText('报价审核事项');
  fireEvent.click(screen.getByRole('tab', { name: '我已处理' }));
  await screen.findByRole('columnheader', { name: '处理结果' });
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/approvals/todos', expect.objectContaining({ params: { query: { tab: 'HANDLED', offset: 10, limit: 10 } } })));
  view.unmount(); mount();
  expect(await screen.findByRole('tab', { name: '我已处理' })).toHaveAttribute('aria-selected', 'true');
  await waitFor(() => expect(get.mock.calls.some(([path, options]) => path.endsWith('/todos') && options.params.query.tab === 'HANDLED' && options.params.query.offset === 10)).toBe(true));
});

it('separates read-only manager business supervision from operating issues', async () => {
  mount();
  fireEvent.click(await screen.findByRole('radio', { name: '项目经理督办' }));
  await screen.findByText('经营项目');
  expect(screen.queryByText('经理业务事项')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '业务待办' }));
  await screen.findByText('经理业务事项');
  expect(screen.queryByText('经营项目')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /通过|退回/ })).not.toBeInTheDocument();
});

it('removes operating data and supervision immediately on revoked permissions', async () => {
  mount(); fireEvent.click(await screen.findByRole('tab', { name: '经营核对' }));
  await screen.findByText('经营项目');
  get.mockImplementation(async (path: string) => path.endsWith('/operations/capabilities') ? ok({ ...caps, can_view: false, can_supervise: false }) : reply(path));
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await waitFor(() => expect(screen.queryByText('经营项目')).not.toBeInTheDocument());
  expect(screen.queryByRole('tab', { name: '经营核对' })).not.toBeInTheDocument();
  expect(screen.queryByRole('radio', { name: '项目经理督办' })).not.toBeInTheDocument();
  expect(await screen.findByText('报价审核事项')).toBeVisible();
});

it('returns to the last available page when a saved page becomes empty after handling tasks', async () => {
  sessionStorage.setItem('mmos.todo-page.approval.PENDING', JSON.stringify({ page: 2, pageSize: 10 }));
  get.mockImplementation(async (path: string, options: { params?: { query?: { offset?: number } } }) => {
    if (path.endsWith('/pending-inbox')) return ok({ count: 10, items: options.params?.query?.offset === 0 ? [pendingApproval(approval)] : [] });
    return reply(path);
  });
  mount();
  expect(await screen.findByText('报价审核事项')).toBeVisible();
  expect(JSON.parse(sessionStorage.getItem('mmos.todo-page.approval.PENDING')!)).toEqual({ page: 1, pageSize: 10 });
});

it('keeps an open reason drawer readable during background refresh but clears it on permission change', async () => {
  mount(); fireEvent.click(await screen.findByRole('tab', { name: '经营核对' }));
  fireEvent.click(await screen.findByRole('button', { name: /查看.*原因/ }));
  expect(await screen.findByRole('dialog')).toHaveTextContent('岗位成本未配置');
  get.mockImplementation(async (path: string) => path.endsWith('/operations/issues') ? new Promise(() => {}) : reply(path));
  await act(async () => { window.dispatchEvent(new Event('focus')); });
  expect(screen.getByRole('dialog')).toHaveTextContent('岗位成本未配置');
  get.mockImplementation(async (path: string) => path.endsWith('/operations/capabilities') ? ok({ ...caps, can_view: false, can_supervise: false }) : reply(path));
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  expect(screen.queryByText('岗位成本未配置')).not.toBeInTheDocument();
});
