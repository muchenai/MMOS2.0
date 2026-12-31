import { ConfigProvider } from 'antd';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { PilotNavigationProvider } from '../../shared/navigation/PilotNavigationProvider';
import { legacyCapabilities } from '../../test/fixtures';
import BankingPage from './BankingPage';
import { BALANCE_HINTS } from './balanceHints';

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const access = Object.fromEntries(['account_number', 'opening_amount', 'current_balance', 'period_opening', 'period_income', 'period_expense', 'period_closing', 'total_balance', 'income', 'expense', 'bank_balance', 'counterparty_account', 'source_file', 'account_label', 'bank_name', 'name', 'holder_name', 'branch_name', 'transaction_at', 'counterparty_name', 'summary', 'bank_reference', 'status', 'original_name'].map(key => [key, { read: 'full', editable: true, exportable: true }]));
const account = { id: 1, bank_id: 1, bank_name: '测试银行', name: '基本户', holder_name: '测试公司', branch_name: '测试支行', account_number: '000123456789', currency: 'CNY', status: 'ACTIVE', version: 1, opening_version: 0, opening_amount: null, opening_date: null, field_access: access, can_manage: true, can_open: true, can_reconcile: true };
const caps = { ...legacyCapabilities, finance_access: true, operations: Object.fromEntries(['view_cash_journal', 'view_bank_accounts', 'manage_banks', 'manage_bank_accounts', 'import_bank_statements', 'post_bank_statements', 'match_bank_statements', 'reconcile_bank_accounts', 'cancel_bank_imports', 'view_bank_sources', 'manage_bank_transfers'].map(code => [`annotation.${code}`, true])) };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.clearAllMocks(); window.sessionStorage.clear(); get.mockImplementation(async (path: string) => ok(path.endsWith('/banks') ? { items: [{ id: 1, name: '测试银行', is_active: true, version: 1 }], count: 1 } : path.endsWith('/bank-balances') ? { items: [{ ...account, current_balance: null, readiness: 'OPENING_UNCONFIRMED' }, { ...account, id: 2, name: '零余额户', opening_amount: '0.00', current_balance: '0.00', readiness: 'READY' }], total_balance: null, account_mode_active: false, version: 1, can_activate: true, field_access: access } : path.endsWith('/bank-accounts') ? { items: [account, { ...account, id: 2, name: '零余额户' }], count: 2, account_mode_active: false, field_access: access } : { items: [], count: 0 })); post.mockResolvedValue(ok(account)); });
const openPage = (capabilities = caps) => render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BankingPage capabilities={capabilities} /></ConfigProvider></AppProviders>);

it('marks only explicitly disabled banks with visible status in the summary', async () => {
  const banks = [
    { id: 1, name: '启用银行', is_active: true, field_access: access },
    { id: 2, name: '历史银行', is_active: false, field_access: access },
    { id: 3, name: '受限银行', is_active: false, field_access: { ...access, status: { read: 'hidden' } } },
  ];
  const summaries = banks.toReversed().map(({ id, name }) => ({ id, bank_id: id, bank_name: name, field_access: { ...access, bank_id: access.name } }));
  get.mockImplementation(async (path: string) => ok(path.endsWith('/banks') ? { items: banks, count: banks.length }
    : path.endsWith('/bank-balances') ? { items: [], banks: summaries, field_access: access } : { items: [], count: 0 }));
  openPage();
  expect(await screen.findByRole('row', { name: /历史银行.*已停用/ })).toBeVisible();
  expect(screen.getAllByText('已停用')).toHaveLength(1);
  expect(screen.getByRole('button', { name: '历史银行' })).toBeEnabled();
});

it('keeps tabs, actions and filters in the fixed chrome and each tab table in the scrolling body', async () => {
  openPage();
  const tablist = screen.getByRole('tablist');
  const tabs = within(tablist.closest<HTMLElement>('.erp-scroll-list-tabs-row')!);
  const addBank = tabs.getByRole('button', { name: '新增银行' });
  expect(screen.queryByRole('button', { name: '导入流水' })).not.toBeInTheDocument();
  const refresh = tabs.getByRole('button', { name: /刷\s*新/ });
  const lastTab = tabs.getByRole('tab', { name: '银行账户' });
  expect(within(tablist).getAllByRole('tab').map(tab => tab.textContent)).toEqual(['银行汇总', '银行账户']);
  expect(within(tablist).queryByRole('button', { name: '新增银行' })).not.toBeInTheDocument();
  expect(lastTab.compareDocumentPosition(addBank) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(addBank.compareDocumentPosition(refresh) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const page = screen.getByRole('region', { name: '银行账户' });
  expect(page).toHaveAttribute('id', 'page-title');
  expect(page).toHaveAttribute('tabindex', '-1');
  expect(page).toHaveClass('erp-scroll-list');
  expect(within(page).queryByRole('heading', { name: '银行账户' })).not.toBeInTheDocument();
  const filters = page.querySelector('.erp-scroll-list-filters')!;
  expect(filters).toContainElement(within(page).getByText(/^全部银行余额/));
  const bankHeader = await screen.findByRole('columnheader', { name: '银行名称' });
  expect(bankHeader.closest('.erp-scroll-list-table')).toBeInTheDocument();
  expect(bankHeader.closest('.ant-table-sticky-holder')).toBeNull();
  expect(screen.getByRole('columnheader', { name: '期末余额' })).toHaveStyle({ textAlign: 'right' });
  fireEvent.click(screen.getByRole('tab', { name: '银行账户' }));
  expect((await screen.findByRole('columnheader', { name: '账户名称' })).closest('.erp-scroll-list-table')).toBeInTheDocument();
  expect(filters).toContainElement(screen.getByRole('button', { name: '新增账户' }));
  expect(filters).toContainElement(screen.getByLabelText('搜索账户'));
  expect(await within(page.querySelector<HTMLElement>('.erp-scroll-list-pager')!).findByText('共 2 条')).toBeInTheDocument();
  expect(tabs.getByRole('button', { name: '新增银行' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '导入流水' })).not.toBeInTheDocument();
});

it('opens one bank\'s journal flows in a drawer instead of stacking a second list', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path.endsWith('/bank-balances')
    ? ok({ ...(await originalGet(path, options)).data, banks: [{ id: 1, bank_id: 1, bank_name: '测试银行', account_count: 2, period_opening: '0.00', period_income: '0.00', period_expense: '0.00', period_closing: '0.00', field_access: { ...access, bank_id: access.name } }] })
    : path === '/api/v1/annotation-projects/cash-journal' ? ok({ items: [], total: 0 }) : originalGet(path, options));
  openPage();
  fireEvent.click(await screen.findByRole('button', { name: '测试银行' }));
  expect(await screen.findByRole('columnheader', { name: '账户名称' })).toBeInTheDocument();
  expect(screen.queryByRole('columnheader', { name: '实际收付日期' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '查看该银行流水' }));
  const drawer = await screen.findByRole('dialog');
  expect(drawer).toHaveTextContent('银行流水 · 测试银行');
  await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/cash-journal', expect.objectContaining({ params: { query: expect.objectContaining({ bank_id: 1 }) } })));
});

it('keeps refresh on the bank tab row when import is unavailable', async () => {
  openPage({ ...caps, operations: { 'annotation.view_bank_accounts': true } });
  const tabs = within(screen.getByRole('tablist').closest<HTMLElement>('.erp-scroll-list-tabs-row')!);
  expect(screen.queryByRole('button', { name: '新增银行' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '导入流水' })).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: '导入批次' })).not.toBeInTheDocument();
  await screen.findByText(/^全部银行余额：待完善/);
  fireEvent.click(tabs.getByRole('button', { name: /刷\s*新/ }));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/bank-balances'))).toHaveLength(2));
});

it('hides account import records without the import permission', async () => {
  openPage({ ...caps, operations: { 'annotation.view_bank_accounts': true } });
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  fireEvent.click((await screen.findAllByRole('button', { name: '账户详情' }))[0]);
  // Test ids are not unique under jsdom, so locate the only dialog and check its title instead of its accessible name.
  const detail = await screen.findByRole('dialog');
  expect(within(detail).getByText('账户详情')).toBeInTheDocument();
  expect(within(detail).getByRole('tab', { name: '期初记录' })).toBeInTheDocument();
  expect(within(detail).queryByRole('tab', { name: '导入记录' })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/bank-imports'))).toBe(false);
});

it('shows unknown and authorized zero separately and hides an unavailable total', async () => {
  openPage();
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  expect(await screen.findByText('基本户')).toBeVisible();
  expect((await screen.findAllByText('期初未确认')).length).toBeGreaterThan(0);
  expect(screen.getAllByText('0.00').length).toBeGreaterThan(0);
  expect(screen.queryByText('公司总余额')).not.toBeInTheDocument();
});
it('keeps large opening and current balances in dedicated single-line columns', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path.endsWith('/bank-balances')
    ? ok({ items: [{ ...account, opening_amount: '50000000000.00', current_balance: '-50000017153.99', readiness: 'READY' }], field_access: access })
    : originalGet(path, options));
  openPage();
  fireEvent.click(screen.getByRole('tab', { name: '银行账户' }));
  expect(await screen.findByText('50,000,000,000.00')).toHaveClass('banking-balance');
  expect(screen.getByText('-50,000,017,153.99')).toHaveClass('banking-balance');
});
it('creates a separate bank institution through the bank form', async () => {
  openPage(); fireEvent.click(await screen.findByRole('tab', { name: '银行汇总' })); fireEvent.click(screen.getByRole('button', { name: '新增银行' }));
  expect(screen.getByLabelText('银行名称')).toHaveAttribute('placeholder', '请输入银行名称');
  fireEvent.change(screen.getByLabelText('银行名称'), { target: { value: '新银行' } }); fireEvent.click(screen.getByRole('button', { name: /保\s*存/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/banks', expect.objectContaining({ body: expect.objectContaining({ name: '新银行' }) })));
});
it('keeps transfers and legacy maintenance out of bank management', async () => {
  openPage();
  await screen.findByRole('tab', { name: '银行账户' });
  for (const name of ['内部转账', '旧总账', '历史归属']) {
    expect(screen.queryByRole('tab', { name })).not.toBeInTheDocument();
  }
});
it('uses bank summaries without an account activation gate', async () => {
  openPage();
  expect(await screen.findByRole('tab', { name: '银行汇总' })).toBeVisible();
  expect(screen.queryByRole('button', { name: '启用账户' })).not.toBeInTheDocument();
  expect(screen.queryByText('总账模式')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: '银行账户' }));
  fireEvent.click((await screen.findAllByRole('button', { name: '确认期初' }))[0]);
  await waitFor(() => expect(screen.getByRole('dialog')).toBeVisible());
});

it.each([
  ['确认期初', BALANCE_HINTS.opening, '期初余额'],
  ['余额核对', BALANCE_HINTS.reconcile, '银行余额'],
])('explains %s on hover and again inside its dialog', async (name, hint, field) => {
  openPage();
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  const button = (await screen.findAllByRole('button', { name }))[0];
  expect(screen.queryByText(hint)).not.toBeInTheDocument();
  fireEvent.mouseEnter(button);
  expect(await screen.findByRole('tooltip')).toHaveTextContent(hint);
  fireEvent.mouseLeave(button);
  fireEvent.click(button);
  const dialog = await screen.findByRole('dialog');
  await waitFor(() => expect(within(dialog).getByLabelText(field)).toBeInTheDocument());
  expect(within(dialog).getByText(hint)).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('requires explicit import decisions and keeps original bank facts read-only', async () => {
  const batch = { id: 8, version: 1, status: 'PREVIEW', account_id: 1, bank_name: '测试银行', original_name: 'synthetic.xlsx', format: 'ICBC', source_count: 1, income: '5.00', expense: '0.00', warnings: [], field_access: access, capabilities: { can_confirm: true, can_post: true, can_match: true, can_cancel: true, can_download: true }, rows: [{ id: 9, row_number: 2, transaction_at: '2026-11-12T09:00:00', income: '5.00', expense: '0.00', bank_balance: '5.00', counterparty_name: '测试方', counterparty_account: '00009', summary: '原始摘要', bank_reference: 'R-1', status: 'SUSPECT', message: '疑似重复', candidate_entry_ids: [12], entry_id: null }] };
  get.mockImplementation(async (path: string) => ok(path.includes('{batch_id}') ? batch : path.endsWith('/bank-imports') ? { items: [batch], count: 1 } : path.endsWith('/cash-journal') ? { items: [], total: 0 } : path.endsWith('/opening-history') || path.endsWith('/reconciliations') ? { items: [], count: 0 } : path.endsWith('/banks') ? { items: [], count: 0 } : path.endsWith('/bank-balances') ? { items: [], total_balance: null, account_mode_active: true, version: 1, field_access: access } : { items: [account], count: 1, account_mode_active: true, field_access: access }));
  openPage();
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  fireEvent.click(await screen.findByRole('button', { name: '账户详情' }));
  // Test ids are not unique under jsdom, so locate the only dialog and check its title instead of its accessible name.
  const detail = await screen.findByRole('dialog');
  expect(within(detail).getByText('账户详情')).toBeInTheDocument();
  fireEvent.click(within(detail).getByRole('tab', { name: '导入记录' }));
  expect(await within(detail).findByText('synthetic.xlsx')).toBeInTheDocument();
  expect(within(detail).queryByRole('columnheader', { name: '银行' })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-imports', expect.objectContaining({ params: { query: { account_id: 1, offset: 0, limit: 20 } } }));
  fireEvent.click(within(detail).getByRole('button', { name: /查\s*看/ }));
  expect(await screen.findByText('原始摘要')).toBeInTheDocument();
  expect(screen.queryByDisplayValue('原始摘要')).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第2行处理' })); fireEvent.click(await screen.findByText('匹配已有'));
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第2行匹配' })); fireEvent.click(await screen.findByText('#12'));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-imports/{batch_id}/confirm', expect.objectContaining({ body: expect.objectContaining({ decisions: [{ row_id: 9, action: 'MATCH', entry_id: 12, reason: '' }] }) })));
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path.endsWith('/bank-balances'))).toHaveLength(2));
});

it('opens the source import batch from its URL', async () => {
  window.history.replaceState(null, '', '/finance/banking?batch=71');
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path.includes('{batch_id}') ? ok({ id: 71, version: 1, status: 'CONFIRMED', rows: [], field_access: access, capabilities: {}, warnings: [] }) : originalGet(path, options));
  try {
    openPage();
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('导入批次 #71')).toBeInTheDocument();
  } finally {
    window.history.replaceState(null, '', '/');
  }
});


it('shows loading rather than denied while the balance request is pending', () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path.endsWith('/bank-balances') ? new Promise(() => undefined) : originalGet(path, options));
  const { container } = openPage();
  expect(container.querySelector('.banking-status')).toHaveTextContent('加载中');
  expect(container.querySelector('.banking-status')).not.toHaveTextContent('无权限');
});

it.each([500, 403])('distinguishes balance request failure from denied permission (%s)', async status => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path.endsWith('/bank-balances') ? Promise.resolve({ error: { detail: '读取失败' }, response: new Response(null, { status }) }) : originalGet(path, options));
  const { container } = openPage();
  await waitFor(() => expect(container.querySelector('.banking-status')).toHaveTextContent(status === 403 ? '无权限' : '加载失败'));
  if (status === 500) expect(container.querySelector('.banking-status')).not.toHaveTextContent('无权限');
});

it('keeps search synced across tab switches, resets page on 全部账户, persists view, and clears ?batch= on close', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => {
    if (path.includes('{batch_id}')) {
      return ok({ id: 71, version: 1, status: 'CONFIRMED', rows: [], field_access: access, capabilities: {}, warnings: [] });
    }
    if (path.endsWith('/bank-balances')) {
      return ok({
        ...(await originalGet(path, options)).data,
        banks: [{ id: 1, bank_id: 1, bank_name: '测试银行', account_count: 2, period_opening: '0.00', period_income: '0.00', period_expense: '0.00', period_closing: '0.00', field_access: { ...access, bank_id: access.name } }],
      });
    }
    if (path.endsWith('/bank-accounts')) {
      return ok({ items: [account, { ...account, id: 2, name: '零余额户' }], count: 45, account_mode_active: false, field_access: access });
    }
    return originalGet(path, options);
  });
  window.history.replaceState(null, '', '/finance/banking?batch=71');
  try {
    const view = render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PilotNavigationProvider path="/finance/banking" userId={1}>
            <BankingPage capabilities={caps} />
          </PilotNavigationProvider>
        </ConfigProvider>
      </AppProviders>,
    );
    const batchDialog = await screen.findByRole('dialog');
    expect(within(batchDialog).getByText('导入批次 #71')).toBeInTheDocument();
    fireEvent.click(within(batchDialog).getByLabelText(/^(close|关闭)$/i, { selector: 'button' }));
    await waitFor(() => expect(window.location.search).toBe(''));

    // Drill into 测试银行 -> sets bankId=1, tab='accounts'
    fireEvent.click(await screen.findByRole('button', { name: '测试银行' }));
    const searchInput = await screen.findByLabelText('搜索账户');
    fireEvent.change(searchInput, { target: { value: '基本户' } });
    fireEvent.keyDown(searchInput, { key: 'Enter', code: 'Enter' });
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-accounts', expect.objectContaining({ params: { query: expect.objectContaining({ bank_id: 1, search: '基本户', offset: 0 }) } })));

    // Switch to 银行汇总 and back to 银行账户: search input stays synced!
    fireEvent.click(screen.getByRole('tab', { name: '银行汇总' }));
    fireEvent.click(screen.getByRole('tab', { name: '银行账户' }));
    expect(await screen.findByLabelText('搜索账户')).toHaveValue('基本户');

    // Go to page 2, then click 全部账户 -> resets bankId AND page to 1!
    fireEvent.click(await screen.findByTitle('2'));
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-accounts', expect.objectContaining({ params: { query: expect.objectContaining({ bank_id: 1, offset: 20 }) } })));
    fireEvent.click(screen.getByRole('button', { name: '全部账户' }));
    await waitFor(() => expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-accounts', expect.objectContaining({ params: { query: expect.objectContaining({ bank_id: undefined, offset: 0 }) } })));

    // Unmount and remount inside PilotNavigationProvider: restores tab='accounts' and search='基本户'
    view.unmount();
    render(
      <AppProviders>
        <ConfigProvider theme={{ token: { motion: false } }}>
          <PilotNavigationProvider path="/finance/banking" userId={1}>
            <BankingPage capabilities={caps} />
          </PilotNavigationProvider>
        </ConfigProvider>
      </AppProviders>,
    );
    expect(await screen.findByRole('tab', { name: '银行账户' })).toHaveAttribute('aria-selected', 'true');
    expect(screen.getByLabelText('搜索账户')).toHaveValue('基本户');
  } finally {
    window.history.replaceState(null, '', '/');
  }
});

it('rejects negative zero, oversized balance, invalid account number and formats opening history time', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path.endsWith('/opening-history')
    ? ok({ items: [{ id: 1, opening_date: '2026-11-01', opening_amount: '100.00', reason: '初始化', evidence_reference: '回单', created_at: '2026-11-02T01:05:00Z' }], count: 1 })
    : originalGet(path, options));
  openPage();
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  fireEvent.click((await screen.findAllByRole('button', { name: '确认期初' }))[0]);
  const balanceDialog = within(await screen.findByRole('dialog'));
  fireEvent.change(balanceDialog.getByLabelText('期初余额'), { target: { value: '-0.00' } });
  fireEvent.click(balanceDialog.getByRole('button', { name: /^确\s*认$/ }));
  expect(await balanceDialog.findByText('不能输入负零，请输入 0')).toBeInTheDocument();
  fireEvent.change(balanceDialog.getByLabelText('期初余额'), { target: { value: '9999999999999999.99' } });
  fireEvent.click(balanceDialog.getByRole('button', { name: /^确\s*认$/ }));
  expect(await balanceDialog.findByText(/最多 12 位整数/)).toBeInTheDocument();
  fireEvent.click(balanceDialog.getByRole('button', { name: /^取\s*消$/ }));

  fireEvent.click(screen.getByRole('button', { name: '新增账户' }));
  const accountDialog = within(await screen.findByRole('dialog'));
  expect(accountDialog.getByText('请选择银行机构')).toBeInTheDocument();
  for (const label of ['账户名称', '开户名称', '银行账号']) {
    expect(accountDialog.getByLabelText(label)).toHaveAttribute('placeholder', `请输入${label}`);
  }
  fireEvent.change(accountDialog.getByLabelText('银行账号'), { target: { value: 'ABC-!@#中文账号' } });
  fireEvent.click(accountDialog.getByRole('button', { name: /^保\s*存$/ }));
  expect(await accountDialog.findByText('银行账号仅支持 4–64 位字母、数字或连字符')).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(accountDialog.getByRole('button', { name: /^取\s*消$/ }));

  fireEvent.click((await screen.findAllByRole('button', { name: '账户详情' }))[0]);
  const historyDialog = within(await screen.findByRole('dialog'));
  fireEvent.click(historyDialog.getByRole('tab', { name: '期初记录' }));
  expect(await historyDialog.findByText('2026-11-02 09:05')).toBeInTheDocument();
});

it('binds a legacy account only after selecting an internal company', async () => {
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation(async (path: string, options: unknown) => path.endsWith('/bank-accounts')
    ? ok({ items: [{ ...account, field_access: { ...access, bank_id: access.bank_name, currency: access.name } }], count: 1, company_options: [{ id: 48, name: '独立主体' }], field_access: access })
    : path.endsWith('/bank-balances') ? ok({ items: [], field_access: access })
    : originalGet(path, options));
  patch.mockResolvedValueOnce(ok({ ...account, company_id: 48, company_name: '独立主体' }));
  openPage();
  fireEvent.click(await screen.findByRole('tab', { name: '银行账户' }));
  expect(await screen.findByText('未绑定')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: /^编\s*辑$/ }));
  const dialog = within(await screen.findByRole('dialog'));
  fireEvent.mouseDown(dialog.getByRole('combobox', { name: '公司主体' }));
  fireEvent.click(await screen.findByText('独立主体'));
  fireEvent.click(dialog.getByRole('button', { name: /^保\s*存$/ }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-accounts/{account_id}', expect.objectContaining({
    body: expect.objectContaining({ company_id: 48, version: 1 }),
  })));
});
