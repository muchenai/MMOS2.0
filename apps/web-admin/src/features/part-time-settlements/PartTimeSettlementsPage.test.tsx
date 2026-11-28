import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { projectPaymentPath, projectPaymentRecordPath } from './paths';
import PartTimeSettlementsPage from './PartTimeSettlementsPage';
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
const capabilities = { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_part_time_settlements_all': true } };
beforeEach(() => { window.history.replaceState(null, '', projectPaymentPath); get.mockReset(); get.mockResolvedValue({ data: { items: [], total: 0, offset: 0, limit: 20 }, response: new Response() }); });
it.each(['/unknown', '/records/0', '/records/9007199254740992'])('rejects invalid project payment route %s before querying records', suffix => {
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath + suffix} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(screen.getByText('对象不存在或当前账号无权访问')).toBeVisible();
  expect(get).not.toHaveBeenCalled();
});
it('searches by button and Enter without a project selector', async () => {
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText('暂无记录')).toBeVisible();
  const search = screen.getByRole('searchbox', { name: '搜索结算' });
  fireEvent.change(search, { target: { value: 'P-2' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('P-2'));
  fireEvent.change(search, { target: { value: '审批2' } });
  fireEvent.keyDown(search, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('审批2'));
  expect(screen.queryByRole('button', { name: '同步飞书审批' })).not.toBeInTheDocument();
});

it('keeps source refresh on the payment tab bar when switching to people', async () => {
  const finance = { ...capabilities, finance_access: true, operations: {
    ...capabilities.operations, 'integration.view_finance_approval': true, 'integration.read_finance_approval': true,
  } };
  post.mockResolvedValueOnce({
    data: { id: 1, state: 'PENDING', scan_complete: false, scope: { mode: 'query' }, error_code: '', discovered_count: 0 },
    response: new Response(),
  });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={finance} navigate={vi.fn()} /></AppProviders>);
  const list = screen.getByRole('region', { name: '项目付款' });
  expect(list).toHaveAttribute('id', 'page-title');
  list.focus();
  expect(list).toHaveFocus();
  expect(within(list).queryByRole('heading', { name: '项目付款' })).not.toBeInTheDocument();
  const tablist = within(list).getByRole('tablist');
  expect(list.querySelector('.erp-scroll-list-chrome')).toContainElement(tablist);
  const tabBar = within(tablist.closest<HTMLElement>('.erp-scroll-list-tabs-row')!);
  expect(tabBar.getByRole('tab', { name: '付款记录' })).toHaveAttribute('aria-selected', 'true');
  expect(tabBar.getByRole('button', { name: '同步飞书审批' })).toBeVisible();
  expect(within(tablist).queryByRole('button', { name: '同步飞书审批' })).not.toBeInTheDocument();
  fireEvent.click(tabBar.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('暂无明细');
  fireEvent.click(tabBar.getByRole('button', { name: '同步飞书审批' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('已提交同步，新的飞书审批稍后出现在列表中');
  expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/part-time-settlements/refresh', {
    body: { idempotency_key: expect.any(String) },
  });
});

it('resets paging when a search is submitted and displays server errors', async () => {
  get.mockResolvedValue({ data: { items: [], total: 41, offset: 0, limit: 20 }, response: new Response() });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByTitle('2'));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(20));
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'new' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.offset).toBe(0));
  get.mockResolvedValue({ error: { detail: '读取失败' }, response: new Response(null, { status: 500 }) });
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'failure' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  expect(await screen.findByText('读取失败')).toBeVisible();
});

it('ignores an older response after a newer search finishes', async () => {
  let resolveOld!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }));
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'current' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await screen.findByText('暂无记录');
  resolveOld({ data: { items: [{ id: 1, project_name: '过期项目' }], total: 1, offset: 0, limit: 20 }, response: new Response() });
  await waitFor(() => expect(screen.queryByText('过期项目')).not.toBeInTheDocument());
});


it.each([['identity', '查看证件'], ['remark', '查看备注']])('masks %s again after a tab switch and discards a hidden in-flight reveal', async (kind, label) => {
  let resolveReveal!: (value: unknown) => void;
  const row = { id: 8, record_id: 7, version: 1, name: '测试人员', identity_mask: '000***000', amount: '20.00', subject_code: 'EXT8', association_status: 'MATCHED', can_link: false, remark_available: true };
  get.mockImplementation((path: string) => {
    if (path.endsWith(`/${kind}`)) return new Promise(resolve => { resolveReveal = resolve; });
    if (path.endsWith('/part-time-settlement-lines')) return Promise.resolve({ data: { items: [row], total: 1, offset: 0, limit: 20 }, response: new Response() });
    return Promise.resolve({ data: { items: [], total: 0, offset: 0, limit: 20 }, response: new Response() });
  });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={{ ...capabilities, operations: { ...capabilities.operations, 'annotation.reveal_part_time_identity': true } }} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  fireEvent.click(screen.getByRole('button', { name: '测试人员' }));
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: label }));
  await act(async () => resolveReveal({ data: kind === 'identity' ? { id: 8, identity_number: 'hidden-plaintext' } : { id: 8, remark: 'hidden-plaintext' }, response: new Response() }));
  expect(await within(screen.getByRole('dialog')).findByText('hidden-plaintext')).toBeInTheDocument();
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /close|关闭/i }));
  fireEvent.click(screen.getByRole('tab', { name: '付款记录' }));
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  expect(screen.queryByText('hidden-plaintext')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '测试人员' }));
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: label }));
  fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /close|关闭/i }));
  fireEvent.click(screen.getByRole('tab', { name: '付款记录' }));
  await act(async () => resolveReveal({ data: kind === 'identity' ? { id: 8, identity_number: 'hidden-plaintext' } : { id: 8, remark: 'hidden-plaintext' }, response: new Response() }));
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  await screen.findByText('000***000');
  expect(screen.queryByText('hidden-plaintext')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '测试人员' }));
  expect(within(await screen.findByRole('dialog')).getByRole('button', { name: label })).toBeInTheDocument();
});

it('retains applied search after unmounting the list for a detail', async () => {
  const props = { capabilities, navigate: vi.fn() };
  const view = render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} {...props} /></AppProviders>);
  fireEvent.change(screen.getByRole('searchbox', { name: '搜索结算' }), { target: { value: 'private-query' } });
  fireEvent.click(screen.getByRole('button', { name: '搜索' }));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('private-query'));
  get.mockImplementationOnce(() => new Promise(() => {}));
  view.rerender(<AppProviders><PartTimeSettlementsPage path={projectPaymentRecordPath(7)} {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: /返回/ }));
  expect(props.navigate).toHaveBeenCalledWith(projectPaymentPath);
  view.rerender(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} {...props} /></AppProviders>);
  expect(screen.getByRole('searchbox', { name: '搜索结算' })).toHaveValue('private-query');
});

it('restores the people tab and applied search after detail return', async () => {
  const props = { capabilities, navigate: vi.fn() };
  const view = render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  const input = screen.getByLabelText('搜索人员');
  fireEvent.change(input, { target: { value: 'private-person-search' } });
  fireEvent.keyDown(input, { key: 'Enter', code: 'Enter' });
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.search).toBe('private-person-search'));
  get.mockImplementationOnce(() => new Promise(() => {}));
  view.rerender(<AppProviders><PartTimeSettlementsPage path={projectPaymentRecordPath(7)} {...props} /></AppProviders>);
  fireEvent.click(screen.getByRole('button', { name: /返回/ }));
  view.rerender(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} {...props} /></AppProviders>);
  expect(screen.getByRole('tab', { name: '人员明细' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByLabelText('搜索人员')).toHaveValue('private-person-search');
});

it('restores legacy approval filters and opens a failed record with its list context', async () => {
  const fields = fullFinanceAccess('finance_approval');
  const finance = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fields },
    operations: { 'integration.view_finance_approval': true, 'integration.read_finance_approval': true } };
  const navigate = vi.fn();
  window.history.replaceState(null, '', projectPaymentPath + '?approval_page=2&approval_search=P7&approval_read_status=FAILED');
  get.mockResolvedValue({ data: { items: [{ id: 7, field_access: fields, serial_number: '审-7', read_status: 'FAILED', can_retry: true,
    failure_reason: 'finance_approval_fields_invalid', application: { payment_details: [
      { project_name: '项目乙', field_access: fields }, { project_name: '项目丙', field_access: fields },
    ] } }], total: 40, connection: { state: 'READ_FAILED', reason: '' } }, response: new Response() });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={finance} navigate={navigate} /></AppProviders>);
  expect(await screen.findByText('飞书审批同步失败，请联系管理员核对读取配置')).toBeVisible();
  expect(screen.getByText('项目乙、项目丙')).toBeVisible();
  expect(get.mock.calls.at(-1)?.[1].params.query).toMatchObject({ offset: 20, search: 'P7', read_status: 'FAILED' });
  fireEvent.click(screen.getByRole('button', { name: '失败原因' }));
  expect(await screen.findByText('飞书审批单字段内容与已确认的对应关系不符。')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '前往重试' }));
  const target = new URL(navigate.mock.lastCall![0], window.location.origin);
  expect(target.pathname).toBe(projectPaymentRecordPath(7));
  expect(target.searchParams.get('detail_tab')).toBe('approval');
  expect(target.searchParams.get('return_to')).toBe(window.location.pathname + window.location.search);
});

it('omits unauthorized filters, people queries and financial fields for a scoped viewer', async () => {
  const fields = fullFinanceAccess('finance_approval');
  const hidden = { read: 'hidden' as const, editable: false, exportable: false };
  for (const key of ['attachments', 'conclusion', 'payment_status', 'project_name', 'serial_number', 'approved_amount']) fields[key] = hidden;
  const finance = { ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { finance_approval: fields }, operations: { 'integration.view_finance_approval': true } };
  window.history.replaceState(null, '', projectPaymentPath + '?payment_tab=people&approval_status=APPROVED&payment_status=PAID&attachment_status=FAILED');
  get.mockResolvedValue({ data: { items: [{ id: 4, field_access: fields, approved_amount: '123456.78',
    project_name: 'hidden-project', serial_number: 'hidden-serial', read_status: 'READ' }], total: 1 }, response: new Response() });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={finance} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole('button', { name: '查看详情' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '同步飞书审批' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '人员明细' })).not.toBeInTheDocument();
  expect(screen.queryByLabelText('审批状态')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('付款状态')).not.toBeInTheDocument();
  expect(screen.queryByText(/123456.78|hidden-project|hidden-serial/)).not.toBeInTheDocument();
  expect(get.mock.calls.at(-1)?.[1].params.query).toMatchObject({ approval_status: undefined, payment_status: undefined, attachment_status: undefined });
  expect(get.mock.calls.some(call => call[0].endsWith('part-time-settlement-lines'))).toBe(false);
});

it('keeps pending and reverted approvals out of payable columns while preserving actual cash', async () => {
  const fields = fullFinanceAccess('finance_approval');
  const common = { field_access: fields, currency: 'CNY', approved_amount: '100.00', unpaid_amount: '100.00',
    paid_amount: '0.00', payment_status: 'UNPAID', read_status: 'READ' };
  get.mockResolvedValue({ data: { total: 3, items: [
    { ...common, id: 1, serial_number: 'P1', conclusion: 'PENDING' },
    { ...common, id: 2, serial_number: 'P2', conclusion: 'REVERTED', paid_amount: '25.00' },
    { ...common, id: 3, serial_number: 'P3', conclusion: 'APPROVED' },
  ] }, response: new Response() });
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  const pending = within((await screen.findByRole('button', { name: 'P1' })).closest('tr')!);
  expect(pending.queryByText(/CNY|未付款/)).not.toBeInTheDocument();
  const reverted = within(screen.getByRole('button', { name: 'P2' }).closest('tr')!);
  expect(reverted.getByText('25.00 CNY')).toBeVisible();
  expect(reverted.queryByText(/100\.00|未付款/)).not.toBeInTheDocument();
  const approved = within(screen.getByRole('button', { name: 'P3' }).closest('tr')!);
  expect(approved.getByText('未付款')).toBeVisible();
  expect(approved.getAllByText('100.00 CNY')).toHaveLength(2);
});

it('names the sync filter after its column and shows where each person came from in plain words', async () => {
  const record = { id: 7, field_access: fullFinanceAccess('finance_approval'), serial_number: 'P7', read_status: 'READ', conclusion: 'APPROVED' };
  const person = { id: 9, record_id: 7, name: '人员甲', serial_number: '', association_status: 'MATCHED', amount: '25.00',
    attachment_ordinal: 1, attachment_name: '发佣.xlsx', attachment_occurrence: '7:attachment:1', sheet_name: 'Sheet1', row_number: 8 };
  get.mockImplementation((path: string) => Promise.resolve({ data: { total: 1, offset: 0, limit: 20,
    items: [path.endsWith('settlement-lines') ? person : record] }, response: new Response() }));
  render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole('button', { name: 'P7' });
  expect(screen.getByRole('columnheader', { name: '同步状态' })).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '更多筛选' }));
  const sync = await screen.findByRole('combobox', { name: '同步状态' });
  expect(screen.queryByLabelText('来源读取')).not.toBeInTheDocument();
  fireEvent.mouseDown(sync);
  fireEvent.click(await screen.findByTitle('读取失败'));
  await waitFor(() => expect(get.mock.calls.at(-1)?.[1].params.query.read_status).toBe('FAILED'));
  fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
  const name = await screen.findByRole('button', { name: '人员甲' });
  expect(screen.getByRole('columnheader', { name: '附件位置' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '查看审批' })).toBeInTheDocument();
  fireEvent.click(name);
  const dialog = within(await screen.findByRole('dialog'));
  for (const [label, value] of [['所在附件', '1. 发佣.xlsx'], ['工作表', 'Sheet1'], ['原表行号', '8']]) {
    expect(dialog.getByText(label)).toBeInTheDocument();
    expect(dialog.getByText(value)).toBeInTheDocument();
  }
  expect(dialog.getByRole('button', { name: '查看审批' })).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent(/来源(位置|附件|行号|审批|读取)/);
});

it('keeps amount and status in the three mobile columns and opens the source from person details', async () => {
  const defaultMatch = window.matchMedia;
  const media = vi.spyOn(window, 'matchMedia').mockImplementation(query => ({
    ...defaultMatch(query), matches: query.includes('max-width'),
  }));
  const fields = fullFinanceAccess('finance_approval');
  const record = { id: 7, field_access: fields, project_name: '项目甲', serial_number: 'P7', read_status: 'READ', conclusion: 'APPROVED' };
  const person = { id: 9, record_id: 7, project_name: '项目甲', serial_number: 'P7', name: '人员甲', association_status: 'MATCHED', amount: '25.00', row_number: 8 };
  get.mockImplementation((path: string) => Promise.resolve({ data: { total: 1,
    items: [path.endsWith('settlement-lines') ? person : record] }, response: new Response() }));
  const navigate = vi.fn();
  try {
    render(<AppProviders><PartTimeSettlementsPage path={projectPaymentPath} capabilities={capabilities} navigate={navigate} /></AppProviders>);
    await screen.findByRole('button', { name: '项目甲' });
    expect(screen.getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['项目', '审批金额', '状态']);
    fireEvent.click(screen.getByRole('tab', { name: '人员明细' }));
    fireEvent.click(await screen.findByRole('button', { name: '人员甲' }));
    expect(screen.getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['姓名', '结算金额', '关联状态']);
    const dialog = within(await screen.findByRole('dialog'));
    expect(dialog.getByText('8')).toBeInTheDocument();
    fireEvent.click(dialog.getByRole('button', { name: 'P7' }));
    expect(navigate).toHaveBeenCalledWith(expect.stringContaining(projectPaymentRecordPath(7)));
  } finally {
    media.mockRestore();
  }
});
