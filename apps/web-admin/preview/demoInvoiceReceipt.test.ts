// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { mkdtempSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { registerDemoInvoiceReceipt } from './demoInvoiceReceipt';
import { isRow, type Row } from './contractSamples';
import { DemoStore } from './demoStore';

const invoice = (): Row => ({ id: 10, project_id: 13, project_name: '图像复核', invoice_no: 'INV-10',
  status: 'ISSUED', amount: '1000.00', received_amount: '400.00', version: 3,
  allocations: [{ id: 1, receivable_id: 100, project_id: 13, project_name: '图像复核', batch_title: '阶段一', amount: '600.00', received_amount: '300.00' },
    { id: 2, receivable_id: 101, project_id: 13, project_name: '图像复核', batch_title: '阶段二', amount: '400.00', received_amount: '100.00' }] });
const payload = (): Row => ({ version: 3, cumulative_amount: '700.00', received_on: '2026-11-24', payer: '星行科技',
  summary: '阶段验收回款', idempotency_key: 'local-test', allocations: [{ receivable_id: 100, amount: '500.00' }, { receivable_id: 101, amount: '200.00' }] });
const context = { receiptId: 1001, cashEntryId: 1000, today: '2026-11-25' };

describe('local invoice cumulative receipt transition', () => {
  it('creates exactly the new-money delta in one receipt and one journal fact', () => {
    const before = invoice();
    const result = registerDemoInvoiceReceipt(before, payload(), context);
    expect(result.status).toBe(200);
    if (result.status !== 200) return;
    expect(before.received_amount).toBe('400.00');
    expect(result.invoice).toMatchObject({ version: 4, received_amount: '700.00', outstanding_amount: '300.00', receipt_status: 'PARTIAL' });
    expect(result.receipts).toHaveLength(1);
    expect(result.receipts[0]).toMatchObject({ version: 2, amount: '300.00', project_id: 13, cash_entry_id: 1000, unallocated_amount: '0.00' });
    expect(result.receipts[0].allocations).toMatchObject([{ amount: '200.00' }, { amount: '100.00' }]);
    expect(result.cashEntry).toMatchObject({ income: '300.00', expense: '0.00', status: 'ACTIVE', inclusion_state: 'POSTED', source_kind: 'INVOICE_LEDGER' });
  });
  it('groups combined invoice allocations into project receipts sharing one cash fact', () => {
    const current = invoice();
    (current.allocations as Row[])[1].project_id = 104;
    const result = registerDemoInvoiceReceipt(current, payload(), context);
    if (result.status !== 200) throw new Error('expected receipt transition');
    expect(result.receipts).toMatchObject([{ id: 1001, project_id: 13, amount: '200.00', cash_entry_id: 1000 },
      { id: 1002, project_id: 104, amount: '100.00', cash_entry_id: 1000 }]);
    expect(result.cashEntry?.income).toBe('300.00');
  });
  it('does not create money or advance invoice version when cumulative amounts stay unchanged', () => {
    const current = invoice();
    const result = registerDemoInvoiceReceipt(current, { ...payload(), cumulative_amount: '400.00',
      allocations: [{ receivable_id: 100, amount: '300.00' }, { receivable_id: 101, amount: '100.00' }] }, context);
    expect(result).toEqual({ status: 200, invoice: current, receipts: [] });
  });
  it('marks the invoice paid only when cumulative receipts reach its full amount', () => {
    const result = registerDemoInvoiceReceipt(invoice(), { ...payload(), cumulative_amount: '1000.00',
      allocations: [{ receivable_id: 100, amount: '600.00' }, { receivable_id: 101, amount: '400.00' }] }, context);
    if (result.status !== 200) throw new Error('expected receipt transition');
    expect(result.invoice).toMatchObject({ receipt_status: 'PAID', outstanding_amount: '0.00' });
    expect(result.cashEntry?.income).toBe('600.00');
  });
  it.each([
    [{ version: 2 }, 409],
    [{ cumulative_amount: '1000.01' }, 422],
    [{ cumulative_amount: '-1.00' }, 422],
    [{ cumulative_amount: '0.001' }, 422],
    [{ cumulative_amount: '300.00' }, 409],
    [{ received_on: '2026-11-26' }, 422],
    [{ received_on: '2026-02-30' }, 422],
    [{ payer: ' ' }, 422],
    [{ summary: '' }, 422],
    [{ allocations: [{ receivable_id: 999, amount: '700.00' }] }, 422],
    [{ allocations: [{ receivable_id: 100, amount: '350.00' }, { receivable_id: 100, amount: '350.00' }] }, 422],
    [{ allocations: [{ receivable_id: 100, amount: '700.00' }] }, 422],
    [{ allocations: [{ receivable_id: 100, amount: '250.00' }, { receivable_id: 101, amount: '450.00' }] }, 409],
    [{ allocations: [{ receivable_id: 100, amount: '500.00' }, { receivable_id: 101, amount: '100.00' }] }, 422],
  ])('rejects invalid or conflicting cumulative writes without changing the invoice %#', (patch, status) => {
    const current = invoice(), snapshot = structuredClone(current);
    expect(registerDemoInvoiceReceipt(current, { ...payload(), ...patch }, context).status).toBe(status);
    expect(current).toEqual(snapshot);
  });
  it('uses exact cents for small decimal deltas', () => {
    const current = { ...invoice(), amount: '0.30', allocations: [{ receivable_id: 100, project_id: 13, amount: '0.30', received_amount: '0.10' }] };
    const result = registerDemoInvoiceReceipt(current, { ...payload(), cumulative_amount: '0.30', allocations: [{ receivable_id: 100, amount: '0.30' }] }, context);
    if (result.status !== 200) throw new Error('expected receipt transition');
    expect(result.cashEntry?.income).toBe('0.20');
  });
  it('validates an explicitly selected bank account', () => {
    expect(registerDemoInvoiceReceipt(invoice(), { ...payload(), bank_account_id: 1 }, context).status).toBe(422);
    const result = registerDemoInvoiceReceipt(invoice(), { ...payload(), bank_account_id: 1 }, { ...context, bankAccount: { id: 1, is_active: true, account_name: '项目账户' } });
    if (result.status !== 200) throw new Error('expected receipt transition');
    expect(result.cashEntry).toMatchObject({ bank_account_id: 1, account_label: '项目账户' });
  });
});

it('keeps a registered receipt, project ledgers, module ledgers and journal income consistent across retry and restart', () => {
  const folder = mkdtempSync(join(tmpdir(), 'mmos-local-invoice-receipt-'));
  try {
    const file = join(folder, 'state.json');
    let store = new DemoStore(file);
    const base = '/api/v1/annotation-projects/';
    const read = (path: string): Row => {
      const reply = store.dispatch('GET', new URL(base + path, 'http://127.0.0.1'));
      expect(reply.status).toBe(200);
      expect(isRow(reply.body)).toBe(true);
      return reply.body as Row;
    };
    const items = (path: string) => {
      const page = read(path);
      expect(Array.isArray(page.items)).toBe(true);
      return (page.items as unknown[]).filter(isRow);
    };
    const originalInvoice = items('projects/13/settlement/invoices')[0];
    const beforeProject = read('projects/13/settlement-summary');
    const otherProject = read('projects/104/settlement-summary');
    const beforeCash = read('cash-overview');
    const originalReceipts = items('projects/13/settlement/receipts');
    const originalLinks = originalInvoice.allocations as Row[];
    const delta = 500;
    const cumulative = (Number(originalInvoice.received_amount) + delta).toFixed(2);
    const request = { version: originalInvoice.version, cumulative_amount: cumulative,
      received_on: '2026-11-24', payer: '星行科技', summary: '图像复核项目追加实际回款', idempotency_key: 'invoice-receipt-restart-test',
      allocations: originalLinks.map((line, index) => ({ receivable_id: line.receivable_id,
        amount: (Number(line.received_amount) + (index === 0 ? delta : 0)).toFixed(2) })) };
    const postUrl = new URL(base + 'settlement/invoices/' + originalInvoice.id + '/receipts', 'http://127.0.0.1');
    const reply = store.dispatch('POST', postUrl, request);
    expect(reply.status).toBe(200);
    expect(reply.body).toMatchObject({ id: originalInvoice.id, version: Number(originalInvoice.version) + 1,
      received_amount: cumulative, outstanding_amount: (Number(originalInvoice.amount) - Number(cumulative)).toFixed(2) });
    expect(store.dispatch('POST', postUrl, request)).toEqual(reply);

    const verifyViews = () => {
      const projectInvoice = items('projects/13/settlement/invoices').find(row => row.id === originalInvoice.id)!;
      const moduleInvoice = items('settlement/invoices?project_id=13').find(row => row.id === originalInvoice.id)!;
      expect(projectInvoice).toMatchObject(reply.body as Row);
      expect(moduleInvoice).toMatchObject(reply.body as Row);
      expect(read('projects/13/settlement/invoices/' + originalInvoice.id)).toMatchObject(reply.body as Row);
      expect(read('settlement/invoices/' + originalInvoice.id)).toMatchObject(reply.body as Row);
      const receipts = items('projects/13/settlement/receipts');
      expect(receipts).toHaveLength(originalReceipts.length + 1);
      const added = receipts.find(row => !originalReceipts.some(original => original.id === row.id))!;
      expect(added).toMatchObject({ amount: '500.00', unallocated_amount: '0.00', project_id: 13, status: 'POSTED', cash_entry_id: expect.any(Number) });
      expect(items('settlement/receipts?project_id=13')).toContainEqual(added);
      expect(read('settlement/receipts/' + added.id)).toMatchObject(added);
      expect(read('projects/13/settlement/receipts/' + added.id)).toMatchObject(added);
      const summary = read('projects/13/settlement-summary');
      expect(Number(summary.received_amount)).toBe(Number(beforeProject.received_amount) + delta);
      expect(Number(summary.outstanding_amount)).toBe(Number(beforeProject.outstanding_amount) - delta);
      expect(summary.invoiced_amount).toBe(beforeProject.invoiced_amount);
      expect(summary.accepted_amount).toBe(beforeProject.accepted_amount);
      expect(read('projects/104/settlement-summary')).toEqual(otherProject);
      const journal = items('cash-journal?effective_only=true&direction=income&limit=100');
      const cashEntry = journal.find(row => row.id === added.cash_entry_id)!;
      expect(cashEntry).toMatchObject({ income: '500.00', expense: '0.00', source_kind: 'INVOICE_LEDGER', inclusion_state: 'POSTED', status: 'ACTIVE' });
      expect(read('cash-journal/' + added.cash_entry_id)).toMatchObject(cashEntry);
      expect((cashEntry.allocations as Row[]).reduce((sum, allocation) => sum + Number(allocation.amount), 0)).toBe(delta);
      const cash = read('cash-overview');
      expect(Number(cash.income)).toBe(Number(beforeCash.income) + delta);
      expect(Number(cash.net)).toBe(Number(beforeCash.net) + delta);
      expect(cash.expense).toBe(beforeCash.expense);
      expect(store.dispatch('POST', postUrl, request)).toEqual(reply);
    };
    verifyViews();
    store = new DemoStore(file);
    verifyViews();
    const changed = store.dispatch('POST', postUrl, { ...request, idempotency_key: 'different-attempt-old-version' });
    expect(changed.status).toBe(409);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});
