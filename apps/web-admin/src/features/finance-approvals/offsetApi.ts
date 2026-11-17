import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';

export const expenseLoanOffsetApi = {
  detail: (expense_id: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/expense-loan-offsets/{expense_id}', { params: { path: { expense_id } }, signal })),
  candidates: (expense_id: number, offset: number, signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/expense-loan-offsets/{expense_id}/candidates', { params: { path: { expense_id }, query: { offset, limit: 20 } }, signal })),
  create: (expense_id: number, body: Schema['ExpenseLoanOffsetCreate']) => result(erpApi.POST('/api/v1/annotation-projects/expense-loan-offsets/{expense_id}', { params: { path: { expense_id } }, body })),
  reverse: (expense_id: number, offset_id: number, body: Schema['ExpenseLoanOffsetReverse']) => result(erpApi.POST('/api/v1/annotation-projects/expense-loan-offsets/{expense_id}/{offset_id}/reverse', { params: { path: { expense_id, offset_id } }, body })),
};
