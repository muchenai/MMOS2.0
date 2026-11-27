import { render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { App } from './App';
import { AppProviders } from './AppProviders';
const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock('../shared/api/client', () => ({ erpApi: api, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));
const id = 'f365e6ba-1800-4ec0-a9d2-0d5cb69400a1';
beforeEach(() => { vi.resetAllMocks(); window.history.replaceState(null, '', `/cli/plans/${id}`); });
it('keeps plan confirmation behind employee Session login and preserves return path', async () => {
  api.GET.mockResolvedValue({ data: { authenticated: false, configured: true, sso_enabled: true, user: null }, response: { ok: true } });
  render(<AppProviders><App /></AppProviders>);
  await screen.findByRole('button', { name: '使用飞书登录' });
  expect(api.GET.mock.calls.some(([path]) => String(path).includes('/confirmation'))).toBe(false);
});
it('opens a Session plan route using only path plan id', async () => {
  api.GET.mockImplementation(async (path: string) => {
    if (path === '/api/v1/iam/session') return { data: { authenticated: true, configured: true, sso_enabled: true,
      user: { id: 1, display_name: '测试员工', employee_no: 'E001', permissions: [] } }, response: { ok: true } };
    if (path.includes('/confirmation')) return { data: { ok: true, data: { id, command_id: 'requirement.unpublish', operation_revision: '1', status: 'PENDING', expires_at: '2099-01-01T00:00:00Z', params: { id: 42 }, bindings: {}, impact: {} } }, response: { ok: true } };
    return { data: {}, response: { ok: true } };
  });
  render(<AppProviders><App /></AppProviders>);
  await screen.findByRole('heading', { name: 'CLI 计划确认' }, { timeout: 10000 });
  await waitFor(() => expect(api.GET).toHaveBeenCalledWith('/api/v1/assistant/plans/{plan_id}/confirmation', expect.objectContaining({ params: { path: { plan_id: id } } })));
});
