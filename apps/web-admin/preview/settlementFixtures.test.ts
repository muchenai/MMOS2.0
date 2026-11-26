// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { fixed } from './demoRoutes';
import { DemoStore } from './demoStore';
import { isRow, type Row } from './contractSamples';
import { refreshSettlementViews } from './settlementFixtures';

const root = '/api/v1/annotation-projects/';
const pageRows = (page: unknown): Row[] => isRow(page) && Array.isArray(page.items) ? page.items.filter(isRow) : [];
const sum = (items: Row[], field: string) => items.reduce((total, row) => total + Number(row[field]), 0);
const links = (row: Row) => Array.isArray(row.allocations) ? row.allocations.filter(isRow) : [];

describe('shared acceptance and settlement fixture chain', () => {
  it.each([13, 104])('keeps project %s, financial modules, accepted stages and receipts aligned', projectId => {
    const store = new DemoStore();
    const read = (path: string) => {
      const result = store.dispatch('GET', new URL(root + path, 'http://127.0.0.1'));
      expect(result.status).toBe(200);
      return result.body;
    };
    const summary = read('projects/' + projectId + '/settlement-summary') as Row;
    const invoices = pageRows(read('projects/' + projectId + '/settlement/invoices'));
    const receipts = pageRows(read('projects/' + projectId + '/settlement/receipts'));
    const batches = summary.batches as Row[];
    expect(invoices).toHaveLength(2);
    expect(receipts).toHaveLength(2);
    expect(Number(summary.accepted_amount)).toBe(sum(batches.filter(batch => batch.status === 'ACCEPTED'), 'amount'));
    expect(Number(summary.invoiced_amount)).toBe(sum(invoices, 'amount'));
    expect(Number(summary.received_amount)).toBe(sum(receipts, 'amount'));
    expect(Number(summary.outstanding_amount)).toBe(sum(invoices, 'amount') - sum(receipts, 'amount'));
    expect(summary.invoice_status).toBe('PENDING');
    expect(summary.receipt_status).toBe('PARTIAL');
    for (const invoice of invoices) {
      expect(read('settlement/invoices/' + invoice.id)).toMatchObject(invoice);
      expect(read('projects/' + projectId + '/settlement/invoices/' + invoice.id)).toMatchObject(invoice);
      expect(pageRows(read('settlement/invoices?project_id=' + projectId))).toContainEqual(invoice);
      expect(sum(links(invoice), 'amount')).toBe(Number(invoice.amount));
      const line = links(invoice)[0];
      const batch = batches.find(batch => batch.acceptance_id === line.batch_id)!;
      expect(batch.status).toBe('ACCEPTED');
      expect(line.acceptance_no).toBe(batch.acceptance_no);
      expect(String(batch.approved_at).slice(0, 10) <= String(invoice.issued_on)).toBe(true);
      expect(invoice.company_id).toBe(batch.company_id);
      expect(invoice.company_snapshot).toEqual(batch.company_snapshot);
      expect(invoice.can_reverse).toBe(false);
      expect(invoice.can_record_receipt).toBe(true);
    }
    const receivables = pageRows(read('settlement/receivables?project_id=' + projectId));
    expect(receivables).toHaveLength(2);
    for (const receipt of receipts) {
      expect(read('settlement/receipts/' + receipt.id)).toMatchObject(receipt);
      expect(pageRows(read('settlement/receipts?project_id=' + projectId))).toContainEqual(receipt);
      expect(receipt.cash_entry_id).toBeNull();
      expect(receipt.can_reverse).toBe(false);
      expect(receipt.can_allocate).toBe(false);
      expect(sum(links(receipt), 'amount')).toBe(Number(receipt.amount));
      for (const allocation of links(receipt)) {
        const due = receivables.find(item => item.id === allocation.receivable_id)!;
        expect(due).toBeDefined();
        expect(due.invoice_no).toBe(allocation.invoice_no);
        expect(Number(due.received_amount)).toBe(Number(allocation.amount));
      }
    }
    const requests = pageRows(read('billing-requests?project_id=' + projectId));
    expect(requests).toHaveLength(2);
    const matters = pageRows(read('projects/' + projectId + '/invoice-matters'));
    expect(matters).toHaveLength(2);
    const searchedMatters = pageRows(read('finance/invoice-matters?search=' + batches[0].project_code));
    expect(searchedMatters.map(matter => matter.source_id)).toEqual(matters.map(matter => matter.source_id));
    for (const request of requests) {
      expect(requests.filter(item => item.batch_id === request.batch_id)).toHaveLength(1);
      expect(matters.find(matter => matter.source_id === request.id)?.total_amount).toBe(request.amount);
      expect(pageRows(read('billing-requests?billing_request_id=' + request.id))).toHaveLength(1);
      expect(pageRows(read('billing-requests?billing_request_id=' + request.id))[0]).toMatchObject(request);
    }
  });

  it('recomputes all project projections from edited canonical receipts without restoring seed amounts', () => {
    const pages = structuredClone(fixed);
    const receipts = pageRows(pages[root + 'settlement/receipts']);
    const receipt = receipts.find(item => item.project_id === 13)!;
    receipt.amount = '9000.00';
    links(receipt)[0].amount = '9000.00';
    receipt.version = 2;
    refreshSettlementViews(pages);
    const firstInvoice = pageRows(pages[root + 'settlement/invoices']).find(item => item.project_id === 13)!;
    expect(firstInvoice.received_amount).toBe('9000.00');
    expect(firstInvoice.outstanding_amount).toBe('1000.00');
    expect(pageRows(pages[root + 'projects/13/settlement/receipts']).find(item => item.id === receipt.id)?.amount).toBe('9000.00');
    expect((pages[root + 'projects/13/settlement-summary'] as Row).received_amount).toBe('12000.00');
    expect((pages[root + 'settlement/invoices/' + firstInvoice.id] as Row).version).toBe(1);
  });

  it('keeps unstarted projects intentionally empty across all financial views', () => {
    const pages = structuredClone(fixed);
    const emptyProject = pageRows(pages[root + 'projects']).find(project => !['OPERATING', 'PAUSED', 'ACCEPTING', 'DELIVERY_COMPLETED', 'COMPLETED'].includes(String(project.status)))!;
    expect(emptyProject).toBeDefined();
    const path = root + 'projects/' + emptyProject.project_id;
    expect(pageRows(pages[path + '/settlement/invoices'])).toHaveLength(0);
    expect(pageRows(pages[path + '/settlement/receipts'])).toHaveLength(0);
    expect(pages[path + '/settlement-summary']).toMatchObject({ accepted_amount: '0.00', invoiced_amount: '0.00', received_amount: '0.00', invoice_status: 'NOT_APPLICABLE', receipt_status: 'NOT_APPLICABLE' });
  });
});
