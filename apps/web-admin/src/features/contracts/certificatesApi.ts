import { AUTH_EXPIRED_EVENT, csrfCookie, erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';

export type CertificateBaseplateItem = Schema['CertificateBaseplateOut'];
export type CertificateBaseplateList = Schema['CertificateBaseplateListOut'];
export type CertificateVariableCatalog = Schema['CertificateVariableCatalogOut'];
export type CertificateTemplateItem = Schema['CertificateTemplateOut'];
export type CertificateTemplateList = Schema['CertificateTemplateListOut'];
export type CertificateTemplateVersion = Schema['CertificateTemplateVersionOut'];
export type CertificateTemplateDetail = Schema['CertificateTemplateDetailOut'];
export type CertificateTemplateUpdateBody = Schema['CertificateTemplateUpdateIn'];
export type CertificateDispatchTemplateOption = Schema['CertificateDispatchTemplateOptionOut'];
export type CertificateDispatchTemplateOptions = Schema['CertificateDispatchTemplateOptionsOut'];
export type CertificateApplicationItem = Schema['CertificateApplicationOut'];
export type CertificateApplicationList = Schema['CertificateApplicationListOut'];
export type CertificateApplicationCreateBody = Schema['CertificateApplicationCreateIn'];
export type CertificateBatchItemIn = Schema['CertificateBatchItemIn'];
export type CertificateBatchPreflightIn = Schema['CertificateBatchPreflightIn'];
export type CertificateBatchPreflightItem = Schema['CertificateBatchPreflightItemOut'];
export type CertificateBatchPreflightOut = Schema['CertificateBatchPreflightOut'];
export type CertificateBatchPreviewPdfIn = Schema['CertificateBatchPreviewPdfIn'];
export type CertificateBatchDispatchIn = Schema['CertificateBatchDispatchIn'];
export type CertificateBatchDetail = Schema['CertificateBatchDetailOut'];
export type CertificateRecordItem = Schema['CertificateRecordOut'];
export type CertificateRecordList = Schema['CertificateRecordListOut'];
export type CertificateDeliveryAttemptItem = Schema['CertificateDeliveryAttemptOut'];
export type CertificateDeliveryQueryBody = Schema['CertificateDeliveryQueryIn'];
export type ResignationCertificateTriggerBody = Schema['ResignationCertificateTriggerIn'];
export type ResignationCertificateTriggerOut = Schema['ResignationCertificateTriggerOut'];
export type SchoolDocumentItem = Schema['SchoolDocumentOut'];
export type SchoolDocumentList = Schema['SchoolDocumentListOut'];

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

export const certificatesApi = {
  // 1. 预盖章底板
  listBaseplates: (
    query?: { company_id?: number; status?: string },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-baseplates', {
        params: { query },
        signal,
      }),
    ),

  createBaseplate: (formData: FormData) =>
    postFormData<CertificateBaseplateItem>('/api/v1/hr/certificate-baseplates', formData),

  updateBaseplateStatus: (
    baseplate_id: number,
    body: { status: 'APPROVED' | 'DISABLED'; reason?: string },
  ) =>
    result(
      erpApi.PATCH('/api/v1/hr/certificate-baseplates/{baseplate_id}', {
        params: { path: { baseplate_id } },
        body: { status: body.status, reason: body.reason ?? '' },
      }),
    ),

  // 2. 证明模板库
  variables: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/certificate-templates/variables', { signal })),

  dispatchOptions: (signal?: AbortSignal) =>
    result(erpApi.GET('/api/v1/hr/certificate-templates/dispatch-options', { signal })),

  listTemplates: (
    query?: {
      company_id?: number;
      certificate_type?: string;
      status?: string;
      keyword?: string;
      offset?: number;
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-templates', {
        params: { query },
        signal,
      }),
    ),

  getTemplate: (template_id: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-templates/{template_id}', {
        params: { path: { template_id } },
        signal,
      }),
    ),

  createTemplate: (formData: FormData) =>
    postFormData<CertificateTemplateDetail>('/api/v1/hr/certificate-templates', formData),

  updateTemplate: (template_id: number, body: CertificateTemplateUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/certificate-templates/{template_id}', {
        params: { path: { template_id } },
        body,
      }),
    ),

  uploadVersion: (template_id: number, formData: FormData) =>
    postFormData<CertificateTemplateDetail>(
      `/api/v1/hr/certificate-templates/${template_id}/versions`,
      formData,
    ),

  versionDownloadPath: (template_id: number, version_id: number) =>
    `/api/v1/hr/certificate-templates/${template_id}/versions/${version_id}/download`,

  previewTemplatePdf: async (
    template_id: number,
    version_id: number,
    body?: { field_overrides?: Record<string, string> },
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; pages: number }> => {
    const token = csrfCookie();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['X-CSRFToken'] = token;
    const response = await fetch(
      `/api/v1/hr/certificate-templates/${template_id}/versions/${version_id}/preview-pdf`,
      {
        method: 'POST',
        credentials: 'same-origin',
        headers,
        body: JSON.stringify(body ?? {}),
        signal,
      },
    );
    if (!response.ok) {
      handleAuthEvents(response.status, signal);
      throw new ApiError(response.status, await parseErrorDetail(response));
    }
    return {
      blob: await response.blob(),
      pages: Number(response.headers.get('X-MMOS-Pdf-Pages') || '0'),
    };
  },

  // 3. 证明申请
  listApplications: (
    query?: {
      person_id?: number;
      certificate_type?: string;
      approval_status?: string;
      offset?: number;
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-applications', {
        params: { query },
        signal,
      }),
    ),

  createApplication: (body: CertificateApplicationCreateBody) =>
    result(erpApi.POST('/api/v1/hr/certificate-applications', { body })),

  // 4. 5 步批量发证明
  preflightBatch: (body: CertificateBatchPreflightIn) =>
    result(erpApi.POST('/api/v1/hr/certificate-batches/preflight', { body })),

  previewBatchPdf: async (
    body: CertificateBatchPreviewPdfIn,
    signal?: AbortSignal,
  ): Promise<{
    blob: Blob;
    pages: number;
    fingerprint: string;
    samplePersonId: number | null;
    sampleItemKey: string;
    previewToken: string;
  }> => {
    const token = csrfCookie();
    const headers: Record<string, string> = { 'Content-Type': 'application/json' };
    if (token) headers['X-CSRFToken'] = token;
    const response = await fetch('/api/v1/hr/certificate-batches/preview-pdf', {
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
    const rawSample = response.headers.get('X-MMOS-Sample-Person-Id');
    return {
      blob: await response.blob(),
      pages: Number(response.headers.get('X-MMOS-Pdf-Pages') || '0'),
      fingerprint: response.headers.get('X-MMOS-Preview-Fingerprint') || '',
      samplePersonId: rawSample ? Number(rawSample) : null,
      sampleItemKey: response.headers.get('X-MMOS-Sample-Item-Key') || '',
      previewToken: response.headers.get('X-MMOS-Preview-Token') || '',
    };
  },

  dispatchBatch: (body: CertificateBatchDispatchIn) =>
    result(erpApi.POST('/api/v1/hr/certificate-batches/dispatch', { body })),

  getBatchDetail: (batch_id: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-batches/{batch_id}', {
        params: { path: { batch_id } },
        signal,
      }),
    ),

  // 5. 证明办理记录与飞书单聊投递
  listRecords: (
    query?: {
      person_id?: number;
      certificate_type?: string;
      status?: string;
      search?: string;
      offset?: number;
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-records', {
        params: { query },
        signal,
      }),
    ),

  getRecord: (record_id: number, signal?: AbortSignal) =>
    result(
      erpApi.GET('/api/v1/hr/certificate-records/{record_id}', {
        params: { path: { record_id } },
        signal,
      }),
    ),

  recordPdfPath: (record_id: number) => `/api/v1/hr/certificate-records/${record_id}/pdf`,

  queryDelivery: (record_id: number, body?: Partial<CertificateDeliveryQueryBody>) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-records/{record_id}/query-delivery', {
        params: { path: { record_id } },
        body: {
          resolved_status: body?.resolved_status ?? null,
          confirmed_message_id: body?.confirmed_message_id ?? '',
          note: body?.note ?? '',
        },
      }),
    ),

  retryDelivery: (record_id: number) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-records/{record_id}/retry-delivery', {
        params: { path: { record_id } },
      }),
    ),

  triggerResignationEvaluation: (body: ResignationCertificateTriggerBody) =>
    result(erpApi.POST('/api/v1/hr/certificate-records/resignation-trigger', { body })),

  // 6. 学校三类原件
  listSchoolDocuments: (
    query?: {
      person_id?: number;
      doc_type?: string;
      seal_status?: string;
      search?: string;
      offset?: number;
      limit?: number;
    },
    signal?: AbortSignal,
  ) =>
    result(
      erpApi.GET('/api/v1/hr/school-documents', {
        params: { query },
        signal,
      }),
    ),

  uploadSchoolDocument: (formData: FormData) =>
    postFormData<SchoolDocumentItem>('/api/v1/hr/school-documents', formData),

  updateSchoolDocumentSeal: (doc_id: number, formData: FormData) =>
    postFormData<SchoolDocumentItem>(`/api/v1/hr/school-documents/${doc_id}/seal`, formData),

  schoolDocumentFilePath: (doc_id: number, kind: 'original' | 'final' = 'original') =>
    `/api/v1/hr/school-documents/${doc_id}/file?kind=${kind}`,
};
