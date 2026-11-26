import { cashCents, cashMoney } from '../src/features/operations/cashMoney';
import { allFields, isRow, type Row } from './contractSamples';

export type DemoInvoiceReceiptContext = {
  receiptId: number;
  cashEntryId: number;
  today: string;
  bankAccount?: Row;
};
export type DemoInvoiceReceiptResult =
  | { status: 200; invoice: Row; receipts: Row[]; cashEntry?: Row }
  | { status: 404 | 409 | 422; detail: string };

const fail = (status: 404 | 409 | 422, detail: string): DemoInvoiceReceiptResult => ({ status, detail });
const cents = (value: unknown) => typeof value === 'number' || typeof value === 'string' ? cashCents(String(value)) : null;
const positiveId = (value: unknown): value is number => typeof value === 'number' && Number.isSafeInteger(value) && value > 0;
function validDate(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
    && Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0, 10) === value;
}

/** Pure local transition matching operations/invoice_receipts.py. Persist all returned facts together. */
export function registerDemoInvoiceReceipt(invoice: Row, payload: Row, context: DemoInvoiceReceiptContext): DemoInvoiceReceiptResult {
  if (invoice.status !== 'ISSUED') return fail(404, '未找到可登记回款的发票');
  if (!positiveId(payload.version) || invoice.version !== payload.version) return fail(409, '发票回款已变更，请刷新后重试');
  const cumulative = cents(payload.cumulative_amount), maximum = cents(invoice.amount);
  if (cumulative === null) return fail(422, '累计回款应为非负金额且最多两位小数');
  if (maximum === null) return fail(409, '发票应收金额尚未核实，请刷新后重试');
  if (cumulative > maximum) return fail(422, '累计回款不得超过发票应收金额');
  if (!validDate(payload.received_on)) return fail(422, '请选择有效的实际到账日期');
  if (payload.received_on > context.today) return fail(422, '实际到账日期不能晚于今天');
  const payer = typeof payload.payer === 'string' ? payload.payer.trim() : '';
  const summary = payload.summary === undefined ? '发票回款' : typeof payload.summary === 'string' ? payload.summary.trim() : '';
  if (!payer || !summary || payer.length > 200 || summary.length > 1000) return fail(422, '请填写有效的付款人和摘要');
  if (typeof payload.idempotency_key !== 'string' || !payload.idempotency_key.trim()) return fail(422, '缺少本次回款请求标识');
  if (payload.bank_account_id != null && (!positiveId(payload.bank_account_id)
    || context.bankAccount?.id !== payload.bank_account_id || context.bankAccount?.is_active === false)) {
    return fail(422, '请选择有效的银行账户');
  }
  const lines = Array.isArray(invoice.allocations) ? invoice.allocations.filter(isRow) : [];
  if (!lines.length) return fail(404, '未找到可登记回款的发票');
  const targets = new Map<number, { line: Row; amount: bigint; previous: bigint; projectId: number }>();
  for (const line of lines) {
    const amount = cents(line.amount), previous = cents(line.received_amount);
    const projectId = line.project_id ?? invoice.project_id;
    if (!positiveId(line.receivable_id) || !positiveId(projectId) || amount === null || previous === null
      || previous > amount || targets.has(line.receivable_id)) return fail(409, '验收应收数据尚未核实，请刷新后重试');
    targets.set(line.receivable_id, { line, amount, previous, projectId });
  }
  if ([...targets.values()].reduce((sum, target) => sum + target.amount, 0n) !== maximum) return fail(404, '未找到完整的发票验收应收');
  const previous = [...targets.values()].reduce((sum, target) => sum + target.previous, 0n);
  if (cumulative < previous) return fail(409, '回款调减规则尚待后续交付，当前只能登记新增实际回款');
  if (!Array.isArray(payload.allocations) || payload.allocations.length > 100) return fail(422, '请填写有效的验收回款分配');
  const requested = new Map<number, bigint>();
  for (const input of payload.allocations) {
    if (!isRow(input) || !positiveId(input.receivable_id) || !targets.has(input.receivable_id)) return fail(422, '回款分项必须属于当前发票');
    if (requested.has(input.receivable_id)) return fail(422, '不能重复选择同一验收应收');
    const amount = cents(input.amount);
    if (amount === null || amount <= 0n) return fail(422, '验收分配金额必须大于零且最多两位小数');
    requested.set(input.receivable_id, amount);
  }
  if ([...requested.values()].reduce((sum, amount) => sum + amount, 0n) !== cumulative) return fail(422, '各验收累计分配合计必须等于整票累计回款');
  const deltas: { line: Row; projectId: number; amount: bigint }[] = [];
  for (const [id, target] of targets) {
    const next = requested.get(id) ?? 0n;
    if (next < target.previous) return fail(409, '本期不开放减少或转移已保存的验收回款分配');
    if (next > target.amount) return fail(422, '验收累计分配不得超过本条应收金额');
    if (next > target.previous) deltas.push({ line: target.line, projectId: target.projectId, amount: next - target.previous });
  }
  if (!deltas.length) return { status: 200, invoice, receipts: [] };
  const now = context.today + 'T12:00:00+08:00';
  const delta = cumulative - previous;
  const projects = new Map<number, typeof deltas>();
  for (const line of deltas) {
    const group = projects.get(line.projectId) ?? [];
    group.push(line);
    projects.set(line.projectId, group);
  }
  const receipts = [...projects].map(([projectId, parts], index): Row => {
    const id = context.receiptId + index;
    return { id, version: parts.length, project_id: projectId, project_name: parts[0].line.project_name ?? invoice.project_name,
      amount: cashMoney(parts.reduce((sum, part) => sum + part.amount, 0n)), currency: 'CNY',
      received_on: payload.received_on, reference: `CASH-${context.cashEntryId}-${projectId}`,
      cash_entry_id: context.cashEntryId, cash_amount: cashMoney(delta), source_kind: 'BANK_RECEIPT',
      unallocated_amount: '0.00', status: 'POSTED', can_reverse: false, can_allocate: false,
      reason: '', evidence_url: '', reversal_evidence_url: '', field_access: allFields,
      allocations: parts.map((part, partIndex) => ({ id: id * 100 + partIndex, version: 1, can_reverse: false,
        receivable_id: part.line.receivable_id, invoice_no: invoice.invoice_no, batch_title: part.line.batch_title,
        amount: cashMoney(part.amount), status: 'POSTED', reason: '', evidence_url: '', field_access: allFields })) };
  });
  const cashEntry: Row = {
    id: context.cashEntryId, version: 1, business_date: payload.received_on, payer, summary,
    income: cashMoney(delta), expense: '0.00', allocated_amount: cashMoney(delta), unallocated_amount: '0.00',
    purpose: 'BUSINESS', source_kind: 'INVOICE_LEDGER', status: 'ACTIVE', inclusion_state: 'POSTED', is_opening: false,
    bank_account_id: payload.bank_account_id ?? null, account_label: context.bankAccount?.account_name ?? null,
    balance: null, balance_before: null, account_balance: null, balance_status: 'UNKNOWN',
    allocation_status: 'linked', transaction_reference: 'DEMO-INVOICE-RECEIPT-' + context.cashEntryId,
    original_entry_id: null, replacement_entry_id: null, transfer_id: null, transfer_status: null,
    bank_import_batch_id: null, bank_import_row_id: null, recorded_actor: 10, recorded_actor_name: '陈宁',
    created_at: now, updated_at: now, history: [], remarks: '', field_access: allFields,
    can_correct: false, can_refund: false, can_repay: false, can_manage_transfer: false, can_review_history: true,
    allocations: deltas.map((part, index) => ({ id: `${context.cashEntryId}-${index}`, receivable_id: part.line.receivable_id,
      finance_approval_id: null, amount: cashMoney(part.amount), category: 'INVOICE', object_key: 'receivable/' + part.line.receivable_id,
      field_access: allFields, business: { kind: 'INVOICE', project_name: part.line.project_name ?? invoice.project_name,
        project_code: part.line.project_code ?? null, acceptance_no: part.line.acceptance_no ?? null,
        label: `${invoice.invoice_no} · ${part.line.batch_title}`, detail_path: '/invoices/' + invoice.id, field_access: allFields } })),
  };
  return { status: 200, receipts, cashEntry, invoice: { ...invoice, version: Number(invoice.version) + 1,
    received_amount: cashMoney(cumulative), outstanding_amount: cashMoney(maximum - cumulative),
    receipt_status: cumulative === maximum ? 'PAID' : 'PARTIAL',
    allocations: lines.map(line => ({ ...line, received_amount: cashMoney(requested.get(Number(line.receivable_id)) ?? 0n),
      outstanding_amount: cashMoney(cents(line.amount)! - (requested.get(Number(line.receivable_id)) ?? 0n)) })) } };
}
