import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { CliAuthorizePage } from './CliAuthorizePage';
import { CliDevicesPage } from './CliDevicesPage';

const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: api }));
const device = {
  id: 'f365e6ba-1800-4ec0-a9d2-0d5cb69400a1', device_name: '工作电脑',
  verification_code: 'A1B2C3', scopes: ['project:read', 'quotation:read'],
  status: 'PENDING', expires_at: '2099-01-01T00:00:00Z',
  object_scope: 'all_visible_objects', instance_id: 'mmos-test',
};
const result = (data: unknown) => ({ data: { ok: true, data }, response: { ok: true } });
const user = { display_name: '张经理', employee_no: 'EMP001' };
beforeEach(() => { vi.resetAllMocks(); api.GET.mockResolvedValue(result(device)); });

describe('CLI authorization', () => {
  it('requires explicit code acknowledgement and submits only selected scopes', async () => {
    api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    expect(await screen.findByText('A1B2C3')).toBeInTheDocument();
    expect(screen.getByText('mmos-test')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '允许授权' })).toBeDisabled();
    fireEvent.click(screen.getByLabelText('读取报价上下文'));
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: true, scopes: ['project:read'] } }),
    ));
    expect(await screen.findByText('已授权，请返回终端继续。')).toBeInTheDocument();
  });
  it('can deny without acknowledging the code', async () => {
    api.POST.mockResolvedValue(result({ ...device, status: 'DENIED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    fireEvent.click(await screen.findByRole('button', { name: /^拒\s*绝$/ }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: false, scopes: [] } }),
    ));
    expect(await screen.findByText('已拒绝此授权请求。')).toBeInTheDocument();
  });
  it('does not allow an expired request', async () => {
    api.GET.mockResolvedValue(result({ ...device, expires_at: '2000-01-01T00:00:00Z' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    expect(await screen.findByText('请求已过期，请在终端重新登录。')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '允许授权' })).not.toBeInTheDocument();
  });
  it('shows a failure without reporting successful consent', async () => {
    api.POST.mockResolvedValue({ error: { error: { code: 'FORBIDDEN' } }, response: { ok: false } });
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    await screen.findByText('A1B2C3');
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    expect(await screen.findByText(/操作失败：FORBIDDEN/)).toBeInTheDocument();
    expect(screen.queryByText('已授权，请返回终端继续。')).not.toBeInTheDocument();
  });
  it('rejects malformed request IDs before requesting', async () => {
    render(<CliAuthorizePage user={user} requestId="invalid" />);
    expect(await screen.findByText('授权链接无效，请从终端重新发起登录。')).toBeInTheDocument();
    expect(api.GET).not.toHaveBeenCalled();
  });
});

describe('CLI device management', () => {
  it('does not claim revocation on a server failure', async () => {
    api.GET.mockResolvedValue(result({ items: [{ id: device.id, device_name: '工作电脑',
      scopes: ['project:read'], expires_at: device.expires_at, revoked_at: null }] }));
    api.POST.mockResolvedValue({ error: { error: { code: 'REQUEST_FAILED' } }, response: { ok: false } });
    render(<CliDevicesPage />);
    fireEvent.click(await screen.findByRole('button', { name: '撤销 工作电脑' }));
    expect(await screen.findByText(/撤销失败/)).toBeInTheDocument();
    expect(screen.getByText('有效')).toBeInTheDocument();
  });
});
