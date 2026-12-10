import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { CliPlanPage } from './CliPlanPage';
const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: api }));
const id = 'f365e6ba-1800-4ec0-a9d2-0d5cb69400a1';
const plan = { id, command_id: 'project.reassign', operation_revision: '1', status: 'PENDING',
  expires_at: '2099-01-01T00:00:00Z', params: { id: 3, version: 7, reason: '<img src=x onerror=alert(1)>' },
  bindings: { members: [12], evidence: '合同', downstream: ['财务交接'] },
  impact: { action: 'project.reassign', to_status: 'TRIAL', amount: '9007199254740993.01', creates: ['group'] } };
const result = (data: unknown) => ({ data: { ok: true, data }, response: { ok: true } });
beforeEach(() => { vi.resetAllMocks(); api.GET.mockResolvedValue(result(plan)); });
it('shows server facts escaped and confirms only after explicit acknowledgement with empty body', async () => {
  api.POST.mockResolvedValue(result({ ...plan, status: 'CONFIRMED' }));
  const { container } = render(<CliPlanPage planId={id} />);
  await screen.findByText('9007199254740993.01');
  expect(screen.getByText('Session 确认；不证明真人在场')).toBeInTheDocument();
  expect(screen.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument();
  expect(container.querySelector('img')).toBeNull();
  expect(screen.getByText('财务交接')).toBeInTheDocument();
  expect(screen.getByText('合同')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认此计划' })).toBeDisabled();
  expect(api.POST).not.toHaveBeenCalled();
  fireEvent.click(screen.getByLabelText('我已核对以上对象、动作和实际影响'));
  fireEvent.click(screen.getByRole('button', { name: '确认此计划' }));
  await screen.findByText('已确认，请返回 CLI 使用原计划和幂等键执行。');
  expect(api.POST).toHaveBeenCalledExactlyOnceWith('/api/v1/assistant/plans/{plan_id}/confirmation', {
    params: { path: { plan_id: id } }, body: {},
  });
});
it('blocks expired plans', async () => {
  api.GET.mockResolvedValue(result({ ...plan, expires_at: '2000-01-01T00:00:00Z' }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText('计划已到期，请在 CLI 重新生成计划。');
  expect(screen.getByRole('button', { name: '确认此计划' })).toBeDisabled();
});
it.each(['SCOPE_DENIED', 'PLAN_STALE', 'PLAN_EXPIRED', 'AUTHENTICATION_REQUIRED'])('preserves %s and blocks further confirmation', async code => {
  api.POST.mockResolvedValue({ error: { ok: false, error: { code }, request_id: 'trace-1' }, response: { ok: false } });
  render(<CliPlanPage planId={id} />);
  await screen.findByText('9007199254740993.01');
  fireEvent.click(screen.getByLabelText('我已核对以上对象、动作和实际影响'));
  fireEvent.click(screen.getByRole('button', { name: '确认此计划' }));
  await screen.findByText(new RegExp(code));
  expect(screen.getByText(/trace-1/)).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole('button', { name: '确认此计划' })).toBeDisabled());
  expect(screen.queryByText('已确认，请返回 CLI 使用原计划和幂等键执行。')).toBeNull();
});
it('does not trust URL facts or invalid identifiers', async () => {
  render(<CliPlanPage planId="invalid?impact=approve" />);
  await screen.findByText('计划链接无效，请从 CLI 重新获取。');
  await waitFor(() => expect(api.GET).not.toHaveBeenCalled());
});
it('keeps a failed initial read closed', async () => {
  api.GET.mockResolvedValue({ error: { error: { code: 'FORBIDDEN' } }, response: { ok: false } });
  render(<CliPlanPage planId={id} />);
  await screen.findByText(/FORBIDDEN/);
  expect(screen.queryByRole('button', { name: '确认此计划' })).toBeNull();
});
it('displays item count summary for batch arrays larger than five entries', async () => {
  api.GET.mockResolvedValue(result({
    ...plan,
    impact: { action: 'org.structure.save', items: [1, 2, 3, 4, 5, 6] },
  }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText('共 6 项');
});
