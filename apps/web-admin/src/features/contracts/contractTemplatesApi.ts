import { erpApi } from '../../shared/api/client';
import { blobResult, multipartBody } from '../../shared/api/request';
import { result, type Schema } from '../projects/api';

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

  createTemplate: (formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contract-templates', {
        ...multipartBody({ code: '', name: '', contract_type: '', file: '' }, formData),
        signal,
      }),
    ),

  updateTemplate: (template_id: number, body: ContractTemplateUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/contract-templates/{template_id}', {
        params: { path: { template_id } },
        body,
      }),
    ),

  deleteTemplate: (template_id: number, reason: string) =>
    result(
      erpApi.POST('/api/v1/hr/contract-templates/{template_id}/delete', {
        params: { path: { template_id } },
        body: { reason },
      }),
    ),

  uploadVersion: (template_id: number, formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/contract-templates/{template_id}/versions', {
        params: { path: { template_id } },
        ...multipartBody({ file: '' }, formData),
        signal,
      }),
    ),

  versionDownloadPath: (template_id: number, version_id: number) =>
    `/api/v1/hr/contract-templates/${template_id}/versions/${version_id}/download`,

  previewPdf: async (
    template_id: number,
    version_id: number,
    body?: { person_id?: number; field_overrides?: Record<string, string> },
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; pages: number; cacheHit: boolean }> => {
    const { blob, headers } = await blobResult(
      erpApi.POST('/api/v1/hr/contract-templates/{template_id}/versions/{version_id}/preview-pdf', {
        params: { path: { template_id, version_id } },
        body: body ?? {},
        parseAs: 'blob',
        signal,
      }),
    );
    const pages = Number(headers.get('X-MMOS-Pdf-Pages') || '0');
    const cacheHit = headers.get('X-MMOS-Pdf-Cache-Hit') === '1';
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
