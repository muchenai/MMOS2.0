import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Empty,
  Form,
  Input,
  Modal,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
  Typography,
  message,
} from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { contractDispatchApi, type ResolvedBatchPerson } from './contractDispatchApi';
import {
  certificatesApi,
  type CertificateApplicationItem,
  type CertificateDeliveryAttemptItem,
  type CertificateRecordItem,
  type ResignationCertificateTriggerOut,
} from './certificatesApi';
import { formatDeliveryErrorReason } from './contractPresentation';

const STATUS_META: Record<string, { label: string; color: string }> = {
  NEEDS_REVIEW: { label: '人工复核', color: 'warning' },
  SKIPPED: { label: '已跳过', color: 'default' },
  QUEUED: { label: '排队推送中', color: 'processing' },
  SENDING: { label: '推送中', color: 'processing' },
  SENT: { label: '已送达本人', color: 'success' },
  FAILED: { label: '发送失败', color: 'error' },
  RESULT_PENDING: { label: '结果待查', color: 'orange' },
};

const ATTEMPT_STATUS_META: Record<string, { label: string; color: string }> = {
  PENDING: { label: '处理中', color: 'processing' },
  SENDING: { label: '推送中', color: 'processing' },
  SENT: { label: '已送达', color: 'success' },
  FAILED: { label: '明确失败', color: 'error' },
  RESULT_PENDING: { label: '结果待查', color: 'orange' },
};

const DEFAULT_CERTIFICATE_TYPES = [
  '全职离职证明',
  '在职证明',
  '薪资证明',
  '实习证明',
  '线上单位接收函',
  '线下单位接收函',
];

const APP_APPROVAL_STATUS_META: Record<string, { label: string; color: string }> = {
  APPROVED: { label: '审批已通过', color: 'success' },
  PENDING: { label: '审批中', color: 'processing' },
  REJECTED: { label: '已驳回', color: 'error' },
  CANCELLED: { label: '已撤回', color: 'default' },
};

const APP_SOURCE_LABELS: Record<string, string> = {
  HR_MANUAL_EVIDENCE: '人事按审批凭据登记',
  APPROVAL_SYNC: '飞书审批同步',
  FEISHU_APPROVAL: '飞书审批同步',
  RESIGNATION_AUTO: '离职双条件自动触发',
};

export function CertificateRecordsTab({
  canIssue,
  onOpenBatchDispatch,
}: {
  canIssue: boolean;
  onOpenBatchDispatch?: () => void;
}) {
  const [activeSubTab, setActiveSubTab] = useState<'records' | 'applications'>('records');
  const [statusFilter, setStatusFilter] = useState<string | undefined>();
  const [typeFilter, setTypeFilter] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [appPage, setAppPage] = useState(1);
  const [appTypeFilter, setAppTypeFilter] = useState('');
  const pageSize = 20;

  const loadList = useCallback(
    (signal: AbortSignal) =>
      certificatesApi.listRecords(
        {
          ...(statusFilter ? { status: statusFilter } : {}),
          ...(typeFilter.trim() ? { certificate_type: typeFilter.trim() } : {}),
          ...(search.trim() ? { search: search.trim() } : {}),
          offset: (page - 1) * pageSize,
          limit: pageSize,
        },
        signal,
      ),
    [statusFilter, typeFilter, search, page],
  );
  const listState = useResource(loadList, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const loadApplications = useCallback(
    (signal: AbortSignal) =>
      canIssue
        ? certificatesApi.listApplications(
            {
              ...(appTypeFilter.trim() ? { certificate_type: appTypeFilter.trim() } : {}),
              offset: (appPage - 1) * pageSize,
              limit: pageSize,
            },
            signal,
          )
        : Promise.resolve(null),
    [canIssue, appTypeFilter, appPage],
  );
  const applicationsState = useResource(loadApplications, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  // 详情抽屉
  const [detailRec, setDetailRec] = useState<CertificateRecordItem | null>(null);

  // 登记证明申请弹窗
  const [appModalOpen, setAppModalOpen] = useState(false);
  const [personOptions, setPersonOptions] = useState<ResolvedBatchPerson[]>([]);
  const [appForm] = Form.useForm();
  const appMut = useMutation();
  const personSearchSeqRef = useRef(0);
  const personSearchAbortRef = useRef<AbortController | null>(null);
  const selectedAppCertType = Form.useWatch('certificate_type', appForm);
  const isSelectedResignation = Boolean(
    selectedAppCertType && String(selectedAppCertType).includes('离职证明'),
  );

  // RESULT_PENDING 核查结果弹窗
  const [queryTarget, setQueryTarget] = useState<CertificateRecordItem | null>(null);
  const [queryForm] = Form.useForm();
  const queryMut = useMutation();
  const selectedQueryStatus = Form.useWatch('resolved_status', queryForm);

  // 单条重试 & 重新核验重发
  const retryMut = useMutation();
  const reverifyMut = useMutation();
  const [reverifyingId, setReverifyingId] = useState<number | null>(null);

  // 离职证明双条件核验/触发弹窗
  const [resignModalOpen, setResignModalOpen] = useState(false);
  const [resignForm] = Form.useForm();
  const resignMut = useMutation();
  const [resignResult, setResignResult] = useState<ResignationCertificateTriggerOut | null>(null);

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

  async function handleCreateApplication() {
    const values = await appForm.validateFields();
    await appMut.run(
      () =>
        certificatesApi.createApplication({
          person_id: values.person_id,
          certificate_type: values.certificate_type,
          source_channel: values.source_channel,
          approval_status: 'APPROVED',
          application_no: (values.application_no || '').trim(),
          evidence_note: (values.evidence_note || '').trim(),
          application_fields: {},
        }),
      created => {
        message.success(`已登记证明申请单 ${created.application_no || `#${created.id}`}`);
        setAppModalOpen(false);
        applicationsState.reload();
      },
    );
  }

  async function handleQuerySubmit() {
    if (!queryTarget) return;
    const values = await queryForm.validateFields();
    await queryMut.run(
      () =>
        certificatesApi.queryDelivery(queryTarget.id, {
          resolved_status: values.resolved_status,
          confirmed_message_id: (values.confirmed_message_id || '').trim(),
          note: (values.note || '').trim(),
        }),
      updated => {
        message.success('已完成原飞书投递结果核查');
        setQueryTarget(null);
        if (detailRec?.id === updated.id) setDetailRec(updated);
        listState.reload();
      },
    );
  }

  async function handleRetry(rec: CertificateRecordItem) {
    await retryMut.run(
      () => certificatesApi.retryDelivery(rec.id),
      updated => {
        message.success('已核对原本人企业飞书账号一致，并按原成品快照发起单条重试');
        if (detailRec?.id === updated.id) setDetailRec(updated);
        listState.reload();
      },
    );
  }

  async function handleReverify(rec: CertificateRecordItem) {
    setReverifyingId(rec.id);
    reverifyMut.reset();
    try {
      await reverifyMut.run(
        () => certificatesApi.reverifyRecord(rec.id),
        updated => {
          if (updated.status === 'NEEDS_REVIEW') {
            message.warning(
              `重新核验后仍存在待处理项：${updated.skip_or_block_reason || '请查看详情'}`,
            );
          } else {
            message.success('前置条件重新核验通过，已重新入队推送');
          }
          if (detailRec?.id === updated.id) setDetailRec(updated);
          listState.reload();
        },
      );
    } finally {
      setReverifyingId(prev => (prev === rec.id ? null : prev));
    }
  }

  async function handleResignTrigger() {
    const values = await resignForm.validateFields();
    setResignResult(null);
    await resignMut.run(
      () =>
        certificatesApi.triggerResignationEvaluation({
          person_id: Number(values.person_id),
        }),
      res => {
        setResignResult(res);
        if (res.triggered && res.status === 'QUEUED') {
          message.success(res.reason || '已触发离职证明推送');
        } else if (res.status === 'NEEDS_REVIEW') {
          message.warning(res.reason || '离职证明核验未完全通过，已更新为人工复核');
        } else {
          message.info(res.reason || '已完成离职证明条件核验');
        }
        listState.reload();
        applicationsState.reload();
      },
    );
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
      <Alert
        type="info"
        showIcon
        title="证明推送严格通过企业飞书机器人单聊发给员工本人。处于「结果待查」状态的记录严禁直接重发，须先核查原投递状态；仅明确失败且账号未变更时允许按原成品单条重试。"
      />

      <div
        style={{
          display: 'flex',
          flexWrap: 'wrap',
          gap: 8,
          alignItems: 'center',
          justifyContent: 'space-between',
        }}
      >
        {activeSubTab === 'records' ? (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
            <Input
              aria-label="搜索员工或申请单号"
              placeholder="搜索姓名/工号/申请单号"
              allowClear
              style={{ width: 220 }}
              value={search}
              onChange={e => {
                setSearch(e.target.value);
                setPage(1);
              }}
            />
            <Select
              aria-label="筛选证明类型"
              placeholder="证明类型"
              allowClear
              style={{ width: 140 }}
              value={typeFilter || undefined}
              onChange={v => {
                setTypeFilter(v || '');
                setPage(1);
              }}
              options={DEFAULT_CERTIFICATE_TYPES.map(t => ({
                value: t,
                label: t,
              }))}
            />
            <Select
              aria-label="筛选推送状态"
              placeholder="推送状态"
              allowClear
              style={{ width: 140 }}
              value={statusFilter}
              onChange={v => {
                setStatusFilter(v);
                setPage(1);
              }}
              options={Object.entries(STATUS_META).map(([value, m]) => ({
                value,
                label: m.label,
              }))}
            />
            <Button onClick={listState.reload}>刷新</Button>
          </div>
        ) : (
          <div />
        )}

        {canIssue && (
          <Space wrap>
            <Button
              onClick={() => {
                resignForm.resetFields();
                resignMut.reset();
                setResignResult(null);
                setResignModalOpen(true);
                void searchPeople('');
              }}
            >
              离职证明核验/触发
            </Button>
            <Button
              onClick={() => {
                appForm.resetFields();
                appForm.setFieldsValue({
                  certificate_type: '在职证明',
                  source_channel: 'HR_MANUAL_EVIDENCE',
                });
                appMut.reset();
                setAppModalOpen(true);
                void searchPeople('');
              }}
            >
              登记证明申请
            </Button>
            {onOpenBatchDispatch && (
              <Button type="primary" onClick={onOpenBatchDispatch}>
                批量发证明
              </Button>
            )}
          </Space>
        )}
      </div>

      {retryMut.error && (
        <Alert
          type="error"
          showIcon
          title={retryMut.error.message}
          closable
          onClose={retryMut.reset}
        />
      )}
      {reverifyMut.error && (
        <Alert
          type="error"
          showIcon
          title={reverifyMut.error.message}
          closable
          onClose={reverifyMut.reset}
        />
      )}

      <Tabs
        activeKey={activeSubTab}
        onChange={k => setActiveSubTab(k as 'records' | 'applications')}
        items={[
          {
            key: 'records',
            label: `证明办理记录（${listState.data?.total ?? 0}）`,
            children: listState.error ? (
              <ResourceState error={listState.error} reload={listState.reload} />
            ) : (
              <Table<CertificateRecordItem>
                rowKey="id"
                size="small"
                loading={listState.loading}
                dataSource={listState.data?.items ?? []}
                scroll={{ x: 'max-content' }}
                pagination={{
                  current: page,
                  pageSize,
                  total: listState.data?.total ?? 0,
                  showSizeChanger: false,
                  onChange: setPage,
                }}
                locale={{
                  emptyText: (
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description="暂无证明办理记录"
                    />
                  ),
                }}
                columns={[
                  {
                    title: '员工',
                    width: 140,
                    render: (_, r) => `${r.person_name}${r.employee_no ? ` (${r.employee_no})` : ''}`,
                  },
                  { title: '证明类型', dataIndex: 'certificate_type', width: 120 },
                  { title: '归属主体', dataIndex: 'company_name', width: 190, render: v => v || '—' },
                  { title: '申请单号', dataIndex: 'application_no', width: 145, render: v => v || '—' },
                  { title: '开具日期', dataIndex: 'issue_date', width: 110, render: v => v || '—' },
                  {
                    title: '投递渠道',
                    width: 95,
                    render: () => <Tag color="blue">飞书单聊</Tag>,
                  },
                  {
                    title: '状态',
                    width: 115,
                    render: (_, r) => {
                      const meta = STATUS_META[r.status] ?? { label: r.status, color: 'default' };
                      return <Tag color={meta.color}>{meta.label}</Tag>;
                    },
                  },
                  {
                    title: '飞书账号（脱敏）',
                    dataIndex: 'verified_receive_id_masked',
                    width: 140,
                    render: v => v || '—',
                  },

                  {
                    title: '送达时间',
                    width: 155,
                    render: (_, r) => (r.latest_sent_at ? formatDateTime(r.latest_sent_at) : '—'),
                  },
                  {
                    title: '操作',
                    fixed: 'right',
                    width: 280,
                    render: (_, r) => (
                      <div style={{ display: 'inline-flex', gap: 4, whiteSpace: 'nowrap' }}>
                        <Button type="link" size="small" onClick={() => setDetailRec(r)}>
                          详情
                        </Button>
                        {r.has_pdf && (
                          <Button
                            type="link"
                            size="small"
                            href={certificatesApi.recordPdfPath(r.id)}
                            target="_blank"
                            rel="noopener noreferrer"
                          >
                            下载 PDF
                          </Button>
                        )}
                        {r.can_query_delivery && (
                          <Button
                            type="link"
                            size="small"
                            onClick={() => {
                              queryForm.resetFields();
                              queryForm.setFieldsValue({ resolved_status: 'SENT' });
                              queryMut.reset();
                              setQueryTarget(r);
                            }}
                          >
                            核查结果
                          </Button>
                        )}
                        {r.can_retry && (
                          <Button
                            type="link"
                            size="small"
                            loading={retryMut.pending}
                            onClick={() => void handleRetry(r)}
                          >
                            单条重试
                          </Button>
                        )}
                        {r.can_reverify && (
                          <Button
                            type="link"
                            size="small"
                            loading={reverifyMut.pending && reverifyingId === r.id}
                            onClick={() => void handleReverify(r)}
                          >
                            重新核验并重发
                          </Button>
                        )}
                      </div>
                    ),
                  },
                ]}
              />
            ),
          },
          ...(canIssue
            ? [
                {
                  key: 'applications',
                  label: `证明申请记录（${applicationsState.data?.total ?? 0}）`,
                  children: (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
                        <Select
                          aria-label="按证明类型筛选申请"
                          placeholder="按证明类型筛选"
                          allowClear
                          style={{ width: 160 }}
                          value={appTypeFilter || undefined}
                          onChange={v => {
                            setAppTypeFilter(v || '');
                            setAppPage(1);
                          }}
                          options={DEFAULT_CERTIFICATE_TYPES.map(t => ({ value: t, label: t }))}
                        />
                        <Button onClick={applicationsState.reload}>刷新申请列表</Button>
                      </div>
                      {applicationsState.error ? (
                        <ResourceState
                          error={applicationsState.error}
                          reload={applicationsState.reload}
                        />
                      ) : (
                        <Table<CertificateApplicationItem>
                          rowKey="id"
                          size="small"
                          loading={applicationsState.loading}
                          dataSource={applicationsState.data?.items ?? []}
                          scroll={{ x: 'max-content' }}
                          pagination={{
                            current: appPage,
                            pageSize,
                            total: applicationsState.data?.total ?? 0,
                            showSizeChanger: false,
                            onChange: setAppPage,
                          }}
                          locale={{
                            emptyText: (
                              <Empty
                                image={Empty.PRESENTED_IMAGE_SIMPLE}
                                description="暂无证明申请登记记录"
                              />
                            ),
                          }}
                          columns={[
                            {
                              title: '员工',
                              width: 150,
                              render: (_, a) =>
                                `${a.person_name}${a.employee_no ? ` (${a.employee_no})` : ''}`,
                            },
                            { title: '证明类型', dataIndex: 'certificate_type', width: 120 },
                            {
                              title: '申请单号',
                              dataIndex: 'application_no',
                              width: 150,
                              render: v => v || '—',
                            },
                            {
                              title: '申请来源',
                              dataIndex: 'source_channel',
                              width: 160,
                              render: (v: string) => APP_SOURCE_LABELS[v] ?? v,
                            },
                            {
                              title: '审批状态',
                              dataIndex: 'approval_status',
                              width: 110,
                              render: (st: string) => {
                                const meta = APP_APPROVAL_STATUS_META[st] ?? {
                                  label: st,
                                  color: 'default',
                                };
                                return <Tag color={meta.color}>{meta.label}</Tag>;
                              },
                            },
                            {
                              title: '凭据备注',
                              dataIndex: 'evidence_note',
                              width: 220,
                              render: v => v || '—',
                            },
                            { title: '登记人', dataIndex: 'created_by_name', width: 100 },
                            {
                              title: '登记时间',
                              width: 155,
                              render: (_, a) => formatDateTime(a.created_at),
                            },
                          ]}
                        />
                      )}
                    </div>
                  ),
                },
              ]
            : []),
        ]}
      />

      {/* 办理记录与飞书投递历史抽屉 */}
      <Drawer
        open={Boolean(detailRec)}
        size="large"
        title={detailRec ? `证明办理详情：${detailRec.person_name} · ${detailRec.certificate_type}` : '证明办理详情'}
        onClose={() => setDetailRec(null)}
      >
        {detailRec && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
            <Descriptions size="small" bordered column={2}>
              <Descriptions.Item label="员工">{`${detailRec.person_name}（${detailRec.employee_no || detailRec.person_id}）`}</Descriptions.Item>
              <Descriptions.Item label="证明类型">{detailRec.certificate_type}</Descriptions.Item>
              <Descriptions.Item label="归属公司主体">{detailRec.company_name}</Descriptions.Item>
              <Descriptions.Item label="申请单号">{detailRec.application_no || '—'}</Descriptions.Item>
              <Descriptions.Item label="模板与版本">
                {detailRec.template_name
                  ? `${detailRec.template_name} (v${detailRec.template_version_no ?? 1})`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="预盖章底板">{detailRec.baseplate_name || '—'}</Descriptions.Item>
              <Descriptions.Item label="状态">
                <Tag color={STATUS_META[detailRec.status]?.color}>
                  {STATUS_META[detailRec.status]?.label ?? detailRec.status}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="飞书消息 ID">{detailRec.latest_message_id || '—'}</Descriptions.Item>
              {detailRec.skip_or_block_reason && (
                <Descriptions.Item label="说明/原因" span={2}>
                  {detailRec.skip_or_block_reason}
                </Descriptions.Item>
              )}
            </Descriptions>

            <div>
              <Typography.Title level={5} style={{ marginTop: 0, marginBottom: 8 }}>
                飞书单聊投递尝试历史（共 {(detailRec.attempts ?? []).length} 次）
              </Typography.Title>
              <Table<CertificateDeliveryAttemptItem>
                rowKey="id"
                size="small"
                pagination={false}
                scroll={{ x: 'max-content' }}
                dataSource={detailRec.attempts ?? []}
                locale={{
                  emptyText: (
                    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无飞书投递尝试" />
                  ),
                }}
                columns={[
                  { title: '次数', dataIndex: 'attempt_no', width: 65, render: v => `第 ${v} 次` },
                  {
                    title: '结果',
                    width: 95,
                    render: (_, a) => {
                      const meta = ATTEMPT_STATUS_META[a.status] ?? { label: a.status, color: 'default' };
                      return <Tag color={meta.color}>{meta.label}</Tag>;
                    },
                  },
                  { title: '脱敏账号', dataIndex: 'verified_receive_id_masked', width: 135 },
                  { title: '消息 ID', dataIndex: 'feishu_message_id', width: 170, render: v => v || '—' },
                  {
                    title: '失败原因',
                    width: 220,
                    render: (_, a) => formatDeliveryErrorReason(a.error_code, a.error_message),
                  },
                  {
                    title: '时间',
                    width: 155,
                    render: (_, a) => formatDateTime(a.sent_at || a.created_at),
                  },
                ]}
              />
            </div>
          </div>
        )}
      </Drawer>

      {/* 登记证明申请弹窗 */}
      <Modal
        open={appModalOpen}
        destroyOnHidden
        title="登记证明申请或审批凭据"
        onCancel={() => setAppModalOpen(false)}
        onOk={() => void handleCreateApplication()}
        okText="保存登记"
        confirmLoading={appMut.pending}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title="离职证明受双前置条件硬约束（离职审批通过 + 离职确认单双签完成），严禁通过「人事手工凭据」绕过。"
        />
        <Form form={appForm} layout="vertical">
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
            label="证明类型"
            name="certificate_type"
            rules={[
              { required: true, message: '请选择证明类型' },
              {
                validator: (_, val) => {
                  if (val && String(val).includes('离职证明')) {
                    return Promise.reject(
                      new Error('离职证明严禁手工登记审批凭据，须由离职审批通过 + 离职确认单双签自动触发'),
                    );
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <Select
              options={DEFAULT_CERTIFICATE_TYPES.map(t => ({
                value: t,
                label: t === '全职离职证明' ? `${t}（禁止手工登记）` : t,
              }))}
            />
          </Form.Item>
          <Form.Item
            label="申请来源"
            name="source_channel"
            rules={[{ required: true }]}
          >
            <Select
              options={[
                {
                  value: 'HR_MANUAL_EVIDENCE',
                  label: '人事按实际审批凭据登记（仅非离职证明）',
                  disabled: isSelectedResignation,
                },
              ]}
            />
          </Form.Item>
          <Form.Item label="申请/审批单号" name="application_no">
            <Input placeholder="例如 CERT-202612-001" />
          </Form.Item>
          <Form.Item label="来源说明 / 凭据备注" name="evidence_note">
            <Input.TextArea rows={2} placeholder="注明审批单号或核验说明" />
          </Form.Item>
        </Form>
        {appMut.error && <Alert type="error" showIcon title={appMut.error.message} />}
      </Modal>

      {/* RESULT_PENDING 核查结果弹窗 */}
      <Modal
        open={Boolean(queryTarget)}
        destroyOnHidden
        title="核查原飞书投递结果（结果待查）"
        onCancel={() => setQueryTarget(null)}
        onOk={() => void handleQuerySubmit()}
        okText="提交核查结论"
        confirmLoading={queryMut.pending}
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          title="严禁对「结果待查」直接重发。请先在飞书后台核实原消息是否已送达本人，再回填准确结论。"
        />
        <Form form={queryForm} layout="vertical">
          <Form.Item
            label="核查结论"
            name="resolved_status"
            rules={[{ required: true }]}
          >
            <Select
              options={[
                { value: 'SENT', label: '确认已送达本人（锁定完成，禁止重发）' },
                { value: 'FAILED', label: '确认未送达（转为明确失败，允许单条重试）' },
              ]}
            />
          </Form.Item>
          <Form.Item
            label="飞书消息标识（确认已送达时必填，以 om_ 开头）"
            name="confirmed_message_id"
            dependencies={['resolved_status']}
            rules={[
              {
                validator: (_, val) => {
                  if (selectedQueryStatus === 'SENT') {
                    const clean = String(val ?? '').trim();
                    if (!clean || !/^om_[a-zA-Z0-9_-]+$/.test(clean)) {
                      return Promise.reject(
                        new Error('确认已送达时必须填写合法的飞书消息 ID（以 om_ 开头）'),
                      );
                    }
                  }
                  return Promise.resolve();
                },
              },
            ]}
          >
            <Input placeholder="例如 om_xxxxxxxxxxxxxxxx" />
          </Form.Item>
          <Form.Item label="核查备注" name="note">
            <Input placeholder="记录核查依据" />
          </Form.Item>
        </Form>
        {queryMut.error && <Alert type="error" showIcon title={queryMut.error.message} />}
      </Modal>

      {/* 离职证明双条件核验与触发弹窗 */}
      <Modal
        open={resignModalOpen}
        destroyOnHidden
        title="离职证明双条件核验与触发"
        onCancel={() => {
          if (!resignMut.pending) setResignModalOpen(false);
        }}
        onOk={() => void handleResignTrigger()}
        okText="开始核验并触发"
        confirmLoading={resignMut.pending}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          title="系统将自动核验员工是否同时满足「离职审批已通过」与「离职确认单已双签」，并在通过后开具/重发离职证明；若此前处于「人工复核」或「发送失败」，补齐模板/底板/账号后可在此重新核验放行。"
        />
        <Form form={resignForm} layout="vertical" disabled={resignMut.pending}>
          <Form.Item
            label="选择员工"
            name="person_id"
            rules={[{ required: true, message: '请搜索并选择员工' }]}
          >
            <Select
              aria-label="选择离职核验员工"
              showSearch
              filterOption={false}
              onSearch={q => void searchPeople(q)}
              placeholder="输入姓名或工号搜索员工"
              options={personOptions.map(p => ({
                value: p.person_id,
                label: `${p.name}（${p.employee_no || '无工号'}）`,
              }))}
            />
          </Form.Item>
        </Form>
        {resignMut.error && (
          <Alert type="error" showIcon title={resignMut.error.message} style={{ marginTop: 8 }} />
        )}
        {resignResult && (
          <Alert
            type={
              resignResult.status === 'QUEUED' || resignResult.status === 'SENT'
                ? 'success'
                : resignResult.status === 'NEEDS_REVIEW'
                  ? 'warning'
                  : 'info'
            }
            showIcon
            style={{ marginTop: 8 }}
            title={resignResult.reason}
          />
        )}
      </Modal>
    </div>
  );
}
