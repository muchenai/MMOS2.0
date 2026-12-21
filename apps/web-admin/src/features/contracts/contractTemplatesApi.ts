import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

export type ContractVariableCatalog = Schema['ContractVariableCatalogOut'];
export type ContractTemplatePage = Schema['ContractTemplatePageOut'];
export type ContractTemplateItem = Schema['ContractTemplateItemOut'];
export type ContractTemplateDetail = Schema['ContractTemplateDetailOut'];
export type ContractTemplateVersion = Schema['ContractTemplateVersionOut'];
export type ContractTemplateUpdateBody = Schema['ContractTemplateUpdateIn'];
export type ContractDispatchRuleList = Schema['ContractDispatchRuleListOut'];
export type ContractDispatchRuleItem = Schema['ContractDispatchRuleOut'];
export type ContractDispatchRuleCreateBody = Schema['ContractDispatchRuleCreateIn'];
export type ContractDispatchRuleUpdateBody = Schema['ContractDispatchRuleUpdateIn'];
export type ContractDispatchRuleSimulateBody = Schema['ContractDispatchRuleSimulateIn'];
export type ContractDispatchRuleSimulateOut = Schema['ContractDispatchRuleSimulateOut'];
export type ContractSigningEntityList = Schema['ContractSigningEntityListOut'];
export type ContractSigningEntityItem = Schema['ContractSigningEntityOut'];
export type ContractSigningEntityCreateBody = Schema['ContractSigningEntityCreateIn'];
export type ContractSigningEntityUpdateBody = Schema['ContractSigningEntityUpdateIn'];
export type ContractSigningEntityVerifyOut = Schema['ContractSigningEntityVerifyOut'];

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

async function postFormData<T>(url: string, formData: FormData): Promise<T> {
  const token = csrfCookie();
  const headers: Record<string, string> = {};
  if (token) headers['X-CSRFToken'] = token;
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers,
    body: formData,
  });
  if (!response.ok) {
    handleAuthEvents(response.status);
    throw new ApiError(response.status, await parseErrorDetail(response));
  }
  return (await response.json()) as T;
}

export const contractTemplatesApi = {
  variables: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/contract-templates/variables', { signal })),

  listTemplates: (
    query: {
      status?: string;
      contract_type?: string;
      keyword?: string;
      page?: number;
      page_size?: number;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-templates', {
        params: { query },
        signal,
      }),
    ),

  getTemplate: (template_id: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/hr/contract-templates/{template_id}', {
        params: { path: { template_id } },
        signal,
      }),
    ),

  createTemplate: (formData: FormData) =>
    postFormData<ContractTemplateDetail>('/api/v1/hr/contract-templates', formData),

  updateTemplate: (template_id: number, body: ContractTemplateUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/contract-templates/{template_id}', {
        params: { path: { template_id } },
        body,
      }),
    ),

  uploadVersion: (template_id: number, formData: FormData) =>
    postFormData<ContractTemplateDetail>(
      `/api/v1/hr/contract-templates/${template_id}/versions`,
      formData,
    ),

  versionDownloadPath: (template_id: number, version_id: number) =>
    `/api/v1/hr/contract-templates/${template_id}/versions/${version_id}/download`,

  previewPdf: async (
    template_id: number,
    version_id: number,
    body?: { person_id?: number; field_overrides?: Record<string, string> },
  ): Promise<{ blob: Blob; pages: number; cacheHit: boolean }> => {
    const token = csrfCookie();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['X-CSRFToken'] = token;
    const response = await fetch(
      `/api/v1/hr/contract-templates/${template_id}/versions/${version_id}/preview-pdf`,
      {
        method: 'POST',
        credentials: 'same-origin',
        headers,
        body: JSON.stringify(body ?? {}),
      },
    );
    if (!response.ok) {
      handleAuthEvents(response.status);
      throw new ApiError(response.status, await parseErrorDetail(response));
    }
    const blob = await response.blob();
    const pages = Number(response.headers.get('X-MMOS-Pdf-Pages') || '0');
    const cacheHit = response.headers.get('X-MMOS-Pdf-Cache-Hit') === '1';
    return { blob, pages, cacheHit };
  },

  listRules: (
    query?: { scene?: string; is_enabled?: boolean; template_id?: number },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/contract-dispatch-rules', {
        params: { query },
        signal,
      }),
    ),

  createRule: (body: ContractDispatchRuleCreateBody) =>
    result(erpApi.POST('/api/v1/hr/contract-dispatch-rules', { body })),

  updateRule: (rule_id: number, body: ContractDispatchRuleUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/contract-dispatch-rules/{rule_id}', {
        params: { path: { rule_id } },
        body,
      }),
    ),

  toggleRule: (rule_id: number, body: { is_enabled: boolean; reason?: string }) =>
    result(
      erpApi.POST('/api/v1/hr/contract-dispatch-rules/{rule_id}/toggle', {
        params: { path: { rule_id } },
        body: { is_enabled: body.is_enabled, reason: body.reason ?? '' },
      }),
    ),

  simulateRule: (body: ContractDispatchRuleSimulateBody) =>
    result(erpApi.POST('/api/v1/hr/contract-dispatch-rules/simulate', { body })),

  listSigningEntities: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/contract-signing-entities', { signal })),

  createSigningEntity: (body: ContractSigningEntityCreateBody) =>
    result(erpApi.POST('/api/v1/hr/contract-signing-entities', { body })),

  updateSigningEntity: (config_id: number, body: ContractSigningEntityUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/contract-signing-entities/{config_id}', {
        params: { path: { config_id } },
        body,
      }),
    ),

  verifySigningEntity: (config_id: number) =>
    result(
      erpApi.POST('/api/v1/hr/contract-signing-entities/{config_id}/verify', {
        params: { path: { config_id } },
      }),
    ),
};
