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
it.each([
  ['SCOPE_DENIED', '当前权限不足'],
  ['PLAN_STALE', '业务数据已变化，请返回 CLI 重新生成计划'],
  ['PLAN_EXPIRED', '计划已过期，请返回 CLI 重新生成计划'],
  ['PLAN_CONSUMED', '该计划已执行，无需重复确认'],
  ['AUTHENTICATION_REQUIRED', '登录状态已失效，请重新登录'],
])('maps %s to friendly Chinese, shows secondary request_id, and blocks further confirmation', async (code, message) => {
  api.POST.mockResolvedValue({
    error: { ok: false, error: { code, type: 'request_error', retryable: false, hint: 'Request rejected' }, meta: { request_id: 'trace-1' } },
    response: { ok: false },
  });
  render(<CliPlanPage planId={id} />);
  await screen.findByText('9007199254740993.01');
  fireEvent.click(screen.getByLabelText('我已核对以上对象、动作和实际影响'));
  fireEvent.click(screen.getByRole('button', { name: '确认此计划' }));
  await screen.findByText(message);
  expect(screen.getByText('请求编号：trace-1')).toBeInTheDocument();
  expect(screen.queryByText(new RegExp(code))).toBeNull();
  expect(screen.queryByText(/"ok":false/)).toBeNull();
  await waitFor(() => expect(screen.getByRole('button', { name: '确认此计划' })).toBeDisabled());
  expect(screen.queryByText('已确认，请返回 CLI 使用原计划和幂等键执行。')).toBeNull();
});
it('does not trust URL facts or invalid identifiers', async () => {
  render(<CliPlanPage planId="invalid?impact=approve" />);
  await screen.findByText('计划链接无效，请从 CLI 重新获取。');
  await waitFor(() => expect(api.GET).not.toHaveBeenCalled());
});
it('maps UNKNOWN_PLAN and unknown codes on initial read without dumping raw JSON', async () => {
  api.GET.mockResolvedValueOnce({
    error: {
      ok: false,
      meta: { request_id: 'req-unknown-404' },
      error: { type: 'request_error', code: 'UNKNOWN_PLAN', retryable: false, hint: 'Request rejected' },
    },
    response: { ok: false },
  });
  const { unmount } = render(<CliPlanPage planId={id} />);
  await screen.findByText('计划不存在、已失效或当前账号无权查看');
  expect(screen.getByText('请求编号：req-unknown-404')).toBeInTheDocument();
  expect(screen.queryByText(/UNKNOWN_PLAN/)).toBeNull();
  expect(screen.queryByText(/Request rejected/)).toBeNull();
  expect(screen.queryByRole('button', { name: '确认此计划' })).toBeNull();
  unmount();

  api.GET.mockResolvedValueOnce({
    error: {
      ok: false,
      meta: { request_id: 'req-fallback-500' },
      error: { code: 'SOME_UNMAPPED_BACKEND_ERROR' },
    },
    response: { ok: false },
  });
  render(<CliPlanPage planId={id} />);
  await screen.findByText('服务处理异常，请稍后重试');
  expect(screen.getByText('请求编号：req-fallback-500')).toBeInTheDocument();
  expect(screen.queryByText(/SOME_UNMAPPED_BACKEND_ERROR/)).toBeNull();
});
it('keeps a failed initial read closed', async () => {
  api.GET.mockResolvedValue({ error: { error: { code: 'FORBIDDEN' } }, response: { ok: false } });
  render(<CliPlanPage planId={id} />);
  await screen.findByText('当前无权执行此操作');
  expect(screen.queryByText(/FORBIDDEN/)).toBeNull();
  expect(screen.queryByRole('button', { name: '确认此计划' })).toBeNull();
});
it('collapses long preview_token by default with length badge and bounded expand/collapse toggle', async () => {
  const token = `BASE64_HEAD_${'A'.repeat(45000)}_BASE64_TAIL`;
  api.GET.mockResolvedValue(result({
    ...plan,
    command_id: 'iam.authorization.save',
    params: { kind: 'role', id: 1, preview_token: token },
  }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText(`共 ${token.length} 字符`);
  expect(screen.queryByText(token)).toBeNull();
  const toggle = screen.getByRole('button', { name: /^展\s*开$/ });
  expect(toggle).toHaveAttribute('aria-expanded', 'false');

  fireEvent.click(toggle);
  const fullTokenEl = await screen.findByText(token);
  expect(fullTokenEl).toHaveStyle({ maxHeight: '240px', overflowY: 'auto' });
  const collapseBtn = screen.getByRole('button', { name: /^收\s*起$/ });
  expect(collapseBtn).toHaveAttribute('aria-expanded', 'true');

  fireEvent.click(collapseBtn);
  expect(screen.queryByText(token)).toBeNull();
});
it('collapses generic long text fields over 120 characters by default', async () => {
  const longNote = `说明开头-${'测试内容'.repeat(40)}-说明结尾`;
  api.GET.mockResolvedValue(result({
    ...plan,
    params: { id: 3, version: 7, reason: longNote },
  }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText(`共 ${longNote.length} 字符`);
  expect(screen.queryByText(longNote)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /^展\s*开$/ }));
  expect(await screen.findByText(longNote)).toBeInTheDocument();
});
it('displays item count summary for batch arrays larger than five entries', async () => {
  api.GET.mockResolvedValue(result({
    ...plan,
    impact: { action: 'org.structure.save', items: [1, 2, 3, 4, 5, 6] },
  }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText('共 6 项');
});
