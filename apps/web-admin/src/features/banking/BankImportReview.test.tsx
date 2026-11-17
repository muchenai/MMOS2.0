import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { BankBatchReview } from './BankImports';
import type { BankBatch } from './api';
const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { POST: post } }));
const row = { id: 1, row_number: 2, transaction_at: '2026-11-12T09:00:00+08:00', income: '5.00', expense: '0.00', bank_balance: '5.00', counterparty_name: '合成客户', counterparty_account: '00002', summary: '合成摘要', bank_reference: 'R1', status: 'READY', message: '', candidate_entry_ids: [], entry_id: null };
const batch: BankBatch = { id: 1, version: 2, account_id: 1, opening_confirmed: true, can_open: true, status: 'PREVIEW', bank_name: '合成银行', original_name: 'synthetic.xlsx', format: 'ICBC', source_count: 3, income: '15.00', expense: '0.00', warnings: [], completeness_pending: false, created_at: '2026-11-12T10:00:00+08:00', confirmed_at: null, cancelled_at: null, field_access: fullFinanceAccess('bank_import'), capabilities: { can_confirm: true, can_post: true, can_match: true, can_cancel: true, can_download: true }, rows: [row, { ...row, id: 2, row_number: 3, status: 'DUPLICATE' }, { ...row, id: 3, row_number: 4, status: 'SUSPECT' }] };
beforeEach(() => { vi.clearAllMocks(); post.mockResolvedValue({ data: { ...batch, status: 'CONFIRMED' }, response: new Response() }); });
const open = (value = batch) => render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BankBatchReview batch={value} onChanged={vi.fn()} /></ConfigProvider></AppProviders>);
it('bulk-selects ready rows without posting and leaves suspected duplicates unresolved', async () => {
  open(); fireEvent.click(screen.getByRole('button', { name: '批量入账' })); fireEvent.click(screen.getByRole('button', { name: '跳过重复' }));
  expect(post).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第4行处理' })); fireEvent.click(screen.getByText('入账', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.change(screen.getByLabelText('第4行原因'), { target: { value: '已核对为独立交易' } });
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.decisions).toEqual([{ row_id: 1, action: 'POST', reason: '' }, { row_id: 2, action: 'SKIP', reason: '重复流水' }, { row_id: 3, action: 'POST', reason: '已核对为独立交易' }]);
});
it('retains decisions and the same request key when confirmation fails and retries', async () => {
  post.mockResolvedValue({ error: { detail: '版本冲突' }, response: new Response(null, { status: 409 }) });
  open({ ...batch, rows: [row] }); fireEvent.click(screen.getByRole('button', { name: '批量入账' })); fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await screen.findByText('版本冲突');
  const body = post.mock.calls[0][1].body;
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(body);
});

it('allows preview but disables posting until the individual opening is confirmed', () => {
  open({ ...batch, opening_confirmed: false, rows: [row] });
  expect(screen.getByText('期初未确认')).toBeVisible();
  expect(screen.getByRole('button', { name: '确认期初' })).toBeEnabled();
  expect(screen.getByRole('button', { name: '批量入账' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});
