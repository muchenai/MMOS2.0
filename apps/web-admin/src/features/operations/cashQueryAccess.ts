import type { FieldAccessMap } from '../../shared/finance/fieldAccess';
import type { CashEntriesQuery } from './cashApi';

/** Mirrors the journal's existing require_search prerequisites; never changes the cohort. */
export function canQueryCashEntries(query: CashEntriesQuery, access: FieldAccessMap | undefined): boolean {
  const fields: string[] = [];
  if (query.bank_account_id != null) fields.push('bank_account_id');
  if (query.date_from || query.date_to) fields.push('business_date');
  if (query.payer != null) fields.push('payer');
  if ((query.direction && query.direction !== 'all') || query.effective_only || query.category != null) fields.push('income', 'expense', 'status', 'is_opening');
  if (query.unallocated_only) fields.push('income', 'expense', 'allocation_amount', 'unallocated_amount', 'status', 'inclusion_state', 'is_opening');
  if (query.category != null) fields.push('category', 'allocation_amount', 'expense');
  return fields.every(key => access?.[key]?.read === 'full');
}
