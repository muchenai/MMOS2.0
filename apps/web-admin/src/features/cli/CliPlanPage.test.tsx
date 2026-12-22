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
it('uses wide-bindings layout and collapsible sections for approval plans with nested bindings', async () => {
  const objectDigest = '9e1b4f00'.repeat(8);
  const factsDigest = 'a3f58e12'.repeat(8);
  const evidenceDigest = '7b2c9a44'.repeat(8);
  const acceptancePlan = {
    id,
    command_id: 'approval.acceptance.approve',
    operation_revision: '1',
    status: 'PENDING',
    expires_at: '2099-01-01T00:00:00Z',
    params: { task_id: 456, version: 1, reason: '同意验收', period_start: '2026-10-01', period_end: '2026-10-31' },
    bindings: {
      object: objectDigest,
      group: null,
      project: {
        project_id: 1323,
        version: 4,
        status: 'CLOSED',
        flow_revision: 7,
        commercial_workflow_version: 2,
        project_type: 'ORDINARY',
        custom_round_flag: 'CUSTOM_FLAG',
      },
      commercial: {
        facts_digest: factsDigest,
      },
      customer: [
        { pk: 8, status: 'ACTIVE', project_prefix: 'ACME' },
      ],
      task: {
        task_id: 456,
        type: 'PROJECT_ACCEPTANCE',
        object_type: 'acceptance_batch',
        status: 'PENDING',
        round: 1,
        evidence: evidenceDigest,
      },
    },
    impact: {
      action: 'approval.acceptance.approve',
      decision: 'APPROVE',
      from_status: 'PENDING',
      to_status: 'APPROVED',
      creates: ['billing_request'],
    },
  };
  api.GET.mockResolvedValue(result(acceptancePlan));
  api.POST.mockResolvedValue(result({ ...acceptancePlan, status: 'CONFIRMED' }));

  const { container } = render(<CliPlanPage planId={id} />);
  await screen.findByText('1323');

  const sections = container.querySelector('.cli-plan-sections');
  expect(sections).toHaveAttribute('data-layout-mode', 'wide-bindings');
  expect(sections).toHaveClass('cli-plan-sections--wide-bindings');

  // Nested bindings must render as collapsible sections rather than nested tables inside tables.
  const bindingsSection = screen.getByRole('region', { name: '关联事实' });
  expect(bindingsSection.querySelector('table table')).toBeNull();
  expect(bindingsSection.querySelector('.cli-plan-nested-collapse')).not.toBeNull();

  // Atomic identifiers, enums, and numbers keep dedicated nowrap atomic styling.
  for (const token of ['1323', 'CLOSED', 'ACTIVE', 'PROJECT_ACCEPTANCE', 'CUSTOM_FLAG']) {
    expect(screen.getByText(token)).toHaveClass('cli-plan-value-text--atomic');
  }
  expect(screen.getByText('round')).toHaveClass('cli-plan-kv-label-key');
  expect(screen.getByText('custom_round_flag')).toHaveClass('cli-plan-kv-label-key--only');

  // 64-char SHA-256 digests collapse by default and expand inside bounded boxes.
  expect(screen.getAllByText('共 64 字符')).toHaveLength(3);
  expect(screen.queryByText(factsDigest)).toBeNull();
  const commercialHeader = screen.getByText('commercial').closest('.ant-collapse-item')!;
  fireEvent.click(commercialHeader.querySelector('button')!);
  const expandedDigest = await screen.findByText(factsDigest);
  expect(expandedDigest).toHaveStyle({ maxHeight: '240px', overflowY: 'auto' });

  // Single nested panel collapse/expand works independently.
  const projectButton = screen.getByText('project').closest('[role="button"]')!;
  expect(projectButton).toHaveAttribute('aria-expanded', 'true');
  fireEvent.click(projectButton);
  expect(projectButton).toHaveAttribute('aria-expanded', 'false');
  fireEvent.click(projectButton);
  expect(projectButton).toHaveAttribute('aria-expanded', 'true');

  // Batch collapse/expand toggles all top-level nested groups.
  const toggleAll = screen.getByRole('button', { name: '全部收起' });
  fireEvent.click(toggleAll);
  expect(screen.getByRole('button', { name: '全部展开' })).toBeInTheDocument();
  const collapsedHeaders = bindingsSection.querySelectorAll('.ant-collapse-header[aria-expanded="false"]');
  expect(collapsedHeaders.length).toBe(4);

  fireEvent.click(screen.getByRole('button', { name: '全部展开' }));
  const expandedHeaders = bindingsSection.querySelectorAll('.ant-collapse-header[aria-expanded="true"]');
  expect(expandedHeaders.length).toBe(4);

  // Side sections and plan confirmation remain intact.
  expect(screen.getByRole('region', { name: '规范参数' })).toHaveTextContent('同意验收');
  expect(screen.getByRole('region', { name: '实际影响' })).toHaveTextContent('billing_request');
  fireEvent.click(screen.getByLabelText('我已核对以上对象、动作和实际影响'));
  fireEvent.click(screen.getByRole('button', { name: '确认此计划' }));
  await screen.findByText('已确认，请返回 CLI 使用原计划和幂等键执行。');
});
it('keeps deeper nested levels collapsed by default and expands multi-item arrays on demand', async () => {
  api.GET.mockResolvedValue(result({
    ...plan,
    command_id: 'approval.application.approve',
    bindings: {
      people: {
        people: [{ pk: 11, status: 'ACTIVE', employment_status: 'EMPLOYED' }],
        assignments: [
          { pk: 21, person_id: 11, status: 'ACTIVE' },
          { pk: 22, person_id: 11, status: 'INACTIVE' },
        ],
      },
    },
  }));

  render(<CliPlanPage planId={id} />);
  await screen.findByText('任职信息');

  // Depth-1 sub-groups start collapsed to avoid vertical flooding.
  expect(screen.queryByText('INACTIVE')).toBeNull();
  const assignmentsHeader = screen.getByText('assignments').closest('[role="button"]')!;
  expect(assignmentsHeader).toHaveAttribute('aria-expanded', 'false');

  fireEvent.click(assignmentsHeader);
  expect(await screen.findByText('INACTIVE')).toHaveClass('cli-plan-value-text--atomic');
  expect(screen.getByText('第 1 项')).toBeInTheDocument();
  expect(screen.getByText('第 2 项')).toBeInTheDocument();
});
it('keeps ordinary flat plans in balanced layout without nested group toolbars and wraps long unbroken strings safely', async () => {
  const mediumUnbroken = 'https://example.internal/contracts/2026/acceptance/evidence/item-1234567890';
  api.GET.mockResolvedValue(result({
    ...plan,
    bindings: { members: [12], evidence: mediumUnbroken, downstream: ['财务交接'] },
  }));

  const { container } = render(<CliPlanPage planId={id} />);
  await screen.findByText(mediumUnbroken);

  const sections = container.querySelector('.cli-plan-sections');
  expect(sections).toHaveAttribute('data-layout-mode', 'balanced');
  expect(sections).not.toHaveClass('cli-plan-sections--wide-bindings');
  expect(screen.queryByText(/组嵌套结构/)).toBeNull();

  // Medium-length (>32, <=120) unbroken strings allow safe wrapping instead of forcing nowrap overflow.
  const urlEl = screen.getByText(mediumUnbroken);
  expect(urlEl).toHaveClass('cli-plan-value-text');
  expect(urlEl).not.toHaveClass('cli-plan-value-text--atomic');
});
it('shows auto-confirmed guidance when a plan was confirmed via device grant', async () => {
  api.GET.mockResolvedValue(result({
    ...plan,
    command_id: 'iam.authorization.batch-save',
    status: 'CONFIRMED',
    confirmed_via_grant: true,
    impact: {
      summary: '批量发布保存权限配置变更（共 2 项，预计影响 5 人）',
      item_count: 2,
      affected_count: 5,
      affected_people: ['何雪', '张伟'],
    },
  }));
  render(<CliPlanPage planId={id} />);
  await screen.findByText('已通过设备委托一次授权自动确认，请直接返回 CLI 使用原计划和幂等键执行。');
  expect(screen.getByText('预计影响人数')).toBeInTheDocument();
  expect(screen.getByText('受影响人员')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认此计划' })).toBeDisabled();
});
