import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { CashJournalEditor } from '../operations/CashJournalEditor';
import { maskAccountNumber } from './accountLabels';
import { BankAccountSelect } from './BankAccountField';
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue({ data: { items: [{ id: 1, bank_id: 1, name: '基本户', bank_name: '测试行', account_number: '00001', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }, { id: 2, name: '关闭户', status: 'CLOSED', field_access: fullFinanceAccess('bank') }], count: 2, account_mode_active: true, field_access: fullFinanceAccess('bank') }, response: new Response() }); });
it('requires an active bank account on actual cash entry after cutover', async () => {
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess('cash')} open canManage canAllocate={false} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(await screen.findByLabelText('银行账户')).toBeInTheDocument();
  await waitFor(() => expect(screen.getByLabelText('银行账户')).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByLabelText('银行账户'));
  expect(await screen.findByText('测试行 · 基本户 · …0001')).toBeInTheDocument();
  expect(screen.queryByText('关闭户')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '保存日记账' }));
  await waitFor(() => expect(screen.getByText('请选择银行账户')).toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it('masks the account number in the cash entry account field and its selected value', async () => {
  get.mockResolvedValue({ data: { items: [{ id: 1, bank_id: 1, name: '基本户', bank_name: '招商银行', account_number: '6214830123451234', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }], count: 1, account_mode_active: true, field_access: fullFinanceAccess('bank') }, response: new Response() });
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess('cash')} open canManage canAllocate={false} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  await waitFor(() => expect(screen.getByLabelText('银行账户')).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByLabelText('银行账户'));
  fireEvent.click(await screen.findByTitle('招商银行 · 基本户 · 6214…1234'));
  await waitFor(() => expect(screen.getAllByText('招商银行 · 基本户 · 6214…1234').length).toBeGreaterThan(0));
  expect(document.body).not.toHaveTextContent(/6214830123/);
});

it.each([true, false])('requests inactive options only for historical filtering %s', async includeClosed => {
  get.mockImplementation(async (_path: string, options: { params: { query: { include_inactive?: boolean } } }) => ({ data: { items: [{ id: 1, name: '启用户', status: 'ACTIVE', bank_name: '合成行', field_access: fullFinanceAccess('bank') }, ...(options.params.query.include_inactive ? [{ id: 2, name: '历史户', status: 'CLOSED', bank_name: '合成行', field_access: fullFinanceAccess('bank') }] : [])], count: options.params.query.include_inactive ? 2 : 1, field_access: fullFinanceAccess('bank') }, response: new Response() }));
  render(<AppProviders><BankAccountSelect includeClosed={includeClosed} /></AppProviders>);
  await waitFor(() => expect(screen.getByRole('combobox', { name: '银行账户' })).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '银行账户' }));
  expect(await screen.findByTitle('合成行 · 启用户')).toBeInTheDocument();
  if (includeClosed) expect(screen.getByTitle('合成行 · 历史户（已关闭）')).toBeInTheDocument();
  else expect(screen.queryByText(/历史户/)).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-account-options', expect.objectContaining({ params: { query: { offset: 0, limit: 100, include_inactive: includeClosed } } }));
});

it.each([
  ['6214 8301 2345 1234', '6214…1234'],
  ['00001', '…0001'],
  ['1234', '1234'],
  [null, ''],
])('never prints a full account number %s', (number, masked) => {
  expect(maskAccountNumber(number)).toBe(masked);
});

it('lists accounts on two readable lines and keeps a distinguishing short value in a compact selector', async () => {
  const holder = '重庆合成人工智能科技有限公司';
  get.mockResolvedValue({ data: { items: [
    { id: 1, name: holder, bank_name: '招商银行', account_number: '6214830123451234', status: 'ACTIVE', field_access: fullFinanceAccess('bank') },
    { id: 2, name: holder, bank_name: '招商银行', account_number: '6214830123455678', status: 'CLOSED', field_access: fullFinanceAccess('bank') },
    { id: 3, name: '无账号户', bank_name: '合成行', account_number: null, status: 'ACTIVE', field_access: fullFinanceAccess('bank') },
  ], count: 3, field_access: fullFinanceAccess('bank') }, response: new Response() });
  render(<AppProviders><BankAccountSelect includeClosed compact value={2} /></AppProviders>);
  const select = screen.getByRole('combobox', { name: '银行账户' });
  await waitFor(() => expect(select).not.toBeDisabled());
  const selected = await screen.findByText('招商银行 · 尾号5678');
  expect(selected.closest('[title]')).toHaveAttribute('title', `招商银行 · ${holder} · 6214…5678（已关闭）`);
  fireEvent.mouseDown(select);
  const first = await screen.findByTitle(`招商银行 · ${holder} · 6214…1234`);
  expect(first).toHaveTextContent(`招商银行${holder} · 6214…1234`);
  const popup = within(first.closest<HTMLElement>('.ant-select-dropdown')!);
  expect(within(popup.getByTitle(`招商银行 · ${holder} · 6214…5678（已关闭）`)).getByText('已关闭')).toBeInTheDocument();
  expect(popup.getByTitle('合成行 · 无账号户')).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent(/6214830123/);
  fireEvent.change(select, { target: { value: '1234' } });
  await waitFor(() => expect(popup.queryByTitle(`招商银行 · ${holder} · 6214…5678（已关闭）`)).not.toBeInTheDocument());
  expect(popup.getByTitle(`招商银行 · ${holder} · 6214…1234`)).toBeInTheDocument();
});

it('keeps the full masked label in a regular selector', async () => {
  render(<AppProviders><BankAccountSelect value={1} /></AppProviders>);
  await waitFor(() => expect(screen.getByRole('combobox', { name: '银行账户' })).not.toBeDisabled());
  expect(await screen.findByText('测试行 · 基本户 · …0001')).toBeInTheDocument();
});

it('shows the company on transfer options and excludes other companies', async () => {
  const fields = { status: 'ACTIVE', bank_name: '合成行', field_access: fullFinanceAccess('bank') };
  get.mockResolvedValue({ data: { items: [
    { ...fields, id: 1, name: '转出户', company_id: 5, company_name: '甲公司' },
    { ...fields, id: 2, name: '同主体户', company_id: 5, company_name: '甲公司' },
    { ...fields, id: 3, name: '不同主体户', company_id: 6, company_name: '乙公司' },
    { ...fields, id: 4, name: '未绑定户' },
  ], count: 4, field_access: fields.field_access }, response: new Response() });
  render(<AppProviders><BankAccountSelect excludeAccountId={1} /></AppProviders>);
  const select = screen.getByRole('combobox', { name: '银行账户' });
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.mouseDown(select);
  expect(await screen.findByTitle('合成行 · 同主体户 · 甲公司')).toBeInTheDocument();
  expect(document.body).not.toHaveTextContent(/转出户|不同主体户|未绑定户/);
});
