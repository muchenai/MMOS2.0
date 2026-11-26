import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
it('one click preselects ready and duplicate rows but leaves suspected duplicates to a person', async () => {
  open(); fireEvent.click(screen.getByRole('button', { name: '一键入账' }));
  expect(post).not.toHaveBeenCalled();
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  expect(screen.getByText('还有 1 行需逐行处理：第 4 行')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第4行处理' })); fireEvent.click(screen.getByText('入账', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.change(screen.getByLabelText('第4行原因'), { target: { value: '已核对为独立交易' } });
  expect(screen.queryByText(/需逐行处理/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.decisions).toEqual([{ row_id: 1, action: 'POST', reason: '' }, { row_id: 2, action: 'SKIP', reason: '重复流水' }, { row_id: 3, action: 'POST', reason: '已核对为独立交易' }]);
});
it('one click confirms the whole batch after a summary and keeps manual choices', async () => {
  const changed = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BankBatchReview batch={{ ...batch, rows: [row, { ...row, id: 2, row_number: 3, status: 'DUPLICATE' }, { ...row, id: 3, row_number: 4 }] }} onChanged={changed} /></ConfigProvider></AppProviders>);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第4行处理' })); fireEvent.click(screen.getByText('跳过', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(screen.getByLabelText('第4行原因'), { target: { value: '对方退回' } });
  fireEvent.click(screen.getByRole('button', { name: '一键入账' }));
  const summary = await screen.findByRole('dialog');
  expect(summary).toHaveTextContent('将入账 1 条、匹配已有 0 条、跳过 2 条，确认后写入日记账。');
  fireEvent.click(within(summary).getByRole('button', { name: /取\s*消/ }));
  expect(post).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: '一键入账' }));
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body).toEqual({ version: 2, idempotency_key: expect.any(String), decisions: [{ row_id: 1, action: 'POST', reason: '' }, { row_id: 2, action: 'SKIP', reason: '重复流水' }, { row_id: 3, action: 'SKIP', reason: '对方退回' }] });
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
});
it('retains decisions and the same request key when a one-click confirmation fails and retries', async () => {
  post.mockResolvedValue({ error: { detail: '版本冲突' }, response: new Response(null, { status: 409 }) });
  open({ ...batch, rows: [row] }); fireEvent.click(screen.getByRole('button', { name: '一键入账' }));
  fireEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: '确认入账' }));
  await screen.findByText('版本冲突');
  const body = post.mock.calls[0][1].body;
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(body);
});
it('hides one click without the posting capability', () => {
  open({ ...batch, capabilities: { ...batch.capabilities, can_post: false } });
  expect(screen.queryByRole('button', { name: '一键入账' })).not.toBeInTheDocument();
  expect(screen.getByRole('button', { name: '跳过重复' })).toBeEnabled();
});

it('allows preview but disables posting until the individual opening is confirmed', () => {
  open({ ...batch, opening_confirmed: false, rows: [row] });
  expect(screen.getByText('期初未确认')).toBeVisible();
  expect(screen.getByRole('button', { name: '确认期初' })).toBeEnabled();
  expect(screen.getByRole('button', { name: '一键入账' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});
