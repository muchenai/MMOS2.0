import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Collapse,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Steps,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { FileUploadButton } from '../../shared/components/FileUploadButton';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { TemplateFieldMappingsEditor } from './TemplateFieldMappingsEditor';
import {
  CERTIFICATE_LOCKED_SYSTEM_VARS,
  normalizeFieldMappings,
  type TemplateFieldMappingItem,
} from './templateFieldMappings';
import {
  certificatesApi,
  type CertificateBaseplateItem,
  type CertificateTemplateDetail,
  type CertificateTemplateItem,
  type CertificateTemplateVersion,
} from './certificatesApi';

const BASEPLATE_STATUS: Record<string, { label: string; color: string }> = {
  DRAFT: { label: '待核准', color: 'default' },
  APPROVED: { label: '已核准', color: 'success' },
  DISABLED: { label: '已停用', color: 'error' },
};

const TEMPLATE_STATUS: Record<string, { label: string; color: string }> = {
  DRAFT: { label: '草稿', color: 'default' },
  PUBLISHED: { label: '已发布（唯一生效）', color: 'success' },
  DISABLED: { label: '已停用', color: 'error' },
};

function generateAutoCertCode(prefix: 'bp' | 'cert'): string {
  const now = new Date();
  const yyyymmdd =
    String(now.getFullYear()) +
    String(now.getMonth() + 1).padStart(2, '0') +
    String(now.getDate()).padStart(2, '0');
  const chars = 'abcdefghijklmnopqrstuvwxyz0123456789';
  const seed = Date.now().toString(36);
  let rand = '';
  for (let i = 0; i < 6; i += 1) {
    rand += chars[Math.floor(Math.random() * chars.length)] ?? seed[i % seed.length] ?? 'a';
  }
  return `${prefix}_${yyyymmdd}_${rand}`;
}

function isAbortError(err: unknown, signal?: AbortSignal): boolean {
  if (signal?.aborted) return true;
  return err instanceof Error && err.name === 'AbortError';
}

const DEFAULT_CERT_TYPES = [
  '全职离职证明',
  '在职证明',
  '薪资证明',
  '实习证明',
  '线上单位接收函',
  '线下单位接收函',
];

export function CertificateTemplatesTab({
  canManage,
  canIssue = false,
  onBatchDispatchTemplate,
}: {
  canManage: boolean;
  canIssue?: boolean;
  onBatchDispatchTemplate?: (template: CertificateTemplateItem) => void;
}) {
  const [companyFilter, setCompanyFilter] = useState<number | undefined>();
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [keyword, setKeyword] = useState('');

  const loadBaseplates = useCallback(
    (signal: AbortSignal) => certificatesApi.listBaseplates(undefined, signal),
    [],
  );
  const baseplateState = useResource(loadBaseplates, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const loadTemplates = useCallback(
    (signal: AbortSignal) =>
      certificatesApi.listTemplates(
        {
          ...(companyFilter ? { company_id: companyFilter } : {}),
          ...(statusFilter ? { status: statusFilter } : {}),
          ...(keyword.trim() ? { keyword: keyword.trim() } : {}),
          offset: 0,
          limit: 100,
        },
        signal,
      ),
    [companyFilter, statusFilter, keyword],
  );
  const templateState = useResource(loadTemplates, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const loadVariables = useCallback(
    (signal: AbortSignal) => certificatesApi.variables(signal),
    [],
  );
  const varState = useResource(loadVariables, { refreshOnPermissionsChanged: true });

  const companyOptions = useMemo(
    () => baseplateState.data?.company_options ?? [],
    [baseplateState.data],
  );
  const allBaseplates = useMemo(
    () => baseplateState.data?.items ?? [],
    [baseplateState.data],
  );
  const certTypes = useMemo(
    () => varState.data?.default_certificate_types ?? DEFAULT_CERT_TYPES,
    [varState.data],
  );



  // 上传预盖章底板弹窗与行级状态操作
  const [bpModalOpen, setBpModalOpen] = useState(false);
  const [bpFile, setBpFile] = useState<File | null>(null);
  const [bpInputKey, setBpInputKey] = useState(0);
  const [bpForm] = Form.useForm();
  const bpCreateMut = useMutation();
  const bpStatusMut = useMutation();
  const [bpBusyId, setBpBusyId] = useState<number | null>(null);

  // 3 步建库弹窗（上传体检 -> 字段映射与底板 -> 试填预览并发布）
  const [wizardOpen, setWizardOpen] = useState(false);
  const [wizardStep, setWizardStep] = useState(0);
  const [wizardFile, setWizardFile] = useState<File | null>(null);
  const [wizardInputKey, setWizardInputKey] = useState(0);
  const [wizardDetail, setWizardDetail] = useState<CertificateTemplateDetail | null>(null);
  const [wizardMappings, setWizardMappings] = useState<TemplateFieldMappingItem[]>([]);
  const [wizardBaseplateId, setWizardBaseplateId] = useState<number | undefined>();
  const [wizardPreviewUrl, setWizardPreviewUrl] = useState<string | null>(null);
  const [wizardPreviewPages, setWizardPreviewPages] = useState(0);
  const [wizardPreviewBaseplateApplied, setWizardPreviewBaseplateApplied] = useState(false);
  const [wizardPreviewBaseplateSource, setWizardPreviewBaseplateSource] = useState('NONE');
  const [wizardForm] = Form.useForm();
  const wizardMut = useMutation();
  const wizardCompanyId = Form.useWatch('company_id', wizardForm);
  const wizardCertificateType = Form.useWatch('certificate_type', wizardForm);
  const wizardSelectedCompanyHasApprovedBaseplate = useMemo(
    () =>
      allBaseplates.some(
        bp => bp.company_id === wizardCompanyId && bp.status === 'APPROVED',
      ),
    [allBaseplates, wizardCompanyId],
  );
  const [wizardPreviewPending, setWizardPreviewPending] = useState(false);
  const [wizardPreviewError, setWizardPreviewError] = useState<Error | null>(null);
  const wizardPreviewReqRef = useRef(0);
  const wizardPreviewAbortRef = useRef<AbortController | null>(null);

  // 上传新版弹窗
  const [uploadTarget, setUploadTarget] = useState<CertificateTemplateItem | null>(null);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadInputKey, setUploadInputKey] = useState(0);
  const [uploadCustomMappings, setUploadCustomMappings] = useState<TemplateFieldMappingItem[]>([]);
  const [uploadForm] = Form.useForm();
  const uploadMut = useMutation();
  const uploadPrefillSeqRef = useRef(0);
  const uploadPrefillAbortRef = useRef<AbortController | null>(null);

  // 变量速查抽屉
  const [guideOpen, setGuideOpen] = useState(false);

  // 详情与配置抽屉
  const [detailId, setDetailId] = useState<number | null>(null);
  const loadDetail = useCallback(
    (signal: AbortSignal) =>
      detailId ? certificatesApi.getTemplate(detailId, signal) : Promise.resolve(null),
    [detailId],
  );
  const detailState = useResource(loadDetail, {
    preserveDataOnReload: false,
    refreshOnPermissionsChanged: true,
  });
  const [detailMappingsDraft, setDetailMappingsDraft] = useState<{
    versionId: number;
    items: TemplateFieldMappingItem[];
  } | null>(null);
  const [detailForm] = Form.useForm();
  const saveMut = useMutation();
  const deleteDraftMut = useMutation();
  const [deleteTarget, setDeleteTarget] = useState<{ id: number; name: string; code: string } | null>(null);
  const [deleteReason, setDeleteReason] = useState('');
  const [publishingVersionId, setPublishingVersionId] = useState<number | null>(null);

  const currentDetailVersion = useMemo(() => {
    const d = detailState.data;
    if (!d) return null;
    return d.versions.find(v => v.id === d.template.current_version_id) ?? d.versions[0] ?? null;
  }, [detailState.data]);

  const detailMappings = useMemo(() => {
    if (!currentDetailVersion) return [];
    if (detailMappingsDraft && detailMappingsDraft.versionId === currentDetailVersion.id) {
      return detailMappingsDraft.items;
    }
    return normalizeFieldMappings(currentDetailVersion.field_mappings ?? []);
  }, [currentDetailVersion, detailMappingsDraft]);

  // 试填预览弹窗
  const previewReqRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);
  const [previewPending, setPreviewPending] = useState(false);
  const [previewError, setPreviewError] = useState<Error | null>(null);
  const [previewModal, setPreviewModal] = useState<{
    templateId: number;
    version: CertificateTemplateVersion;
    blobUrl: string | null;
    pages: number;
    baseplateApplied: boolean;
    baseplateSource: string;
  } | null>(null);

  const resetDetailSaveError = saveMut.reset;
  useEffect(() => {
    resetDetailSaveError();
  }, [detailId, resetDetailSaveError]);

  useEffect(() => {
    const d = detailState.data;
    if (!d) return;
    detailForm.setFieldsValue({
      name: d.template.name,
      certificate_type: d.template.certificate_type,
      baseplate_id: d.template.baseplate_id ?? undefined,
      allow_manual_select: d.template.allow_manual_select,
      change_note: '',
    });
  }, [detailState.data, detailForm]);

  useEffect(() => {
    return () => {
      wizardPreviewReqRef.current += 1;
      wizardPreviewAbortRef.current?.abort();
      previewReqRef.current += 1;
      previewAbortRef.current?.abort();
      uploadPrefillSeqRef.current += 1;
      uploadPrefillAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (wizardPreviewUrl) URL.revokeObjectURL(wizardPreviewUrl);
    };
  }, [wizardPreviewUrl]);

  useEffect(() => {
    return () => {
      if (previewModal?.blobUrl) URL.revokeObjectURL(previewModal.blobUrl);
    };
  }, [previewModal?.blobUrl]);

  function clearWizardPreview() {
    wizardPreviewReqRef.current += 1;
    wizardPreviewAbortRef.current?.abort();
    wizardPreviewAbortRef.current = null;
    if (wizardPreviewUrl) URL.revokeObjectURL(wizardPreviewUrl);
    setWizardPreviewUrl(null);
    setWizardPreviewPages(0);
    setWizardPreviewBaseplateApplied(false);
    setWizardPreviewBaseplateSource('NONE');
    setWizardPreviewPending(false);
    setWizardPreviewError(null);
  }

  function openBaseplateModal(companyId?: number) {
    bpForm.resetFields();
    bpForm.setFieldsValue({
      ...(companyId !== undefined ? { company_id: companyId } : {}),
      auto_approve: true,
    });
    setBpFile(null);
    setBpInputKey(k => k + 1);
    bpCreateMut.reset();
    setBpModalOpen(true);
  }

  function closeWizard() {
    clearWizardPreview();
    setWizardOpen(false);
    setWizardStep(0);
    setWizardFile(null);
    setWizardDetail(null);
    setWizardMappings([]);
    setWizardBaseplateId(undefined);
    setWizardInputKey(k => k + 1);
    wizardMut.reset();
  }

  function openDeleteModal(target: { id: number; name: string; code: string }) {
    deleteDraftMut.reset();
    setDeleteReason('');
    setDeleteTarget(target);
  }

  function closeDeleteModal() {
    if (deleteDraftMut.pending) return;
    deleteDraftMut.reset();
    setDeleteReason('');
    setDeleteTarget(null);
  }

  async function handleConfirmDeleteDraft() {
    if (!deleteTarget || !deleteReason.trim()) return;
    const deletedId = deleteTarget.id;
    await deleteDraftMut.run(
      () => certificatesApi.deleteTemplate(deletedId, deleteReason.trim()),
      () => {
        message.success(`已删除证明模板草稿「${deleteTarget.name}」`);
        setDeleteReason('');
        setDeleteTarget(null);
        if (detailId === deletedId) {
          setDetailMappingsDraft(null);
          setDetailId(null);
        }
        templateState.reload();
      },
    );
  }

  async function handleCreateBaseplate() {
    const values = await bpForm.validateFields();
    if (!bpFile) {
      message.warning('请先选择 PDF 或 PNG 格式的预盖章底板文件');
      return;
    }
    const fd = new FormData();
    fd.append('company_id', String(values.company_id));
    fd.append('code', generateAutoCertCode('bp'));
    fd.append('name', values.name.trim());
    fd.append('auto_approve', values.auto_approve ? 'true' : 'false');
    fd.append('file', bpFile);
    await bpCreateMut.run(
      () => certificatesApi.createBaseplate(fd),
      created => {
        message.success(`预盖章底板「${created.name}」已上传`);
        setBpModalOpen(false);
        setBpFile(null);
        setBpInputKey(k => k + 1);
        baseplateState.reload();
      },
    );
  }

  async function handleBaseplateStatus(bp: CertificateBaseplateItem, status: 'APPROVED' | 'DISABLED') {
    setBpBusyId(bp.id);
    try {
      await bpStatusMut.run(
        () => certificatesApi.updateBaseplateStatus(bp.id, { status }),
        () => {
          message.success(status === 'APPROVED' ? '底板已核准启用' : '底板已停用');
          baseplateState.reload();
        },
      );
    } finally {
      setBpBusyId(prev => (prev === bp.id ? null : prev));
    }
  }

  async function handleWizardStep1Upload() {
    const values = await wizardForm.validateFields();
    if (!wizardFile) {
      message.warning('请先选择 .docx 格式的证明 Word 模板文件');
      return;
    }
    const fd = new FormData();
    fd.append('company_id', String(values.company_id));
    fd.append('code', generateAutoCertCode('cert'));
    fd.append('name', values.name.trim());
    fd.append('certificate_type', values.certificate_type.trim());
    fd.append('allow_manual_select', 'true');
    fd.append('change_note', (values.change_note || '初始证明模板上传').trim());
    fd.append('file', wizardFile);
    await wizardMut.run(
      () => certificatesApi.createTemplate(fd),
      created => {
        setWizardDetail(created);
        const v1 = created.versions[0];
        setWizardMappings(normalizeFieldMappings(v1?.field_mappings ?? []));
        const approvedSameCo = allBaseplates.find(
          bp => bp.company_id === created.template.company_id && bp.status === 'APPROVED',
        );
        setWizardBaseplateId(created.template.baseplate_id ?? approvedSameCo?.id);
        setWizardStep(1);
        templateState.reload();
        message.success('底稿体检完成，请核对字段映射并绑定同公司已核准底板');
      },
    );
  }

  async function handleWizardStep2Save() {
    if (!wizardDetail) return;
    await wizardMut.run(
      () =>
        certificatesApi.updateTemplate(wizardDetail.template.id, {
          ...(wizardBaseplateId ? { baseplate_id: wizardBaseplateId } : {}),
          field_mappings: wizardMappings as unknown as Record<string, unknown>[],
          change_note: '三步建库配置字段映射与预盖章底板',
        }),
      updated => {
        clearWizardPreview();
        setWizardDetail(updated);
        setWizardStep(2);
        templateState.reload();
      },
    );
  }

  async function handleWizardPreviewPdf() {
    if (!wizardDetail) return;
    const ver = wizardDetail.versions[0];
    if (!ver) return;
    wizardPreviewAbortRef.current?.abort();
    const controller = new AbortController();
    wizardPreviewAbortRef.current = controller;
    const reqId = ++wizardPreviewReqRef.current;
    if (wizardPreviewUrl) URL.revokeObjectURL(wizardPreviewUrl);
    setWizardPreviewUrl(null);
    setWizardPreviewPending(true);
    setWizardPreviewError(null);
    try {
      const res = await certificatesApi.previewTemplatePdf(
        wizardDetail.template.id,
        ver.id,
        {},
        controller.signal,
      );
      const url = URL.createObjectURL(res.blob);
      if (wizardPreviewReqRef.current !== reqId || controller.signal.aborted) {
        URL.revokeObjectURL(url);
        return;
      }
      setWizardPreviewUrl(url);
      setWizardPreviewPages(res.pages);
      setWizardPreviewBaseplateApplied(res.baseplateApplied);
      setWizardPreviewBaseplateSource(res.baseplateSource);
    } catch (err) {
      if (isAbortError(err, controller.signal) || wizardPreviewReqRef.current !== reqId) return;
      setWizardPreviewError(err instanceof Error ? err : new Error('试填预览生成失败'));
    } finally {
      if (wizardPreviewReqRef.current === reqId) setWizardPreviewPending(false);
    }
  }

  async function handleWizardPublish() {
    if (!wizardDetail) return;
    await wizardMut.run(
      () =>
        certificatesApi.updateTemplate(wizardDetail.template.id, {
          status: 'PUBLISHED',
          ...(wizardBaseplateId ? { baseplate_id: wizardBaseplateId } : {}),
          field_mappings: wizardMappings as unknown as Record<string, unknown>[],
          change_note: '试填校验通过后正式发布',
        }),
      () => {
        message.success('证明模板已正式发布生效');
        templateState.reload();
        closeWizard();
      },
    );
  }

  async function handleSaveDetail(targetStatus?: 'PUBLISHED' | 'DISABLED') {
    const d = detailState.data;
    if (!d) return;
    const values = await detailForm.validateFields();
    await saveMut.run(
      () =>
        certificatesApi.updateTemplate(d.template.id, {
          name: values.name.trim(),
          certificate_type: values.certificate_type.trim(),
          ...(values.baseplate_id ? { baseplate_id: values.baseplate_id } : {}),
          allow_manual_select: Boolean(values.allow_manual_select),
          field_mappings: detailMappings as unknown as Record<string, unknown>[],
          change_note: (values.change_note || '').trim(),
          ...(targetStatus ? { status: targetStatus } : {}),
        }),
      () => {
        message.success(
          targetStatus === 'PUBLISHED'
            ? '证明模板已发布生效'
            : targetStatus === 'DISABLED'
              ? '证明模板已停用'
              : '证明模板配置已保存',
        );
        setDetailMappingsDraft(null);
        templateState.reload();
        detailState.reload();
      },
    );
  }

  async function handlePublishVersion(templateId: number, version: CertificateTemplateVersion) {
    setPublishingVersionId(version.id);
    try {
      await saveMut.run(
        () =>
          certificatesApi.updateTemplate(templateId, {
            current_version_id: version.id,
            status: 'PUBLISHED',
            ...(version.baseplate_id ? { baseplate_id: version.baseplate_id } : {}),
            change_note: `将 v${version.version_no} 发布为当前生效版本`,
          }),
        () => {
          message.success(`已将 v${version.version_no} 发布为当前生效版本`);
          templateState.reload();
          detailState.reload();
        },
      );
    } finally {
      setPublishingVersionId(prev => (prev === version.id ? null : prev));
    }
  }

  function openUploadVersionModal(row: CertificateTemplateItem) {
    uploadPrefillAbortRef.current?.abort();
    const seq = ++uploadPrefillSeqRef.current;
    uploadForm.resetFields();
    uploadForm.setFieldsValue({
      baseplate_id: row.baseplate_id ?? undefined,
      publish_immediately: false,
      change_note: '',
    });
    setUploadFile(null);
    setUploadInputKey(k => k + 1);
    uploadMut.reset();
    setUploadTarget(row);
    if (detailState.data?.template.id === row.id) {
      const curVer =
        detailState.data.versions.find(v => v.id === detailState.data!.template.current_version_id) ??
        detailState.data.versions[0];
      setUploadCustomMappings(normalizeFieldMappings(curVer?.field_mappings ?? []));
      return;
    }
    setUploadCustomMappings([]);
    const controller = new AbortController();
    uploadPrefillAbortRef.current = controller;
    void certificatesApi
      .getTemplate(row.id, controller.signal)
      .then(detail => {
        if (uploadPrefillSeqRef.current !== seq || controller.signal.aborted) return;
        const curVer =
          detail.versions.find(v => v.id === detail.template.current_version_id) ??
          detail.versions[0];
        setUploadCustomMappings(normalizeFieldMappings(curVer?.field_mappings ?? []));
      })
      .catch(() => {
        // 预填失败时仍可手动新增字段配置
      });
  }

  async function handleUploadNewVersion() {
    if (!uploadTarget) return;
    const values = await uploadForm.validateFields();
    if (!uploadFile) {
      message.warning('请先选择新版 .docx 证明底稿');
      return;
    }
    const fd = new FormData();
    fd.append('change_note', (values.change_note || '').trim());
    fd.append('publish_immediately', values.publish_immediately ? 'true' : 'false');
    if (values.baseplate_id) fd.append('baseplate_id', String(values.baseplate_id));
    if (uploadCustomMappings.length > 0) {
      fd.append('field_mappings_json', JSON.stringify(uploadCustomMappings));
    }
    fd.append('file', uploadFile);
    await uploadMut.run(
      () => certificatesApi.uploadVersion(uploadTarget.id, fd),
      updated => {
        message.success(`已上传新版 v${updated.versions[0]?.version_no ?? ''}`);
        setUploadTarget(null);
        setUploadFile(null);
        setUploadCustomMappings([]);
        setUploadInputKey(k => k + 1);
        templateState.reload();
        if (detailId === uploadTarget.id) detailState.reload();
      },
    );
  }

  async function runPreviewPdf(templateId: number, version: CertificateTemplateVersion) {
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    const reqId = ++previewReqRef.current;
    if (previewModal?.blobUrl) URL.revokeObjectURL(previewModal.blobUrl);
    setPreviewModal({
      templateId,
      version,
      blobUrl: null,
      pages: 0,
      baseplateApplied: false,
      baseplateSource: 'NONE',
    });
    setPreviewPending(true);
    setPreviewError(null);
    try {
      const res = await certificatesApi.previewTemplatePdf(
        templateId,
        version.id,
        {},
        controller.signal,
      );
      const url = URL.createObjectURL(res.blob);
      if (previewReqRef.current !== reqId || controller.signal.aborted) {
        URL.revokeObjectURL(url);
        return;
      }
      setPreviewModal({
        templateId,
        version,
        blobUrl: url,
        pages: res.pages,
        baseplateApplied: res.baseplateApplied,
        baseplateSource: res.baseplateSource,
      });
    } catch (err) {
      if (isAbortError(err, controller.signal) || previewReqRef.current !== reqId) return;
      setPreviewError(err instanceof Error ? err : new Error('试填预览生成失败'));
    } finally {
      if (previewReqRef.current === reqId) setPreviewPending(false);
    }
  }

  function closePreviewModal() {
    previewReqRef.current += 1;
    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    if (previewModal?.blobUrl) URL.revokeObjectURL(previewModal.blobUrl);
    setPreviewModal(null);
    setPreviewPending(false);
    setPreviewError(null);
  }

  const wizardCompanyBaseplates = useMemo(() => {
    if (!wizardDetail) return [];
    return allBaseplates.filter(
      bp => bp.company_id === wizardDetail.template.company_id && bp.status === 'APPROVED',
    );
  }, [allBaseplates, wizardDetail]);

  const detailCompanyBaseplates = useMemo(() => {
    if (!detailState.data) return [];
    return allBaseplates.filter(
      bp => bp.company_id === detailState.data!.template.company_id && bp.status === 'APPROVED',
    );
  }, [allBaseplates, detailState.data]);

  const uploadCompanyBaseplates = useMemo(() => {
    if (!uploadTarget) return [];
    return allBaseplates.filter(
      bp => bp.company_id === uploadTarget.company_id && bp.status === 'APPROVED',
    );
  }, [allBaseplates, uploadTarget]);

  const variableGroups = useMemo(() => {
    const groups: Record<string, Array<{ key: string; label: string; description: string; example: string }>> = {};
    for (const v of varState.data?.items ?? []) {
      const g = v.group_label || v.group || '通用字段';
      if (!groups[g]) groups[g] = [];
      groups[g].push({
        key: v.name,
        label: v.placeholder || `{{${v.name}}}`,
        description: v.description,
        example: v.mock_value,
      });
    }
    return Object.entries(groups);
  }, [varState.data]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16, width: '100%', minWidth: 0 }}>
      {/* 1. 公司预盖章底板管理 */}
      <Card
        size="small"
        title="公司预盖章证明底板（仅内部合成使用）"
        extra={
          canManage ? (
            <Button
              size="small"
              type="primary"
              onClick={() => openBaseplateModal()}
            >
              上传预盖章底板
            </Button>
          ) : null
        }
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title="红线保护：空白预盖章底板仅用于系统后台叠加生成成品证明 PDF，绝不向员工开放下载，且严格按公司主体隔离绑定。"
        />
        {bpStatusMut.error && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 8 }}
            title={bpStatusMut.error.message}
            closable
            onClose={bpStatusMut.reset}
          />
        )}
        {baseplateState.error ? (
          <ResourceState error={baseplateState.error} reload={baseplateState.reload} />
        ) : (
          <Table<CertificateBaseplateItem>
            rowKey="id"
            size="small"
            loading={baseplateState.loading}
            dataSource={allBaseplates}
            pagination={false}
            scroll={{ x: 'max-content' }}
            locale={{
              emptyText: (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂未上传公司预盖章底板" />
              ),
            }}
            columns={[
              { title: '公司主体', dataIndex: 'company_name', width: 220 },
              { title: '底板编号', dataIndex: 'code', width: 150 },
              { title: '底板名称', dataIndex: 'name', width: 190 },
              { title: '格式', dataIndex: 'file_type', width: 70 },
              {
                title: '状态',
                width: 95,
                render: (_, bp) => {
                  const meta = BASEPLATE_STATUS[bp.status] ?? { label: bp.status, color: 'default' };
                  return <Tag color={meta.color}>{meta.label}</Tag>;
                },
              },
              {
                title: '核准人 / 时间',
                width: 190,
                render: (_, bp) =>
                  bp.approved_at ? `${bp.approved_by_name} · ${formatDateTime(bp.approved_at)}` : '—',
              },
              ...(canManage
                ? [
                    {
                      title: '操作',
                      fixed: 'right' as const,
                      width: 130,
                      render: (_: unknown, bp: CertificateBaseplateItem) => (
                        <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                          {bp.status !== 'APPROVED' && (
                            <Button
                              type="link"
                              size="small"
                              loading={bpStatusMut.pending && bpBusyId === bp.id}
                              onClick={() => void handleBaseplateStatus(bp, 'APPROVED')}
                            >
                              核准启用
                            </Button>
                          )}
                          {bp.status !== 'DISABLED' && (
                            <Button
                              type="link"
                              size="small"
                              danger
                              loading={bpStatusMut.pending && bpBusyId === bp.id}
                              onClick={() => void handleBaseplateStatus(bp, 'DISABLED')}
                            >
                              停用
                            </Button>
                          )}
                        </div>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        )}
      </Card>

      {/* 2. 证明模板不可变版本库 */}
      <Card
        size="small"
        title="证明模板库（同公司 + 同类型唯一生效版本）"
        extra={
          <Space size={8}>
            <Button size="small" onClick={() => setGuideOpen(true)}>
              变量速查
            </Button>
            {canManage && (
              <Button
                type="primary"
                size="small"
                onClick={() => {
                  wizardForm.resetFields();
                  wizardForm.setFieldsValue({
                    company_id: companyOptions[0]?.id,
                    certificate_type: certTypes[0] ?? '在职证明',
                  });
                  setWizardStep(0);
                  setWizardFile(null);
                  setWizardDetail(null);
                  setWizardMappings([]);
                  setWizardBaseplateId(undefined);
                  setWizardInputKey(k => k + 1);
                  wizardMut.reset();
                  clearWizardPreview();
                  setWizardOpen(true);
                }}
              >
                三步新建证明模板
              </Button>
            )}
          </Space>
        }
      >
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 8,
            marginBottom: 12,
            alignItems: 'center',
          }}
        >
          <Input
            aria-label="搜索证明模板"
            placeholder="搜索模板名称/编号/类型"
            allowClear
            style={{ width: 220 }}
            value={keyword}
            onChange={e => setKeyword(e.target.value)}
          />
          <Select
            aria-label="按公司筛选证明模板"
            placeholder="所属公司主体"
            allowClear
            style={{ width: 220 }}
            value={companyFilter}
            onChange={setCompanyFilter}
            options={companyOptions.map(c => ({ value: c.id, label: c.name }))}
          />
          <Select
            aria-label="按状态筛选证明模板"
            placeholder="模板状态"
            allowClear
            style={{ width: 150 }}
            value={statusFilter}
            onChange={setStatusFilter}
            options={Object.entries(TEMPLATE_STATUS).map(([value, m]) => ({
              value,
              label: m.label,
            }))}
          />
          <Button onClick={templateState.reload}>刷新</Button>
        </div>

        {templateState.error ? (
          <ResourceState error={templateState.error} reload={templateState.reload} />
        ) : (
          <Table<CertificateTemplateItem>
            rowKey="id"
            size="small"
            loading={templateState.loading}
            dataSource={templateState.data?.items ?? []}
            pagination={false}
            scroll={{ x: 'max-content' }}
            locale={{
              emptyText: (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无证明模板" />
              ),
            }}
            columns={[
              { title: '公司主体', dataIndex: 'company_name', width: 210 },
              { title: '证明类型', dataIndex: 'certificate_type', width: 120 },
              { title: '模板名称', dataIndex: 'name', width: 200 },
              { title: '模板编号', dataIndex: 'code', width: 140 },
              {
                title: '预盖章底板',
                width: 165,
                render: (_, row) =>
                  row.baseplate_name ? (
                    <Tag color={row.baseplate_status === 'APPROVED' ? 'green' : 'orange'}>
                      {row.baseplate_name}
                    </Tag>
                  ) : (
                    <Tag color="red">未绑定底板</Tag>
                  ),
              },
              {
                title: '当前版本',
                width: 90,
                render: (_, row) =>
                  row.current_version_no ? <Tag color="blue">{`v${row.current_version_no}`}</Tag> : '—',
              },
              {
                title: '状态',
                width: 145,
                render: (_, row) => {
                  const meta = TEMPLATE_STATUS[row.status] ?? { label: row.status, color: 'default' };
                  return <Tag color={meta.color}>{meta.label}</Tag>;
                },
              },
              {
                title: '操作',
                fixed: 'right',
                width: canManage && canIssue ? 320 : 250,
                render: (_, row) => (
                  <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                    <Button
                      type="link"
                      size="small"
                      onClick={() => {
                        saveMut.reset();
                        setDetailMappingsDraft(null);
                        setDetailId(row.id);
                      }}
                    >
                      查看与配置
                    </Button>
                    {canIssue &&
                      row.status === 'PUBLISHED' &&
                      row.allow_manual_select &&
                      onBatchDispatchTemplate && (
                        <Button
                          type="link"
                          size="small"
                          onClick={() => onBatchDispatchTemplate(row)}
                        >
                          批量发送
                        </Button>
                      )}
                    {canManage && (
                      <Button
                        type="link"
                        size="small"
                        onClick={() => openUploadVersionModal(row)}
                      >
                        上传新版
                      </Button>
                    )}
                    {canManage && row.status === 'DRAFT' && row.can_delete && (
                      <Button
                        type="link"
                        size="small"
                        danger
                        onClick={() => openDeleteModal(row)}
                      >
                        删除草稿
                      </Button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        )}
      </Card>

      {/* 上传预盖章底板弹窗 */}
      <Modal
        open={bpModalOpen}
        destroyOnHidden
        title="上传公司预盖章底板（PDF / PNG）"
        onCancel={() => setBpModalOpen(false)}
        onOk={() => void handleCreateBaseplate()}
        okText="上传底板"
        confirmLoading={bpCreateMut.pending}
      >
        <Form form={bpForm} layout="vertical">
          <Form.Item
            label="所属公司主体"
            name="company_id"
            rules={[{ required: true, message: '请选择公司主体' }]}
          >
            <Select
              placeholder="选择公司主体"
              options={companyOptions.map(c => ({ value: c.id, label: c.name }))}
            />
          </Form.Item>
          <Form.Item
            label="底板名称"
            name="name"
            rules={[{ required: true, whitespace: true, message: '请输入底板名称' }]}
          >
            <Input placeholder="例如 重庆沐晨红头公章底板" />
          </Form.Item>
          <Form.Item label="底板文件（仅支持 PDF / PNG，最大 10MB）" required>
            <FileUploadButton
              key={bpInputKey}
              ariaLabel="选择预盖章底板文件"
              accept=".pdf,.png"
              fileName={bpFile?.name}
              placeholder="支持 PDF / PNG，最大 10MB"
              onClear={() => setBpFile(null)}
              onFileChange={picked => setBpFile(picked ?? null)}
            />
          </Form.Item>
          <Form.Item label="上传后立即核准可用" name="auto_approve" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
        {bpCreateMut.error && <Alert type="error" showIcon title={bpCreateMut.error.message} />}
      </Modal>

      {/* 三步建库弹窗 */}
      <Modal
        open={wizardOpen}
        destroyOnHidden
        title="三步新建证明模板"
        width={920}
        styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
        onCancel={closeWizard}
        footer={null}
      >
        <Steps
          size="small"
          current={wizardStep}
          style={{ marginBottom: 16 }}
          items={[
            { title: '上传 Word 底稿与体检' },
            { title: '配置字段映射与同公司底板' },
            { title: '试填预览与发布生效' },
          ]}
        />

        {wizardMut.error && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 12 }}
            title={wizardMut.error.message}
          />
        )}

        {wizardStep === 0 && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <Form form={wizardForm} layout="vertical">
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <Form.Item
                  label="所属公司主体"
                  name="company_id"
                  rules={[{ required: true, message: '请选择所属公司' }]}
                >
                  <Select options={companyOptions.map(c => ({ value: c.id, label: c.name }))} />
                </Form.Item>
                <Form.Item
                  label="证明类型"
                  name="certificate_type"
                  rules={[{ required: true, message: '请选择或输入证明类型' }]}
                >
                  <Select
                    showSearch
                    options={certTypes.map(t => ({ value: t, label: t }))}
                  />
                </Form.Item>
              </div>
              <Form.Item
                label="模板名称"
                name="name"
                rules={[{ required: true, whitespace: true, message: '请输入模板名称' }]}
              >
                <Input
                  placeholder={`例如 重庆沐晨-${wizardCertificateType || '在职证明'}标准版`}
                />
              </Form.Item>
              <Form.Item label="证明 Word 底稿（.docx，最大 10MB）" required>
                <FileUploadButton
                  key={wizardInputKey}
                  ariaLabel="选择证明Word底稿"
                  accept=".docx"
                  fileName={wizardFile?.name}
                  placeholder="支持 .docx，最大 10MB"
                  onClear={() => setWizardFile(null)}
                  onFileChange={picked => setWizardFile(picked ?? null)}
                />
              </Form.Item>
              <Form.Item label="修订说明" name="change_note">
                <Input placeholder="初始标准版本上传" />
              </Form.Item>
            </Form>
            {wizardCompanyId && !wizardSelectedCompanyHasApprovedBaseplate && wizardStep === 0 && (
              <Alert
                type="warning"
                showIcon
                title="当前所选公司尚无已核准的预盖章底板"
                description="可先上传 Word 底稿，下一步再选择底板；发布前必须补齐。"
              />
            )}
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <Button onClick={closeWizard}>取消</Button>
              <Button
                type="primary"
                loading={wizardMut.pending}
                onClick={() => void handleWizardStep1Upload()}
              >
                下一步：上传并体检
              </Button>
            </div>
          </div>
        )}

        {wizardStep === 1 && wizardDetail && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {wizardDetail.versions[0]?.inspection_warnings?.length ? (
              <Alert
                type="warning"
                showIcon
                title="模板检查提示"
                description={wizardDetail.versions[0].inspection_warnings.join('；')}
              />
            ) : (
              <Alert
                type="success"
                showIcon
                title={`v1 安全体检通过，共识别 ${wizardDetail.versions[0]?.declared_variables.length ?? 0} 个占位变量`}
              />
            )}
            <div>
              <Typography.Text strong>绑定同公司已核准预盖章底板（发布必选）</Typography.Text>
              <Select
                aria-label="选择同公司预盖章底板"
                style={{ width: '100%', marginTop: 6 }}
                placeholder="请选择同公司已核准预盖章底板"
                value={wizardBaseplateId}
                onChange={setWizardBaseplateId}
                options={wizardCompanyBaseplates.map(bp => ({
                  value: bp.id,
                  label: `${bp.name}（${bp.code} · ${bp.file_type}）`,
                }))}
              />
              {!wizardCompanyBaseplates.length && (
                <Typography.Text type="danger" style={{ fontSize: 12 }}>
                  当前公司尚无已核准底板，请先上传并核准底板后再发布。
                  <Button
                    type="link"
                    size="small"
                    style={{ padding: 0, marginLeft: 8 }}
                    onClick={() => {
                      const companyId = wizardDetail?.template.company_id;
                      closeWizard();
                      openBaseplateModal(companyId);
                    }}
                  >
                    去上传底板
                  </Button>
                </Typography.Text>
              )}
            </div>
            <TemplateFieldMappingsEditor
              value={wizardMappings}
              onChange={setWizardMappings}
              lockedSystemVars={CERTIFICATE_LOCKED_SYSTEM_VARS}
              allowApplicationSource
            />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
              <Button onClick={closeWizard}>暂存草稿并关闭</Button>
              <Button
                type="primary"
                loading={wizardMut.pending}
                onClick={() => void handleWizardStep2Save()}
              >
                下一步：保存映射并试填预览
              </Button>
            </div>
          </div>
        )}

        {wizardStep === 2 && wizardDetail && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <Alert
              type="info"
              showIcon
              title="试填预览仅用于核对排版与预盖章底板位置，绝不会向任何员工推送飞书消息。"
            />
            <Space wrap>
              <Button
                loading={wizardPreviewPending}
                onClick={() => void handleWizardPreviewPdf()}
              >
                {wizardBaseplateId || wizardDetail.template.baseplate_id
                  ? '生成试填预览 PDF（叠加预盖章底板）'
                  : '生成正文试填预览 PDF'}
              </Button>
              {wizardPreviewUrl && (
                <Tag color={wizardPreviewBaseplateApplied ? 'green' : 'gold'}>
                  {wizardPreviewBaseplateApplied
                    ? wizardPreviewBaseplateSource === 'TEMPLATE'
                      ? `预览已生成（共 ${wizardPreviewPages} 页，已沿用模板预盖章底板）`
                      : `预览已生成（共 ${wizardPreviewPages} 页，已叠加本版预盖章底板）`
                    : `正文预览已生成（共 ${wizardPreviewPages} 页，未叠加预盖章底板）`}
                </Tag>
              )}
            </Space>
            {wizardPreviewError && (
              <Alert type="error" showIcon title={wizardPreviewError.message} />
            )}
            {wizardPreviewUrl && (
              <iframe
                title="证明模板试填预览 PDF"
                src={wizardPreviewUrl}
                style={{ width: '100%', height: 420, border: '1px solid #e5e7eb', borderRadius: 6 }}
              />
            )}
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <Button
                onClick={() => {
                  clearWizardPreview();
                  setWizardStep(1);
                }}
              >
                上一步修改映射
              </Button>
              <Space>
                <Button onClick={closeWizard}>仅保存为草稿</Button>
                <Button
                  type="primary"
                  loading={wizardMut.pending}
                  onClick={() => void handleWizardPublish()}
                >
                  校验并正式发布
                </Button>
              </Space>
            </div>
          </div>
        )}
      </Modal>

      {/* 上传新版本弹窗 */}
      <Modal
        open={Boolean(uploadTarget)}
        destroyOnHidden
        width={860}
        styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
        title={`上传证明模板新版：${uploadTarget?.name ?? ''}`}
        onCancel={() => {
          uploadPrefillSeqRef.current += 1;
          uploadPrefillAbortRef.current?.abort();
          setUploadTarget(null);
        }}
        onOk={() => void handleUploadNewVersion()}
        okText="上传新版"
        confirmLoading={uploadMut.pending}
      >
        <Form form={uploadForm} layout="vertical">
          <Form.Item label="新版 Word 底稿（.docx）" required>
            <FileUploadButton
              key={uploadInputKey}
              ariaLabel="选择证明新版Word文件"
              accept=".docx"
              fileName={uploadFile?.name}
              placeholder="支持 .docx 文件"
              onClear={() => setUploadFile(null)}
              onFileChange={picked => setUploadFile(picked ?? null)}
            />
          </Form.Item>
          <Form.Item label="绑定同公司预盖章底板（可选，默认沿用当前底板）" name="baseplate_id">
            <Select
              aria-label="新版绑定预盖章底板"
              allowClear
              placeholder="选择同公司已核准预盖章底板"
              options={uploadCompanyBaseplates.map(bp => ({
                value: bp.id,
                label: `${bp.name}（${bp.code} · ${bp.file_type}）`,
              }))}
            />
          </Form.Item>
          <Form.Item label="证明自定义字段配置（可选）">
            <TemplateFieldMappingsEditor
              value={uploadCustomMappings}
              onChange={setUploadCustomMappings}
              lockedSystemVars={CERTIFICATE_LOCKED_SYSTEM_VARS}
              allowApplicationSource
            />
          </Form.Item>
          <Form.Item label="修订说明" name="change_note">
            <Input placeholder="简述条款或排版变更" />
          </Form.Item>
          <Form.Item label="体检并试渲染通过后立即发布生效" name="publish_immediately" valuePropName="checked">
            <Switch />
          </Form.Item>
        </Form>
        {uploadMut.error && <Alert type="error" showIcon title={uploadMut.error.message} />}
      </Modal>

      {/* 模板详情与可视化字段映射配置抽屉 */}
      <Drawer
        open={detailId !== null}
        size={980}
        title={
          detailState.data ? `证明模板详情：${detailState.data.template.name}` : '证明模板详情'
        }
        onClose={() => {
          saveMut.reset();
          setDetailMappingsDraft(null);
          setDetailId(null);
        }}
        extra={
          canManage && detailState.data ? (
            <Space>
              <Button loading={saveMut.pending} onClick={() => void handleSaveDetail()}>
                保存配置
              </Button>
              {detailState.data.template.status !== 'PUBLISHED' && (
                <Button
                  type="primary"
                  loading={saveMut.pending}
                  onClick={() => void handleSaveDetail('PUBLISHED')}
                >
                  发布生效
                </Button>
              )}
              {detailState.data.template.status === 'PUBLISHED' && (
                <Button
                  danger
                  loading={saveMut.pending}
                  onClick={() => void handleSaveDetail('DISABLED')}
                >
                  停用
                </Button>
              )}
              {detailState.data.template.status === 'DRAFT' &&
                detailState.data.template.can_delete && (
                  <Button
                    danger
                    onClick={() =>
                      detailState.data &&
                      openDeleteModal({
                        id: detailState.data.template.id,
                        name: detailState.data.template.name,
                        code: detailState.data.template.code,
                      })
                    }
                  >
                    删除草稿
                  </Button>
                )}
            </Space>
          ) : null
        }
      >
        {saveMut.error && (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 12 }}
            title={saveMut.error.message}
            closable
            onClose={saveMut.reset}
          />
        )}
        {detailState.error ? (
          <ResourceState error={detailState.error} reload={detailState.reload} />
        ) : detailState.data ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Descriptions size="small" bordered column={2}>
              <Descriptions.Item label="公司主体">
                {detailState.data.template.company_name}
              </Descriptions.Item>
              <Descriptions.Item label="模板编号">
                {detailState.data.template.code}
              </Descriptions.Item>
              <Descriptions.Item label="当前版本">
                {detailState.data.template.current_version_no
                  ? `v${detailState.data.template.current_version_no}`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="当前状态">
                <Tag color={TEMPLATE_STATUS[detailState.data.template.status]?.color}>
                  {TEMPLATE_STATUS[detailState.data.template.status]?.label ??
                    detailState.data.template.status}
                </Tag>
              </Descriptions.Item>
            </Descriptions>

            <Form form={detailForm} layout="vertical" disabled={!canManage}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <Form.Item label="模板名称" name="name" rules={[{ required: true, whitespace: true }]}>
                  <Input />
                </Form.Item>
                <Form.Item
                  label="证明类型"
                  name="certificate_type"
                  rules={[{ required: true, whitespace: true }]}
                >
                  <Select options={certTypes.map(t => ({ value: t, label: t }))} />
                </Form.Item>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <Form.Item label="绑定同公司预盖章底板" name="baseplate_id">
                  <Select
                    allowClear
                    placeholder="选择同公司已核准底板"
                    options={detailCompanyBaseplates.map(bp => ({
                      value: bp.id,
                      label: `${bp.name}（${bp.code}）`,
                    }))}
                  />
                </Form.Item>
                <Form.Item label="允许批量发证明手动选用" name="allow_manual_select" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </div>
              {canManage && (
                <Form.Item label="本次修订说明" name="change_note">
                  <Input placeholder="可选填写配置调整说明" />
                </Form.Item>
              )}
            </Form>

            <div>
              <Typography.Title level={5} style={{ marginTop: 0, marginBottom: 8 }}>
                证明自定义字段（可选）
              </Typography.Title>
              <TemplateFieldMappingsEditor
                value={detailMappings}
                onChange={next =>
                  currentDetailVersion &&
                  setDetailMappingsDraft({ versionId: currentDetailVersion.id, items: next })
                }
                lockedSystemVars={CERTIFICATE_LOCKED_SYSTEM_VARS}
                allowApplicationSource
                disabled={!canManage}
              />
            </div>

            <div>
              <Typography.Title level={5} style={{ marginTop: 0, marginBottom: 8 }}>
                不可变版本历史（共 {detailState.data.versions.length} 版）
              </Typography.Title>
              <Table<CertificateTemplateVersion>
                rowKey="id"
                size="small"
                pagination={false}
                scroll={{ x: 926 }}
                dataSource={detailState.data.versions}
                locale={{
                  emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无版本记录" />,
                }}
                columns={[
                  {
                    title: '版本',
                    width: 96,
                    render: (_, v) => (
                      <Space size={4}>
                        <Tag
                          color={
                            v.id === detailState.data?.template.current_version_id
                              ? 'blue'
                              : 'default'
                          }
                        >
                          {`v${v.version_no}`}
                        </Tag>
                        {v.id === detailState.data?.template.current_version_id && (
                          <Tag color="green">当前</Tag>
                        )}
                      </Space>
                    ),
                  },
                  { title: '原文件名', dataIndex: 'file_name', width: 150, ellipsis: true },
                  { title: '绑定底板', dataIndex: 'baseplate_name', width: 120, ellipsis: true },
                  { title: '修订说明', dataIndex: 'change_note', width: 120, ellipsis: true },
                  {
                    title: '上传人 / 时间',
                    width: 190,
                    onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                    onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
                    render: (_, v) => `${v.created_by_name} · ${formatDateTime(v.created_at)}`,
                  },
                  {
                    title: '操作',
                    width: 250,
                    render: (_, v) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        {canManage && v.id !== detailState.data?.template.current_version_id && (
                          <Popconfirm
                            title={`确认将 v${v.version_no} 发布为当前生效版本？`}
                            description="切换后新办理的证明将使用该版本底稿，不影响已开具的历史证明。"
                            okText="确认发布"
                            cancelText="取消"
                            onConfirm={() =>
                              void handlePublishVersion(detailState.data!.template.id, v)
                            }
                          >
                            <Button
                              type="link"
                              size="small"
                              loading={saveMut.pending && publishingVersionId === v.id}
                            >
                              发布为当前版本
                            </Button>
                          </Popconfirm>
                        )}
                        <Button
                          type="link"
                          size="small"
                          onClick={() => void runPreviewPdf(detailState.data!.template.id, v)}
                        >
                          试填预览 PDF
                        </Button>
                        <Button
                          type="link"
                          size="small"
                          href={certificatesApi.versionDownloadPath(
                            detailState.data!.template.id,
                            v.id,
                          )}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          下载 Word
                        </Button>
                      </div>
                    ),
                  },
                ]}
              />
            </div>
          </div>
        ) : (
          <Spin />
        )}
      </Drawer>

      {/* 版本试填预览弹窗 */}
      <Modal
        open={Boolean(previewModal)}
        destroyOnHidden
        title={previewModal ? `证明试填预览（v${previewModal.version.version_no}）` : '证明试填预览'}
        width={880}
        onCancel={closePreviewModal}
        footer={null}
      >
        {previewError && <Alert type="error" showIcon title={previewError.message} />}
        {previewPending && !previewModal?.blobUrl && (
          <div style={{ padding: 48, textAlign: 'center' }}>
            <Spin description="正在合成预盖章证明预览 PDF..." />
          </div>
        )}
        {previewModal?.blobUrl && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
            <Alert
              type="info"
              showIcon
              title={
                previewModal.baseplateApplied
                  ? previewModal.baseplateSource === 'TEMPLATE'
                    ? `预览合成成功（共 ${previewModal.pages} 页，已沿用模板预盖章底板，未触发飞书推送）`
                    : `预览合成成功（共 ${previewModal.pages} 页，已叠加本版预盖章底板，未触发飞书推送）`
                  : `正文预览成功（共 ${previewModal.pages} 页，未绑定预盖章底板；本次仅为正文预览，不能作为可发送成品）`
              }
            />
            <iframe
              title="证明版本试填预览 PDF"
              src={previewModal.blobUrl}
              style={{ width: '100%', height: 500, border: '1px solid #e5e7eb', borderRadius: 6 }}
            />
          </div>
        )}
      </Modal>

      {/* 证明标准化占位变量速查抽屉 */}
      <Drawer
        open={guideOpen}
        size={640}
        title="证明模板可用字段速查"
        onClose={() => setGuideOpen(false)}
      >
        <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
          <Alert
            type="info"
            showIcon
            title="在 Word 模板中直接写入 {{字段名}} 即可由系统自动填充"
            description="点击右侧按钮可复制占位符到 Word 中使用；若需新增业务自定义字段，可在上传或编辑模板的「证明自定义字段」中声明。"
          />
          {varState.loading ? (
            <Spin />
          ) : varState.error ? (
            <ResourceState error={varState.error} reload={varState.reload} />
          ) : (
            <Collapse
              defaultActiveKey={variableGroups.map(([g]) => g)}
              items={variableGroups.map(([groupName, vars]) => ({
                key: groupName,
                label: `${groupName}（${vars.length}）`,
                children: (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                    {vars.map(v => (
                      <div
                        key={v.key}
                        style={{
                          display: 'flex',
                          justifyContent: 'space-between',
                          alignItems: 'center',
                          gap: 8,
                          padding: '6px 8px',
                          borderRadius: 6,
                          background: '#fafafa',
                        }}
                      >
                        <div>
                          <Tag color="blue">{`{{${v.key}}}`}</Tag>
                          <Typography.Text>{v.description || v.label}</Typography.Text>
                          {v.example && (
                            <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
                              （示例：{v.example}）
                            </Typography.Text>
                          )}
                        </div>
                        <Button
                          size="small"
                          onClick={() => {
                            const token = `{{${v.key}}}`;
                            if (navigator.clipboard?.writeText) {
                              void navigator.clipboard.writeText(token).then(
                                () => message.success(`已复制 ${token}`),
                                () => message.info(`请复制占位符：${token}`),
                              );
                            } else {
                              message.info(`请复制占位符：${token}`);
                            }
                          }}
                        >
                          复制占位符
                        </Button>
                      </div>
                    ))}
                  </div>
                ),
              }))}
            />
          )}
        </div>
      </Drawer>

      <Modal
        open={Boolean(deleteTarget)}
        destroyOnHidden
        title="删除证明模板草稿"
        okText="确认删除草稿"
        cancelText="取消"
        okButtonProps={{ danger: true, disabled: !deleteReason.trim() }}
        confirmLoading={deleteDraftMut.pending}
        onCancel={closeDeleteModal}
        onOk={() => void handleConfirmDeleteDraft()}
      >
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title="仅可删除从未发布且 0 引用的草稿模板，删除后不可恢复"
            description={deleteTarget ? `模板：${deleteTarget.name}（${deleteTarget.code}）` : undefined}
          />
          {deleteDraftMut.error && (
            <Alert type="error" showIcon title={deleteDraftMut.error.message} />
          )}
          <label htmlFor="delete-cert-template-reason">删除原因（必填）</label>
          <Input.TextArea
            id="delete-cert-template-reason"
            rows={3}
            maxLength={500}
            placeholder="请填写删除原因（如测试误建草稿、重复草稿等）"
            value={deleteReason}
            onChange={e => setDeleteReason(e.target.value)}
          />
        </Space>
      </Modal>
    </div>
  );
}
