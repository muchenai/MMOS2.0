import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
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
  it('allows all reviewed M1b read scopes after explicit acknowledgement', async () => {
    const scopes = ['project:read', 'quotation:read', 'requirement:read', 'application:read',
      'trial:read', 'acceptance:read', 'settlement:read', 'approval:read', 'file:read'];
    api.GET.mockResolvedValue(result({ ...device, scopes }));
    api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    await screen.findByText('A1B2C3');
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    expect(screen.getByRole('button', { name: '允许授权' })).toBeEnabled();
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: true, scopes, confirm_high_risk: false } }),
    ));
  });
  it('授权页可只保留名册查询并取消学历原件下载', async () => {
    const roster = 'project:personnel:read';
    const original = 'project:personnel:education-attachment:read';
    api.GET.mockResolvedValue(result({ ...device, scopes: [roster, original] }));
    api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    fireEvent.click(await screen.findByLabelText('下载项目成员学历证明原件（敏感只读）'));
    expect(screen.getByLabelText('读取项目人员名册、脱敏用人画像与执行招聘需求')).toBeChecked();
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: true, scopes: [roster], confirm_high_risk: false } }),
    ));
  });
  it('requires explicit code acknowledgement and submits only selected scopes', async () => {
    api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    expect(await screen.findByText('A1B2C3')).toBeInTheDocument();
    expect(screen.getByText('mmos-test')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: '允许授权' })).toBeDisabled();
    fireEvent.click(screen.getByLabelText('读取报价'));
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: true, scopes: ['project:read'], confirm_high_risk: false } }),
    ));
    expect(await screen.findByText('已授权，请返回终端继续。')).toBeInTheDocument();
  });
  it('can deny without acknowledging the code', async () => {
    api.POST.mockResolvedValue(result({ ...device, status: 'DENIED' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    fireEvent.click(await screen.findByRole('button', { name: /^拒\s*绝$/ }));
    await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
      '/api/v1/iam/cli/device-requests/{device_id}/consent',
      expect.objectContaining({ body: { approved: false, scopes: [], confirm_high_risk: false } }),
    ));
    expect(await screen.findByText('已拒绝此授权请求。')).toBeInTheDocument();
  });
  it('does not allow an expired request', async () => {
    api.GET.mockResolvedValue(result({ ...device, expires_at: '2000-01-01T00:00:00Z' }));
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    expect(await screen.findByText('请求已过期，请在终端重新登录。')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '允许授权' })).not.toBeInTheDocument();
  });
  it('shows a localized failure without reporting successful consent', async () => {
    api.POST.mockResolvedValue({ error: { error: { code: 'FORBIDDEN' } }, response: { ok: false } });
    render(<CliAuthorizePage user={user} requestId={device.id} />);
    await screen.findByText('A1B2C3');
    fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
    fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
    expect(await screen.findByText(/操作失败：当前无权执行此操作/)).toBeInTheDocument();
    expect(screen.queryByText(/FORBIDDEN|REQUEST_FAILED/)).not.toBeInTheDocument();
    expect(screen.queryByText('已授权，请返回终端继续。')).not.toBeInTheDocument();
  });
  it('rejects malformed request IDs before requesting', async () => {
    render(<CliAuthorizePage user={user} requestId="invalid" />);
    expect(await screen.findByText('授权链接无效，请从终端重新发起登录。')).toBeInTheDocument();
    expect(api.GET).not.toHaveBeenCalled();
  });
});

describe('CLI device management', () => {
  const grant = { id: device.id, device_name: '工作电脑', scopes: ['project:read'], expires_at: device.expires_at, revoked_at: null };

  it('disables revocation and repeated refresh until the pending GET completes', async () => {
    let finishRefresh!: (value: ReturnType<typeof result>) => void;
    api.GET.mockResolvedValueOnce(result({ items: [grant] }))
      .mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve; }));
    render(<CliDevicesPage />);
    const revoke = await screen.findByRole('button', { name: '撤销 工作电脑' });
    await waitFor(() => expect(revoke).toBeEnabled());
    const refresh = screen.getByRole('button', { name: /^刷\s*新$/ });
    fireEvent.click(refresh);
    await waitFor(() => expect(api.GET).toHaveBeenCalledTimes(2));
    expect(refresh).toBeDisabled();
    expect(revoke).toBeDisabled();
    expect(screen.getByRole('button', { name: '撤销全部' })).toBeDisabled();
    fireEvent.click(refresh);
    fireEvent.click(revoke);
    expect(api.GET).toHaveBeenCalledTimes(2);
    expect(api.POST).not.toHaveBeenCalled();
    await act(async () => finishRefresh(result({ items: [grant] })));
    expect(refresh).toBeEnabled();
    expect(revoke).toBeEnabled();
  });

  it('blocks an already-open revoke-all confirmation during refresh', async () => {
    let finishRefresh!: (value: ReturnType<typeof result>) => void;
    api.GET.mockResolvedValueOnce(result({ items: [grant] }))
      .mockImplementationOnce(() => new Promise(resolve => { finishRefresh = resolve; }));
    api.POST.mockResolvedValue(result({ revoked: true }));
    render(<CliDevicesPage />);
    await waitFor(() => expect(screen.getByRole('button', { name: '撤销全部' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: '撤销全部' }));
    await screen.findByText('撤销所有 CLI 委托？');
    const confirmation = screen.getAllByRole('button', { name: '撤销全部' }).at(-1)!;
    fireEvent.click(screen.getByRole('button', { name: /^刷\s*新$/ }));
    await waitFor(() => expect(api.GET).toHaveBeenCalledTimes(2));
    fireEvent.click(confirmation);
    expect(api.POST).not.toHaveBeenCalled();
    await act(async () => finishRefresh(result({ items: [grant] })));
    fireEvent.click(screen.getByRole('button', { name: '撤销 工作电脑' }));
    expect(await screen.findByText('撤销终端「工作电脑」的 CLI 委托？')).toBeInTheDocument();
    expect(api.POST).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '确认撤销' }));
    expect(await screen.findByText('已撤销')).toBeInTheDocument();
    expect(api.POST).toHaveBeenCalledTimes(1);
  });

  it('requires confirmation before revoking a single grant and localizes server failures', async () => {
    api.GET.mockResolvedValue(result({ items: [{ id: device.id, device_name: '工作电脑',
      scopes: ['project:read'], expires_at: device.expires_at, revoked_at: null }] }));
    api.POST.mockResolvedValue({ error: { error: { code: 'REQUEST_FAILED' } }, response: { ok: false } });
    render(<CliDevicesPage />);
    fireEvent.click(await screen.findByRole('button', { name: '撤销 工作电脑' }));
    expect(await screen.findByText('撤销终端「工作电脑」的 CLI 委托？')).toBeInTheDocument();
    expect(api.POST).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '确认撤销' }));
    expect(await screen.findByText(/撤销失败：请求未完成，请稍后重试/)).toBeInTheDocument();
    expect(screen.queryByText(/REQUEST_FAILED/)).not.toBeInTheDocument();
    expect(screen.getByText('有效')).toBeInTheDocument();
  });

  it('collapses 60 scopes by default with expand toggle and prevents right-column wrapping', async () => {
    const scopeDetails = Array.from({ length: 60 }, (_, index) => ({
      scope: `domain${index}:read`,
      domain: 'annotation',
      domain_label: '测试域',
      group: 'test',
      group_label: '测试组',
      label: `权限项_${String(index + 1).padStart(2, '0')}`,
      risk: 'read',
      confirmation_mode: 'none',
    }));
    api.GET.mockResolvedValue(result({
      items: [{
        id: device.id,
        device_name: 'all-read 终端',
        scopes: scopeDetails.map(item => item.scope),
        scope_details: scopeDetails,
        expires_at: device.expires_at,
        revoked_at: null,
      }],
    }));
    render(<CliDevicesPage />);
    await screen.findByText(/等共 60 项/);
    expect(screen.getByText(/权限项_01/)).toBeInTheDocument();
    expect(screen.getByText(/权限项_05/)).toBeInTheDocument();
    expect(screen.queryByText(/权限项_60/)).not.toBeInTheDocument();

    // Right three column headers and cells must disable single-character wrapping and keep min widths.
    for (const [header, minWidth] of [['到期时间', '168px'], ['状态', '88px'], ['操作', '88px']] as const) {
      const th = screen.getByRole('columnheader', { name: header });
      expect(th).toHaveStyle({ whiteSpace: 'nowrap', minWidth });
    }
    const statusCell = screen.getByText('有效').closest('td')!;
    expect(statusCell).toHaveStyle({ whiteSpace: 'nowrap', minWidth: '88px' });
    const actionCell = screen.getByRole('button', { name: '撤销 all-read 终端' }).closest('td')!;
    expect(actionCell).toHaveStyle({ whiteSpace: 'nowrap', minWidth: '88px' });

    const expandBtn = screen.getByRole('button', { name: '展开全部（+55 项）' });
    expect(expandBtn).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(expandBtn);
    expect(await screen.findByText(/权限项_60/)).toBeInTheDocument();
    const collapseBtn = screen.getByRole('button', { name: /^收\s*起$/ });
    expect(collapseBtn).toHaveAttribute('aria-expanded', 'true');
    fireEvent.click(collapseBtn);
    expect(screen.queryByText(/权限项_60/)).not.toBeInTheDocument();
  });
});

it('describes requested write and submit capabilities before allowing consent', async () => {
  api.GET.mockResolvedValue(result({ ...device, scopes: ['requirement:read', 'requirement:write', 'requirement:submit'] }));
  render(<CliAuthorizePage user={user} requestId={device.id} />);
  await screen.findByText('A1B2C3');
  expect(screen.getByLabelText('创建和修改需求、承接需求')).toBeInTheDocument();
  expect(screen.getByLabelText('提交需求')).toBeInTheDocument();
  expect(screen.getByText('写入授权可创建、修改或提交业务数据，请逐项核对所选能力。')).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
  expect(screen.getByRole('button', { name: '允许授权' })).toBeEnabled();
});

it('renders grouped server scope_details including new domains, risk tags, group toggle, and search filter', async () => {
  const scope_details = [
    { scope: 'project:read', domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营', label: '读取项目', risk: 'read', confirmation_mode: 'none' },
    { scope: 'requirement:read', domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营', label: '读取需求', risk: 'read', confirmation_mode: 'none' },
    { scope: 'application:read', domain: 'annotation', domain_label: '项目经营与财务', group: 'project', group_label: '项目经营', label: '读取立项申请', risk: 'read', confirmation_mode: 'none' },
    { scope: 'hr:person:read', domain: 'hr', domain_label: '人事管理', group: 'hr', group_label: '人事管理', label: '读取人员档案', risk: 'read', confirmation_mode: 'none' },
    { scope: 'hr:contract:terminate', domain: 'hr', domain_label: '人事管理', group: 'hr', group_label: '人事管理', label: '终止员工合同', risk: 'write', confirmation_mode: 'session' },
    { scope: 'org:structure:save', domain: 'organization', domain_label: '组织架构与日历', group: 'organization', group_label: '组织架构', label: '调整组织任职', risk: 'write', confirmation_mode: 'session' },
  ];
  const requestedScopes = scope_details.map(item => item.scope);
  api.GET.mockResolvedValue(result({ ...device, scopes: requestedScopes, scope_details }));
  api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
  render(<CliAuthorizePage user={user} requestId={device.id} />);
  await screen.findByText('A1B2C3');
  expect(screen.getByText('人事管理')).toBeInTheDocument();
  expect(screen.getByText('组织架构')).toBeInTheDocument();
  expect(screen.getByText('包含高危敏感操作权限')).toBeInTheDocument();
  expect(screen.getByLabelText('终止员工合同')).toBeInTheDocument();

  // Filter scopes by keyword
  fireEvent.change(screen.getByLabelText('筛选申请权限'), { target: { value: '合同' } });
  expect(screen.getByLabelText('终止员工合同')).toBeInTheDocument();
  expect(screen.queryByLabelText('读取项目')).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText('筛选申请权限'), { target: { value: '' } });

  // Toggle entire HR group off and verify submission omits HR scopes
  const groupToggles = screen.getAllByRole('button', { name: '取消本组' });
  fireEvent.click(groupToggles[1]);
  fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
  fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
  await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
    '/api/v1/iam/cli/device-requests/{device_id}/consent',
    expect.objectContaining({
      body: {
        approved: true,
        scopes: ['project:read', 'requirement:read', 'application:read', 'org:structure:save'],
        confirm_high_risk: true,
      },
    }),
  ));
});

it('allows opting out of high-risk auto-confirmation and shows pre-confirmed tag in devices list', async () => {
  const scope_details = [
    { scope: 'iam:authorization:write', domain: 'iam', domain_label: '权限与账号', group: 'iam', group_label: '权限治理', label: '发布保存权限配置变更', risk: 'write', confirmation_mode: 'session' },
  ];
  api.GET.mockResolvedValue(result({ ...device, scopes: ['iam:authorization:write'], scope_details }));
  api.POST.mockResolvedValue(result({ ...device, status: 'APPROVED' }));
  const { unmount } = render(<CliAuthorizePage user={user} requestId={device.id} />);
  await screen.findByText('A1B2C3');
  const autoConfirmBox = screen.getByLabelText(
    '允许本终端在本次委托有效期内执行所选高危写操作免逐次网页计划确认（撤销委托即失效）',
  );
  expect(autoConfirmBox).toBeChecked();
  fireEvent.click(autoConfirmBox);
  expect(autoConfirmBox).not.toBeChecked();
  fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
  fireEvent.click(screen.getByRole('button', { name: '允许授权' }));
  await waitFor(() => expect(api.POST).toHaveBeenCalledWith(
    '/api/v1/iam/cli/device-requests/{device_id}/consent',
    expect.objectContaining({
      body: {
        approved: true,
        scopes: ['iam:authorization:write'],
        confirm_high_risk: false,
      },
    }),
  ));
  unmount();

  api.GET.mockResolvedValue(result({
    items: [{
      id: device.id,
      device_name: '高危终端',
      scopes: ['iam:authorization:write'],
      scope_details,
      high_risk_confirmed_at: '2026-12-21T10:00:00Z',
      expires_at: device.expires_at,
      revoked_at: null,
    }],
  }));
  render(<CliDevicesPage />);
  expect(await screen.findByText('高危写操作已预确认（免逐次计划确认）')).toBeInTheDocument();
});

it('blocks consent when an unknown scope has neither server metadata nor local label', async () => {
  api.GET.mockResolvedValue(result({ ...device, scopes: ['mystery:action'], scope_details: [] }));
  render(<CliAuthorizePage user={user} requestId={device.id} />);
  await screen.findByText('请求包含当前页面不支持的权限，请拒绝并升级客户端。');
  fireEvent.click(screen.getByLabelText('我已核对终端中的确认码一致'));
  expect(screen.getByRole('button', { name: '允许授权' })).toBeDisabled();
});
