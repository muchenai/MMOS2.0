import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { CashJournalEditor } from '../operations/CashJournalEditor';
import { BankAccountSelect } from './BankAccountField';
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post } }));
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue({ data: { items: [{ id: 1, bank_id: 1, name: '基本户', bank_name: '测试行', account_number: '00001', status: 'ACTIVE', field_access: fullFinanceAccess('bank') }, { id: 2, name: '关闭户', status: 'CLOSED', field_access: fullFinanceAccess('bank') }], count: 2, account_mode_active: true, field_access: fullFinanceAccess('bank') }, response: new Response() }); });
it('requires an active bank account on actual cash entry after cutover', async () => {
  render(<AppProviders><CashJournalEditor fieldAccess={fullFinanceAccess('cash')} open canManage canAllocate={false} onClose={vi.fn()} onSaved={vi.fn()} /></AppProviders>);
  expect(await screen.findByLabelText('银行账户')).toBeInTheDocument();
  await waitFor(() => expect(screen.getByLabelText('银行账户')).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByLabelText('银行账户'));
  expect(await screen.findByText('测试行 · 基本户 · 00001')).toBeInTheDocument();
  expect(screen.queryByText('关闭户')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '保存日记账' }));
  await waitFor(() => expect(screen.getByText('请选择银行账户')).toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it.each([true, false])('requests inactive options only for historical filtering %s', async includeClosed => {
  get.mockImplementation(async (_path: string, options: { params: { query: { include_inactive?: boolean } } }) => ({ data: { items: [{ id: 1, name: '启用户', status: 'ACTIVE', bank_name: '合成行', field_access: fullFinanceAccess('bank') }, ...(options.params.query.include_inactive ? [{ id: 2, name: '历史户', status: 'CLOSED', bank_name: '合成行', field_access: fullFinanceAccess('bank') }] : [])], count: options.params.query.include_inactive ? 2 : 1, field_access: fullFinanceAccess('bank') }, response: new Response() }));
  render(<AppProviders><BankAccountSelect includeClosed={includeClosed} /></AppProviders>);
  await waitFor(() => expect(screen.getByRole('combobox', { name: '银行账户' })).not.toBeDisabled());
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '银行账户' }));
  expect(await screen.findByText('合成行 · 启用户')).toBeInTheDocument();
  if (includeClosed) expect(screen.getByText('合成行 · 历史户（已关闭）')).toBeInTheDocument();
  else expect(screen.queryByText(/历史户/)).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-account-options', expect.objectContaining({ params: { query: { offset: 0, limit: 100, include_inactive: includeClosed } } }));
});
