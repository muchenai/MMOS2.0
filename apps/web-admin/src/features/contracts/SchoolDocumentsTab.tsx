import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  DatePicker,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Switch,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import type { Dayjs } from 'dayjs';
import dayjs from 'dayjs';
import { FileUploadButton } from '../../shared/components/FileUploadButton';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { contractDispatchApi, type ResolvedBatchPerson } from './contractDispatchApi';
import { certificatesApi, type SchoolDocumentItem } from './certificatesApi';

const MAX_SCHOOL_DOC_BYTES = 10 * 1024 * 1024;

const DOC_TYPES = [
  { value: 'INTERNSHIP_APPRAISAL', label: '学校实习鉴定表' },
  { value: 'INTERNSHIP_TRIPARTITE', label: '学校实习三方协议' },
  { value: 'EMPLOYMENT_TRIPARTITE', label: '学校就业三方协议' },
];

const SEAL_STATUS_META: Record<string, { label: string; color: string }> = {
  NOT_REQUESTED: { label: '未申请用章', color: 'default' },
  PENDING_APPROVAL: { label: '待审批/评估', color: 'processing' },
  APPROVED: { label: '已批准待用章', color: 'blue' },
  SEALED: { label: '已用章归档', color: 'success' },
  REJECTED: { label: '已驳回', color: 'error' },
};

export function SchoolDocumentsTab({ canManage }: { canManage: boolean }) {
  const [docTypeFilter, setDocTypeFilter] = useState<string | undefined>();
  const [sealFilter, setSealFilter] = useState<string | undefined>();
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const pageSize = 20;

  const loadList = useCallback(
    (signal: AbortSignal) =>
      certificatesApi.listSchoolDocuments(
        {
          ...(docTypeFilter ? { doc_type: docTypeFilter } : {}),
          ...(sealFilter ? { seal_status: sealFilter } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
          offset: (page - 1) * pageSize,
          limit: pageSize,
        },
        signal,
      ),
    [docTypeFilter, sealFilter, search, page],
  );
  const listState = useResource(loadList, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const companyOptions = useMemo(
    () => listState.data?.company_options ?? [],
    [listState.data],
  );

  // 上传学校原件弹窗
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadInputKey, setUploadInputKey] = useState(0);
  const [personOptions, setPersonOptions] = useState<ResolvedBatchPerson[]>([]);
  const [uploadForm] = Form.useForm();
  const uploadMut = useMutation();
  const personSearchSeqRef = useRef(0);
  const personSearchAbortRef = useRef<AbortController | null>(null);

  // 盖章管理弹窗
  const [sealTarget, setSealTarget] = useState<SchoolDocumentItem | null>(null);
  const [finalFile, setFinalFile] = useState<File | null>(null);
  const [finalInputKey, setFinalInputKey] = useState(0);
  const [sealForm] = Form.useForm();
  const sealMut = useMutation();

  useEffect(() => {
    return () => {
      personSearchSeqRef.current += 1;
      personSearchAbortRef.current?.abort();
    };
  }, []);

  async function searchPeople(q: string) {
    personSearchAbortRef.current?.abort();
    const controller = new AbortController();
    personSearchAbortRef.current = controller;
    const seq = ++personSearchSeqRef.current;
    try {
      const res = await contractDispatchApi.resolvePeople(
        { query: q.trim(), page: 1, limit: 30 },
        controller.signal,
      );
      if (personSearchSeqRef.current !== seq || controller.signal.aborted) return;
      setPersonOptions(res.matched ?? []);
    } catch (err) {
      if (
        controller.signal.aborted ||
        (err instanceof Error && err.name === 'AbortError') ||
        personSearchSeqRef.current !== seq
      ) {
        return;
      }
      message.error(err instanceof Error ? err.message : '搜索员工失败，请重试');
    }
  }

  async function handleUploadSubmit() {
    const values = await uploadForm.validateFields();
    if (!uploadFile) {
      message.warning('请先选择 PDF / JPG / PNG / DOCX 格式的学校原件');
      return;
    }
    if (uploadFile.size > MAX_SCHOOL_DOC_BYTES) {
      message.error('学校原件文件大小不能超过 10MB');
      return;
    }
    const fd = new FormData();
    fd.append('person_id', String(values.person_id));
    fd.append('doc_type', values.doc_type);
    const formatDate = (value: string | Dayjs | undefined) =>
      value ? (dayjs.isDayjs(value) ? value.format('YYYY-MM-DD') : String(value).trim()) : '';
    if (formatDate(values.internship_period_start)) {
      fd.append('internship_period_start', formatDate(values.internship_period_start));
    }
    if (formatDate(values.internship_period_end)) {
      fd.append('internship_period_end', formatDate(values.internship_period_end));
    }
    fd.append('remark', (values.remark || '').trim());
    fd.append('file', uploadFile);
    await uploadMut.run(
      () => certificatesApi.uploadSchoolDocument(fd),
      created => {
        message.success(`已归档「${created.doc_type_label}」并绑定至 ${created.person_name}`);
        setUploadOpen(false);
        setUploadFile(null);
        setUploadInputKey(k => k + 1);
        listState.reload();
      },
    );
  }

  async function handleSealSubmit() {
    if (!sealTarget) return;
    const values = await sealForm.validateFields();
    if (finalFile && finalFile.size > MAX_SCHOOL_DOC_BYTES) {
      message.error('已盖章扫描成品文件大小不能超过 10MB');
      return;
    }
    const fd = new FormData();
    if (values.seal_requested !== undefined) {
      fd.append('seal_requested', values.seal_requested ? 'true' : 'false');
    }
    if (values.seal_status) fd.append('seal_status', values.seal_status);
    if (values.seal_approval_ref !== undefined) {
      fd.append('seal_approval_ref', (values.seal_approval_ref || '').trim());
    }
    if (values.company_id) fd.append('company_id', String(values.company_id));
    if (values.remark !== undefined) fd.append('remark', (values.remark || '').trim());
    if (finalFile) fd.append('file', finalFile);
    await sealMut.run(
      () => certificatesApi.updateSchoolDocumentSeal(sealTarget.id, fd),
      () => {
        message.success('学校原件盖章与归档状态已更新');
        setSealTarget(null);
        setFinalFile(null);
        setFinalInputKey(k => k + 1);
        listState.reload();
      },
    );
  }

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: 'minmax(0, 1fr)',
        gap: 12,
        width: '100%',
        maxWidth: '100%',
        minWidth: 0,
      }}
    >
      <Alert
        type="info"
        showIcon
        title="学校实习鉴定表、实习三方协议、就业三方协议在此独立归档管理，仅记录盖章与原件存档，不影响员工劳动合同。"
      />

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          alignItems: 'center',
          justifyContent: 'space-between',
          width: '100%',
          maxWidth: '100%',
          minWidth: 0,
        }}
      >
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 8,
            alignItems: 'center',
            minWidth: 0,
            maxWidth: '100%',
          }}
        >
          <Input
            aria-label="搜索员工或文件名"
            placeholder="搜索姓名/工号/文件名"
            allowClear
            style={{ width: 220 }}
            value={search}
            onChange={e => {
              setSearch(e.target.value);
              setPage(1);
            }}
          />
          <Select
            aria-label="筛选原件分类"
            placeholder="学校原件类型"
            allowClear
            style={{ width: 170 }}
            value={docTypeFilter}
            onChange={v => {
              setDocTypeFilter(v);
              setPage(1);
            }}
            options={DOC_TYPES}
          />
          <Select
            aria-label="筛选盖章状态"
            placeholder="盖章状态"
            allowClear
            style={{ width: 150 }}
            value={sealFilter}
            onChange={v => {
              setSealFilter(v);
              setPage(1);
            }}
            options={Object.entries(SEAL_STATUS_META).map(([value, m]) => ({
              value,
              label: m.label,
            }))}
          />
          <Button onClick={listState.reload}>刷新</Button>
        </div>

        {canManage && (
          <Button
            type="primary"
            onClick={() => {
              uploadForm.resetFields();
              uploadForm.setFieldsValue({ doc_type: 'INTERNSHIP_APPRAISAL' });
              setUploadFile(null);
              setUploadInputKey(k => k + 1);
              uploadMut.reset();
              setUploadOpen(true);
              void searchPeople('');
            }}
          >
            上传学校原件
          </Button>
        )}
      </div>

      {listState.error ? (
        <ResourceState error={listState.error} reload={listState.reload} />
      ) : (
        <Table<SchoolDocumentItem>
          rowKey="id"
          size="small"
          loading={listState.loading}
          dataSource={listState.data?.items ?? []}
          scroll={{ x: 1360 }}
          pagination={{
            current: page,
            pageSize,
            total: listState.data?.total ?? 0,
            showSizeChanger: false,
            onChange: setPage,
          }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无学校原件记录" />
            ),
          }}
          columns={[
            {
              title: '员工',
              width: 136,
              ellipsis: true,
              render: (_, r) => `${r.person_name}${r.employee_no ? ` (${r.employee_no})` : ''}`,
            },
            {
              title: '原件分类',
              width: 118,
              render: (_, r) => <Tag color="geekblue">{r.doc_type_label}</Tag>,
            },
            {
              title: '实习/涉及期间',
              width: 176,
              onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
              render: (_, r) =>
                r.internship_period_start || r.internship_period_end
                  ? `${r.internship_period_start || '—'} ~ ${r.internship_period_end || '—'}`
                  : '—',
            },
            {
              title: '追溯归属主体',
              width: 172,
              ellipsis: true,
              render: (_, r) =>
                r.company_name ? (
                  <Tag color="blue">{r.company_name}</Tag>
                ) : (
                  <Typography.Text type="warning" style={{ fontSize: 12 }}>
                    {r.company_resolution_note || '需人工核对'}
                  </Typography.Text>
                ),
            },
            { title: '原件文件名', dataIndex: 'original_file_name', width: 148, ellipsis: true },
            {
              title: '盖章状态',
              width: 104,
              onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
              render: (_, r) => {
                const meta = SEAL_STATUS_META[r.seal_status] ?? {
                  label: r.seal_status,
                  color: 'default',
                };
                return <Tag color={meta.color}>{meta.label}</Tag>;
              },
            },
            { title: '盖章审批单号', dataIndex: 'seal_approval_ref', width: 140, ellipsis: true, render: v => v || '—' },
            {
              title: '上传人 / 时间',
              width: 166,
              render: (_, r) => `${r.uploaded_by_name} · ${formatDateTime(r.created_at)}`,
            },
            {
              title: '操作',
              fixed: 'right',
              width: 200,
              render: (_, r) => (
                <div style={{ display: 'inline-flex', gap: 2, whiteSpace: 'nowrap' }}>
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4 }}
                    href={certificatesApi.schoolDocumentFilePath(r.id, 'original')}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    下载原件
                  </Button>
                  {r.has_final_file && (
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 4 }}
                      href={certificatesApi.schoolDocumentFilePath(r.id, 'final')}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      盖章成品
                    </Button>
                  )}
                  {canManage && (
                    <Button
                      type="link"
                      size="small"
                      style={{ paddingInline: 4 }}
                      onClick={() => {
                        sealForm.resetFields();
                        sealForm.setFieldsValue({
                          seal_requested: r.seal_requested,
                          seal_status: r.seal_status,
                          seal_approval_ref: r.seal_approval_ref,
                          company_id: r.company_id ?? undefined,
                          remark: r.remark,
                        });
                        setFinalFile(null);
                        setFinalInputKey(k => k + 1);
                        sealMut.reset();
                        setSealTarget(r);
                      }}
                    >
                      盖章管理
                    </Button>
                  )}
                </div>
              ),
            },
          ]}
        />
      )}

      {/* 上传学校原件弹窗 */}
      <Modal
        open={uploadOpen}
        destroyOnHidden
        title="上传学校原件（不触发签署与推送）"
        onCancel={() => setUploadOpen(false)}
        onOk={() => void handleUploadSubmit()}
        okText="上传归档"
        confirmLoading={uploadMut.pending}
      >
        <Form form={uploadForm} layout="vertical">
          <Form.Item
            label="员工"
            name="person_id"
            rules={[{ required: true, message: '请选择员工' }]}
          >
            <Select
              showSearch
              filterOption={false}
              onSearch={q => void searchPeople(q)}
              placeholder="输入姓名或工号搜索"
              options={personOptions.map(p => ({
                value: p.person_id,
                label: `${p.name}（${p.employee_no || p.person_id}）`,
              }))}
            />
          </Form.Item>
          <Form.Item
            label="原件分类"
            name="doc_type"
            rules={[{ required: true, message: '请选择分类' }]}
          >
            <Select options={DOC_TYPES} />
          </Form.Item>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Form.Item label="实习开始日期（可选）" name="internship_period_start">
              <DatePicker style={{ width: '100%' }} placeholder="选择开始日期" />
            </Form.Item>
            <Form.Item
              label="实习结束日期（可选）"
              name="internship_period_end"
              dependencies={['internship_period_start']}
              rules={[
                {
                  validator: (_, val) => {
                    if (!val) return Promise.resolve();
                    const end = dayjs.isDayjs(val) ? val.format('YYYY-MM-DD') : String(val).trim();
                    const startValue = uploadForm.getFieldValue('internship_period_start');
                    const start = startValue
                      ? dayjs.isDayjs(startValue)
                        ? startValue.format('YYYY-MM-DD')
                        : String(startValue).trim()
                      : '';
                    if (start && end < start) {
                      return Promise.reject(new Error('实习结束日期不能早于开始日期'));
                    }
                    return Promise.resolve();
                  },
                },
              ]}
            >
              <DatePicker style={{ width: '100%' }} placeholder="选择结束日期" />
            </Form.Item>
          </div>
          <Form.Item label="学校原件文件（PDF / JPG / PNG / DOCX，最大 10MB）" required>
            <FileUploadButton
              key={uploadInputKey}
              ariaLabel="选择学校原件文件"
              accept=".pdf,.jpg,.jpeg,.png,.docx"
              fileName={uploadFile?.name}
              placeholder="支持 PDF / JPG / PNG / DOCX，最大 10MB"
              onClear={() => setUploadFile(null)}
              onFileChange={picked => {
                const file = picked ?? null;
                if (file && file.size > MAX_SCHOOL_DOC_BYTES) {
                  message.error('学校原件文件大小不能超过 10MB');
                }
                setUploadFile(file);
              }}
            />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input.TextArea rows={2} placeholder="可选填写学校或归档说明" />
          </Form.Item>
        </Form>
        {uploadMut.error && <Alert type="error" showIcon title={uploadMut.error.message} />}
      </Modal>

      {/* 盖章管理弹窗 */}
      <Modal
        open={Boolean(sealTarget)}
        destroyOnHidden
        title={sealTarget ? `学校原件盖章管理：${sealTarget.person_name} · ${sealTarget.doc_type_label}` : '盖章管理'}
        onCancel={() => setSealTarget(null)}
        onOk={() => void handleSealSubmit()}
        okText="保存状态"
        confirmLoading={sealMut.pending}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title="实习三方协议与就业三方协议如需盖章，必须先通过三方协议盖章审批并填写审批单号，严禁跳过审批直接标记已盖章。"
        />
        <Form form={sealForm} layout="vertical">
          <Form.Item label="需要申请公司盖章" name="seal_requested" valuePropName="checked">
            <Switch />
          </Form.Item>
          <Form.Item label="盖章状态" name="seal_status" rules={[{ required: true }]}>
            <Select
              options={Object.entries(SEAL_STATUS_META).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />
          </Form.Item>
          <Form.Item label="盖章审批单号（三方协议盖章必填）" name="seal_approval_ref">
            <Input placeholder="例如 SEAL-202612-008" />
          </Form.Item>
          <Form.Item label="盖章所属公司主体" name="company_id">
            <Select
              allowClear
              placeholder="系统已自动反查实习期主体；无自动依据时人工指定"
              options={companyOptions.map(c => ({ value: c.id, label: c.name }))}
            />
          </Form.Item>
          <Form.Item label="上传已盖章扫描成品（可选，PDF / JPG / PNG / DOCX，最大 10MB）">
            <FileUploadButton
              key={finalInputKey}
              ariaLabel="选择已盖章成品扫描件"
              accept=".pdf,.jpg,.jpeg,.png,.docx"
              fileName={finalFile?.name}
              placeholder="支持 PDF / JPG / PNG / DOCX，最大 10MB"
              onClear={() => setFinalFile(null)}
              onFileChange={picked => {
                const file = picked ?? null;
                if (file && file.size > MAX_SCHOOL_DOC_BYTES) {
                  message.error('已盖章扫描成品文件大小不能超过 10MB');
                }
                setFinalFile(file);
              }}
            />
          </Form.Item>
          <Form.Item label="备注" name="remark">
            <Input.TextArea rows={2} />
          </Form.Item>
        </Form>
        {sealMut.error && <Alert type="error" showIcon title={sealMut.error.message} />}
      </Modal>
    </div>
  );
}
