import { useCallback, useEffect, useRef, useState } from 'react';
import { DownOutlined } from '@ant-design/icons';
import {
  Alert,
  Button,
  Collapse,
  Descriptions,
  Drawer,
  Dropdown,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tag,
  Typography,
  message,
  type MenuProps,
} from 'antd';
import { FileUploadButton } from '../../shared/components/FileUploadButton';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { TemplateFieldMappingsEditor } from './TemplateFieldMappingsEditor';
import {
  CONTRACT_LOCKED_SYSTEM_VARS,
  normalizeFieldMappings,
  type TemplateFieldMappingItem,
} from './templateFieldMappings';
import {
  contractTemplatesApi,
  type ContractTemplateDetail,
  type ContractTemplateItem,
  type ContractTemplateVersion,
  type ContractVariableCatalog,
} from './contractTemplatesApi';

const STATUS_META: Record<string, { label: string; color: string }> = {
  DRAFT: { label: '草稿', color: 'default' },
  PUBLISHED: { label: '已发布', color: 'success' },
  DISABLED: { label: '已停用', color: 'error' },
};

const ANCHOR_LABELS: Record<string, string> = {
  corp_seal: '企业公章锚点',
  person_sign: '员工签字锚点',
  corp_date: '甲方签署日期锚点',
  person_date: '乙方签署日期锚点',
};

const CONTRACT_TYPE_FALLBACK = [
  '劳动合同',
  '实习生协议',
  '兼职劳务合同',
  '劳务协议',
  '补充协议',
  '协商解除协议',
  '社保专项确认书',
];

function generateAutoTemplateCode(): string {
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
  return `tpl_${yyyymmdd}_${rand}`;
}

export function ContractTemplatesTab({
  canManage,
  canDispatch = false,
  onBatchDispatchTemplate,
}: {
  canManage: boolean;
  canDispatch?: boolean;
  onBatchDispatchTemplate?: (template: ContractTemplateItem) => void;
}) {
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [typeFilter, setTypeFilter] = useState<string | undefined>();
  const [keyword, setKeyword] = useState('');
  const [page, setPage] = useState(1);

  const loadList = useCallback(
    (signal: AbortSignal) =>
      contractTemplatesApi.listTemplates(
        {
          page,
          page_size: 20,
          ...(statusFilter ? { status: statusFilter } : {}),
          ...(typeFilter ? { contract_type: typeFilter } : {}),
          ...(keyword.trim() ? { keyword: keyword.trim() } : {}),
        },
        signal,
      ),
    [page, statusFilter, typeFilter, keyword],
  );
  const listState = useResource(loadList, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const loadVariables = useCallback(
    (signal: AbortSignal) => contractTemplatesApi.variables(signal),
    [],
  );
  const varState = useResource(loadVariables, { refreshOnPermissionsChanged: true });

  const [guideOpen, setGuideOpen] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [createInputKey, setCreateInputKey] = useState(0);
  const [createFile, setCreateFile] = useState<File | null>(null);
  const [createCustomMappings, setCreateCustomMappings] = useState<TemplateFieldMappingItem[]>([]);
  const [createResult, setCreateResult] = useState<ContractTemplateDetail | null>(null);
  const [createForm] = Form.useForm();
  const createMut = useMutation();

  const [uploadTarget, setUploadTarget] = useState<ContractTemplateItem | null>(null);
  const [uploadInputKey, setUploadInputKey] = useState(0);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadCustomMappings, setUploadCustomMappings] = useState<TemplateFieldMappingItem[]>([]);
  const [uploadResult, setUploadResult] = useState<ContractTemplateDetail | null>(null);
  const [uploadForm] = Form.useForm();
  const uploadMut = useMutation();
  const uploadPrefillSeqRef = useRef(0);
  const uploadPrefillAbortRef = useRef<AbortController | null>(null);

  const [detailId, setDetailId] = useState<number | null>(null);
  const loadDetail = useCallback(
    (signal: AbortSignal) =>
      detailId ? contractTemplatesApi.getTemplate(detailId, signal) : Promise.resolve(null),
    [detailId],
  );
  const detailState = useResource(loadDetail, {
    preserveDataOnReload: false,
    refreshOnPermissionsChanged: true,
  });
  const [configForm] = Form.useForm();
  const [detailMappingsDraft, setDetailMappingsDraft] = useState<{
    versionId: number;
    items: TemplateFieldMappingItem[];
  } | null>(null);
  const saveMut = useMutation();
  const [publishingVersionId, setPublishingVersionId] = useState<number | null>(null);

  const detailMappings = (() => {
    const ver = detailState.data?.current_version;
    if (!ver) return [];
    if (detailMappingsDraft && detailMappingsDraft.versionId === ver.id) {
      return detailMappingsDraft.items;
    }
    const base = normalizeFieldMappings(ver.field_mappings ?? []);
    const seen = new Set(base.map(item => item.var));
    for (const varName of ver.declared_variables ?? []) {
      const clean = String(varName).trim();
      if (!clean || seen.has(clean)) continue;
      seen.add(clean);
      base.push({
        var: clean,
        source: CONTRACT_LOCKED_SYSTEM_VARS.has(clean) ? 'system' : 'manual',
        resolver_key: '',
        required: true,
        default_value: '',
        empty_display: '',
        format: '',
      });
    }
    return base;
  })();

  const previewReqIdRef = useRef(0);
  const [previewState, setPreviewState] = useState<{
    templateId: number;
    version: ContractTemplateVersion;
    blobUrl: string | null;
    pages: number;
    cacheHit: boolean;
    overridesText: string;
  } | null>(null);
  const previewMut = useMutation();
  const deleteDraftMut = useMutation();
  const [deleteTarget, setDeleteTarget] = useState<{ id: number; name: string; code: string } | null>(null);
  const [deleteReason, setDeleteReason] = useState('');

  const resetSaveError = saveMut.reset;
  useEffect(() => {
    resetSaveError();
  }, [detailId, resetSaveError]);

  useEffect(() => {
    const d = detailState.data;
    if (!d) return;
    const anchors = (d.sign_anchors ?? {}) as Record<string, { keyword?: string } | undefined>;
    const term = d.default_term_config ?? {};
    const cross = d.cross_page_seal_config ?? {};
    configForm.setFieldsValue({
      name: d.name,
      contract_type: d.contract_type,
      allow_manual_select: d.allow_manual_select,
      enable_cross_page_seal: d.enable_cross_page_seal,
      position_y_ratio: typeof cross.position_y_ratio === 'number' ? cross.position_y_ratio : 0.5,
      term_type: term.term_type === 'open_ended' ? 'open_ended' : 'fixed',
      contract_years: term.contract_years ?? 3,
      probation_months: term.probation_months ?? 3,
      anchor_corp_seal: anchors.corp_seal?.keyword ?? '甲方（公章）：',
      anchor_person_sign: anchors.person_sign?.keyword ?? '乙方（签字）：',
      anchor_corp_date: anchors.corp_date?.keyword ?? '甲方签署日期：',
      anchor_person_date: anchors.person_date?.keyword ?? '乙方签署日期：',
      change_note: '',
    });
  }, [detailState.data, configForm]);

  useEffect(() => {
    return () => {
      uploadPrefillSeqRef.current += 1;
      uploadPrefillAbortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    return () => {
      if (previewState?.blobUrl) URL.revokeObjectURL(previewState.blobUrl);
    };
  }, [previewState?.blobUrl]);

  const contractTypes = listState.data?.contract_types?.length
    ? listState.data.contract_types
    : CONTRACT_TYPE_FALLBACK;

  function closeCreateModal() {
    setCreateOpen(false);
    setCreateFile(null);
    setCreateCustomMappings([]);
    setCreateResult(null);
    setCreateInputKey(k => k + 1);
    createMut.reset();
  }

  function closeUploadModal() {
    uploadPrefillSeqRef.current += 1;
    uploadPrefillAbortRef.current?.abort();
    uploadPrefillAbortRef.current = null;
    setUploadTarget(null);
    setUploadFile(null);
    setUploadCustomMappings([]);
    setUploadResult(null);
    setUploadInputKey(k => k + 1);
    uploadMut.reset();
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
      () => contractTemplatesApi.deleteTemplate(deletedId, deleteReason.trim()),
      () => {
        message.success(`已删除草稿模板「${deleteTarget.name}」`);
        setDeleteReason('');
        setDeleteTarget(null);
        if (detailId === deletedId) {
          setDetailMappingsDraft(null);
          setDetailId(null);
        }
        listState.reload();
      },
    );
  }

  function extractExistingManualMappings(detail: ContractTemplateDetail | null | undefined): TemplateFieldMappingItem[] {
    const raw = detail?.current_version?.field_mappings ?? [];
    return normalizeFieldMappings(raw).filter(
      item => !CONTRACT_LOCKED_SYSTEM_VARS.has(item.var) && item.source === 'manual',
    );
  }

  function openUploadModal(row: ContractTemplateItem) {
    uploadPrefillAbortRef.current?.abort();
    const seq = ++uploadPrefillSeqRef.current;
    uploadForm.resetFields();
    uploadForm.setFieldsValue({ publish_immediately: false, change_note: '' });
    setUploadFile(null);
    setUploadResult(null);
    setUploadInputKey(k => k + 1);
    uploadMut.reset();
    setUploadTarget(row);
    if (detailState.data?.id === row.id) {
      setUploadCustomMappings(extractExistingManualMappings(detailState.data));
      return;
    }
    setUploadCustomMappings([]);
    const controller = new AbortController();
    uploadPrefillAbortRef.current = controller;
    void contractTemplatesApi
      .getTemplate(row.id, controller.signal)
      .then(detail => {
        if (uploadPrefillSeqRef.current !== seq || controller.signal.aborted) return;
        setUploadCustomMappings(extractExistingManualMappings(detail));
      })
      .catch(() => {
        // Prefill is best-effort; user can still add custom variables manually
      });
  }

  async function handleCreateSubmit() {
    const values = await createForm.validateFields();
    if (!createFile) {
      message.warning('请先选择 .docx 格式的 Word 模板文件');
      return;
    }
    const fd = new FormData();
    fd.append('code', generateAutoTemplateCode());
    fd.append('name', values.name.trim());
    fd.append('contract_type', values.contract_type);
    fd.append('enable_cross_page_seal', values.enable_cross_page_seal ? 'true' : 'false');
    fd.append('allow_manual_select', values.allow_manual_select ? 'true' : 'false');
    fd.append('change_note', (values.change_note || '').trim());
    fd.append(
      'default_term_config_json',
      JSON.stringify({
        term_type: values.term_type || 'fixed',
        contract_years: values.term_type === 'open_ended' ? null : values.contract_years ?? 3,
        probation_months: values.probation_months ?? 3,
      }),
    );
    if (createCustomMappings.length > 0) {
      fd.append('field_mappings_json', JSON.stringify(createCustomMappings));
    }
    fd.append('file', createFile);
    await createMut.run(
      () => contractTemplatesApi.createTemplate(fd),
      created => {
        setCreateResult(created);
        message.success(`模板「${created.name}」体检通过并已创建 v1 草稿`);
        listState.reload();
      },
    );
  }

  async function handlePublishVersion(templateId: number, version: ContractTemplateVersion) {
    setPublishingVersionId(version.id);
    try {
      await saveMut.run(
        () =>
          contractTemplatesApi.updateTemplate(templateId, {
            current_version_id: version.id,
            status: 'PUBLISHED',
            change_note: `将 v${version.version_no} 发布为当前生效版本`,
          }),
        () => {
          message.success(`已将 v${version.version_no} 发布为当前生效版本`);
          listState.reload();
          detailState.reload();
        },
      );
    } finally {
      setPublishingVersionId(prev => (prev === version.id ? null : prev));
    }
  }

  async function handleUploadVersionSubmit() {
    if (!uploadTarget) return;
    const values = await uploadForm.validateFields();
    if (!uploadFile) {
      message.warning('请先选择新版 .docx 文件');
      return;
    }
    const fd = new FormData();
    fd.append('change_note', (values.change_note || '').trim());
    fd.append('publish_immediately', values.publish_immediately ? 'true' : 'false');
    if (uploadCustomMappings.length > 0) {
      fd.append('field_mappings_json', JSON.stringify(uploadCustomMappings));
    }
    fd.append('file', uploadFile);
    await uploadMut.run(
      () => contractTemplatesApi.uploadVersion(uploadTarget.id, fd),
      updated => {
        setUploadResult(updated);
        setDetailMappingsDraft(null);
        message.success(`已上传新版本 v${updated.versions[0]?.version_no ?? ''}，体检通过`);
        listState.reload();
        if (detailId === uploadTarget.id) detailState.reload();
      },
    );
  }

  async function handleSaveConfig(targetStatus?: 'PUBLISHED' | 'DISABLED') {
    const d = detailState.data;
    if (!d) return;
    const values = await configForm.validateFields();
    const existingAnchors = (d.sign_anchors ?? {}) as Record<string, Record<string, unknown>>;
    await saveMut.run(
      () =>
        contractTemplatesApi.updateTemplate(d.id, {
          name: values.name.trim(),
          contract_type: values.contract_type,
          allow_manual_select: Boolean(values.allow_manual_select),
          enable_cross_page_seal: Boolean(values.enable_cross_page_seal),
          cross_page_seal_config: {
            ...(d.cross_page_seal_config ?? {}),
            position_y_ratio: Number(values.position_y_ratio ?? 0.5),
            page_range:
              typeof d.cross_page_seal_config?.page_range === 'string'
                ? d.cross_page_seal_config.page_range
                : 'all',
          },
          default_term_config: {
            term_type: values.term_type || 'fixed',
            contract_years:
              values.term_type === 'open_ended' ? null : Number(values.contract_years ?? 3),
            probation_months: Number(values.probation_months ?? 0),
          },
          sign_anchors: {
            corp_seal: {
              ...(existingAnchors.corp_seal ?? {}),
              keyword: (values.anchor_corp_seal || '甲方（公章）：').trim(),
            },
            person_sign: {
              ...(existingAnchors.person_sign ?? {}),
              keyword: (values.anchor_person_sign || '乙方（签字）：').trim(),
            },
            corp_date: {
              ...(existingAnchors.corp_date ?? {}),
              keyword: (values.anchor_corp_date || '甲方签署日期：').trim(),
            },
            person_date: {
              ...(existingAnchors.person_date ?? {}),
              keyword: (values.anchor_person_date || '乙方签署日期：').trim(),
            },
          },
          ...(detailMappings.length
            ? { field_mappings: detailMappings as unknown as Record<string, unknown>[] }
            : {}),
          change_note: (values.change_note || '').trim(),
          ...(targetStatus ? { status: targetStatus } : {}),
        }),
      () => {
        message.success(
          targetStatus === 'PUBLISHED'
            ? '模板试渲染校验通过，已发布可用'
            : targetStatus === 'DISABLED'
              ? '模板已停用'
              : '模板配置已保存',
        );
        setDetailMappingsDraft(null);
        listState.reload();
        detailState.reload();
      },
    );
  }

  async function handleQuickStatus(row: ContractTemplateItem, status: 'PUBLISHED' | 'DISABLED') {
    await saveMut.run(
      () => contractTemplatesApi.updateTemplate(row.id, { status, change_note: '' }),
      () => {
        message.success(status === 'PUBLISHED' ? '模板已发布' : '模板已停用');
        listState.reload();
        if (detailId === row.id) detailState.reload();
      },
    );
  }

  async function runPreviewPdf(
    templateId: number,
    version: ContractTemplateVersion,
    overridesText = '{}',
  ) {
    let fieldOverrides: Record<string, string> = {};
    try {
      const parsed = JSON.parse(overridesText || '{}');
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        fieldOverrides = Object.fromEntries(
          Object.entries(parsed).map(([k, v]) => [k, String(v ?? '')]),
        );
      }
    } catch {
      message.error('覆盖字段必须是合法的 JSON 对象（如 {"员工姓名": "李四"}）');
      return;
    }
    const reqId = ++previewReqIdRef.current;
    if (previewState?.blobUrl) URL.revokeObjectURL(previewState.blobUrl);
    setPreviewState({
      templateId,
      version,
      blobUrl: null,
      pages: 0,
      cacheHit: false,
      overridesText,
    });
    await previewMut.run(
      () => contractTemplatesApi.previewPdf(templateId, version.id, { field_overrides: fieldOverrides }),
      res => {
        const url = URL.createObjectURL(res.blob);
        if (previewReqIdRef.current !== reqId) {
          URL.revokeObjectURL(url);
          return;
        }
        setPreviewState({
          templateId,
          version,
          blobUrl: url,
          pages: res.pages,
          cacheHit: res.cacheHit,
          overridesText,
        });
      },
    );
  }

  function closePreviewModal() {
    previewReqIdRef.current += 1;
    if (previewState?.blobUrl) URL.revokeObjectURL(previewState.blobUrl);
    setPreviewState(null);
    previewMut.reset();
  }

  function renderInspectionSummary(version?: ContractTemplateVersion | null) {
    if (!version) return null;
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8, marginTop: 12 }}>
        <Alert
          type="success"
          showIcon
          title={`v${version.version_no} 安全体检通过`}
          description={`识别到 ${version.declared_variables.length} 个占位变量，4 类签章/日期锚点全部命中。`}
        />
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {Object.entries(version.detected_anchors || {}).map(([k, count]) => (
            <Tag key={k} color={count > 0 ? 'green' : 'red'}>
              {ANCHOR_LABELS[k] || k}：命中 {count} 处
            </Tag>
          ))}
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
          {version.declared_variables.map(v => (
            <Tag key={v} color="blue">{`{{${v}}}`}</Tag>
          ))}
        </div>
      </div>
    );
  }

  function renderVariableReference(catalog: ContractVariableCatalog) {
    const items = catalog.groups.map(group => {
      const vars = catalog.items.filter(item => item.group === group.key);
      return {
        key: group.key,
        label: `${group.label}（${vars.length}）`,
        children: (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {vars.map(item => (
              <div
                key={item.name}
                style={{
                  display: 'flex',
                  flexWrap: 'wrap',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 8,
                  padding: '4px 8px',
                  borderRadius: 6,
                  background: '#fafafa',
                }}
              >
                <div>
                  <Tag color="geekblue">{item.placeholder}</Tag>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    {item.description}（示例：{item.mock_value}）
                  </Typography.Text>
                </div>
                <Button
                  size="small"
                  onClick={() => {
                    void navigator.clipboard?.writeText(item.placeholder);
                    message.success(`已复制 ${item.placeholder}`);
                  }}
                >
                  复制占位符
                </Button>
              </div>
            ))}
          </div>
        ),
      };
    });
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {catalog.deprecated_variables.map(dep => (
          <Alert
            key={dep.name}
            type="warning"
            showIcon
            title={`禁止使用 {{${dep.name}}}`}
            description={dep.message}
          />
        ))}
        <Collapse size="small" items={items} />
      </div>
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          <Input
            aria-label="搜索模板名称或编号"
            placeholder="搜索模板名称或编号"
            allowClear
            style={{ width: 220 }}
            value={keyword}
            onChange={e => {
              setKeyword(e.target.value);
              setPage(1);
            }}
          />
          <Select
            aria-label="筛选模板状态"
            placeholder="状态"
            allowClear
            style={{ width: 130 }}
            value={statusFilter}
            onChange={v => {
              setStatusFilter(v);
              setPage(1);
            }}
            options={Object.entries(STATUS_META).map(([value, meta]) => ({ value, label: meta.label }))}
          />
          <Select
            aria-label="筛选合同类型"
            placeholder="合同类型"
            allowClear
            style={{ width: 150 }}
            value={typeFilter}
            onChange={v => {
              setTypeFilter(v);
              setPage(1);
            }}
            options={contractTypes.map(v => ({ value: v, label: v }))}
          />
          <Button onClick={listState.reload}>刷新</Button>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          <Button onClick={() => setGuideOpen(true)}>变量速查指南</Button>
          {canManage && (
            <Button
              type="primary"
              onClick={() => {
                createForm.resetFields();
                createForm.setFieldsValue({
                  contract_type: '劳动合同',
                  allow_manual_select: true,
                  enable_cross_page_seal: false,
                  term_type: 'fixed',
                  contract_years: 3,
                  probation_months: 3,
                });
                setCreateFile(null);
                setCreateCustomMappings([]);
                setCreateResult(null);
                setCreateInputKey(k => k + 1);
                createMut.reset();
                setCreateOpen(true);
              }}
            >
              新建合同模板
            </Button>
          )}
        </div>
      </div>

      {saveMut.error && detailId === null && (
        <Alert type="error" showIcon title={saveMut.error.message} closable onClose={saveMut.reset} />
      )}

      {listState.error ? (
        <ResourceState error={listState.error} reload={listState.reload} />
      ) : (
        <Table<ContractTemplateItem>
          rowKey="id"
          loading={listState.loading}
          dataSource={listState.data?.items ?? []}
          scroll={{ x: 'max-content' }}
          pagination={{
            current: page,
            pageSize: 20,
            total: listState.data?.total ?? 0,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无合同模板" />
            ),
          }}
          columns={[
            { title: '模板编号', dataIndex: 'code', width: 160 },
            { title: '模板名称', dataIndex: 'name', width: 220 },
            { title: '合同类型', dataIndex: 'contract_type', width: 130 },
            {
              title: '当前版本',
              width: 100,
              render: (_, row) =>
                row.current_version_no ? <Tag color="blue">{`v${row.current_version_no}`}</Tag> : '—',
            },
            {
              title: '骑缝章',
              width: 90,
              render: (_, row) =>
                row.enable_cross_page_seal ? <Tag color="cyan">开启</Tag> : <Tag>关闭</Tag>,
            },
            {
              title: '状态',
              width: 100,
              render: (_, row) => {
                const meta = STATUS_META[row.status] ?? { label: '状态待识别', color: 'default' };
                return <Tag color={meta.color}>{meta.label}</Tag>;
              },
            },
            {
              title: '绑定规则',
              width: 130,
              render: (_, row) => `${row.active_rule_count} 启用 / ${row.total_rule_count} 总计`,
            },
            { title: '最近更新人', dataIndex: 'updated_by_name', width: 110 },
            {
              title: '更新时间',
              width: 165,
              render: (_, row) => formatDateTime(row.updated_at),
            },
            {
              title: '操作',
              key: 'actions',
              fixed: 'right',
              width: canManage && canDispatch ? 220 : canManage ? 148 : canDispatch ? 156 : 104,
              render: (_, row) => {
                const showBatchDispatch =
                  canDispatch &&
                  row.status === 'PUBLISHED' &&
                  row.allow_manual_select &&
                  Boolean(onBatchDispatchTemplate);
                const moreItems: MenuProps['items'] = canManage
                  ? [
                      {
                        key: 'upload',
                        label: '上传新版',
                        onClick: () => openUploadModal(row),
                      },
                      ...(row.status !== 'PUBLISHED'
                        ? [
                            {
                              key: 'publish',
                              label: '发布',
                              disabled: saveMut.pending,
                              onClick: () => void handleQuickStatus(row, 'PUBLISHED'),
                            },
                          ]
                        : [
                            {
                              key: 'disable',
                              label: '停用',
                              danger: true,
                              disabled: saveMut.pending,
                              onClick: () => void handleQuickStatus(row, 'DISABLED'),
                            },
                          ]),
                      ...(row.status === 'DRAFT' && row.can_delete
                        ? [
                            {
                              key: 'delete-draft',
                              label: '删除草稿',
                              danger: true,
                              onClick: () => openDeleteModal(row),
                            },
                          ]
                        : []),
                    ]
                  : [];
                return (
                  <div style={{ display: 'inline-flex', alignItems: 'center', gap: 2, whiteSpace: 'nowrap' }}>
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 4 }}
                      onClick={() => {
                        saveMut.reset();
                        setDetailMappingsDraft(null);
                        setDetailId(row.id);
                      }}
                    >
                      查看与配置
                    </Button>
                    {showBatchDispatch && onBatchDispatchTemplate && (
                      <Button
                        type="link"
                        size="small"
                        style={{ paddingInline: 4 }}
                        onClick={() => onBatchDispatchTemplate(row)}
                      >
                        批量发送
                      </Button>
                    )}
                    {canManage && moreItems.length > 0 && (
                      <Dropdown menu={{ items: moreItems }} trigger={['click']}>
                        <Button
                          type="link"
                          size="small"
                          style={{ paddingInline: 4 }}
                          aria-label={`更多操作 ${row.name}`}
                        >
                          更多 <DownOutlined style={{ fontSize: 11 }} />
                        </Button>
                      </Dropdown>
                    )}
                  </div>
                );
              },
            },
          ]}
        />
      )}

      {/* 变量速查指南抽屉（0 模板时也可查阅） */}
      <Drawer
        open={guideOpen}
        title="合同模板标准化白名单变量速查指南"
        size="large"
        onClose={() => setGuideOpen(false)}
      >
        {varState.error ? (
          <ResourceState error={varState.error} reload={varState.reload} />
        ) : varState.data ? (
          renderVariableReference(varState.data)
        ) : (
          <Spin />
        )}
      </Drawer>

      {/* 新建模板并上传 v1 弹窗 */}
      <Modal
        open={createOpen}
        destroyOnHidden
        title="新建合同模板"
        width={860}
        styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
        onCancel={closeCreateModal}
        footer={
          <Space>
            <Button onClick={closeCreateModal}>{createResult ? '完成并关闭' : '关闭'}</Button>
            {!createResult && (
              <Button
                type="primary"
                loading={createMut.pending}
                onClick={() => void handleCreateSubmit()}
              >
                上传并检查
              </Button>
            )}
          </Space>
        }
      >
        <Form form={createForm} layout="vertical" disabled={Boolean(createResult)}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item
              label="模板名称"
              name="name"
              rules={[{ required: true, whitespace: true, message: '请输入模板名称' }]}
            >
              <Input placeholder="例如 重庆沐晨-全职劳动合同（标准版）" />
            </Form.Item>
            <Form.Item
              label="合同类型"
              name="contract_type"
              rules={[{ required: true, message: '请选择合同类型' }]}
            >
              <Select options={contractTypes.map(v => ({ value: v, label: v }))} />
            </Form.Item>
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
            <Form.Item label="默认期限类型" name="term_type">
              <Select
                options={[
                  { value: 'fixed', label: '固定期限' },
                  { value: 'open_ended', label: '无固定期限' },
                ]}
              />
            </Form.Item>
            <Form.Item label="默认合同年限（年）" name="contract_years">
              <InputNumber min={0.5} max={50} step={0.5} style={{ width: '100%' }} />
            </Form.Item>
            <Form.Item label="默认试用期（月）" name="probation_months">
              <InputNumber min={0} max={6} style={{ width: '100%' }} />
            </Form.Item>
          </div>
          <div style={{ display: 'flex', gap: 24 }}>
            <Form.Item label="加盖企业骑缝章" name="enable_cross_page_seal" valuePropName="checked">
              <Switch />
            </Form.Item>
            <Form.Item label="允许批量发送时手动选择" name="allow_manual_select" valuePropName="checked">
              <Switch />
            </Form.Item>
          </div>
          <Form.Item label="Word 底稿（仅支持 .docx，最大 10MB）" required>
            <FileUploadButton
              key={createInputKey}
              ariaLabel="选择新建模板Word文件"
              accept=".docx"
              disabled={Boolean(createResult)}
              fileName={createFile?.name}
              placeholder="支持 .docx，最大 10MB"
              onClear={() => setCreateFile(null)}
              onFileChange={picked => setCreateFile(picked ?? null)}
            />
          </Form.Item>
          <Form.Item label="修订说明" name="change_note">
            <Input placeholder="例如 初始标准版本上传" />
          </Form.Item>
          <Form.Item label="合同自定义字段（可选）">
            <TemplateFieldMappingsEditor
              value={createCustomMappings}
              onChange={setCreateCustomMappings}
              lockedSystemVars={CONTRACT_LOCKED_SYSTEM_VARS}
              allowApplicationSource={false}
              disabled={Boolean(createResult)}
            />
          </Form.Item>
        </Form>
        {createMut.error && (
          <Alert
            type="error"
            showIcon
            title="模板安全体检未通过"
            description={createMut.error.message}
            style={{ marginTop: 8 }}
          />
        )}
        {createResult && renderInspectionSummary(createResult.current_version)}
      </Modal>

      {/* 上传新版本弹窗 */}
      <Modal
        open={Boolean(uploadTarget)}
        destroyOnHidden
        title={`上传新版本 Word 底稿：${uploadTarget?.name ?? ''}`}
        width={720}
        styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
        onCancel={closeUploadModal}
        footer={
          <Space>
            <Button onClick={closeUploadModal}>{uploadResult ? '完成并关闭' : '关闭'}</Button>
            {!uploadResult && (
              <Button
                type="primary"
                loading={uploadMut.pending}
                onClick={() => void handleUploadVersionSubmit()}
              >
                上传并生成新版本
              </Button>
            )}
          </Space>
        }
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title="不可变版本保护"
          description="上传新版将自动递增版本号（vN+1），旧版本及其已签/在途合同记录永久只读，不会被覆盖。"
        />
        <Form form={uploadForm} layout="vertical" disabled={Boolean(uploadResult)}>
          <Form.Item label="新版 Word 底稿（.docx）" required>
            <FileUploadButton
              key={uploadInputKey}
              ariaLabel="选择新版Word文件"
              accept=".docx"
              disabled={Boolean(uploadResult)}
              fileName={uploadFile?.name}
              placeholder="支持 .docx 文件"
              onClear={() => setUploadFile(null)}
              onFileChange={picked => setUploadFile(picked ?? null)}
            />
          </Form.Item>
          <Form.Item label="本次修订说明" name="change_note">
            <Input placeholder="请简述本次条款调整要点" />
          </Form.Item>
          <Form.Item
            label="体检并试渲染通过后立即发布生效"
            name="publish_immediately"
            valuePropName="checked"
          >
            <Switch />
          </Form.Item>
          <Form.Item label="合同自定义字段（可选）">
            <TemplateFieldMappingsEditor
              value={uploadCustomMappings}
              onChange={setUploadCustomMappings}
              lockedSystemVars={CONTRACT_LOCKED_SYSTEM_VARS}
              allowApplicationSource={false}
              disabled={Boolean(uploadResult)}
            />
          </Form.Item>
        </Form>
        {uploadMut.error && (
          <Alert type="error" showIcon title="新版体检未通过" description={uploadMut.error.message} />
        )}
        {uploadResult && renderInspectionSummary(uploadResult.versions[0])}
      </Modal>

      {/* 模板详情、配置、变量速查与不可变版本历史抽屉 */}
      <Drawer
        open={detailId !== null}
        title={detailState.data ? `合同模板详情：${detailState.data.name}` : '合同模板详情'}
        size={980}
        onClose={() => {
          saveMut.reset();
          setDetailMappingsDraft(null);
          setDetailId(null);
        }}
        extra={
          canManage && detailState.data ? (
            <Space>
              <Button loading={saveMut.pending} onClick={() => void handleSaveConfig()}>
                保存配置
              </Button>
              {detailState.data.status !== 'PUBLISHED' && (
                <Button
                  type="primary"
                  loading={saveMut.pending}
                  onClick={() => void handleSaveConfig('PUBLISHED')}
                >
                  校验并发布
                </Button>
              )}
              {detailState.data.status === 'PUBLISHED' && (
                <Button
                  danger
                  loading={saveMut.pending}
                  onClick={() => void handleSaveConfig('DISABLED')}
                >
                  停用模板
                </Button>
              )}
              {detailState.data.status === 'DRAFT' && detailState.data.can_delete && (
                <Button
                  danger
                  onClick={() =>
                    detailState.data &&
                    openDeleteModal({
                      id: detailState.data.id,
                      name: detailState.data.name,
                      code: detailState.data.code,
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
              <Descriptions.Item label="模板编号">{detailState.data.code}</Descriptions.Item>
              <Descriptions.Item label="当前状态">
                <Tag color={STATUS_META[detailState.data.status]?.color}>
                  {STATUS_META[detailState.data.status]?.label ?? detailState.data.status}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="当前生效版本">
                {detailState.data.current_version_no ? `v${detailState.data.current_version_no}` : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="绑定规则数">
                {detailState.data.active_rule_count} 启用 / {detailState.data.total_rule_count} 总计
              </Descriptions.Item>
            </Descriptions>

            {detailState.data.current_version && (
              <div>
                <Typography.Title level={5} style={{ marginTop: 0, marginBottom: 8 }}>
                  当前版本字段配置（{detailState.data.current_version.declared_variables.length} 个）
                </Typography.Title>
                <TemplateFieldMappingsEditor
                  value={detailMappings}
                  onChange={next =>
                    detailState.data?.current_version &&
                    setDetailMappingsDraft({
                      versionId: detailState.data.current_version.id,
                      items: next,
                    })
                  }
                  lockedSystemVars={CONTRACT_LOCKED_SYSTEM_VARS}
                  allowApplicationSource={false}
                  disabled={!canManage}
                />
              </div>
            )}

            <Form form={configForm} layout="vertical" disabled={!canManage}>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <Form.Item label="模板名称" name="name" rules={[{ required: true, whitespace: true }]}>
                  <Input />
                </Form.Item>
                <Form.Item label="合同类型" name="contract_type" rules={[{ required: true }]}>
                  <Select options={contractTypes.map(v => ({ value: v, label: v }))} />
                </Form.Item>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
                <Form.Item label="默认期限类型" name="term_type">
                  <Select
                    options={[
                      { value: 'fixed', label: '固定期限' },
                      { value: 'open_ended', label: '无固定期限' },
                    ]}
                  />
                </Form.Item>
                <Form.Item label="默认合同年限（年）" name="contract_years">
                  <InputNumber min={0.5} max={50} step={0.5} style={{ width: '100%' }} />
                </Form.Item>
                <Form.Item label="默认试用期（月）" name="probation_months">
                  <InputNumber min={0} max={6} style={{ width: '100%' }} />
                </Form.Item>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
                <Form.Item label="加盖企业骑缝章" name="enable_cross_page_seal" valuePropName="checked">
                  <Switch />
                </Form.Item>
                <Form.Item label="骑缝章纵坐标比例" name="position_y_ratio">
                  <InputNumber min={0.05} max={0.95} step={0.05} style={{ width: '100%' }} />
                </Form.Item>
                <Form.Item label="允许批量发送时手动选择" name="allow_manual_select" valuePropName="checked">
                  <Switch />
                </Form.Item>
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
                <Form.Item label="企业公章锚点关键字" name="anchor_corp_seal">
                  <Input />
                </Form.Item>
                <Form.Item label="员工签字锚点关键字" name="anchor_person_sign">
                  <Input />
                </Form.Item>
                <Form.Item label="甲方签署日期锚点关键字" name="anchor_corp_date">
                  <Input />
                </Form.Item>
                <Form.Item label="乙方签署日期锚点关键字" name="anchor_person_date">
                  <Input />
                </Form.Item>
              </div>
              {canManage && (
                <Form.Item
                  label="本次配置修订说明（修改锚点/骑缝章/期限将在发布时冻结生成新版本）"
                  name="change_note"
                >
                  <Input placeholder="可选填写修订原因" />
                </Form.Item>
              )}
            </Form>

            <div>
              <Typography.Title level={5} style={{ marginTop: 0 }}>
                不可变版本历史（共 {detailState.data.versions.length} 个版本）
              </Typography.Title>
              <Table<ContractTemplateVersion>
                rowKey="id"
                size="small"
                pagination={false}
                scroll={{ x: 'max-content' }}
                dataSource={detailState.data.versions}
                columns={[
                  {
                    title: '版本',
                    width: 115,
                    render: (_, v) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        <Tag
                          color={v.id === detailState.data?.current_version_id ? 'blue' : 'default'}
                        >
                          {`v${v.version_no}`}
                        </Tag>
                        {v.id === detailState.data?.current_version_id && (
                          <Tag color="green">当前</Tag>
                        )}
                      </div>
                    ),
                  },
                  { title: '原文件名', dataIndex: 'file_name', width: 180 },
                  {
                    title: '变量数',
                    width: 75,
                    render: (_, v) => v.declared_variables.length,
                  },
                  {
                    title: '锚点命中',
                    width: 280,
                    render: (_, v) => (
                      <Space size={4} wrap>
                        {Object.entries(v.detected_anchors || {}).map(([k, count]) => (
                          <Tag key={k} color={count > 0 ? 'green' : 'red'}>
                            {`${ANCHOR_LABELS[k] || k}：${count}`}
                          </Tag>
                        ))}
                      </Space>
                    ),
                  },
                  { title: '修订说明', dataIndex: 'change_note', width: 180 },
                  {
                    title: '上传人 / 时间',
                    width: 170,
                    render: (_, v) => `${v.created_by_name} · ${formatDateTime(v.created_at)}`,
                  },
                  {
                    title: '操作',
                    fixed: 'right',
                    width: 280,
                    render: (_, v) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        {canManage && v.id !== detailState.data?.current_version_id && (
                          <Popconfirm
                            title={`确认将 v${v.version_no} 发布为当前生效版本？`}
                            description="切换后新发起的合同将使用该版本底稿，不影响已签署的历史合同。"
                            okText="确认发布"
                            cancelText="取消"
                            onConfirm={() => void handlePublishVersion(detailState.data!.id, v)}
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
                          onClick={() => void runPreviewPdf(detailState.data!.id, v)}
                        >
                          预览 PDF
                        </Button>
                        <Button
                          type="link"
                          size="small"
                          href={contractTemplatesApi.versionDownloadPath(detailState.data!.id, v.id)}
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

            {varState.data && (
              <div>
                <Typography.Title level={5} style={{ marginTop: 0 }}>
                  标准化白名单变量速查栏
                </Typography.Title>
                {renderVariableReference(varState.data)}
              </div>
            )}
          </div>
        ) : null}
      </Drawer>

      {/* PDF 模拟预览弹窗 */}
      <Modal
        open={Boolean(previewState)}
        destroyOnHidden
        title={previewState ? `PDF 模拟预览（v${previewState.version.version_no}）` : 'PDF 模拟预览'}
        width={900}
        styles={{ body: { maxHeight: 'calc(100vh - 220px)', overflowY: 'auto' } }}
        onCancel={closePreviewModal}
        footer={
          <Space>
            {previewState?.blobUrl && (
              <Button href={previewState.blobUrl} target="_blank" rel="noopener noreferrer">
                新窗口打开 PDF
              </Button>
            )}
            <Button
              type="primary"
              loading={previewMut.pending}
              onClick={() =>
                previewState &&
                void runPreviewPdf(
                  previewState.templateId,
                  previewState.version,
                  previewState.overridesText,
                )
              }
            >
              按自定义示例值重新渲染
            </Button>
          </Space>
        }
      >
        {previewState && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <Input.TextArea
              aria-label="自定义预览字段JSON"
              rows={2}
              value={previewState.overridesText}
              onChange={e =>
                setPreviewState(prev => (prev ? { ...prev, overridesText: e.target.value } : null))
              }
              placeholder='可选：输入 JSON 覆盖示例值，如 {"员工姓名": "李四", "转正基本工资": "9000"}'
            />
            {previewMut.error && <Alert type="error" showIcon title={previewMut.error.message} />}
            {previewMut.pending && !previewState.blobUrl && (
              <div style={{ padding: 48, textAlign: 'center' }}>
                <Spin description="正在生成 PDF 预览，请稍候..." />
              </div>
            )}
            {previewState.blobUrl && (
              <>
                <Alert
                  type="info"
                  showIcon
                  title={`预览生成成功：共 ${previewState.pages} 页${previewState.cacheHit ? '（命中 10 分钟预览缓存）' : ''}`}
                />
                <iframe
                  title="合同模板 PDF 预览"
                  src={previewState.blobUrl}
                  style={{ width: '100%', height: 520, border: '1px solid #e5e7eb', borderRadius: 6 }}
                />
              </>
            )}
          </div>
        )}
      </Modal>

      <Modal
        open={Boolean(deleteTarget)}
        destroyOnHidden
        title="删除合同模板草稿"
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
          <label htmlFor="delete-contract-template-reason">删除原因（必填）</label>
          <Input.TextArea
            id="delete-contract-template-reason"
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
