import { canReadField } from '../../shared/finance/fieldAccess';
import { approvalMoney } from '../finance-approvals/compactColumns';
import type { Schema } from '../projects/api';

type RecordRow = Schema['SettlementRecordOut'];

export function hasUnapprovedConclusion(row: RecordRow) {
  return row.field_access?.conclusion?.read === 'full' && Boolean(row.conclusion) && row.conclusion !== 'APPROVED';
}

export function paymentMoney(row: RecordRow, field: 'approved_amount' | 'paid_amount' | 'unpaid_amount') {
  if (!canReadField(row.field_access, field)) return '无权限';
  if (hasUnapprovedConclusion(row) && (field !== 'paid_amount' || Number(row.paid_amount) === 0)) return '—';
  return approvalMoney(row, field);
}
