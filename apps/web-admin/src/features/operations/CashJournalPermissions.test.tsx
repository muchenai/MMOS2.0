import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { App } from '../../app/App';
import { AppProviders } from '../../app/AppProviders';
import type { Schema } from '../projects/api';
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { moneyRules } from '../settlement/validation';
import type { CashEntry, CashTarget } from './cashApi';
import './OperationsWorkbench';

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock('../../shared/api/client', () => ({ erpApi: { GET: get, POST: post }, AUTH_EXPIRED_EVENT: 'erp:auth-expired' }));

const ok = (data: unknown) => ({ data: withFinanceFields(data, "cash"), response: new Response() });
function deferred() {
  let resolve!: (value: ReturnType<typeof ok> | { error: { detail: string }; response: Response }) => void;
  const promise = new Promise<ReturnType<typeof ok> | { error: { detail: string }; response: Response }>(done => { resolve = done; });
  return { promise, resolve };
}
const baseCaps: Schema['OperatingCapabilities'] = { can_view_bank_accounts: false, finance_access: true, finance_fields: { cash: fullFinanceAccess('cash'), cash_overview: fullFinanceAccess('cash_overview') }, can_view: false, can_view_cash_balance: false, can_view_cash: true, can_manage_cash: true, can_create_cash: true, can_allocate_cash: true, can_manage_sources: false, can_manage_calendar: false, can_manage_external_rates: false, can_manage_month_days: false, can_submit: false, can_comment: false, can_supervise: false, is_finance: true, scope: 'none', current_week_start: '2026-10-23', current_week_end: '2026-10-29' };
const target: CashTarget = { id: 21, kind: 'RECEIVABLE', label: '保密发票 INV-SECRET', project_name: '授权项目', invoice_id: 10, invoice_no: 'INV-SECRET', currency: 'CNY', available_amount: '10000.00', approval_type: '' };
const entry: CashEntry = { can_manage_transfer: false, can_correct: false, can_refund: false, can_repay: false, can_review_history: false, id: 1, version: 3, source_kind: 'MANUAL', business_date: '2026-10-25', payer: '客户甲', summary: '仍可读取的流水', income: '10000.00', expense: '0.00', is_opening: false, remarks: '', status: 'ACTIVE', allocations: [], created_at: '2026-10-30T01:00:00Z', updated_at: '2026-10-30T02:00:00Z', allocation_status: 'partial', history: [], allocated_amount: '6000.00', unallocated_amount: '4000.00', balance: null, balance_status: 'OPENING_UNCONFIRMED', selected_category_amount: null };
let caps = baseCaps;
let pendingCaps: ReturnType<typeof deferred> | undefined;
let pendingTargets: ReturnType<typeof deferred> | undefined;
const targetCalls = () => get.mock.calls.filter(([path]) => path.endsWith('/cash-journal/targets'));

beforeEach(() => {
  window.history.replaceState({}, '', '/workbench/cash');
  sessionStorage.clear();
  caps = { ...baseCaps }; pendingCaps = undefined; pendingTargets = undefined;
  get.mockReset().mockImplementation(async (path: string) => {
    if (path === '/api/v1/iam/session') return ok({ authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: '财务员工', employee_no: 'E001', permissions: [] } });
    if (path === '/api/v1/annotation-projects/capabilities') return ok(EMPTY_CAPABILITIES);
    if (path === '/api/v1/approvals/todos/count') return ok({ count: 0 });
    if (path.endsWith('/operations/capabilities')) return pendingCaps?.promise ?? ok(caps);
    if (path.endsWith('/cash-journal/targets')) return pendingTargets?.promise ?? ok({ items: [target], total: 1 });
    if (path.endsWith('/bank-account-options')) return ok({ items: [], count: 0, account_mode_active: false });
    if (path.endsWith('/cash-journal')) return ok({ items: [entry], total: 1 });
    throw new Error(`Unexpected HTTP read: ${path}`);
  });
  post.mockReset().mockResolvedValue(ok(entry));
});
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

async function openIncome() {
  render(<AppProviders><App /></AppProviders>);
  await screen.findByText('仍可读取的流水', {}, { timeout: 5000 });
  fireEvent.click(screen.getByRole('button', { name: '登记收入' }));
  return within(await screen.findByRole('dialog', { name: '登记收入' }));
}

async function fillIncome() {
  const form = await openIncome();
  const date = form.getByLabelText('实际收付日期');
  fireEvent.change(date, { target: { value: '2026-10-25' } });
  fireEvent.keyDown(date, { key: 'Enter', code: 'Enter' });
  fireEvent.blur(date);
  fireEvent.change(form.getByLabelText('摘要'), { target: { value: '敏感登记草稿' } });
  fireEvent.change(form.getByLabelText('付款人'), { target: { value: '客户甲' } });
  fireEvent.change(form.getByLabelText('本次实际收入（元）'), { target: { value: '10000' } });
  fireEvent.mouseDown(form.getByRole('combobox', { name: /^关联业务/ }));
  fireEvent.click(await screen.findByTitle('保密发票 INV-SECRET · 授权项目 · 待关联 10,000.00 CNY'));
  fireEvent.change(form.getByLabelText('本次关联金额（元）'), { target: { value: '6000' } });
  await waitFor(() => expect(form.getByRole('status')).toHaveTextContent('保存后未关联：4,000.00 元'));
  return form;
}

it('uses the global import permission independently of manual cash entry and closes the wizard on revocation', async () => {
  let canImport = true;
  caps = { ...caps, can_manage_cash: false, can_create_cash: false, can_allocate_cash: false };
  const originalGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, options: unknown) => path === '/api/v1/annotation-projects/capabilities'
    ? Promise.resolve(ok({ ...EMPTY_CAPABILITIES, finance_access: true, operations: { 'annotation.import_bank_statements': canImport } }))
    : originalGet(path, options));
  render(<AppProviders><App /></AppProviders>);
  await screen.findByText('仍可读取的流水', {}, { timeout: 5000 });
  fireEvent.click(screen.getByRole('button', { name: '导入流水' }));
  const dialog = await screen.findByRole('dialog');
  expect(dialog.closest('[data-sticky-stack]')).toBeNull();
  expect(dialog.querySelector('.ant-modal-body')).toHaveStyle({ overflowY: 'auto' });
  expect(screen.queryByRole('button', { name: '登记支出' })).not.toBeInTheDocument();
  canImport = false;
  act(() => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  await waitFor(() => expect(screen.queryByRole('button', { name: '导入流水' })).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it('closes a sensitive cash draft immediately while capability and target refreshes are pending, retaining authorized reads', async () => {
  const form = await fillIncome();
  pendingTargets = deferred(); pendingCaps = deferred();
  const selector = form.getByRole('combobox', { name: /^关联业务/ });
  fireEvent.change(selector, { target: { value: 'INV' } });
  await waitFor(() => expect(targetCalls().at(-1)![1].params.query.search).toBe('INV'));
  const staleSignal = targetCalls().at(-1)![1].signal as AbortSignal;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByRole('dialog', { name: '登记收入' })).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue('敏感登记草稿')).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue('6000')).not.toBeInTheDocument();
  expect(screen.queryByText(/保密发票 INV-SECRET/)).not.toBeInTheDocument();
  expect(staleSignal.aborted).toBe(true);
  await act(async () => {
    pendingTargets!.resolve(ok({ items: [target], total: 1 }));
    pendingCaps!.resolve(ok({ ...caps, can_manage_cash: false, can_create_cash: false, can_allocate_cash: false }));
  });
  expect(screen.getByText('仍可读取的流水')).toBeVisible();
  expect(screen.queryByRole('button', { name: '登记收入' })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  pendingTargets = undefined; pendingCaps = undefined;
  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  fireEvent.click(screen.getByRole('button', { name: '登记收入' }));
  const reopened = within(await screen.findByRole('dialog', { name: '登记收入' }));
  expect(reopened.getByLabelText('摘要')).toHaveValue('');
  expect(reopened.getByLabelText('本次实际收入（元）')).toHaveValue('');
  expect(reopened.queryByText(/保密发票 INV-SECRET/)).not.toBeInTheDocument();
});

it('blocks a valid deferred create submission as soon as permissions invalidate, before canManage props refresh', async () => {
  const moneyRule = moneyRules.find(rule => rule.validator)!;
  const original = moneyRule.validator!;
  let defer = false;
  let started = false;
  let release!: () => void;
  const gate = new Promise<void>(resolve => { release = resolve; });
  const validator = vi.spyOn(moneyRule, 'validator').mockImplementation(async (rule, value) => {
    await original(rule, value);
    if (defer) { started = true; await gate; }
  });
  try {
    const form = await fillIncome();
    await waitFor(() => expect(validator).toHaveBeenCalled());
    pendingCaps = deferred();
    defer = true;
    fireEvent.click(form.getByRole('button', { name: '保存日记账' }));
    await waitFor(() => expect(started).toBe(true));
    act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
    await act(async () => { release(); await gate; });
    expect(post).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog', { name: '登记收入' })).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('6000')).not.toBeInTheDocument();
  } finally { release(); validator.mockRestore(); }
});

it('keeps an editor closed after its target lookup returns 403 even when refreshed cash capabilities still allow reading', async () => {
  const form = await fillIncome();
  pendingTargets = deferred(); pendingCaps = deferred();
  fireEvent.change(form.getByRole('combobox', { name: /^关联业务/ }), { target: { value: 'other' } });
  await waitFor(() => expect(targetCalls()).toHaveLength(2));
  vi.useFakeTimers();
  await act(async () => { pendingTargets!.resolve({ response: new Response(null, { status: 403 }), error: { detail: '无权读取该业务' } }); });
  expect(screen.queryByRole('dialog', { name: '登记收入' })).not.toBeInTheDocument();
  await act(async () => { await vi.advanceTimersByTimeAsync(1); pendingCaps!.resolve(ok(caps)); });
  await act(async () => { await vi.advanceTimersByTimeAsync(30000); window.dispatchEvent(new Event('focus')); });
  expect(screen.getByText('仍可读取的流水')).toBeVisible();
  expect(screen.queryByRole('dialog', { name: '登记收入' })).not.toBeInTheDocument();
  expect(targetCalls()).toHaveLength(2);
  expect(post).not.toHaveBeenCalled();
});
