import { erpApi } from '../../shared/api/client';
import { blobResult, multipartBody } from '../../shared/api/request';
import { result, type Schema } from '../projects/api';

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

  createBaseplate: (formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-baseplates', {
        ...multipartBody({ code: '', name: '', company_id: 0, file: '' }, formData),
        signal,
      }),
    ),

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

  createTemplate: (formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-templates', {
        ...multipartBody(
          { code: '', name: '', company_id: 0, certificate_type: '', file: '' },
          formData,
        ),
        signal,
      }),
    ),

  updateTemplate: (template_id: number, body: CertificateTemplateUpdateBody) =>
    result(
      erpApi.PATCH('/api/v1/hr/certificate-templates/{template_id}', {
        params: { path: { template_id } },
        body,
      }),
    ),

  deleteTemplate: (template_id: number, reason: string) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-templates/{template_id}/delete', {
        params: { path: { template_id } },
        body: { reason },
      }),
    ),

  uploadVersion: (template_id: number, formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-templates/{template_id}/versions', {
        params: { path: { template_id } },
        ...multipartBody({ file: '' }, formData),
        signal,
      }),
    ),

  versionDownloadPath: (template_id: number, version_id: number) =>
    `/api/v1/hr/certificate-templates/${template_id}/versions/${version_id}/download`,

  previewTemplatePdf: async (
    template_id: number,
    version_id: number,
    body?: { field_overrides?: Record<string, string> },
    signal?: AbortSignal,
  ): Promise<{ blob: Blob; pages: number; baseplateApplied: boolean; baseplateSource: string }> => {
    const { blob, headers } = await blobResult(
      erpApi.POST('/api/v1/hr/certificate-templates/{template_id}/versions/{version_id}/preview-pdf', {
        params: { path: { template_id, version_id } },
        body: body ?? {},
        parseAs: 'blob',
        signal,
      }),
    );
    return {
      blob,
      pages: Number(headers.get('X-MMOS-Pdf-Pages') || '0'),
      baseplateApplied: headers.get('X-MMOS-Baseplate-Applied') === 'true',
      baseplateSource: headers.get('X-MMOS-Baseplate-Source') || 'NONE',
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
    const { blob, headers } = await blobResult(
      erpApi.POST('/api/v1/hr/certificate-batches/preview-pdf', {
        body,
        parseAs: 'blob',
        signal,
      }),
    );
    const rawSample = headers.get('X-MMOS-Sample-Person-Id');
    return {
      blob,
      pages: Number(headers.get('X-MMOS-Pdf-Pages') || '0'),
      fingerprint: headers.get('X-MMOS-Preview-Fingerprint') || '',
      samplePersonId: rawSample ? Number(rawSample) : null,
      sampleItemKey: headers.get('X-MMOS-Sample-Item-Key') || '',
      previewToken: headers.get('X-MMOS-Preview-Token') || '',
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

  reverifyRecord: (record_id: number) =>
    result(
      erpApi.POST('/api/v1/hr/certificate-records/{record_id}/reverify', {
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

  uploadSchoolDocument: (formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/school-documents', {
        ...multipartBody({ doc_type: '', file: '', person_id: 0 }, formData),
        signal,
      }),
    ),

  updateSchoolDocumentSeal: (doc_id: number, formData: FormData, signal?: AbortSignal) =>
    result(
      erpApi.POST('/api/v1/hr/school-documents/{doc_id}/seal', {
        params: { path: { doc_id } },
        ...multipartBody({}, formData),
        signal,
      }),
    ),

  schoolDocumentFilePath: (doc_id: number, kind: 'original' | 'final' = 'original') =>
    `/api/v1/hr/school-documents/${doc_id}/file?kind=${kind}`,
};
