import { allFields, isRow, type Row } from './contractSamples';
import { acceptanceSummary, canStartAcceptance } from './acceptanceFixtures';

const root = '/api/v1/annotation-projects/';
type Project = { project_id: number; project_code: string; project_name: string; customer_name: string; pm_name: string; status: string; started_on: string; ended_on: string };
type Pages = Record<string, unknown>;
const rows = (page: unknown): Row[] => isRow(page) && Array.isArray(page.items) ? page.items.filter(isRow) : [];
const money = (amount: number) => amount.toFixed(2);
const number = (value: unknown) => Number(value ?? 0);
const total = (items: Row[], field: string) => items.reduce((sum, item) => sum + number(item[field]), 0);
const setPage = (pages: Pages, path: string, items: Row[]) => { pages[path] = { count: items.length, items, field_access: allFields }; };
const allocations = (row: Row) => Array.isArray(row.allocations) ? row.allocations.filter(isRow) : [];
const invoiceState = (amount: number, invoiced: number) => !amount ? 'NOT_APPLICABLE' : !invoiced ? 'UNINVOICED' : invoiced < amount ? 'PARTIAL' : 'INVOICED';
const receiptState = (amount: number, received: number) => !amount ? 'NOT_APPLICABLE' : !received ? 'UNPAID' : received < amount ? 'PARTIAL' : 'PAID';

/** One project ledger is shared by the project tab and the existing financial modules. */
export function seedProjectSettlement(pages: Pages, project: Project, batches: Row[]) {
  const projectPath = root + 'projects/' + project.project_id;
  const invoices: Row[] = [];
  const receipts: Row[] = [];
  const accepted = batches.filter(batch => batch.status === 'ACCEPTED');
  for (const [index, batch] of accepted.entries()) {
    const id = 300000 + project.project_id * 10 + index;
    const invoiceAmount = Math.round(number(batch.amount) * 100 * (index ? 0.5 : 1)) / 100;
    const receivedAmount = Math.round(invoiceAmount * 100 * 0.75) / 100;
    const invoiceNo = 'DEMO-INV-' + project.project_code + '-' + (index + 1);
    const issuedOn = index ? '2026-11-18' : '2026-11-16';
    const customerFullName = project.customer_name + '有限公司';
    const company = { short_name: project.customer_name, full_name: customerFullName };
    const line = {
      id: id * 10 + 1, receivable_id: id * 10 + 2, batch_id: batch.acceptance_id,
      batch_title: batch.title, acceptance_no: batch.acceptance_no, project_id: project.project_id,
      project_code: project.project_code, project_name: project.project_name, pm_name: project.pm_name,
      parent_project_name: '', previous_pm_name: '', mentor_pm_name: '',
      project_started_on: project.started_on, project_ended_on: project.ended_on,
      period_start: batch.period_start, period_end: batch.period_end, is_final: batch.is_final,
      approved_at: batch.approved_at, quantity_description: batch.quantity_description,
      customer_full_name: customerFullName, invoice_project_name: project.project_name,
      taxpayer_id: 'DEMO-TAX-' + project.project_id, tax_classification_code: 'DEMO-SERVICE',
      acceptance_file_id: batch.acceptance_file_id, evidence_file_id: batch.evidence_file_id,
      acceptance_url: batch.acceptance_url, ocr_remark: '本地模拟票据，按阶段验收金额分批开票。',
      amount: money(invoiceAmount), received_amount: money(receivedAmount),
      outstanding_amount: money(invoiceAmount - receivedAmount), due_date: '2026-12-20', field_access: allFields,
    };
    invoices.push({ id, version: 1, project_id: project.project_id, project_name: project.project_name,
      amount: money(invoiceAmount), invoice_no: invoiceNo, issued_on: issuedOn, status: 'ISSUED',
      currency: 'CNY', company_id: batch.company_id ?? null, company_snapshot: batch.company_snapshot ?? company,
      invoice_file_id: 1, invoice_file_name: invoiceNo + '.pdf', evidence_url: '/api/v1/integrations/files/1/preview',
      group_id: null, billing_application_id: null, invoice_type: '增值税专用发票',
      invoice_serial_number: 'DEMO-SERIAL-' + id, quantity: null, unit_price: null,
      unit_price_source: '', is_tax_inclusive: true, tax_rate: '6.00',
      net_amount: money(invoiceAmount / 1.06), tax_amount: money(invoiceAmount - invoiceAmount / 1.06),
      confirmed_at: issuedOn + 'T09:30:00+08:00', confirmed_by_name: '陈宁',
      receipt_status: 'PARTIAL', received_amount: money(receivedAmount), outstanding_amount: money(invoiceAmount - receivedAmount),
      can_reverse: false, can_record_receipt: true, can_view_receipts: true,
      reason: '', reversal_evidence_url: '', field_access: allFields, allocations: [line] });
    receipts.push({ id: 400000 + project.project_id * 10 + index, version: 1,
      project_id: project.project_id, project_name: project.project_name, amount: money(receivedAmount),
      currency: 'CNY', reference: 'DEMO-RCP-' + project.project_code + '-' + (index + 1),
      received_on: index ? '2026-11-23' : '2026-11-19', status: 'POSTED', source_kind: 'BANK_RECEIPT',
      // Historical standalone receipts have no fabricated cash-journal relationship.
      cash_entry_id: null, cash_amount: null, unallocated_amount: '0.00',
      evidence_url: '/api/v1/integrations/files/1/preview', reason: '', reversal_evidence_url: '',
      can_reverse: false, can_allocate: false, field_access: allFields,
      allocations: [{ id: id * 10 + 3, version: 1, can_reverse: false,
        receivable_id: line.receivable_id, invoice_no: invoiceNo, batch_title: batch.title,
        amount: money(receivedAmount), status: 'POSTED', reason: '',
        evidence_url: '/api/v1/integrations/files/1/preview', field_access: allFields }] });
  }
  setPage(pages, projectPath + '/settlement/invoices', invoices);
  setPage(pages, projectPath + '/settlement/receipts', receipts);
  pages[projectPath + '/settlement-summary'] = { project_id: project.project_id, project_status: project.status,
    project_version: 1, can_view_finance: true, can_create_acceptance: canStartAcceptance(project), batches,
    lifecycle_actions: [], acceptance_summary: acceptanceSummary(batches as Parameters<typeof acceptanceSummary>[0]),
    invoice_status: invoiceState(total(accepted, 'amount'), total(invoices, 'amount')),
    receipt_status: receiptState(total(invoices, 'amount'), total(receipts, 'amount')),
    accepted_amount: money(total(accepted, 'amount')), invoiced_amount: money(total(invoices, 'amount')),
    received_amount: money(total(receipts, 'amount')), outstanding_amount: money(total(invoices, 'amount') - total(receipts, 'amount')),
    overdue_amount: '0.00', unallocated_amount: '0.00', currency: 'CNY', quotation_adjustment_pending: false };
}

export function finalizeSettlementLists(pages: Pages, projects: Project[]) {
  for (const resource of ['invoices', 'receipts']) {
    const records = projects.flatMap(project => rows(pages[root + 'projects/' + project.project_id + '/settlement/' + resource]));
    setPage(pages, root + 'settlement/' + resource, records);
  }
  refreshSettlementViews(pages);
}

/** Rebuild projections from current canonical lists after a local financial mutation. */
export function refreshSettlementViews(pages: Pages) {
  const projects = rows(pages[root + 'projects']);
  const invoices = rows(pages[root + 'settlement/invoices']);
  const receipts = rows(pages[root + 'settlement/receipts']);
  const acceptances = rows(pages[root + 'acceptances']);
  const receivables: Row[] = [];
  const requests: Row[] = [];
  const matters: Row[] = [];
  for (const invoice of invoices) {
    const active = invoice.status === 'ISSUED';
    for (const line of allocations(invoice)) {
      const received = receipts.filter(receipt => receipt.status === 'POSTED').reduce((sum, receipt) => sum
        + total(allocations(receipt).filter(part => part.status !== 'REVERSED' && part.receivable_id === line.receivable_id), 'amount'), 0);
      line.received_amount = money(active ? received : 0);
      line.outstanding_amount = money(active ? number(line.amount) - received : 0);
      if (active) receivables.push({ id: line.receivable_id, project_id: invoice.project_id,
        project_name: invoice.project_name, invoice_id: invoice.id, invoice_no: invoice.invoice_no,
        batch_id: line.batch_id, batch_title: line.batch_title, currency: 'CNY', amount: line.amount,
        received_amount: line.received_amount, outstanding_amount: line.outstanding_amount,
        due_date: line.due_date, is_overdue: false, overdue_amount: '0.00', field_access: allFields });
    }
    invoice.received_amount = money(total(allocations(invoice), 'received_amount'));
    invoice.outstanding_amount = money(total(allocations(invoice), 'outstanding_amount'));
    invoice.receipt_status = receiptState(active ? number(invoice.amount) : 0, number(invoice.received_amount));
    invoice.can_reverse = active && number(invoice.received_amount) === 0;
    invoice.can_record_receipt = active && allocations(invoice).length > 0;
    pages[root + 'settlement/invoices/' + invoice.id] = invoice;
  }
  for (const receipt of receipts) pages[root + 'settlement/receipts/' + receipt.id] = receipt;
  for (const project of projects) {
    const path = root + 'projects/' + project.project_id;
    const previous = isRow(pages[path + '/settlement-summary']) ? pages[path + '/settlement-summary'] as Row : {};
    const batches = acceptances.filter(batch => batch.project_id === project.project_id);
    const projectInvoices = invoices.filter(invoice => invoice.project_id === project.project_id);
    const projectReceipts = receipts.filter(receipt => receipt.project_id === project.project_id);
    const activeInvoices = projectInvoices.filter(invoice => invoice.status === 'ISSUED');
    const activeReceipts = projectReceipts.filter(receipt => receipt.status === 'POSTED');
    const projectReceivables = receivables.filter(item => item.project_id === project.project_id);
    for (const batch of batches) {
      const accepted = batch.status === 'ACCEPTED';
      const linked = activeInvoices.flatMap(allocations).filter(line => line.batch_id === batch.acceptance_id);
      const billed = total(linked, 'amount');
      const received = total(linked, 'received_amount');
      const complete = accepted && billed === number(batch.amount);
      const batchInvoiceStatus = accepted ? complete ? 'COMPLETED' : billed ? 'PARTIAL' : 'PENDING' : billed ? 'PARTIAL' : 'NOT_APPLICABLE';
      Object.assign(batch, { invoiced_amount: money(billed), received_amount: money(received),
        outstanding_amount: money(billed - received), overdue_amount: '0.00',
        billing_request_status: accepted ? complete ? 'COMPLETED' : 'PENDING' : null,
        invoice_status: batchInvoiceStatus,
        receipt_status: receiptState(billed, received) });
      pages[root + 'acceptances/' + batch.acceptance_id] = batch;
      if (!accepted) continue;
      const id = 500000 + number(batch.acceptance_id);
      const lastInvoice = activeInvoices.filter(invoice => allocations(invoice).some(line => line.batch_id === batch.acceptance_id))
        .sort((left, right) => String(right.issued_on).localeCompare(String(left.issued_on)))[0];
      const member = { billing_request_id: id, batch_id: batch.acceptance_id, project_id: project.project_id,
        acceptance_no: batch.acceptance_no, project_name: project.project_name, project_code: project.project_code,
        customer_name: project.customer_name, customer_full_name: String(project.customer_name) + '有限公司',
        company_id: batch.company_id ?? null,
        company_snapshot: batch.company_snapshot ?? { short_name: project.customer_name, full_name: String(project.customer_name) + '有限公司' },
        invoice_project_name: project.project_name, pm_name: project.pm_name, amount: batch.amount,
        current_target_amount: batch.amount, status: complete ? 'COMPLETED' : 'PENDING',
        payment_terms_days: 30, taxpayer_id: 'DEMO-TAX-' + project.project_id,
        tax_classification_code: 'DEMO-SERVICE', invoice_type: '增值税专用发票', invoice_serial_number: '',
        is_tax_inclusive: true, tax_rate: '6.00', quantity: null, unit_price: null,
        ocr_remark: '', field_access: allFields, company_current_status: 'ACTIVE' };
      const source = isRow(batch.source) ? batch.source : {};
      const request: Row = { ...member, id, customer_id: source.customer_id ?? project.customer_id ?? null,
        project_id: project.project_id, period_start: batch.period_start,
        period_end: batch.period_end, is_final: batch.is_final, approved_at: batch.approved_at,
        created_at: batch.approved_at ?? batch.created_at,
        completed_at: complete && lastInvoice ? lastInvoice.confirmed_at ?? lastInvoice.issued_on + 'T09:30:00+08:00' : null,
        can_complete_zero: false, evidence_file_id: batch.evidence_file_id,
        invoice_status: complete ? 'COMPLETED' : billed ? 'PARTIAL' : 'PENDING',
        receipt_status: batch.receipt_status, invoice_facts: member };
      requests.push(request);
      pages[path + '/billing-requests/' + id] = request;
      matters.push({ key: 'REQUEST:' + id, source_type: 'REQUEST', source_id: id,
        target_url: '/invoices/requests/' + id, status: complete ? 'COMPLETED' : billed ? 'PROCESSING' : 'PENDING',
        source_status: request.invoice_status, total_amount: batch.amount, customer_name: project.customer_name,
        company_id: member.company_id, company_snapshot: member.company_snapshot,
        created_at: request.created_at, members: [member], field_access: allFields });
    }
    const accepted = batches.filter(batch => batch.status === 'ACCEPTED');
    const acceptedAmount = total(accepted, 'amount');
    const invoicedAmount = total(activeInvoices, 'amount');
    const receivedAmount = total(projectReceivables, 'received_amount');
    const summary = { ...previous, project_id: project.project_id, project_status: project.status,
      project_version: project.version ?? 1, batches, can_view_finance: true, can_create_acceptance: canStartAcceptance({ ...project, ...(isRow(pages[path]) ? pages[path] as Row : {}) }),
      acceptance_summary: acceptanceSummary(batches as Parameters<typeof acceptanceSummary>[0]),
      accepted_amount: money(acceptedAmount), invoiced_amount: money(invoicedAmount),
      received_amount: money(receivedAmount), outstanding_amount: money(invoicedAmount - receivedAmount),
      overdue_amount: '0.00', unallocated_amount: money(total(activeReceipts, 'unallocated_amount')),
      invoice_status: accepted.some(batch => batch.billing_request_status === 'PENDING') ? 'PENDING'
        : accepted.length ? 'COMPLETED' : invoicedAmount ? 'PARTIAL' : 'NOT_APPLICABLE',
      receipt_status: receiptState(invoicedAmount, receivedAmount),
      lifecycle_actions: previous.lifecycle_actions ?? [], currency: 'CNY' };
    pages[path + '/settlement-summary'] = summary;
    Object.assign(project, { acceptance_summary: summary.acceptance_summary, invoice_status: summary.invoice_status, receipt_status: summary.receipt_status });
    if (isRow(pages[path])) Object.assign(pages[path] as Row, { acceptance_summary: summary.acceptance_summary, invoice_status: summary.invoice_status, receipt_status: summary.receipt_status });
    for (const [resource, records] of Object.entries({ invoices: projectInvoices, receipts: projectReceipts, receivables: projectReceivables })) {
      setPage(pages, path + '/settlement/' + resource, records);
      for (const record of records) pages[path + '/settlement/' + resource + '/' + record.id] = record;
    }
    setPage(pages, path + '/billing-requests', requests.filter(request => request.project_id === project.project_id));
    setPage(pages, path + '/invoice-matters', matters.filter(matter => matter.members && (matter.members as Row[]).some(member => member.project_code === project.project_code)));
  }
  setPage(pages, root + 'settlement/receivables', receivables);
  setPage(pages, root + 'billing-requests', requests);
  setPage(pages, root + 'finance/invoice-matters', matters);
  setPage(pages, root + 'settlement/invoice-options', acceptances.filter(batch => batch.status === 'ACCEPTED' && number(batch.amount) > number(batch.invoiced_amount)).map(batch => ({ ...batch, id: batch.acceptance_id, available_amount: money(number(batch.amount) - number(batch.invoiced_amount)), field_access: allFields })));
  setPage(pages, root + 'settlement/allocation-options', receivables.filter(item => number(item.outstanding_amount) > 0).map(item => ({ ...item, label: item.invoice_no + ' · ' + item.batch_title })));
}
