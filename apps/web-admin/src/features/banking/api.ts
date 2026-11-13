import { erpApi } from '../../shared/api/client';
import { financialResponse } from '../../shared/finance/fieldAccess';
import { result, type Schema } from '../projects/api';

export type Bank = Schema['BankOut'];
export type BankAccount = Schema['BankAccountOut'];
export type BankBatch = Schema['BankImportOut'];
const base = '/api/v1/annotation-projects';
const bank = <T,>(promise: Promise<T>) => financialResponse(promise, 'bank');
const bankInstitution = <T,>(promise: Promise<T>) => financialResponse(promise, 'bank_institution');
const bankImport = <T,>(promise: Promise<T>) => financialResponse(promise, 'bank_import');
const bankTransfer = <T,>(promise: Promise<T>) => financialResponse(promise, 'bank_transfer');
export const bankingApi = {
  classifyLegacy: (entry_id: number, body: Schema["LegacyCashChannelInput"]) => result(erpApi.POST(`${base}/cash-journal/{entry_id}/legacy-channel`, { params: { path: { entry_id } }, body })),
  banks: async (signal?: AbortSignal) => {
    const first = await bankInstitution(result(erpApi.GET(`${base}/banks`, { params: { query: { offset: 0, limit: 100 } }, signal })));
    const items = [...first.items];
    while (items.length < first.count) { const next = await bankInstitution(result(erpApi.GET(`${base}/banks`, { params: { query: { offset: items.length, limit: 100 } }, signal }))); if (!next.items.length) break; items.push(...next.items); }
    return { ...first, items };
  },
  createBank: (body: Schema['BankInput']) => bankInstitution(result(erpApi.POST(`${base}/banks`, { body }))),
  patchBank: (bank_id: number, body: Schema['BankPatch']) => bankInstitution(result(erpApi.PATCH(`${base}/banks/{bank_id}`, { params: { path: { bank_id } }, body }))),
  accounts: (query: { bank_id?: number; status?: string; search?: string; offset?: number; limit?: number } = {}, signal?: AbortSignal) => bank(result(erpApi.GET(`${base}/bank-accounts`, { params: { query }, signal }))),
  accountOptions: async (query: { include_inactive?: boolean } = {}, signal?: AbortSignal) => {
    const first = await bank(result(erpApi.GET(`${base}/bank-account-options`, { params: { query: { ...query, offset: 0, limit: 100 } }, signal })));
    const items = [...first.items];
    while (items.length < first.count) { const next = await bank(result(erpApi.GET(`${base}/bank-account-options`, { params: { query: { ...query, offset: items.length, limit: 100 } }, signal }))); if (!next.items.length) break; items.push(...next.items); }
    return { ...first, items };
  },
  account: (account_id: number, signal?: AbortSignal) => bank(result(erpApi.GET(`${base}/bank-accounts/{account_id}`, { params: { path: { account_id } }, signal }))),
  createAccount: (body: Schema['BankAccountInput']) => bank(result(erpApi.POST(`${base}/bank-accounts`, { body }))),
  patchAccount: (account_id: number, body: Schema['BankAccountPatch']) => bank(result(erpApi.PATCH(`${base}/bank-accounts/{account_id}`, { params: { path: { account_id } }, body }))),
  opening: (account_id: number, body: Schema['BankOpeningInput']) => bank(result(erpApi.POST(`${base}/bank-accounts/{account_id}/opening`, { params: { path: { account_id } }, body }))),
  openingHistory: (account_id: number, signal?: AbortSignal) => bank(result(erpApi.GET(`${base}/bank-accounts/{account_id}/opening-history`, { params: { path: { account_id } }, signal }))),
  balances: (query: { date_from?: string; date_to?: string } = {}, signal?: AbortSignal) => bank(result(erpApi.GET(`${base}/bank-balances`, { params: { query }, signal }))),
  reconciliations: (account_id: number, signal?: AbortSignal) => bank(result(erpApi.GET(`${base}/bank-accounts/{account_id}/reconciliations`, { params: { path: { account_id } }, signal }))),
  reconcile: (account_id: number, body: Schema['BankReconciliationInput']) => bank(result(erpApi.POST(`${base}/bank-accounts/{account_id}/reconciliations`, { params: { path: { account_id } }, body }))),
  attribute: (entry_id: number, body: Schema['BankAttributionInput']) => result(erpApi.POST(`${base}/cash-journal/{entry_id}/bank-account`, { params: { path: { entry_id } }, body })),
  transfers: (query: { offset?: number; limit?: number } = {}, signal?: AbortSignal) => bankTransfer(result(erpApi.GET(`${base}/bank-transfers/candidates`, { params: { query }, signal }))),
  transfer: (body: Schema['BankTransferInput']) => bankTransfer(result(erpApi.POST(`${base}/bank-transfers`, { body }))),
  cancelTransfer: (transfer_id: number, body: Schema['BankCancelInput']) => bankTransfer(result(erpApi.POST(`${base}/bank-transfers/{transfer_id}/cancel`, { params: { path: { transfer_id } }, body }))),
  createTransferIntent: (body: Schema['BankTransferIntentInput']) => bankTransfer(result(erpApi.POST(`${base}/bank-transfers/intents`, { body }))),
  cancelTransferIntent: (intent_id: number, body: Schema['BankCancelInput']) => bankTransfer(result(erpApi.POST(`${base}/bank-transfers/intents/{intent_id}/cancel`, { params: { path: { intent_id } }, body }))),
  batches: (query: { account_id?: number; offset?: number; limit?: number } = {}, signal?: AbortSignal) => bankImport(result(erpApi.GET(`${base}/bank-imports`, { params: { query }, signal }))),
  batch: (batch_id: number, signal?: AbortSignal) => bankImport(result(erpApi.GET(`${base}/bank-imports/{batch_id}`, { params: { path: { batch_id } }, signal }))),
  preview: (input: { file: File; account_id: number; idempotency_key: string; confirm_account: boolean }) => bankImport(result(erpApi.POST(`${base}/bank-imports/preview`, { body: { ...input, file: input.file.name }, bodySerializer: () => { const form = new FormData(); form.append('file', input.file); form.append('account_id', String(input.account_id)); form.append('idempotency_key', input.idempotency_key); form.append('confirm_account', String(input.confirm_account)); return form; } }))),
  confirm: (batch_id: number, body: Schema['BankImportConfirm']) => bankImport(result(erpApi.POST(`${base}/bank-imports/{batch_id}/confirm`, { params: { path: { batch_id } }, body }))),
  cancelBatch: (batch_id: number, body: Schema['BankImportCancel']) => bankImport(result(erpApi.POST(`${base}/bank-imports/{batch_id}/cancel`, { params: { path: { batch_id } }, body }))),
  source: (batch_id: number) => result(erpApi.GET(`${base}/bank-imports/{batch_id}/source`, { params: { path: { batch_id } }, parseAs: 'blob' })),
};
