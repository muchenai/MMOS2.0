import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { Suspense } from 'react';
import { AppProviders } from '../../app/AppProviders';
import { AppRoutes } from '../../app/AppRoutes';
import { legacyCapabilities } from '../../test/fixtures';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import ContractRenewalsPage from './ContractRenewalsPage';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));

const ok = (data: unknown) => ({ data, response: new Response() });
const row = {
  id: 1,
  person_id: 7,
  person_name: '测试实习生',
  employee_no: 'MCE-007',
  employee_type: '在校实习生',
  original_contract_id: 31,
  original_contract_number: 'OLD-31',
  original_starts_on: '2026-01-01',
  original_ends_on: '2026-12-15',
  expiry_delta_days: 24,
  renewal_type: '实习生协议',
  renewal_starts_on: '2026-12-16',
  renewal_ends_on: '2027-03-15',
  stage: '待员工确认',
  assignee_name: '林经理',
  assignee_kind: 'PM',
  round_no: 1,
  version: 1,
  decision: null,
  source_status: 'LOCAL_SOURCE',
};

const originalPdf = '/api/v1/hr/historical-contracts/31/pdf?download=false';
const signedPdf = '/api/v1/hr/contract-renewals/1/pdf';

beforeEach(() => {
  get.mockReset();
  post.mockReset();
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, original_contract_url: originalPdf, department_name: '测试部门', position_name: '测试岗位', employee_decision: '同意续签', pm_decision: '同意', signing_task_status: '未发起', missing_items: ['合同文件归档'], reminders: [{ key: 'renewal:1:expiry:30:待员工确认', kind: 'contract_renewal_expiry', due_days: 30, original_ends_on: '2026-12-15', stage: '待员工确认', recipient_kind: 'PM', recipient_name: '林经理', scheduled_for: '2026-11-15T02:00:00Z', state: 'SCHEDULED_LOCAL' }], history: [{ id: 9, action: 'contract_renewal.transferred_to_hr', created_at: '2026-11-21T08:00:00Z', reason: '特殊续签', before_stage: '待PM确认', after_stage: '人事办理中', result: null }] })
    : ok({ items: [row], count: 1, source_state: 'AVAILABLE' })));
});

it('shows the renewal list and keeps the tab query scoped', async () => {
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  expect(await screen.findByLabelText('续签管理')).toBeInTheDocument();
  expect(screen.getByText('续签到期检查与办理')).toBeInTheDocument();
  expect(screen.getByText(/按当前用工主合同检查到期/)).toBeInTheDocument();
  expect(screen.getByText('测试实习生')).toBeInTheDocument();
  expect(screen.getByRole('cell', { name: '待员工确认' })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/hr/contract-renewals', expect.objectContaining({
    params: { query: expect.objectContaining({ employee_type: 'INTERN', offset: 0, limit: 20 }) },
  }));
  fireEvent.click(screen.getByRole('button', { name: '查看详情' }));
  expect(await screen.findByText('确认记录')).toBeInTheDocument();
  expect(screen.getByText('测试部门')).toBeInTheDocument();
  const originalContractLink = screen.getByRole('link', { name: '查看原合同' });
  expect(originalContractLink).toHaveAttribute('href', '/api/v1/hr/historical-contracts/31/pdf?download=false');
  expect(originalContractLink).toHaveAttribute('target', '_blank');
  expect(screen.getByRole('region', { name: '续签提醒记录' })).toHaveTextContent('距到期 30 天');
  expect(screen.getByRole('region', { name: '续签提醒记录' })).toHaveTextContent('收件人：林经理（PM）');
  expect(screen.getByText('当前待核对项')).toBeInTheDocument();
  expect(screen.getByText('合同文件归档')).toBeInTheDocument();
  expect(screen.getByText('办理记录')).toBeInTheDocument();
  expect(screen.getByText('转人事办理 · 2026-11-21 16:00')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('tab', { name: '全职员工续签' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/hr/contract-renewals', expect.objectContaining({
    params: { query: expect.objectContaining({ employee_type: 'FULL_TIME', offset: 0, limit: 20 }) },
  })));
});

it('lets the linked employee submit a renewal decision from the detail drawer', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, stage: '待员工确认', employee_decision: null, can_record_employee_decision: true, salary_amount: '231.42', salary_unit: '元/天', salary_basis: 'self-confirmed-basis', missing_items: [], history: [] })
    : ok({ items: [{ ...row, stage: '待员工确认' }], count: 1, source_state: 'AVAILABLE' })));
  post.mockResolvedValue(ok({ ...row, stage: '待PM确认', employee_decision: '同意续签' }));
  render(<AppProviders><ContractRenewalsPage canManage={false} canViewOriginal={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByText('231.42 元/天')).toBeVisible();
  fireEvent.click(await screen.findByRole('button', { name: '同意续签' }));
  const dialog = (await screen.findAllByRole('dialog')).at(-1)!;
  fireEvent.click(within(dialog).getByRole('button', { name: '确认提交' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/employee-decision', {
    params: { path: { renewal_id: 1 } }, body: { decision: 'renew', expected_round: 1, expected_version: 1, expected_salary_basis: 'self-confirmed-basis' },
  }));
});

it('lets the current PM submit a renewal decision from the detail drawer', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, stage: '待PM确认', employee_decision: '同意续签', pm_decision: null, can_record_pm_decision: true, missing_items: [], history: [] })
    : ok({ items: [{ ...row, stage: '待PM确认' }], count: 1, source_state: 'AVAILABLE' })));
  post.mockResolvedValue(ok({ ...row, stage: '待发放合同', pm_decision: '同意' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '同意续签' }));
  const dialog = (await screen.findAllByRole('dialog')).at(-1)!;
  fireEvent.click(within(dialog).getByRole('button', { name: '确认提交' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/pm-decision', {
    params: { path: { renewal_id: 1 } }, body: { decision: 'approve', expected_round: 1, expected_version: 1 },
  }));
});

it('shows renewal confirmers by name and employee number without an avatar', async () => {
  const pending = { ...row, stage: '待PM确认', missing_items: [], history: [] };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith('/people')) return ok({ count: 1, items: [
      { person_id: 8, name: '张经理', employee_no: 'E008', avatar_url: '/avatar.png' },
    ] });
    return path.endsWith('/{renewal_id}') ? ok(pending) : ok({ items: [pending], count: 1, source_state: 'AVAILABLE' });
  });
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '指定确认人' }));
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '续签确认人' }));
  const option = await screen.findByText('张经理（E008）');
  expect(document.querySelector('.erp-person-avatar')).toBeNull();
  fireEvent.click(option);
  fireEvent.change(screen.getByLabelText('续签办理依据'), { target: { value: '确认接手' } });
  expect(screen.getByRole('button', { name: '确认办理' })).toBeEnabled();
});

it('keeps the opened confirmation bound to its original round after a refresh', async () => {
  let current = { ...row, employee_decision: null, can_record_employee_decision: true, salary_basis: 'first-round-basis', missing_items: [], history: [] };
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok(current)
    : ok({ items: [row], count: 1, source_state: 'AVAILABLE' })));
  post.mockResolvedValue(ok({ ...current, stage: '待PM确认' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '同意续签' }));
  current = { ...current, person_name: '重新发起后的人员', round_no: 2, version: 8, salary_basis: 'second-round-basis' };
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await screen.findByText('重新发起后的人员 · MCE-007');
  const dialog = (await screen.findAllByRole('dialog')).at(-1)!;
  fireEvent.click(within(dialog).getByRole('button', { name: '确认提交' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/employee-decision', {
    params: { path: { renewal_id: 1 } }, body: { decision: 'renew', expected_round: 1, expected_version: 1, expected_salary_basis: 'first-round-basis' },
  }));
});

it('closes an open employee confirmation when the detail no longer grants it', async () => {
  let eligible = true;
  get.mockImplementation(async (path: string) => ok(path.endsWith('/{renewal_id}')
    ? { ...row, can_record_employee_decision: eligible, missing_items: [] } : { items: [row], count: 1 }));
  render(<AppProviders><ContractRenewalsPage canManage={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '同意续签' }));
  expect(await screen.findByRole('button', { name: '确认提交' })).toBeEnabled();
  eligible = false;
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await screen.findByText('确认记录');
  expect(screen.queryByRole('button', { name: '确认提交' })).not.toBeInTheDocument();
  eligible = true;
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByRole('button', { name: '同意续签' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: '确认提交' })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('transfers an eligible renewal to HR with a required reason', async () => {
  post.mockResolvedValue(ok({ ...row, stage: '人事办理中', assignee_kind: 'HR', assignee_name: '人事' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '转人事办理' }));
  const dialog = (await screen.findByText('转人事办理', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!;
  const reason = within(dialog).getByRole('textbox', { name: '转人事办理原因' });
  fireEvent.change(reason, { target: { value: '特殊续签由人事线下办理' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认转交' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/transfer-to-hr', {
    params: { path: { renewal_id: 1 } }, body: { reason: '特殊续签由人事线下办理' },
  }));
});

it('restarts an eligible renewal confirmation round with a required reason', async () => {
  post.mockResolvedValue(ok({ ...row, stage: '待员工确认', round_no: 2, assignee_kind: 'EMPLOYEE', assignee_name: '测试实习生' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '重新发起确认' }));
  const dialog = (await screen.findByText('重新发起续签确认', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!;
  fireEvent.change(within(dialog).getByRole('textbox', { name: '重新发起原因' }), { target: { value: '续签条件已调整' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认发起' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/restart', {
    params: { path: { renewal_id: 1 } }, body: { reason: '续签条件已调整' },
  }));
});

it('records a non-renewal result for a renewal being handled by HR', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, stage: '人事办理中', missing_items: [] })
    : ok({ items: [{ ...row, stage: '人事办理中' }], count: 1, source_state: 'AVAILABLE' })));
  post.mockResolvedValue(ok({ ...row, stage: '不续签', decision: '不续签' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '登记不续签' }));
  const dialog = (await screen.findByText('登记不续签', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!;
  fireEvent.change(within(dialog).getByRole('textbox', { name: '不续签原因' }), { target: { value: '人员已确定不再续签' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认登记' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/manual-result', {
    params: { path: { renewal_id: 1 } }, body: { result: 'not_renewed', reason: '人员已确定不再续签' },
  }));
});

const mockPersonContracts = {
  items: [
    { id: 22, label: '实习协议 · 2026-12-16 至 2027-03-15', company_name: '' },
    { id: 999999, label: '历史异常合同 · 测试', company_name: '' },
  ],
};

async function pickContractOption(dialog: ReturnType<typeof within>, labelText: string) {
  const combo = dialog.getByRole('combobox', { name: '人员合同记录编号' });
  fireEvent.mouseDown(combo);
  const opt = await screen.findByText(labelText, { selector: '.ant-select-item-option-content' });
  fireEvent.click(opt);
}

it('records a salary without echoing it after the write-only operator completes the renewal', async () => {
  const initial = { ...row, stage: '人事办理中', can_record_manual_salary: true, salary_amount: null, salary_unit: null, original_contract_url: null, pdf_url: null, missing_items: [], history: [] };
  const completed = { ...initial, stage: '已完成', decision: '已完成', can_record_manual_salary: false };
  let detail: typeof initial | typeof completed = initial;
  get.mockImplementation((path: string) => Promise.resolve(
    path.endsWith('/contracts') ? ok(mockPersonContracts)
      : path.endsWith('/{renewal_id}') ? ok(detail) : ok({ items: [row], count: 1, source_state: 'AVAILABLE' }),
  ));
  let finishPost!: (value: ReturnType<typeof ok>) => void;
  post.mockImplementationOnce(() => new Promise(resolve => { finishPost = resolve; }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByText('合同替代关系')).toBeInTheDocument();
  expect(screen.getByText('OLD-31 → 新合同待关联')).toBeInTheDocument();
  expect(screen.getByText('待核对或无字段查看权限')).toBeVisible();
  expect(screen.queryByRole('link', { name: '查看原合同' })).not.toBeInTheDocument();
  fireEvent.click(await screen.findByRole('button', { name: '登记已完成' }));
  const dialog = (await screen.findByText('登记已完成', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!;
  await pickContractOption(within(dialog), '实习协议 · 2026-12-16 至 2027-03-15');
  fireEvent.change(within(dialog).getByRole('spinbutton', { name: '实际续签薪资' }), { target: { value: '5628.75' } });
  fireEvent.change(within(dialog).getByRole('textbox', { name: '实际计薪单位' }), { target: { value: '元/月' } });
  fireEvent.change(within(dialog).getByRole('textbox', { name: '实际签署单位' }), { target: { value: '实际签署公司' } });
  fireEvent.change(within(dialog).getByRole('textbox', { name: '完成登记依据' }), { target: { value: '已核验合同原件' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认登记' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/manual-complete', {
    params: { path: { renewal_id: 1 } }, body: { contract_id: 22, reason: '已核验合同原件', salary_amount: '5628.75', salary_unit: '元/月', signing_company: '实际签署公司' },
  }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByRole('button', { name: '登记已完成' })).toBeDisabled();
  expect(screen.queryByDisplayValue('5628.75')).not.toBeInTheDocument();
  detail = completed;
  await act(async () => finishPost(ok(completed)));
  await screen.findByRole('heading', { name: '已完成' });
  expect(screen.getByText('待核对或无字段查看权限')).toBeVisible();
  expect(screen.queryByText(/5628\.75/)).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue('5628.75')).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '查看已签PDF' })).not.toBeInTheDocument();
});

async function openManualComplete() {
  fireEvent.click(await screen.findByRole('button', { name: '登记已完成' }));
  const title = await screen.findByText('登记已完成', { selector: '.ant-modal-title' });
  return within(title.closest<HTMLElement>('[role=dialog]')!);
}

it.each(['GRANULAR', 'LEGACY'] as const)('keeps ordinary completion available without exposing salary through old finance grants in %s', async mode => {
  const caps = { ...legacyCapabilities, permissions_mode: mode, operations: {
    'hr.view_employmentcontract': true, 'hr.change_employmentcontract': true, 'hr.view_employmentcontract_original': true,
    'payroll.view_current_position_costs': true, 'annotation.view_bank_accounts': true,
  } };
  get.mockImplementation(async (path: string) => ok(
    path.endsWith('/contracts') ? mockPersonContracts
      : path.endsWith('/{renewal_id}')
        ? { ...row, stage: '人事办理中', original_contract_url: originalPdf, salary_amount: null, can_record_manual_salary: false, missing_items: [] }
        : { items: [row], count: 1 },
  ));
  render(<AppProviders><Suspense fallback={null}><AppRoutes path="/hr/renewals" capabilities={caps} capabilitiesFailed={false}
    user={{ id: 1, employee_no: 'E1', display_name: '人事', permissions: [] }} canReadAudit={false} navigate={vi.fn()} /></Suspense></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByRole('link', { name: '查看原合同' })).toHaveAttribute('href', originalPdf);
  expect(screen.getByText('待核对或无字段查看权限')).toBeVisible();
  const form = await openManualComplete();
  expect(form.getByRole('combobox', { name: '人员合同记录编号' })).toBeEnabled();
  expect(form.queryByLabelText('实际续签薪资')).not.toBeInTheDocument();
  expect(form.queryByLabelText('实际计薪单位')).not.toBeInTheDocument();
});

it('discards the salary draft on revocation and sends only contract fields with read-only salary access', async () => {
  const initial = { ...row, stage: '人事办理中', salary_amount: '166.80', salary_unit: '元/天', can_record_manual_salary: true,
    original_contract_url: originalPdf, pdf_url: signedPdf, missing_items: [] };
  const readOnly = { ...initial, salary_amount: '180.32', can_record_manual_salary: false, original_contract_url: null, pdf_url: null };
  let detail: typeof initial | typeof readOnly = initial;
  get.mockImplementation(async (path: string) => ok(
    path.endsWith('/contracts') ? mockPersonContracts : path.endsWith('/{renewal_id}') ? detail : { items: [row], count: 1 },
  ));
  post.mockResolvedValue(ok({ ...row, stage: '已完成' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByRole('link', { name: '查看已签PDF' })).toHaveAttribute('href', signedPdf);
  const draft = await openManualComplete();
  fireEvent.change(draft.getByRole('spinbutton', { name: '实际续签薪资' }), { target: { value: '5158.25' } });
  fireEvent.change(draft.getByRole('textbox', { name: '实际计薪单位' }), { target: { value: '元/月' } });

  detail = readOnly;
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(await screen.findByText('180.32 元/天')).toBeVisible();
  expect(screen.queryByText(/166\.80/)).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue('5158.25')).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /查看原合同|查看已签PDF/ })).not.toBeInTheDocument();
  const fresh = await openManualComplete();
  expect(fresh.queryByLabelText('实际续签薪资')).not.toBeInTheDocument();
  expect(fresh.queryByLabelText('实际计薪单位')).not.toBeInTheDocument();
  await pickContractOption(fresh, '实习协议 · 2026-12-16 至 2027-03-15');
  fireEvent.change(fresh.getByRole('textbox', { name: '完成登记依据' }), { target: { value: '沿用已签合同' } });
  fireEvent.click(fresh.getByRole('button', { name: '确认登记' }));
  await waitFor(() => expect(post).toHaveBeenCalledExactlyOnceWith('/api/v1/hr/contract-renewals/{renewal_id}/manual-complete', {
    params: { path: { renewal_id: 1 } }, body: { contract_id: 22, reason: '沿用已签合同' },
  }));
});

it('keeps a late completion reply and the previous record’s salary, files and draft out of the next drawer', async () => {
  const first = { ...row, stage: '人事办理中', can_record_manual_salary: true, salary_amount: '312.45', salary_unit: '元/天',
    original_contract_url: originalPdf, pdf_url: signedPdf, missing_items: [] };
  const next = { ...row, id: 2, person_id: 8, person_name: '第二位员工', employee_no: 'MCE-008', stage: '人事办理中',
    original_contract_id: 45, original_contract_url: null, pdf_url: null, can_record_manual_salary: true, salary_amount: null, salary_unit: null, missing_items: [] };
  let finishNext!: (value: ReturnType<typeof ok>) => void;
  let finishPost!: (value: ReturnType<typeof ok>) => void;
  get.mockImplementation((path: string, options) => {
    if (path.endsWith('/contracts')) return Promise.resolve(ok(mockPersonContracts));
    if (!path.endsWith('/{renewal_id}')) return Promise.resolve(ok({ items: [row, next], count: 2 }));
    if (options.params.path.renewal_id === row.id) return Promise.resolve(ok(first));
    return new Promise(resolve => { finishNext = resolve; });
  });
  post.mockImplementationOnce(() => new Promise(resolve => { finishPost = resolve; }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  const [openFirst, openNext] = await screen.findAllByRole('button', { name: '查看详情' });
  fireEvent.click(openFirst);
  expect(await screen.findByText('312.45 元/天')).toBeVisible();
  expect(screen.getByRole('link', { name: '查看已签PDF' })).toHaveAttribute('href', signedPdf);
  const draft = await openManualComplete();
  await pickContractOption(draft, '实习协议 · 2026-12-16 至 2027-03-15');
  fireEvent.change(draft.getByLabelText('实际续签薪资'), { target: { value: '4712.60' } });
  fireEvent.change(draft.getByLabelText('实际计薪单位'), { target: { value: '元/月' } });
  fireEvent.change(draft.getByLabelText('完成登记依据'), { target: { value: '首份合同' } });
  fireEvent.click(draft.getByRole('button', { name: '确认登记' }));
  expect(post).toHaveBeenCalledOnce();

  fireEvent.click(openNext);
  expect(screen.queryByText(/312\.45/)).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue('4712.60')).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /查看原合同|查看已签PDF/ })).not.toBeInTheDocument();
  await act(async () => finishNext(ok(next)));
  const fresh = await openManualComplete();
  await act(async () => finishPost(ok({ ...first, stage: '已完成', salary_amount: '4712.60' })));
  expect(screen.getByText('第二位员工 · MCE-008')).toBeInTheDocument();
  expect(fresh.queryByText('实习协议 · 2026-12-16 至 2027-03-15')).not.toBeInTheDocument();
  expect(fresh.getByLabelText('实际续签薪资')).toHaveValue(null);
  expect(fresh.getByLabelText('实际计薪单位')).toHaveValue('');
  expect(fresh.getByLabelText('完成登记依据')).toHaveValue('');
  expect(screen.queryByText(/4712\.60|312\.45/)).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /查看原合同|查看已签PDF/ })).not.toBeInTheDocument();
});

it('recovers the original signing task using the displayed round and version and retains input on conflict', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, stage: '待发放合同', round_no: 2, version: 6, can_manage_signing: true, signing_attempt_state: 'UNKNOWN', missing_items: [], history: [] })
    : ok({ items: [{ ...row, stage: '待发放合同' }], count: 1, source_state: 'AVAILABLE' })));
  post.mockResolvedValue({ error: { detail: '续签记录或轮次已变化，请刷新' }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '核对原签署任务' }));
  const dialog = within((await screen.findByText('核对原签署任务', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  fireEvent.change(dialog.getByRole('textbox', { name: '原签署任务编号' }), { target: { value: 'verified-original-task' } });
  fireEvent.change(dialog.getByRole('textbox', { name: '续签办理依据' }), { target: { value: '已核对原请求建立的任务' } });
  fireEvent.click(dialog.getByRole('button', { name: '确认办理' }));
  await screen.findByText('续签记录或轮次已变化，请刷新');
  expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/{renewal_id}/signing', {
    params: { path: { renewal_id: 1 } }, body: {
      action: 'recover_task', expected_round: 2, expected_version: 6,
      reason: '已核对原请求建立的任务', task_id: 'verified-original-task',
    },
  });
  expect(dialog.getByRole('textbox', { name: '原签署任务编号' })).toHaveValue('verified-original-task');
});

it('requires management and original access for manual completion and original access for both PDF links', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, stage: '人事办理中', original_contract_url: originalPdf, pdf_url: signedPdf, missing_items: [] })
    : ok({ items: [row], count: 1, source_state: 'AVAILABLE' })));
  const page = (manage: boolean, original: boolean) => <AppProviders><ContractRenewalsPage canManage={manage} canViewOriginal={original} /></AppProviders>;
  const view = render(page(false, true));
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByText('当前仅支持查看')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '登记不续签' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '登记已完成' })).not.toBeInTheDocument();
  expect(screen.getByRole('link', { name: '查看原合同' })).toHaveAttribute('href', originalPdf);

  view.rerender(page(true, false));
  expect(screen.getByRole('button', { name: '登记不续签' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: '登记已完成' })).not.toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /查看原合同|查看已签PDF/ })).not.toBeInTheDocument();
});

it('states that no records are available without inventing rows', async () => {
  get.mockResolvedValue(ok({ items: [], count: 0, source_state: 'NO_RECORDS' }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  expect(await screen.findByText('暂无续签记录')).toBeInTheDocument();
  expect(screen.queryByRole('cell', { name: '测试实习生' })).not.toBeInTheDocument();
});

it('requests later renewal pages from the server', async () => {
  get.mockImplementation((path: string, options: { params?: { query?: { offset?: number } } }) =>
    Promise.resolve(path.endsWith('/{renewal_id}')
      ? ok({ ...row })
      : ok({ items: [row], count: 21, source_state: 'AVAILABLE', requestedOffset: options.params?.query?.offset })));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  await screen.findByText('测试实习生');
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith('/api/v1/hr/contract-renewals', expect.objectContaining({
    params: { query: expect.objectContaining({ offset: 20, limit: 20 }) },
  })));
});

it('checks due contracts and reloads the list with the returned summary', async () => {
  get.mockResolvedValue(ok({ items: [row], count: 1, source_state: 'AVAILABLE', can_discover: true }));
  post.mockResolvedValue(ok({ state: 'COMPLETED', scanned: 12, created: 2, updated: 1, existing: 3, skipped: 6, needs_review: 1, failed: 0 }));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '检查到期合同' }));
  expect(await screen.findByText('已检查 12 人，新增 2 条，更新 1 条，待核对 1 条')).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith('/api/v1/hr/contract-renewals/discover');
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
});

it('uses both the page permission and server capability for manual discovery', async () => {
  get.mockResolvedValue(ok({ items: [row], count: 1, source_state: 'AVAILABLE', can_discover: true }));
  render(<AppProviders><ContractRenewalsPage canManage={false} /></AppProviders>);
  await screen.findByText('测试实习生');
  expect(screen.queryByRole('button', { name: '检查到期合同' })).not.toBeInTheDocument();
});

it('shows a failed scan and retains the current list', async () => {
  get.mockResolvedValue(ok({ items: [row], count: 1, source_state: 'AVAILABLE', can_discover: true }));
  post.mockRejectedValue(new Error('当前没有检查到期合同的权限'));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '检查到期合同' }));
  expect(await screen.findByText('当前没有检查到期合同的权限')).toBeInTheDocument();
  expect(screen.getByText('测试实习生')).toBeInTheDocument();
});

it('opens an unclassified review record and explains the source issue', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, person_name: '类型未确认人员', employee_type: null, stage: '待人事核对', discovery_state: 'review', discovery_issues: ['人员用工类型待核对'], can_record_employee_decision: false, can_record_pm_decision: false, missing_items: [], history: [] })
    : ok({ items: [], count: 0, source_state: 'AVAILABLE', review_count: 1, review_items: [{ ...row, person_name: '类型未确认人员', employee_type: null }] })));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '类型未确认人员' }));
  expect(await screen.findByText('续签来源待核对')).toBeInTheDocument();
  expect(screen.getByText('人员用工类型待核对')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '同意续签' })).not.toBeInTheDocument();
});

it('uses the linked onboarding original for a directly signed contract', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({ ...row, original_contract_url: '/api/v1/hr/onboarding-contract-samples/45/pdf', missing_items: [] })
    : ok({ items: [row], count: 1, source_state: 'AVAILABLE' })));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByRole('link', { name: '查看原合同' })).toHaveAttribute('href', '/api/v1/hr/onboarding-contract-samples/45/pdf');
});

it('renders manual complete field labels and HTTP 409 errors inside the modal instead of the background drawer', async () => {
  get.mockImplementation((path: string) => Promise.resolve(
    path.endsWith('/contracts') ? ok(mockPersonContracts)
      : path.endsWith('/{renewal_id}')
        ? ok({ ...row, stage: '待人事办理', can_record_manual_salary: true, missing_items: [], history: [] })
        : ok({ items: [{ ...row, stage: '待人事办理' }], count: 1, source_state: 'AVAILABLE' }),
  ));
  post.mockRejectedValue(new Error('所选合同不存在或不属于当前人员'));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(await screen.findByRole('button', { name: '登记已完成' }));
  const dialog = (await screen.findAllByRole('dialog')).at(-1)!;
  expect(within(dialog).getByText('选择已签新合同')).toBeInTheDocument();
  expect(within(dialog).getByText('实际续签薪资')).toBeInTheDocument();
  expect(within(dialog).getByText('实际计薪单位')).toBeInTheDocument();
  expect(within(dialog).getByText('实际签署单位')).toBeInTheDocument();
  expect(within(dialog).getByText('完成登记依据')).toBeInTheDocument();
  await pickContractOption(within(dialog), '历史异常合同 · 测试');
  fireEvent.change(within(dialog).getByRole('textbox', { name: '完成登记依据' }), { target: { value: '核验测试' } });
  fireEvent.click(within(dialog).getByRole('button', { name: '确认登记' }));
  expect(await within(dialog).findByText('所选合同不存在或不属于当前人员')).toBeInTheDocument();
});

it('hides the original contract link and shows 待建立 when a completed renewal only stores new_contract_id', async () => {
  get.mockImplementation((path: string) => Promise.resolve(path.endsWith('/{renewal_id}')
    ? ok({
      ...row,
      stage: '已完成',
      original_contract_id: null,
      original_contract_number: null,
      original_contract_url: null,
      new_contract_id: 55,
      replacement_status: '待建立',
      missing_items: [],
      history: [],
    })
    : ok({ items: [{ ...row, stage: '已完成', original_contract_id: null }], count: 1, source_state: 'AVAILABLE' })));
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByText('原合同待核对 → 新合同已关联')).toBeInTheDocument();
  expect(screen.getByText('待建立')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: '查看原合同' })).not.toBeInTheDocument();
});

it('uses @mmos/ui DateRangePicker with mobile-safe calendar popup classes (MOB-02)', async () => {
  render(<AppProviders><ContractRenewalsPage /></AppProviders>);
  const startInput = await screen.findByPlaceholderText('原合同到期起');
  expect(startInput.closest('.mmos-date-range-picker')).not.toBeNull();
  fireEvent.mouseDown(startInput);
  fireEvent.click(startInput);
  await waitFor(() => {
    const popup = document.querySelector('.mmos-calendar-popup.mmos-date-range-popup');
    expect(popup).not.toBeNull();
  });
});
