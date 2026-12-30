import { fullFinanceAccess } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { legacyCapabilities } from '../../test/fixtures';
import ContractsPage, { OnboardingContracts } from './ContractsPage';
import { ContractDetail } from './ContractDetail';
import { contractsApi } from './api';
import { ApiError } from '../projects/api';

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock('../../shared/api/client', () => ({
  AUTH_EXPIRED_EVENT: 'erp:auth-expired', csrfCookie: () => '', erpApi: { GET: get, POST: post, PUT: put },
}));
vi.mock('@mmos/api-client', () => ({ createErpApiClient: () => ({ GET: get }) }));
beforeEach(() => { get.mockReset(); post.mockReset(); put.mockReset(); window.sessionStorage.clear(); });

it('opens the matching onboarding record from a refreshed local contract and filters server-side', async () => {
  const navigate = vi.fn();
  const contract = {
    id: 12,
    onboarding_id: 42,
    recruitment_number: 'DEMO-042',
    person_name: '合同测试人员',
    contract_type: '劳动合同',
    task_id: 'demo-contract-42',
    launch_status: 'launched',
  };
  const contractPage = (items: Record<string, unknown>[]) => ({
    items,
    total: items.length,
    page: 1,
    page_size: 20,
    filter_options: { contract_types: ['劳动合同', '实习生协议', '兼职劳务合同'] },
  });
  get.mockImplementation((_path: string, init?: { params?: { query?: { q?: string; contract_type?: string } } }) => {
    const q = init?.params?.query?.q;
    const type = init?.params?.query?.contract_type;
    const matched = (!q || ['合同测试人员', 'DEMO-042', 'demo-contract-42'].some(v => v.includes(q))) &&
      (!type || type === '劳动合同');
    return Promise.resolve({
      data: contractPage(matched ? [{ ...contract, contract_status: 'unknown' }] : []),
      response: new Response(),
    });
  });
  render(<AppProviders><OnboardingContracts navigate={navigate} /></AppProviders>);
  expect(await screen.findByText('待确认')).toBeInTheDocument();
  expect(screen.getByText('劳动合同')).toBeInTheDocument();
  const search = screen.getByRole('textbox', { name: '搜索姓名、招聘编号或签署任务编号' });
  fireEvent.change(search, { target: { value: '未知人员' } });
  await waitFor(() => expect(screen.queryByText('DEMO-042')).not.toBeInTheDocument());
  fireEvent.change(search, { target: { value: '合同测试人员' } });
  expect(await screen.findByText('DEMO-042')).toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选合同类型' }));
  fireEvent.click(await screen.findByText('实习生协议', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/hr/onboarding-contract-samples/page',
    expect.objectContaining({ params: expect.objectContaining({ query: expect.objectContaining({ contract_type: '实习生协议', page: 1 }) }) }),
  ));
  fireEvent.click(screen.getByRole('button', { name: '清除条件' }));
  get.mockResolvedValue({ data: contractPage([{ ...contract, contract_status: 'signed' }]), response: new Response() });
  fireEvent.click(screen.getByRole('button', { name: '刷新入职合同' }));
  expect(await screen.findByText('已签署')).toBeInTheDocument();
  expect(screen.getByText('待归档')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看详情' }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '查看入职办理' }));
  expect(navigate).toHaveBeenCalledWith('/hr/onboarding/42');
  expect(get.mock.calls.every(([path]) => path === '/api/v1/hr/onboarding-contract-samples/page')).toBe(true);
});

it('shows the original PDF link only when the server grants access', async () => {
  const contract = {
    id: 12, onboarding_id: 42, person_name: '归档人员', launch_status: 'launched',
    contract_status: 'signed', archive_status: 'archived',
  };
  const pageData = (canView: boolean) => ({
    items: [{ ...contract, can_view_original: canView }],
    total: 1,
    page: 1,
    page_size: 20,
    filter_options: { contract_types: ['劳动合同'] },
  });
  get.mockResolvedValue({ data: pageData(false), response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(within(screen.getByRole('dialog')).queryByRole('link', { name: '查看合同原件' })).not.toBeInTheDocument();
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: '关闭' }));
  get.mockResolvedValue({ data: pageData(true), response: new Response() });
  fireEvent.click(screen.getByRole('button', { name: '刷新入职合同' }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  expect(await screen.findByRole('link', { name: '查看合同原件' }))
    .toHaveAttribute('href', '/api/v1/hr/onboarding-contract-samples/42/pdf');
});

it('gates the historical contract entry and keeps original download separate from preview', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === '/api/v1/hr/historical-contracts' ? {
      count: 1, can_add: false, contract_types: ['劳动合同', '实习生协议', '兼职劳务合同'], items: [{
        id: 15, person_name: '历史合同人员', execution: { state: 'expired' },
        has_original: true, can_view_original: true, can_download_original: false,
      }],
    } : { items: [], total: 0, page: 1, page_size: 20, filter_options: { contract_types: [] } }, response: new Response(),
  }));
  const view = render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole('button', { name: '历史合同' })).not.toBeInTheDocument();
  view.rerender(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  expect(await screen.findByRole('link', { name: '查看原件' }))
    .toHaveAttribute('href', '/api/v1/hr/historical-contracts/15/pdf?download=false');
  expect(screen.queryByRole('link', { name: '下载原件' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '补录合同' })).not.toBeInTheDocument();
  const drawer = screen.getByRole('dialog');
  fireEvent.mouseDown(within(drawer).getByRole('combobox', { name: '筛选合同类型' }));
  fireEvent.click(await screen.findByText('兼职劳务合同', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    '/api/v1/hr/historical-contracts',
    expect.objectContaining({ params: expect.objectContaining({ query: expect.objectContaining({ contract_type: '兼职劳务合同' }) }) }),
  ));
});

it('records a historical contract termination with its current revision and evidence', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === '/api/v1/hr/historical-contracts' ? {
      count: 1, can_add: false, items: [{
        id: 15, person_name: '历史合同人员', execution: { state: 'needs_review' },
        contract_number: 'H-15', has_original: false, can_edit: true, revision: 2,
        can_replace_original: true,
      }],
    } : [], response: new Response(),
  }));
  post.mockResolvedValue({ data: { id: 15 }, response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  fireEvent.click(await screen.findByRole('button', { name: '补齐或更正' }));
  const form = within((await screen.findByText('补齐或更正历史合同', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  expect(form.getByLabelText('合同编号')).toHaveValue('H-15');
  fireEvent.change(form.getByLabelText('合同类型'), { target: { value: '劳动合同' } });
  const termDateInput = form.getByLabelText('终止生效日（北京时间）');
  fireEvent.mouseDown(termDateInput);
  fireEvent.change(termDateInput, { target: { value: '2026-11-20' } });
  fireEvent.keyDown(termDateInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(termDateInput);
  fireEvent.change(form.getByLabelText('更正依据'), { target: { value: '按原件复核' } });
  fireEvent.click(form.getByRole('button', { name: '保存更正' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/historical-contracts/{contract_id}/update', expect.objectContaining({
    params: { path: { contract_id: 15 } },
    body: expect.objectContaining({
      contract_number: 'H-15', expected_revision: 2, contract_type: '劳动合同',
      termination_effective_on: '2026-11-20', reason: '按原件复核',
    }),
  })));
});

it('deletes a historical contract with a reason and keeps the restore path available', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === '/api/v1/hr/historical-contracts' ? {
      count: 1, can_add: false, items: [{
        id: 15, person_name: '历史合同人员', execution: { state: 'needs_review' },
        contract_number: 'H-15', has_original: false, can_edit: true, can_restore: false,
        deleted: false, revision: 0,
      }],
    } : [], response: new Response(),
  }));
  post.mockResolvedValue({ data: { id: 15 }, response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  fireEvent.click(await screen.findByRole('button', { name: '删除' }));
  const dialog = within((await screen.findByText('删除历史合同', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  fireEvent.change(dialog.getByLabelText('处理依据'), { target: { value: '重复补录' } });
  fireEvent.click(dialog.getByRole('button', { name: '确认删除' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/historical-contracts/{contract_id}/delete', {
    params: { path: { contract_id: 15 } }, body: { reason: '重复补录', expected_revision: 0 },
  }));
});

it('exports selected historical contract originals through the protected endpoint', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path === '/api/v1/hr/historical-contracts' ? {
      count: 1, can_add: false, items: [{
        id: 15, person_name: '可导出人员', execution: { state: 'in_effect' },
        contract_number: 'H-15', has_original: true, can_view_original: true,
        can_download_original: true, can_edit: false, can_restore: false, deleted: false,
      }],
    } : { items: [], total: 0, page: 1, page_size: 20, filter_options: { contract_types: [] } }, response: new Response(),
  }));
  post.mockResolvedValue({ data: new Blob(['zip']), response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  const person = await screen.findByText('可导出人员');
  const row = person.closest('tr');
  expect(row).not.toBeNull();
  fireEvent.click(row!.querySelector('input[type="checkbox"]')!);
  fireEvent.click(screen.getByRole('button', { name: '导出所选原件' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/historical-contracts/export', {
    body: { contract_ids: [15] }, parseAs: 'blob',
  }));
});

it('recovers the existing provider task from the original reference', async () => {
  get.mockResolvedValue({
    data: {
      items: [{
        id: 12, onboarding_id: 42, recruitment_number: 'DEMO-042', person_name: '待核对人员',
        contract_status: 'unknown', launch_status: 'needs_review', recovery_reference: 'request-reference',
      }],
      total: 1,
      page: 1,
      page_size: 20,
      filter_options: { contract_types: [] },
    },
    response: new Response(),
  });
  post.mockResolvedValue({ data: true, response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '查看详情' }));
  fireEvent.click(screen.getByRole('button', { name: '核对已有签署任务' }));
  const dialog = within((await screen.findByText('核对已有签署任务', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  expect(dialog.getByText('request-reference')).toBeInTheDocument();
  fireEvent.change(dialog.getByLabelText('法大大任务编号'), { target: { value: 'task-42' } });
  fireEvent.change(dialog.getByLabelText('核对依据'), { target: { value: '已按原发起记录核对' } });
  fireEvent.click(dialog.getByRole('button', { name: '核验并关联' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/recover-task', {
    params: { path: { onboarding_id: 42 } }, body: { task_id: 'task-42', reason: '已按原发起记录核对' },
  }));
});

it('saves verified contract terms with the displayed revision', async () => {
  get.mockResolvedValue({
    data: {
      items: [{
        id: 12, onboarding_id: 42, person_name: '期限核对人员', launch_status: 'launched',
        contract_status: 'signed', archive_status: 'archived', can_record_terms: true,
        execution: {
          state: 'needs_review', term_type: null, starts_on: null, ends_on: null,
          revision: 3, issue: 'term_type_missing',
        },
      }],
      total: 1,
      page: 1,
      page_size: 20,
      filter_options: { contract_types: [] },
    },
    response: new Response(),
  });
  post.mockResolvedValue({ data: true, response: new Response() });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('执行待核对')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看详情' }));
  fireEvent.click(screen.getByRole('button', { name: '核对合同期限' }));
  const form = within((await screen.findByText('核对合同期限', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  const startsInput = form.getByLabelText('开始日期');
  fireEvent.mouseDown(startsInput);
  fireEvent.change(startsInput, { target: { value: '2026-11-10' } });
  fireEvent.keyDown(startsInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(startsInput);
  const endsInput = form.getByLabelText('截止日期');
  fireEvent.mouseDown(endsInput);
  fireEvent.change(endsInput, { target: { value: '2026-11-30' } });
  fireEvent.keyDown(endsInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(endsInput);
  expect(form.getByRole('button', { name: '保存期限' })).toBeDisabled();
  fireEvent.change(form.getByLabelText('原件核对依据'), { target: { value: '已核对归档原件' } });
  fireEvent.click(form.getByRole('button', { name: '保存期限' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/hr/onboarding-contract-samples/{onboarding_id}/terms', {
    params: { path: { onboarding_id: 42 } },
    body: {
      term_type: 'fixed', starts_on: '2026-11-10', ends_on: '2026-11-30',
      expected_revision: 3, reason: '已核对归档原件',
    },
  }));
});

const LEDGER = '/api/v1/annotation-projects/contracts';
const FILTER_OPTIONS = '/api/v1/annotation-projects/contracts/filter-options/{kind}';
type FilterRequest = { params: { path: { kind: string }; query: { search: string; offset: number; limit: number } } };

function mockLedger(choices: Record<string, string[]>, total?: number) {
  get.mockImplementation((path: string, init?: FilterRequest) => {
    if (path !== FILTER_OPTIONS) return Promise.resolve({ data: { items: [], count: 0, offset: 0, limit: 20 }, response: new Response() });
    const values = (choices[init!.params.path.kind] ?? []).filter(value => value.includes(init!.params.query.search));
    return Promise.resolve({ data: { count: total ?? values.length, items: values.map(value => ({ value, label: value })) }, response: new Response() });
  });
}
const ledgerQueries = () => get.mock.calls.filter(([path]) => path === LEDGER).map(([, init]) => init.params.query);
const optionRequests = () => get.mock.calls.filter(([path]) => path === FILTER_OPTIONS).map(([, init]) => init.params);
const ledgerCapabilities = { ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess('contract') }, contracts: { view: true } };
const SUMMARY = '/api/v1/annotation-projects/contracts/summary';
const totals = { active_count: 12, expiring_count: 3, expiring_days: 90, as_of: '2026-11-30' };
/** Serves the counts and an empty 45-row page for every ledger request. */
function serveLedger(summary: object | Response = totals) {
  get.mockImplementation((path: string) => {
    if (path !== SUMMARY) return Promise.resolve({ data: { items: [], count: 45, offset: 0, limit: 20 }, response: new Response() });
    if (summary instanceof Response) return Promise.resolve({ error: { detail: '失败' }, response: summary });
    return Promise.resolve({ data: summary, response: new Response() });
  });
}
const summaryCalls = () => get.mock.calls.filter(([path]) => path === SUMMARY);

it('counts contracts in effect and expiring within 90 days above the filters', async () => {
  serveLedger();
  const view = render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  const active = await screen.findByLabelText('生效中数量');
  await waitFor(() => expect(active).toHaveTextContent('12份'));
  expect(active.closest('.commercial-stat')).toHaveTextContent('按合同起止日期');
  const expiring = screen.getByLabelText('90 天内到期数量');
  expect(expiring).toHaveTextContent('3份');
  expect(expiring.closest('.commercial-stat')).toHaveClass('commercial-stat-warning');
  expect(expiring.closest('.commercial-stat')).toHaveTextContent('自 2026-11-30 起算');
  // The cards describe the ledger; neither of them is a filter.
  expect(view.container.querySelector('.erp-scroll-list-summary')).toContainElement(active);
  expect(view.container.querySelector('.erp-scroll-list-summary button')).toBeNull();
  expect(get.mock.calls[0][0]).toBe(LEDGER);
  expect(summaryCalls()).toEqual([[SUMMARY, { signal: expect.any(AbortSignal) }]]);
});

it('keeps the counts while searching and paging, and refreshes them on 刷新', async () => {
  serveLedger();
  render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  await waitFor(() => expect(screen.getByLabelText('生效中数量')).toHaveTextContent('12份'));
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(ledgerQueries().at(-1)?.offset).toBe(20));
  fireEvent.change(screen.getByLabelText('搜索合同'), { target: { value: 'C1' } });
  await waitFor(() => expect(ledgerQueries().at(-1)?.search).toBe('C1'));
  expect(summaryCalls()).toHaveLength(1);
  // Ant Design spaces out two-character button labels.
  fireEvent.click(screen.getByRole('button', { name: /^刷\s*新$/ }));
  await waitFor(() => expect(summaryCalls()).toHaveLength(2));
});

it('says which counts are withheld', async () => {
  serveLedger({ ...totals, active_count: null });
  render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  await waitFor(() => expect(screen.getByLabelText('生效中数量').textContent).toBe('无权限'));
  expect(screen.getByLabelText('90 天内到期数量')).toHaveTextContent('3份');
});

it('shows rejected counts as not loaded without denying the ledger or refreshing permissions', async () => {
  serveLedger(new Response(null, { status: 403 }));
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
    await waitFor(() => expect(screen.getByLabelText('生效中数量').textContent).toBe('未能加载'));
    expect(screen.getByLabelText('90 天内到期数量').textContent).toBe('未能加载');
    await act(async () => { await new Promise(resolve => setTimeout(resolve, 20)); });
    expect(listener).not.toHaveBeenCalled();
    expect(screen.getByRole('search', { name: '公司合同筛选' })).toBeInTheDocument();
    expect(screen.getByText('共 45 条')).toBeInTheDocument();
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('omits a retained status filter when that field is revoked', async () => {
  mockLedger({ status: ['ACTIVE'] });
  const fields = fullFinanceAccess('contract');
  const capabilities = { ...legacyCapabilities, finance_fields: { contract: fields }, contracts: { view: true } };
  const view = render(<AppProviders><ContractsPage capabilities={capabilities} /></AppProviders>);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '合同状态' }));
  fireEvent.click(await screen.findByText('ACTIVE', { selector: '.ant-select-item-option-content' }));
  await waitFor(() => expect(ledgerQueries().at(-1)?.status).toBe('ACTIVE'));
  view.rerender(<AppProviders><ContractsPage capabilities={{ ...capabilities, finance_fields: { contract: { ...fields, status: { read: 'hidden', editable: false, exportable: false } } } }} /></AppProviders>);
  expect(screen.queryByRole('combobox', { name: '合同状态' })).not.toBeInTheDocument();
  await waitFor(() => expect(ledgerQueries().at(-1)?.status).toBe(''));
});

it('reads type options only once the dropdown opens and filters by the picked value at once', async () => {
  mockLedger({ contract_type: ['劳动合同', '租赁合同'] });
  render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  await waitFor(() => expect(ledgerQueries()).toHaveLength(1));
  expect(optionRequests()).toEqual([]);
  const select = screen.getByRole('combobox', { name: '合同类型' });
  fireEvent.mouseDown(select);
  expect(await screen.findByText('劳动合同', { selector: '.ant-select-item-option-content' })).toBeInTheDocument();
  expect(optionRequests()).toEqual([{ path: { kind: 'contract_type' }, query: { search: '', offset: 0, limit: 100 } }]);
  // Typing searches the server after a pause; the typed text never becomes a ledger filter.
  for (const value of ['租', '租赁']) fireEvent.change(select, { target: { value } });
  await waitFor(() => expect(optionRequests().at(-1)?.query.search).toBe('租赁'));
  expect(optionRequests().map(params => params.query.search)).not.toContain('租');
  await waitFor(() => expect(screen.queryByText('劳动合同', { selector: '.ant-select-item-option-content' })).not.toBeInTheDocument());
  fireEvent.click(screen.getByText('租赁合同', { selector: '.ant-select-item-option-content' }));
  expect(ledgerQueries().at(-1)?.type).toBe('租赁合同');
  expect(ledgerQueries().map(query => query.type)).toEqual(['', '租赁合同']);
});

it('tells the user when type options are cut off or cannot be read', async () => {
  mockLedger({ contract_type: ['劳动合同'] }, 250);
  const view = render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '合同类型' }));
  expect(await screen.findByText('仅列出前 100 项，可输入关键字缩小范围')).toBeInTheDocument();
  view.unmount();
  get.mockImplementation((path: string) => Promise.resolve(path === FILTER_OPTIONS
    ? { error: { detail: '服务暂不可用' }, response: new Response(null, { status: 503 }) }
    : { data: { items: [], count: 0, offset: 0, limit: 20 }, response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '合同类型' }));
  expect(await screen.findByText('选项读取失败，请稍后重试')).toBeInTheDocument();
});

it('formats contract amounts with thousand separators and two decimals, labels header with unit, and constrains search wrapper width', async () => {
  const { readFileSync } = await import('node:fs');
  const { resolve } = await import('node:path');
  const css = readFileSync(resolve(import.meta.dirname, 'contracts.css'), 'utf8');
  expect(css).toMatch(/\.contracts\s+\.commercial-toolbar\s*>\s*\.ant-input-affix-wrapper\s*\{[^}]*width:/);

  get.mockImplementation((path: string) => Promise.resolve({
    data: path.endsWith('/summary')
      ? { active_count: 6, expiring_count: 0, expiring_days: 90, as_of: '2026-12-28' }
      : {
          items: [
            { field_access: fullFinanceAccess('contract'), id: 1, name: '合同甲', number: 'C1', contract_type: '销售', status: '生效', amount: '8751.9', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
            { field_access: fullFinanceAccess('contract'), id: 2, name: '合同乙', number: 'C2', contract_type: '销售', status: '生效', amount: '0', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
            { field_access: fullFinanceAccess('contract'), id: 3, name: '合同丙', number: 'C3', contract_type: '销售', status: '生效', amount: '209443', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
            { field_access: fullFinanceAccess('contract'), id: 5, name: '合同戊', number: 'C5', contract_type: '销售', status: '生效', amount: '100000000000000.01', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
            { field_access: fullFinanceAccess('contract'), id: 6, name: '合同己', number: 'C6', contract_type: '销售', status: '生效', amount: '999999999999999999999999.995', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
            { field_access: fullFinanceAccess('contract'), id: 4, name: '合同丁', number: 'C4', contract_type: '销售', status: '生效', amount: null, party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 },
          ],
          count: 6,
          offset: 0,
          limit: 20,
        },
    response: new Response(),
  }));

  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess('contract') }, contracts: { view: true, sync: true } }} /></AppProviders>);
  expect(await screen.findByRole('columnheader', { name: '合同金额（元）' })).toBeInTheDocument();
  expect(screen.getByText('8,751.90')).toBeInTheDocument();
  expect(screen.getByText('0.00')).toBeInTheDocument();
  expect(screen.getByText('209,443.00')).toBeInTheDocument();
  expect(screen.getByText('100,000,000,000,000.01')).toBeInTheDocument();
  expect(screen.getByText('1,000,000,000,000,000,000,000,000.00')).toBeInTheDocument();
  expect(screen.getByText('未提供')).toBeInTheDocument();
});

it('shows the read-only ledger without contract write controls', async () => {
  get.mockResolvedValue({ data: { items: [{ field_access: fullFinanceAccess("contract"), id: 1, name: '合成合同', number: 'C1', contract_type: '未知类型', status: '新状态', amount: '0', party_a: '甲', party_b: '乙', owner: null, signing_date: null, start_date: null, end_date: null, source_updated_at: null, last_success_at: null, missing_from_scan: false, company_id: 1 }], count: 1, offset: 0, limit: 20 }, response: new Response() });
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
  expect(await screen.findByText('合成合同')).toBeInTheDocument();
  expect(screen.getByText('0.00')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '同步管理' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /新增合同|编辑合同|删除合同/ })).not.toBeInTheDocument();
});

it('allows a configuration-only actor without loading contract values', async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path?.endsWith('/companies') ? [{ id: 1, name: '公司 A' }] : { items: [], count: 0, offset: 0, limit: 20 }, response: new Response(),
  }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
  const toolbar = within(screen.getByRole('search', { name: '公司合同筛选' }));
  expect(toolbar.queryByRole('textbox')).not.toBeInTheDocument();
  expect(toolbar.queryByRole('button', { name: /刷\s*新/ })).not.toBeInTheDocument();
  fireEvent.click(toolbar.getByRole('button', { name: '同步管理' }));
  fireEvent.click(await screen.findByRole('button', { name: '配置同步' }));
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: '公司' }));
  expect(await screen.findByText('公司 A')).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === '/api/v1/annotation-projects/contracts')).toBe(false);
  expect(summaryCalls()).toEqual([]);
  expect(screen.queryByLabelText('生效中数量')).not.toBeInTheDocument();
});


it('clears selected contract after permissions change', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/contracts') ? { items: [{ field_access: fullFinanceAccess("contract"), id: 1, name: '私密合同', number: 'C', company_id: 1, owner: null, amount: null }], count: 1, offset: 0, limit: 20 } : undefined, response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
  expect(await screen.findByText('私密合同')).toBeInTheDocument();
  get.mockImplementation(() => new Promise(() => {}));
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  expect(screen.queryByText('私密合同')).not.toBeInTheDocument();
});



it('clears the ledger when background history access is revoked', async () => {
  get.mockImplementation((path?: string) => Promise.resolve(path?.endsWith('/contracts')
    ? { data: { items: [{ field_access: fullFinanceAccess("contract"), id: 1, name: '私密合同', number: 'C', company_id: 1, owner: null, amount: null }], count: 1, offset: 0, limit: 20 }, response: new Response() }
    : { error: { detail: '无权访问' }, response: new Response(null, { status: 403 }) }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true, history: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(screen.queryByText('私密合同')).not.toBeInTheDocument();
});


it('requires an explicit weekday and time before enabling a configured source', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/companies') ? [{ id: 1, name: '公司 A' }] : path?.endsWith('/contract-sources') ? { items: [{ id: 3, company_id: 1, mapping_version: 2, field_mapping: { '合同名称': 'field1' }, sync_enabled: false, weekday: null, scheduled_time: null }], count: 1, offset: 0, limit: 20 } : [], response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  fireEvent.click(await screen.findByRole('button', { name: '编辑调度' }));
  fireEvent.click(screen.getByRole('switch', { name: '启用每周同步' }));
  expect(screen.getByRole('button', { name: '保存调度' })).toBeDisabled();
});

it('renders all canonical detail slots, distinguishes missing from null and blocks unsafe links', async () => {
  const fields = ['合同编号','申请编号','合同名称','合同类型','合同扫描件','双签合同附件','合同附件（超链接）','申请事由','工位数','合同状态','签订日期','合同开始日期','合同到期日期','甲方名称','乙方名称','甲方银行账户信息','乙方银行账户信息（含账号、开户行、名称）','单价','数量（面积/台数等）','合同总金额','标的物（项目/用途/地点）','合同主要条款（付款周期/单价/计价方式/付款周期及方式等）','负责人','创建人','创建时间','最后更新时间','合同期','AI提取结果','合同扫描件附件','人工已复核','智能文档处理错误','智能文档处理文件ID','智能文档处理状态','合同月数','月均费用','预算科目','本月费用','采购发生月份','采购发生金额','是否物资采购'];
  const missing = ['合同月数','月均费用','预算科目','本月费用'];
  const values: Record<string, unknown> = Object.fromEntries(fields.map(field => [field, null]));
  values['合同总金额'] = '0'; values['合同附件（超链接）'] = 'javascript:alert(1)';
  values['合同扫描件'] = [{ name: '扫描合同.pdf', size: 1024, mime: 'application/pdf' }];
  values['合同扫描件附件'] = [{ name: '待同步.pdf' }];
  values['双签合同附件'] = { text: '签署来源', url: 'https://example.com/signed' };
  const attachments = [{ field_access: fullFinanceAccess('contract'), field_key: 'scan', id: 7, field: '合同扫描件', name: '扫描合同.pdf', size: 1024, content_type: 'application/pdf', status: 'READY', current: true, error_code: '', error_message: '', can_retry: false, download_url: '/api/v1/annotation-projects/contracts/1/attachments/7', preview_url: '/api/v1/annotation-projects/contracts/1/attachments/7?preview=true' }];
  const field_status = Object.fromEntries(fields.map(field => [field, { status: missing.includes(field) ? 'source_unavailable' : 'mapped', source_field_id: null }]));
  const row = { field_access: fullFinanceAccess("contract"), id: 1, name: '合成合同', number: 'C1', company_id: 1, owner: null, amount: '0', missing_from_scan: false, last_success_at: '2026-11-03T00:15:00Z' };
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/contracts') ? { items: [row], count: 1, offset: 0, limit: 20 } : { ...row, values, field_status, attachments, source_entry_url: null }, response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '合成合同' }));
  // Recognition diagnostics are folded by default and shown under plain-language labels.
  const labels: Record<string, string> = { 'AI提取结果': '自动识别结果', '智能文档处理错误': '识别错误', '智能文档处理文件ID': '识别文件编号', '智能文档处理状态': '识别状态' };
  fireEvent.click(await screen.findByText('识别复核信息'));
  expect(screen.getByText('识别文件编号')).toBeInTheDocument();
  for (const field of fields) expect(screen.getAllByText(labels[field] ?? field).length).toBeGreaterThan(0);
  for (const raw of Object.keys(labels)) expect(screen.queryByText(raw)).not.toBeInTheDocument();
  expect(screen.getAllByText('源字段未提供')).toHaveLength(4);
  expect(screen.getByText('上次成功读取（北京时间）：2026-11-03 08:15')).toBeInTheDocument();
  expect(screen.getByText('链接不可用')).toBeInTheDocument();
  expect(screen.getByText('来源入口不可用，请联系来源管理员。')).toBeInTheDocument();
  const scanField = screen.getByText('合同扫描件').closest('div')!;
  expect(within(scanField).getByRole('link', { name: '查看 扫描合同.pdf' })).toBeInTheDocument();
  expect(screen.getAllByText('扫描合同.pdf')).toHaveLength(1);
  expect(screen.getByRole('link', { name: '签署来源' })).toHaveAttribute('href', 'https://example.com/signed');
  expect(screen.getByText('待同步.pdf（待归档）')).toBeInTheDocument();
});

it('reports a manual request as queued without claiming completion', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/sync-options') ? { items: [{ id: 3, company_id: 1 }], count: 1, offset: 0, limit: 20 } : [], response: new Response() }));
  post.mockResolvedValue({ data: { id: 'synthetic-job', state: 'PENDING' }, response: new Response() });
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { sync: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  fireEvent.click(await screen.findByRole('button', { name: '手动同步' }));
  expect(await screen.findByText('已排队')).toBeInTheDocument();
  expect(screen.queryByText('同步成功')).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path === '/api/v1/annotation-projects/contracts')).toBe(false);
});


it('retains the source version on configuration conflict and displays the error', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/contract-sources') ? { items: [{ id: 3, company_id: 1, mapping_version: 7, field_mapping: { '合同名称': 'field1' }, sync_enabled: false, weekday: null, scheduled_time: null }], count: 1, offset: 0, limit: 20 } : [], response: new Response() }));
  put.mockResolvedValue({ error: { detail: '配置已变更或校验失败，请重新读取后检查' }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  fireEvent.click(await screen.findByRole('button', { name: '编辑调度' }));
  fireEvent.click(screen.getByRole('button', { name: '保存调度' }));
  expect(await screen.findByText('配置已变更或校验失败，请重新读取后检查')).toBeInTheDocument();
  expect(put.mock.calls[0][1].body.expected_version).toBe(7);
  expect(screen.getByText('编辑调度（北京时间）')).toBeInTheDocument();
});



it('pages authorized sync sources using the server total', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({ data: path?.endsWith('/sync-options') ? { items: [{ id: 3, company_id: 1 }], count: 25, offset: 0, limit: 20 } : [], response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { sync: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  expect(await screen.findByRole('button', { name: '手动同步' })).toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  await waitFor(() => expect(get.mock.calls.some(([path, options]) => path?.endsWith('/sync-options') && options.params.query.offset === 20)).toBe(true));
});

it.each([401, 403])('ignores a canceled list request that later rejects with %s', async status => {
  let rejectOld!: (error: Error) => void;
  const old = new Promise<never>((_, reject) => { rejectOld = reject; });
  const row = { field_access: fullFinanceAccess("contract"), id: 2, name: '新合同', number: 'N', company_id: 1, owner: null, amount: null };
  get.mockImplementation((_path: string, options: { params: { query: { search: string } } }) =>
    options.params.query.search ? Promise.resolve({ data: { items: [row], count: 1, offset: 0, limit: 20 }, response: new Response() }) : old,
  );
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
  fireEvent.change(screen.getByLabelText('搜索合同'), { target: { value: 'new' } });
  expect(await screen.findByText('新合同')).toBeInTheDocument();
  await act(async () => { rejectOld(new ApiError(status, '已撤权')); await Promise.resolve(); });
  expect(screen.getByText('新合同')).toBeInTheDocument();
  expect(screen.queryByText('对象不存在或当前账号无权访问')).not.toBeInTheDocument();
});

it.each([401, 403])('ignores canceled detail request %s after switching contracts', async status => {
  let rejectOld!: (error: Error) => void;
  const old = new Promise<never>((_, reject) => { rejectOld = reject; });
  get.mockImplementation((_path: string, options: { params: { path: { contract_id: number } } }) =>
    options.params.path.contract_id === 1 ? old : new Promise(() => {}),
  );
  const onClose = vi.fn();
  const onDenied = vi.fn();
  const view = render(<AppProviders><ContractDetail id={1} onClose={onClose} onDenied={onDenied} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  view.rerender(<AppProviders><ContractDetail id={2} onClose={onClose} onDenied={onDenied} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await act(async () => { rejectOld(new ApiError(status, '已撤权')); await Promise.resolve(); });
  expect(onDenied).not.toHaveBeenCalled();
  expect(onClose).not.toHaveBeenCalled();
});

it('does not broadcast an expired list response as an authorization change', async () => {
  let resolveOld!: (value: { error: { detail: string }; response: Response }) => void;
  const old = new Promise<{ error: { detail: string }; response: Response }>(resolve => { resolveOld = resolve; });
  const row = { field_access: fullFinanceAccess("contract"), id: 2, name: '当前合同', number: 'N', company_id: 1, owner: null, amount: null };
  get.mockImplementation((_path: string, options: { params: { query: { search: string } } }) =>
    options.params.query.search ? Promise.resolve({ data: { items: [row], count: 1, offset: 0, limit: 20 }, response: new Response() }) : old,
  );
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
    fireEvent.change(screen.getByLabelText('搜索合同'), { target: { value: 'current' } });
    expect(await screen.findByText('当前合同')).toBeInTheDocument();
    await act(async () => {
      resolveOld({ error: { detail: '已撤权' }, response: new Response(null, { status: 403 }) });
      await new Promise(resolve => setTimeout(resolve, 20));
    });
    expect(listener).not.toHaveBeenCalled();
    expect(screen.getByText('当前合同')).toBeInTheDocument();
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('broadcasts current 401 as identity expiry through the contract reader', async () => {
  get.mockResolvedValue({ error: { detail: 'expired' }, response: new Response(null, { status: 401 }) });
  const listener = vi.fn();
  window.addEventListener('erp:auth-expired', listener);
  try {
    await expect(contractsApi.list({ search: '', type: '', status: '', offset: 0, limit: 20 }, new AbortController().signal)).rejects.toMatchObject({ status: 401 });
    expect(listener).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener('erp:auth-expired', listener); }
});

it.each([401, 403])('suppresses global events for canceled contract reader response %s', async status => {
  let resolveOld!: (value: { error: { detail: string }; response: Response }) => void;
  get.mockReturnValue(new Promise(resolve => { resolveOld = resolve; }));
  const auth = vi.fn();
  const permissions = vi.fn();
  window.addEventListener('erp:auth-expired', auth);
  window.addEventListener('erp:permissions-changed', permissions);
  try {
    const controller = new AbortController();
    const request = contractsApi.list({ search: '', type: '', status: '', offset: 0, limit: 20 }, controller.signal);
    controller.abort();
    resolveOld({ error: { detail: 'expired' }, response: new Response(null, { status }) });
    await expect(request).rejects.toMatchObject({ status });
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(auth).not.toHaveBeenCalled();
    expect(permissions).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener('erp:auth-expired', auth);
    window.removeEventListener('erp:permissions-changed', permissions);
  }
});

it('identifies authorized configured sources by company and source coordinates', async () => {
  get.mockImplementation((path?: string) => Promise.resolve({
    data: path?.endsWith('/companies') ? [{ id: 1, name: '合成公司' }] : {
      items: [{ id: 3, company_id: 1, tenant_key: 'tenant-a', app_id: 'app-a', base_id: 'base-a', table_id: 'table-a', view_id: 'view-a', mapping_version: 2, field_mapping: {}, sync_enabled: false, weekday: null, scheduled_time: null }], count: 1, offset: 0, limit: 20,
    }, response: new Response(),
  }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  expect(await screen.findByText(/合成公司/)).toBeInTheDocument();
  expect(screen.queryByText(/base-a/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '配置详情' }));
  expect(screen.getByText(/base-a/)).toHaveTextContent('tenant-a');
  expect(screen.getByText(/base-a/)).toHaveTextContent('app-a');
  expect(screen.getByText(/base-a/)).toHaveTextContent('table-a');
  expect(screen.getByText(/base-a/)).toHaveTextContent('view-a');
});

it('broadcasts a current panel 403 even when the denied panel unmounts', async () => {
  get.mockResolvedValue({ error: { detail: '无权访问' }, response: new Response(null, { status: 403 }) });
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
    fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
    expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
    await waitFor(() => expect(listener).toHaveBeenCalled());
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('preserves contract reader success, failure parsing and current 403 event', async () => {
  const data = { items: [], count: 0, offset: 0, limit: 20 };
  const query = { search: '', type: '', status: '', offset: 0, limit: 20 };
  get.mockResolvedValueOnce({ data, response: new Response() });
  expect(await contractsApi.list(query, new AbortController().signal)).toEqual(data);
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    get.mockResolvedValueOnce({ error: { detail: 'scope denied' }, response: new Response(null, { status: 403 }) });
    await expect(contractsApi.list(query, new AbortController().signal)).rejects.toMatchObject({ status: 403, message: 'scope denied' });
    await waitFor(() => expect(listener).toHaveBeenCalledTimes(1));
    get.mockResolvedValueOnce({ error: { detail: 'network issue' }, response: new Response(null, { status: 500 }) });
    await expect(contractsApi.list(query, new AbortController().signal)).rejects.toMatchObject({ status: 500, message: 'network issue' });
    expect(listener).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it.each([401, 403])('suppresses canceled detail response %s global events', async status => {
  let resolveOld!: (value: { error: { detail: string }; response: Response }) => void;
  get.mockReturnValue(new Promise(resolve => { resolveOld = resolve; }));
  const auth = vi.fn();
  const permissions = vi.fn();
  window.addEventListener('erp:auth-expired', auth);
  window.addEventListener('erp:permissions-changed', permissions);
  try {
    const controller = new AbortController();
    const request = contractsApi.detail(1, controller.signal);
    controller.abort();
    resolveOld({ error: { detail: 'expired' }, response: new Response(null, { status }) });
    await expect(request).rejects.toMatchObject({ status });
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(auth).not.toHaveBeenCalled();
    expect(permissions).not.toHaveBeenCalled();
  } finally {
    window.removeEventListener('erp:auth-expired', auth);
    window.removeEventListener('erp:permissions-changed', permissions);
  }
});

it('keeps a confirmed 403 event after subsequent cancellation', async () => {
  get.mockResolvedValue({ error: { detail: 'denied' }, response: new Response(null, { status: 403 }) });
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    const controller = new AbortController();
    const request = contractsApi.detail(1, controller.signal);
    await expect(request).rejects.toMatchObject({ status: 403 });
    controller.abort();
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(listener).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('cancels an in-flight preset read on permission changes', async () => {
  let resolvePreset!: (value: { error: { detail: string }; response: Response }) => void;
  const pending = new Promise<{ error: { detail: string }; response: Response }>(resolve => { resolvePreset = resolve; });
  get.mockImplementation((path?: string) => {
    if (path?.endsWith('/preset')) return pending;
    if (path?.endsWith('/companies')) return Promise.resolve({ data: [], response: new Response() });
    return Promise.resolve({ data: { items: [], count: 0, offset: 0, limit: 20 }, response: new Response() });
  });
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
    fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
    fireEvent.click(await screen.findByRole('button', { name: '配置同步' }));
    fireEvent.click(screen.getByRole('button', { name: '选择 35 字段预设' }));
    act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
    await act(async () => {
      resolvePreset({ error: { detail: 'expired' }, response: new Response(null, { status: 403 }) });
      await new Promise(resolve => setTimeout(resolve, 20));
    });
    expect(listener).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('对象不存在或当前账号无权访问')).not.toBeInTheDocument();
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('does not abort an active preset lookup on a duplicate click', async () => {
  get.mockImplementation((path?: string) => {
    if (path?.endsWith('/preset')) return new Promise(() => {});
    if (path?.endsWith('/companies')) return Promise.resolve({ data: [], response: new Response() });
    return Promise.resolve({ data: { items: [], count: 0, offset: 0, limit: 20 }, response: new Response() });
  });
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { configure: true } }} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: '同步管理' }));
  fireEvent.click(await screen.findByRole('button', { name: '配置同步' }));
  const button = screen.getByRole('button', { name: '选择 35 字段预设' });
  fireEvent.click(button);
  fireEvent.click(button);
  const calls = get.mock.calls.filter(([path]) => path?.endsWith('/preset'));
  expect(calls).toHaveLength(1);
  expect(calls[0][1].signal.aborted).toBe(false);
});

it('broadcasts a current detail 403 when the detail closes after denial', async () => {
  const row = { field_access: fullFinanceAccess("contract"), id: 1, name: '当前详情', number: 'D', company_id: 1, owner: null, amount: null };
  get.mockImplementation((path?: string) => Promise.resolve(path?.endsWith('/contracts')
    ? { data: { items: [row], count: 1, offset: 0, limit: 20 }, response: new Response() }
    : { error: { detail: '无权访问' }, response: new Response(null, { status: 403 }) }));
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  try {
    render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess("contract") }, contracts: { view: true } }} /></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: '当前详情' }));
    expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
    await waitFor(() => expect(listener).toHaveBeenCalledTimes(1));
  } finally { window.removeEventListener('erp:permissions-changed', listener); }
});

it('broadcasts a confirmed detail 403 after its denial unmount aborts the signal', async () => {
  let resolveRead!: (value: { error: { detail: string }; response: Response }) => void;
  get.mockReturnValue(new Promise(resolve => { resolveRead = resolve; }));
  const listener = vi.fn();
  window.addEventListener('erp:permissions-changed', listener);
  let view: ReturnType<typeof render>;
  const onDenied = vi.fn(() => view.unmount());
  try {
    view = render(<AppProviders><ContractDetail id={1} onClose={vi.fn()} onDenied={onDenied} /></AppProviders>);
    await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
    const signal: AbortSignal = get.mock.calls[0][1].signal;
    vi.useFakeTimers();
    await act(async () => {
      resolveRead({ error: { detail: 'denied' }, response: new Response(null, { status: 403 }) });
      await Promise.resolve();
    });
    expect(onDenied).toHaveBeenCalledTimes(1);
    expect(signal.aborted).toBe(true);
    expect(listener).not.toHaveBeenCalled();
    await act(async () => { await vi.runAllTimersAsync(); });
    expect(listener).toHaveBeenCalledTimes(1);
  } finally {
    vi.useRealTimers();
    window.removeEventListener('erp:permissions-changed', listener);
  }
});

it('loads synchronization only on demand and closes it when permissions change', async () => {
  get.mockImplementation((path: string) => Promise.resolve({ data: path.endsWith('/companies') ? [] : { items: [], count: 0, offset: 0, limit: 20 }, response: new Response() }));
  render(<AppProviders><ContractsPage capabilities={{ ...legacyCapabilities, finance_fields: { contract: fullFinanceAccess('contract') }, contracts: { view: true, configure: true } }} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(get.mock.calls.every(([path]) => path === LEDGER || path === SUMMARY)).toBe(true);
  expect(screen.queryByRole('dialog', { name: '同步管理' })).not.toBeInTheDocument();
  const list = screen.getByRole('region', { name: '公司合同' });
  expect(list).toHaveAttribute('id', 'page-title');
  expect(within(list).queryByRole('heading', { name: '公司合同' })).not.toBeInTheDocument();
  const toolbar = within(within(list).getByRole('search', { name: '公司合同筛选' }));
  expect(toolbar.getByRole('textbox', { name: '搜索合同' })).toBeVisible();
  const sync = toolbar.getByRole('button', { name: '同步管理' });
  expect(toolbar.getAllByRole('button')).toEqual([toolbar.getByRole('button', { name: /刷\s*新/ }), sync]);
  fireEvent.click(sync);
  expect(await screen.findByRole('dialog', { name: '同步管理' })).toBeVisible();
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith('/contract-sources'))).toBe(true));
  act(() => window.dispatchEvent(new Event('erp:permissions-changed')));
  await waitFor(() => expect(screen.queryByRole('dialog', { name: '同步管理' })).not.toBeInTheDocument());
});

it('shows actor_name in historical contract change history modal', async () => {
  get.mockImplementation((path: string) => {
    if (path === '/api/v1/hr/historical-contracts') {
      return Promise.resolve({
        data: {
          count: 1,
          can_add: false,
          items: [{
            id: 15, person_name: '历史合同人员', execution: { state: 'in_effect' },
            contract_number: 'H-15', has_original: false, can_edit: true, revision: 1,
          }],
        },
        response: new Response(),
      });
    }
    if (path === '/api/v1/hr/historical-contracts/{contract_id}/changes') {
      return Promise.resolve({
        data: {
          count: 1,
          items: [{
            id: 9,
            actor_id: 1427,
            actor_name: '刘欣炆',
            created_at: '2026-12-03T06:00:00Z',
            revision: 1,
            reason: '复核原件补正',
            changes: [{ field: 'contract_type', before: null, after: '劳动合同' }],
          }],
        },
        response: new Response(),
      });
    }
    return Promise.resolve({ data: [], response: new Response() });
  });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  fireEvent.click(await screen.findByRole('button', { name: '更正记录' }));
  const modal = within((await screen.findByText('历史合同更正记录', { selector: '.ant-modal-title' })).closest<HTMLElement>('[role=dialog]')!);
  expect(await modal.findByText('刘欣炆')).toBeInTheDocument();
  expect(modal.queryByText('操作人编号')).not.toBeInTheDocument();
  expect(modal.queryByText('1427')).not.toBeInTheDocument();
});

it('persists OnboardingContracts filters and controlled pagination across unmount and remount', async () => {
  const rows = Array.from({ length: 25 }, (_, index) => ({
    id: index + 1,
    onboarding_id: index + 100,
    recruitment_number: `REC-${String(index + 1).padStart(3, '0')}`,
    person_name: `筛选员工-${index + 1}`,
    task_id: `task-${index + 1}`,
    launch_status: 'launched',
    contract_status: 'signed',
    execution: { state: 'in_effect' },
  }));
  get.mockImplementation((_path: string, init?: { params?: { query?: { page?: number; page_size?: number } } }) => {
    const page = init?.params?.query?.page ?? 1;
    const pageSize = init?.params?.query?.page_size ?? 20;
    const start = (page - 1) * pageSize;
    return Promise.resolve({
      data: {
        items: rows.slice(start, start + pageSize),
        total: rows.length,
        page,
        page_size: pageSize,
        filter_options: { contract_types: ['劳动合同'] },
      },
      response: new Response(),
    });
  });

  const first = render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/contracts" userId={1}>
        <OnboardingContracts navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await screen.findByText('筛选员工-1');
  fireEvent.change(screen.getByRole('textbox', { name: '搜索姓名、招聘编号或签署任务编号' }), { target: { value: '筛选员工' } });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '筛选签署状态' }));
  fireEvent.click(await screen.findByText('已签署', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(await screen.findByTitle('2'));
  expect(await screen.findByText('筛选员工-21')).toBeInTheDocument();
  first.unmount();

  render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/contracts" userId={1}>
        <OnboardingContracts navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByText('筛选员工-21')).toBeInTheDocument();
  expect(screen.getByRole('textbox', { name: '搜索姓名、招聘编号或签署任务编号' })).toHaveValue('筛选员工');
  expect(await screen.findByTitle('2')).toHaveClass('ant-pagination-item-active');

  fireEvent.click(screen.getByRole('button', { name: '清除条件' }));
  expect(await screen.findByText('筛选员工-1')).toBeInTheDocument();
  expect(await screen.findByTitle('1')).toHaveClass('ant-pagination-item-active');
});

it('persists HistoricalContractsDrawer filters across close and reopen', async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path === '/api/v1/hr/historical-contracts'
        ? { count: 1, can_add: false, items: [{ id: 15, person_name: '历史人员', execution: { state: 'in_effect' }, contract_number: 'H-15', has_original: false }] }
        : [],
      response: new Response(),
    }),
  );
  render(
    <AppProviders>
      <PilotNavigationProvider path="/hr/contracts" userId={1}>
        <OnboardingContracts navigate={vi.fn()} canReadHistory />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
  const drawer = await screen.findByRole('dialog');
  const search = await within(drawer).findByRole('searchbox', { name: '姓名或员工编号' });
  fireEvent.change(search, { target: { value: '历史人员' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/historical-contracts', expect.objectContaining({ params: { query: expect.objectContaining({ search: '历史人员' }) } })));

  fireEvent.click(within(drawer).getByRole('button', { name: /^(Close|关闭)$/i }));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole('button', { name: '历史合同' }));
  expect(await screen.findByRole('searchbox', { name: '姓名或员工编号' })).toHaveValue('历史人员');
});

it('opens the historical contract add modal on LAN HTTP without crypto.randomUUID', async () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal('crypto', { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  try {
    get.mockImplementation((path: string) => Promise.resolve({
      data: path === '/api/v1/hr/historical-contracts'
        ? { count: 0, can_add: true, items: [] }
        : path === '/api/v1/hr/historical-contracts/people'
          ? [{ id: 10, label: '员工甲 (E010)' }]
          : [],
      response: new Response(),
    }));
    render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
    fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));
    fireEvent.click(await screen.findByRole('button', { name: '补录合同' }));
    const modal = await screen.findByText('补录历史合同', { selector: '.ant-modal-title' });
    expect(modal).toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});

it('applies erp-sticky-list and supports single-sided signed date filter on onboarding contracts', async () => {
  get.mockResolvedValue({
    data: { items: [], total: 0, page: 1, page_size: 20, filter_options: { contract_types: [] } },
    response: new Response(),
  });
  const { container } = render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/hr/onboarding-contract-samples/page', expect.any(Object)));
  expect(container.querySelector('.erp-sticky-list')).not.toBeNull();
  const startInput = screen.getByPlaceholderText('签署日期起');
  fireEvent.mouseDown(startInput);
  fireEvent.change(startInput, { target: { value: '2026-12-01' } });
  fireEvent.keyDown(startInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(startInput);
  const endInput = screen.getByPlaceholderText('签署日期止');
  fireEvent.keyDown(endInput, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(endInput);
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    '/api/v1/hr/onboarding-contract-samples/page',
    expect.objectContaining({
      params: { query: expect.objectContaining({ signed_from: '2026-12-01' }) },
    }),
  ));
  expect(get.mock.calls.at(-1)?.[1]?.params?.query?.signed_to).toBeUndefined();
});

it('uses AntD DatePicker for signed_at in HistoricalContractsDrawer and preserves, updates, or clears Beijing time', async () => {
  const row = {
    id: 21,
    person_name: '历史人员甲',
    employee_no: 'MCE-H-021',
    contract_type: '劳动合同',
    contract_number: 'HT-HIST-21',
    contract_form: '纸质',
    affiliation: '重庆沐晨',
    signed_at: '2025-05-01T02:30:45Z',
    revision: 3,
    has_original: false,
    can_edit: true,
    can_replace_original: false,
    provider_managed: false,
    execution: { state: 'in_effect', term_type: 'fixed', starts_on: '2025-05-01', ends_on: '2028-04-30' },
  };
  get.mockImplementation((path: string) =>
    Promise.resolve({
      data: path === '/api/v1/hr/historical-contracts'
        ? { count: 1, can_add: true, items: [row] }
        : path === '/api/v1/hr/contract-scenarios/options'
          ? { companies: [] }
          : [],
      response: new Response(),
    }),
  );
  post.mockResolvedValue({ data: { id: 21 }, response: new Response() });

  render(<AppProviders><OnboardingContracts navigate={vi.fn()} canReadHistory /></AppProviders>);
  fireEvent.click(await screen.findByRole('button', { name: '历史合同' }));

  const openEditModal = async () => {
    fireEvent.click(await screen.findByRole('button', { name: '补齐或更正' }));
    await screen.findByText('补齐或更正历史合同', { selector: '.ant-modal-title' });
  };

  // 1) Unchanged signed_at preserves original ISO string (including seconds) and renders no native datetime-local input
  await openEditModal();
  expect(document.querySelector('input[type="datetime-local"]')).toBeNull();
  const signedInput = screen.getByPlaceholderText('选择实际签署时间');
  expect(signedInput).toHaveValue('2025-05-01 10:30');
  const reasonBox = screen.getByLabelText('更正依据');
  fireEvent.change(reasonBox, { target: { value: '核对签署时间原值不变' } });
  fireEvent.click(screen.getByRole('button', { name: '保存更正' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/hr/historical-contracts/{contract_id}/update',
    expect.objectContaining({
      params: { path: { contract_id: 21 } },
      body: expect.objectContaining({ signed_at: '2025-05-01T02:30:45Z' }),
    }),
  ));

  // 2) Modified signed_at submits YYYY-MM-DDTHH:mm:00+08:00
  post.mockClear();
  await openEditModal();
  const signedInput2 = screen.getByPlaceholderText('选择实际签署时间');
  fireEvent.mouseDown(signedInput2);
  fireEvent.change(signedInput2, { target: { value: '2025-06-15 14:20' } });
  fireEvent.keyDown(signedInput2, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(signedInput2);
  fireEvent.change(screen.getByLabelText('更正依据'), { target: { value: '更正为新的北京时间' } });
  fireEvent.click(screen.getByRole('button', { name: '保存更正' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/hr/historical-contracts/{contract_id}/update',
    expect.objectContaining({
      body: expect.objectContaining({ signed_at: '2025-06-15T14:20:00+08:00' }),
    }),
  ));

  // 3) Cleared signed_at submits null
  post.mockClear();
  await openEditModal();
  const signedInput3 = screen.getByPlaceholderText('选择实际签署时间');
  const clearBtn = signedInput3.closest('.ant-picker')?.querySelector('.ant-picker-clear');
  expect(clearBtn).not.toBeNull();
  fireEvent.mouseDown(clearBtn!);
  fireEvent.mouseUp(clearBtn!);
  fireEvent.click(clearBtn!);
  fireEvent.change(screen.getByLabelText('更正依据'), { target: { value: '清空签署时间' } });
  fireEvent.click(screen.getByRole('button', { name: '保存更正' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    '/api/v1/hr/historical-contracts/{contract_id}/update',
    expect.objectContaining({
      body: expect.objectContaining({ signed_at: null }),
    }),
  ));
});

it('prevents orphan wrapping on code/type/status/date columns and adds single-line ellipsis tooltips on long contract text (UI-C02)', async () => {
  const { readFileSync } = await import('node:fs');
  const { resolve } = await import('node:path');
  const css = readFileSync(resolve(import.meta.dirname, 'contracts.css'), 'utf8');
  expect(css).toMatch(/\.contracts\s+\.contracts-table\s+\.ant-table-thead\s*>\s*tr\s*>\s*th[\s\S]*white-space:\s*nowrap/);
  expect(css).toMatch(/\.contracts\s+\.contracts-table\s+\.contract-col-nowrap\s*\{[^}]*white-space:\s*nowrap/);
  expect(css).toMatch(/\.contracts\s+\.contracts-table\s+\.contract-ellipsis-text\s*\{[^}]*text-overflow:\s*ellipsis[^}]*white-space:\s*nowrap/);

  const longName = '2026年度AI多模态数据标注框架服务协议补充条款（长标题验证）';
  const longPartyA = '北京超长甲方信息科技服务集团有限公司华东分公司';
  const longPartyB = '上海超长乙方人工智能数据标注技术有限责任公司';
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.endsWith('/summary')
      ? totals
      : {
          items: [{
            field_access: fullFinanceAccess('contract'),
            id: 101,
            number: 'HT-2026-0099',
            name: longName,
            contract_type: '其他-不计入费用成本',
            party_a: longPartyA,
            party_b: longPartyB,
            status: '已识别',
            end_date: '2026-10-02',
            amount: '60000.00',
            owner: null,
            signing_date: null,
            start_date: null,
            source_updated_at: null,
            last_success_at: null,
            missing_from_scan: false,
            company_id: 1,
          }],
          count: 1,
          offset: 0,
          limit: 20,
        },
    response: new Response(),
  }));

  const { container } = render(<AppProviders><ContractsPage capabilities={ledgerCapabilities} /></AppProviders>);
  const nameButton = await screen.findByRole('button', { name: longName });
  expect(container.querySelector('.contracts-table')).not.toBeNull();
  expect(screen.getByText('HT-2026-0099').closest('td')).toHaveClass('contract-col-nowrap');
  expect(screen.getByText('其他-不计入费用成本').closest('td')).toHaveClass('contract-col-nowrap');
  expect(screen.getByText('已识别').closest('td')).toHaveClass('contract-col-nowrap');
  expect(screen.getByText('2026-10-02').closest('td')).toHaveClass('contract-col-nowrap');

  fireEvent.mouseOver(nameButton);
  expect(await screen.findByRole('tooltip')).toHaveTextContent(longName);
  fireEvent.mouseOut(nameButton);

  const partyACell = screen.getByText(longPartyA);
  expect(partyACell).toHaveClass('contract-ellipsis-text');
  fireEvent.mouseOver(partyACell);
  await waitFor(() => expect(screen.getAllByRole('tooltip').some(tip => tip.textContent === longPartyA)).toBe(true));

  const partyBCell = screen.getByText(longPartyB);
  expect(partyBCell).toHaveClass('contract-ellipsis-text');
  fireEvent.mouseOver(partyBCell);
  await waitFor(() => expect(screen.getAllByRole('tooltip').some(tip => tip.textContent === longPartyB)).toBe(true));
});

it('uses @mmos/ui DateRangePicker with mobile-safe calendar popup classes on onboarding contracts (MOB-02)', async () => {
  get.mockResolvedValue({
    data: { items: [], total: 0, page: 1, page_size: 20, filter_options: { contract_types: [] } },
    response: new Response(),
  });
  render(<AppProviders><OnboardingContracts navigate={vi.fn()} /></AppProviders>);
  const startInput = await screen.findByPlaceholderText('签署日期起');
  expect(startInput.closest('.mmos-date-range-picker')).not.toBeNull();
  fireEvent.mouseDown(startInput);
  fireEvent.click(startInput);
  await waitFor(() => {
    expect(document.querySelector('.mmos-calendar-popup.mmos-date-range-popup')).not.toBeNull();
  });
});
