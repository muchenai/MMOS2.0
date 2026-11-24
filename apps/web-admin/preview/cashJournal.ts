import { cashCents, cashMoney } from '../src/features/operations/cashMoney';
import { isRow, readFields, type Row } from './contractSamples';

export const cashJournalPath = '/api/v1/annotation-projects/cash-journal';
export const cashOverviewPath = '/api/v1/annotation-projects/cash-overview';

function addAmount(totals: Map<string, bigint>, category: string, amount: bigint) {
  totals.set(category, (totals.get(category) ?? 0n) + amount);
}

function expenseCategories(row: Row, expense: bigint) {
  const categories = new Map<string, bigint>();
  if (expense === 0n) return categories;
  let remaining = expense;
  for (const part of Array.isArray(row.allocations) ? row.allocations : []) {
    const amount = isRow(part) ? cashCents(part.amount) : null;
    if (amount === null || amount > remaining) return new Map([['分配待核对', expense]]);
    if (amount === 0n) continue;
    const category = typeof part.category === 'string' ? part.category.trim() : '';
    addAmount(categories, category || (part.finance_approval_id ? '财务审批' : '已关联待分类'), amount);
    remaining -= amount;
  }
  if (remaining > 0n) addAmount(categories, '未关联支出', remaining);
  return categories;
}

function effectiveAmounts(row: Row): { income: bigint; expense: bigint } | string {
  if (row.status === 'VOIDED') return 'voided';
  if (row.is_opening) return 'opening';
  if (row.inclusion_state === 'PENDING_REVIEW') return 'pending_review';
  if (row.inclusion_state !== 'POSTED' || row.status !== 'ACTIVE') return 'excluded';
  if (row.transfer_status === 'ACTIVE' || row.transfer_status === 'PAIRED') return 'excluded';
  const date = row.business_date;
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date) ||
      !Number.isFinite(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date) return 'invalid_date';
  const income = cashCents(row.income), expense = cashCents(row.expense);
  if (income === null || expense === null) {
    return [row.income, row.expense].some(value => typeof value === 'string' && value.startsWith('-')) ? 'negative_amount' : 'invalid_amount';
  }
  if (income > 0n && expense > 0n) return 'both_directions';
  if (income === 0n && expense === 0n) return 'zero';
  return { income, expense };
}

// Read the full journal before the caller paginates the drill-down.
export function cashActivity(rows: unknown[], query: URLSearchParams, direction: string | null = null) {
  const from = query.get('date_from'), to = query.get('date_to'), payer = query.get('payer');
  const entries: Row[] = [];
  const exclusions: Row[] = [];
  const composition = new Map<string, bigint>();
  const selectedCategory = query.get('category');
  let totalIncome = 0n, totalExpense = 0n;
  for (const row of rows) {
    if (!isRow(row) || (payer && row.payer !== payer)) continue;
    const date = String(row.business_date ?? '');
    if ((from && date < from) || (to && date > to)) continue;
    const amounts = effectiveAmounts(row);
    if (typeof amounts === 'string') {
      exclusions.push({ id: row.id, reason: amounts, field_access: row.field_access });
      continue;
    }
    const { income, expense } = amounts;
    if ((direction === 'income' && income === 0n) || (direction === 'expense' && expense === 0n)) continue;
    const categories = expenseCategories(row, expense);
    if (selectedCategory) {
      const amount = categories.get(selectedCategory);
      if (amount === undefined) continue;
      entries.push({ ...row, selected_category_amount: cashMoney(amount) });
    } else {
      entries.push(row);
    }
    for (const [category, amount] of categories) addAmount(composition, category, amount);
    totalIncome += income;
    totalExpense += expense;
  }
  return { entries, totals: { income: cashMoney(totalIncome), expense: cashMoney(totalExpense),
    net: cashMoney(totalIncome - totalExpense), count: entries.length, exclusions,
    composition: [...composition].map(([category, amount]) => ({
      category, amount: cashMoney(amount), field_access: readFields.cash_overview,
    })) } };
}
