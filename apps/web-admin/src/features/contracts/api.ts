import { projectFinancialResponse } from "../../shared/finance/fieldAccess";
import { createErpApiClient } from '@mmos/api-client';
import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { isUserRecentlyActive } from '../../shared/api/userActivity';
import { ApiError, result, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

const contractReader = createErpApiClient({
  getCsrfToken: csrfCookie,
  isUserActive: isUserRecentlyActive,
});

export type ContractFilterKind = 'contract_type' | 'status';

async function read<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
  signal: AbortSignal,
): Promise<T> {
  try {
    return await result(promise, false);
  } catch (error) {
    if (!signal.aborted && error instanceof ApiError && error.status === 401) {
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }
    if (!signal.aborted && error instanceof ApiError && error.status === 403) {
      // This response was current when accepted. Denial may unmount its reader
      // before the queued notification runs; the confirmed event still matters.
      window.setTimeout(() => {
        window.dispatchEvent(new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: 'access-denied' } }));
      }, 0);
    }
    throw error;
  }
}

export const contractsApi = {
  list: (query: Schema['ContractQuery'], signal: AbortSignal) =>
    read(contractReader.GET('/api/v1/annotation-projects/contracts', { params: { query }, signal }), signal).then(value => projectFinancialResponse("contract", value)),
  filterOptions: (kind: ContractFilterKind, query: Schema['ContractFilterQuery'], signal: AbortSignal) =>
    read(contractReader.GET('/api/v1/annotation-projects/contracts/filter-options/{kind}', {
      params: { path: { kind }, query }, signal,
    }), signal),
  // Totals neither deny the ledger nor refresh permissions; a withheld count comes back as null.
  summary: async (signal: AbortSignal) => {
    try {
      return await result(contractReader.GET('/api/v1/annotation-projects/contracts/summary', { signal }), false);
    } catch (error) {
      if (!signal.aborted && error instanceof ApiError && error.status === 401) {
        window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
      }
      throw error;
    }
  },
  detail: (contract_id: number, signal: AbortSignal) =>
    read(contractReader.GET('/api/v1/annotation-projects/contracts/{contract_id}', {
      params: { path: { contract_id } }, signal,
    }), signal).then(value => projectFinancialResponse("contract", value)),
  retryAttachment: (contract_id: number, attachment_id: number, signal: AbortSignal) =>
    read(contractReader.POST('/api/v1/annotation-projects/contracts/{contract_id}/attachments/{attachment_id}/retry', {
      params: { path: { contract_id, attachment_id } }, signal,
    }), signal),
  companies: (signal: AbortSignal) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/companies', { signal }), signal),
  sources: (signal: AbortSignal, offset: number) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources', {
      params: { query: { offset, limit: 20 } }, signal,
    }), signal),
  preset: (signal: AbortSignal) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/preset', { signal }), signal),
  syncOptions: (signal: AbortSignal, offset: number) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/sync-options', {
      params: { query: { offset, limit: 20 } }, signal,
    }), signal),
  retryOptions: (signal: AbortSignal, offset: number) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/retry-options', {
      params: { query: { offset, limit: 20 } }, signal,
    }), signal),
  historySources: (signal: AbortSignal, offset: number) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/history', {
      params: { query: { offset, limit: 20 } }, signal,
    }), signal),
  history: (source_id: number, signal: AbortSignal, offset: number) =>
    read(contractReader.GET('/api/v1/integrations/contract-sources/{source_id}/history', {
      params: { path: { source_id }, query: { offset, limit: 20 } }, signal,
    }), signal),
  create: (body: Schema['ContractSourceInput']) =>
    result(erpApi.POST('/api/v1/integrations/contract-sources', { body })),
  remove: (source_id: number, body: Schema['ContractSourceDeleteInput']) =>
    result(erpApi.POST('/api/v1/integrations/contract-sources/{source_id}/delete', {
      params: { path: { source_id } }, body,
    })),
  configure: (source_id: number, body: Schema['ContractConfigInput']) =>
    result(erpApi.PUT('/api/v1/integrations/contract-sources/{source_id}', {
      params: { path: { source_id } }, body,
    })),
  sync: (source_id: number, idempotency_key: string) =>
    result(erpApi.POST('/api/v1/integrations/contract-sources/{source_id}/sync', {
      params: { path: { source_id } }, body: { idempotency_key },
    })),
  retry: (job_id: string, idempotency_key: string) =>
    result(erpApi.POST('/api/v1/integrations/contract-sources/jobs/{job_id}/retry', {
      params: { path: { job_id } }, body: { idempotency_key },
    })),
};
