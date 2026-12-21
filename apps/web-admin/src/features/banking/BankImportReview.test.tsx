import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { ConfigProvider } from 'antd';
import { AppProviders } from '../../app/AppProviders';
import { fullFinanceAccess } from '../../test/financeFixtures';
import { BankBatchReview } from './BankImports';
import { BALANCE_HINTS } from './balanceHints';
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

it('allows preview but disables posting until the individual opening is confirmed', async () => {
  open({ ...batch, opening_confirmed: false, rows: [row] });
  expect(screen.getByText('期初未确认')).toBeVisible();
  const opening = screen.getByRole('button', { name: '确认期初' });
  expect(opening).toBeEnabled();
  fireEvent.mouseEnter(opening);
  expect(await screen.findByRole('tooltip')).toHaveTextContent(BALANCE_HINTS.opening);
  expect(screen.getByRole('button', { name: '一键入账' })).toBeDisabled();
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it('rejects non-xlsx files in the import wizard and resets file error when stepping back', async () => {
  const { BankImportWizard } = await import('./BankImports');
  const { bankingApi } = await import('./api');
  vi.spyOn(bankingApi, 'accountOptions').mockResolvedValue({ items: [{ id: 1, bank_name: '测试银行', name: '基本户', account_number: '0001', status: 'ACTIVE' }], count: 1, account_mode_active: true } as never);
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BankImportWizard canViewBankAccounts onClose={vi.fn()} onConfirmed={vi.fn()} /></ConfigProvider></AppProviders>);
  const select = await screen.findByRole('combobox', { name: '银行账户' });
  await waitFor(() => expect(select).toBeEnabled());
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText(/基本户/));
  fireEvent.click(screen.getByRole('button', { name: '下一步' }));
  fireEvent.change(screen.getByLabelText('流水文件'), { target: { files: [new File(['bad'], 'wrong.txt', { type: 'text/plain' })] } });
  expect(await screen.findByText('仅支持上传 .xlsx 格式的银行流水文件')).toBeVisible();
  expect(screen.getByRole('button', { name: /^预\s*览$/ })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: '上一步' }));
  fireEvent.click(screen.getByRole('button', { name: '下一步' }));
  expect(screen.queryByText('仅支持上传 .xlsx 格式的银行流水文件')).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it('requires a separate acknowledgement of a bank balance difference', async () => {
  open({ ...batch, rows: [{ ...row, system_balance: '4.00', balance_difference: '1.00' }] });
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第2行处理' }));
  fireEvent.click(screen.getByText('入账', { selector: '.ant-select-item-option-content' }));
  expect(screen.getByRole('button', { name: '确认入账' })).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: '已核对余额差异' }));
  fireEvent.click(screen.getByRole('button', { name: '确认入账' }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body.decisions[0].confirmed_system_balance).toBe('4.00');
});

it('rechecks the decision amounts without posting and clears previous approval', async () => {
  const changed = vi.fn();
  const initial = { ...batch, rows: [{ ...row, system_balance: '4.00', balance_difference: '1.00' }] };
  post.mockResolvedValueOnce({ data: { ...initial, rows: [{ ...row, system_balance: '3.00', balance_difference: '2.00' }] }, response: new Response() });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><BankBatchReview batch={initial} onChanged={changed} /></ConfigProvider></AppProviders>);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第2行处理' }));
  fireEvent.click(screen.getByText('入账', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(screen.getByRole('checkbox', { name: '已核对余额差异' }));
  fireEvent.click(screen.getByRole('button', { name: '核对余额' }));
  expect(await screen.findByText('3.00')).toBeVisible();
  expect(post.mock.calls[0][1].body.review_only).toBe(true);
  expect(post.mock.calls[0][1].body.decisions[0].confirmed_system_balance).toBeUndefined();
  expect(screen.getByRole('checkbox', { name: '已核对余额差异' })).not.toBeChecked();
  expect(await screen.findByRole('button', { name: '确认入账' })).toBeDisabled();
  expect(changed).not.toHaveBeenCalled();
});

it('allows cancellation but no row decisions on expired previews', async () => {
  const expired = { ...batch, capabilities: { ...batch.capabilities, can_confirm: false, can_match: false, can_post: false }, warnings: ['旧版预览已失效，请先撤销批次后重新导入'] };
  post.mockResolvedValueOnce({ data: { ...expired, status: 'CANCELLED' }, response: new Response() });
  open(expired);
  expect(screen.getByText(expired.warnings[0])).toBeVisible();
  expect(screen.queryByRole('combobox', { name: '第2行处理' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: '确认入账' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: '撤销批次' }));
  fireEvent.change(await screen.findByLabelText('撤销原因'), { target: { value: '重新校验' } });
  fireEvent.click(screen.getByRole('button', { name: /^撤\s*销$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith('/api/v1/annotation-projects/bank-imports/{batch_id}/cancel', expect.objectContaining({ body: expect.objectContaining({ reason: '重新校验' }) })));
});

it('collects the reason when a new duplicate appears during review', async () => {
  const original = { ...batch, rows: [row] };
  open(original);
  fireEvent.mouseDown(screen.getByRole('combobox', { name: '第2行处理' }));
  fireEvent.click(screen.getByText('入账', { selector: '.ant-select-item-option-content' }));
  post.mockResolvedValueOnce({
    data: { ...original, rows: [{ ...row, status: 'SUSPECT', message: '疑似重复，请核对', candidate_entry_ids: [21] }] },
    response: new Response(),
  });
  fireEvent.click(screen.getByRole('button', { name: '核对余额' }));
  const reason = await screen.findByLabelText('第2行原因');
  const submit = screen.getByRole('button', { name: /确认入账/ });
  await waitFor(() => expect(reason).toBeEnabled());
  expect(submit).toBeDisabled();
  fireEvent.change(reason, { target: { value: '同额不同笔' } });
  await waitFor(() => expect(submit).toBeEnabled());
  fireEvent.click(submit);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.decisions).toEqual([{ row_id: row.id, action: 'POST', reason: '同额不同笔' }]);
});
