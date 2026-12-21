import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

export const MAX_BATCH_PEOPLE = 100;

export function parseSingleColumnPaste(
  rawText: string,
  expectedCount: number,
): { ok: true; values: string[] } | { ok: false; error: string } {
  const normalized = rawText.replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  if (!normalized) {
    return { ok: false, error: '请先粘贴单列内容' };
  }
  // Remove a single trailing newline produced by Excel row copy
  const trimmedTrailing = normalized.endsWith('\n') ? normalized.slice(0, -1) : normalized;
  const lines = trimmedTrailing.split('\n');
  if (lines.some(line => line.includes('\t'))) {
    return {
      ok: false,
      error: '检测到多列粘贴（含制表符 Tab），仅支持从 Excel 复制单列内容',
    };
  }
  if (lines.length !== expectedCount) {
    return {
      ok: false,
      error: `粘贴行数（${lines.length} 行）与目标人数（${expectedCount} 人）不一致，请核对后再应用`,
    };
  }
  return { ok: true, values: lines.map(line => line.trim()) };
}

export type ContractBatchTemplateOption = Schema['ContractBatchTemplateOptionOut'];
export type ContractBatchTemplateOptionsOut = Schema['ContractBatchTemplateOptionsOut'];
export type ContractBatchItemInput = Schema['ContractBatchItemIn'];
export type ContractBatchPreflightBody = Schema['ContractBatchPreflightIn'];
export type ContractBatchPreflightOut = Schema['ContractBatchPreflightOut'];
export type ContractBatchPreflightItem = Schema['ContractBatchPreflightItemOut'];
export type ContractBatchFieldMeta = Schema['ContractBatchFieldMetaOut'];
export type ContractBatchPreviewPdfBody = Schema['ContractBatchPreviewPdfIn'];
export type ContractBatchDispatchBody = Schema['ContractBatchDispatchIn'];
export type ContractDispatchBatchList = Schema['ContractDispatchBatchListOut'];
export type ContractDispatchBatchSummary = Schema['ContractDispatchBatchSummaryOut'];
export type ContractDispatchBatchDetail = Schema['ContractDispatchBatchDetailOut'];
export type ContractDispatchBatchItem = Schema['ContractDispatchBatchItemOut'];
export type ExternalFadadaClaimBody = Schema['ExternalFadadaClaimIn'];
export type ExternalFadadaClaimOut = Schema['ExternalFadadaClaimOut'];
export type ContractSigningUrlOut = Schema['ContractSigningUrlOut'];
export type ResolveBatchPeopleBody = Schema['ResolveBatchPeopleIn'];
export type ResolveBatchPeopleOut = Schema['ResolveBatchPeopleOut'];
export type ResolvedBatchPerson = Schema['ResolvedBatchPersonOut'];

function handleAuthEvents(status: number, signal?: AbortSignal) {
  if (signal?.aborted) return;
  if (status === 401) {
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
  } else if (status === 403) {
    window.setTimeout(() => {
      window.dispatchEvent(
        new CustomEvent(PERMISSIONS_CHANGED_EVENT, { detail: { reason: 'access-denied' } }),
      );
    }, 0);
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === 'string' && data.detail.trim()) return data.detail;
    if (Array.isArray(data?.detail) && data.detail.length) {
      return data.detail
        .map((item: { msg?: string }) => item?.msg || JSON.stringify(item))
        .join('；');
    }
  } catch {
    // ignore json parse failure
  }
  return `请求失败（HTTP ${response.status}）`;
}

export const contractDispatchApi = {
  listTemplateOptions: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/contract-batches/template-options', { signal })),

  preflight: (body: ContractBatchPreflightBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-batches/preflight', { body, signal })),

  previewPdf: async (
    body: ContractBatchPreviewPdfBody,
    signal?: AbortSignal,
  ): Promise<{
    blob: Blob;
    pages: number;
    fingerprint: string;
    samplePersonId: number | null;
    sampleItemKey: string;
  }> => {
    const token = csrfCookie();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['X-CSRFToken'] = token;
    const response = await fetch('/api/v1/hr/contract-batches/preview-pdf', {
      method: 'POST',
      credentials: 'same-origin',
      headers,
      body: JSON.stringify(body),
      signal,
    });
    if (!response.ok) {
      handleAuthEvents(response.status, signal);
      throw new ApiError(response.status, await parseErrorDetail(response));
    }
    const blob = await response.blob();
    const pages = Number(response.headers.get('X-MMOS-Pdf-Pages') ?? '1') || 1;
    const fingerprint = response.headers.get('X-MMOS-Preview-Fingerprint') ?? '';
    const samplePidRaw = response.headers.get('X-MMOS-Sample-Person-Id');
    const samplePersonId = samplePidRaw ? Number(samplePidRaw) : null;
    const sampleItemKey = response.headers.get('X-MMOS-Sample-Item-Key') ?? '';
    return { blob, pages, fingerprint, samplePersonId, sampleItemKey };
  },

  dispatch: (body: ContractBatchDispatchBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-batches/dispatch', { body, signal })),

  listBatches: (
    query: { entry_source?: string; offset?: number; limit?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-batches', {
        params: { query },
        signal,
      }),
    ),

  getBatchDetail: (
    batch_id: number,
    query?: { item_status?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-batches/{batch_id}', {
        params: { path: { batch_id }, query },
        signal,
      }),
    ),

  claimExternalFadada: (body: ExternalFadadaClaimBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contracts/claim-external-fadada', { body, signal })),

  getSigningUrl: (contract_id: number, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contracts/{contract_id}/signing-url', {
        params: { path: { contract_id } },
        signal,
      }),
    ),

  resolvePeople: (body: ResolveBatchPeopleBody, signal?: AbortSignal) =>
    result(erpApi.POST('/api/v1/hr/contract-batches/resolve-people', { body, signal })),
};
