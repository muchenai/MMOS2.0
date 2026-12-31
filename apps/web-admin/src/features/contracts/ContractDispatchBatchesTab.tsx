import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import {
  contractDispatchApi,
  type ContractDispatchBatchItem,
  type ContractDispatchBatchSummary,
} from './contractDispatchApi';
import { formatDeliveryErrorReason } from './contractPresentation';

const ENTRY_LABELS: Record<string, string> = {
  ONBOARDING_LIST: '入职清单',
  RENEWAL_LIST: '续签列表',
  CONTRACT_MANAGEMENT: '人员合同管理',
};

const MODE_LABELS: Record<string, string> = {
  UNIFIED_TEMPLATE: '统一模板',
  RULE_MATCHED: '按规则预匹配',
};

const ITEM_STATUS_META: Record<string, { label: string; color: string }> = {
  QUEUED: { label: '排队中', color: 'default' },
  RENDERING: { label: '渲染准备中', color: 'processing' },
  SENT_TO_FADADA: { label: '已发送签署', color: 'blue' },
  SIGNED: { label: '已签署归档', color: 'success' },
  FAILED: { label: '发送失败', color: 'error' },
  NEEDS_REVIEW: { label: '待核对', color: 'warning' },
  SKIPPED: { label: '已跳过', color: 'default' },
};

export interface ContractDispatchBatchesTabProps {
  canDispatch: boolean;
  onOpenNewBatch?: () => void;
  onOpenExternalClaim?: () => void;
}

export function ContractDispatchBatchesTab({
  canDispatch,
  onOpenNewBatch,
  onOpenExternalClaim,
}: ContractDispatchBatchesTabProps) {
  const [entryFilter, setEntryFilter] = useState<string | undefined>();
  const [page, setPage] = useState(1);
  const [detailBatchId, setDetailBatchId] = useState<number | null>(null);
  const [itemStatusFilter, setItemStatusFilter] = useState<string | undefined>();
  const signingUrlMut = useMutation();
  const [copyingContractId, setCopyingContractId] = useState<number | null>(null);
  const retryItemMut = useMutation();
  const rollbackSourceMut = useMutation();
  const cancelSigningMut = useMutation();
  const [busyItemId, setBusyItemId] = useState<number | null>(null);
  const [cancelTarget, setCancelTarget] = useState<ContractDispatchBatchItem | null>(null);
  const [cancelReason, setCancelReason] = useState('');

  const loadList = useCallback(
    (signal: AbortSignal) =>
      contractDispatchApi.listBatches(
        {
          offset: (page - 1) * 20,
          limit: 20,
          ...(entryFilter ? { entry_source: entryFilter } : {}),
        },
        signal,
      ),
    [page, entryFilter],
  );
  const listState = useResource(loadList, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  const loadDetail = useCallback(
    (signal: AbortSignal) =>
      detailBatchId
        ? contractDispatchApi.getBatchDetail(
            detailBatchId,
            itemStatusFilter ? { item_status: itemStatusFilter } : undefined,
            signal,
          )
        : Promise.resolve(null),
    [detailBatchId, itemStatusFilter],
  );
  const detailState = useResource(loadDetail, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });

  async function handleCopySigningUrl(contractId: number) {
    setCopyingContractId(contractId);
    try {
      await signingUrlMut.run(
        () => contractDispatchApi.getSigningUrl(contractId),
        async res => {
          try {
            await navigator.clipboard.writeText(res.signing_url);
            message.success('已复制员工 H5 催签链接');
          } catch {
            message.info(`催签链接：${res.signing_url}`);
          }
        },
      );
    } finally {
      setCopyingContractId(null);
    }
  }

  async function handleRetryItem(item: ContractDispatchBatchItem) {
    if (!detailBatchId) return;
    setBusyItemId(item.id);
    retryItemMut.reset();
    rollbackSourceMut.reset();
    try {
      await retryItemMut.run(
        () => contractDispatchApi.retryBatchItem(detailBatchId, item.id),
        () => {
          message.success(`已重新提交「${item.person_name || '该人员'}」的发单任务`);
          detailState.reload();
          listState.reload();
        },
      );
    } finally {
      setBusyItemId(prev => (prev === item.id ? null : prev));
    }
  }

  async function handleRollbackSource(item: ContractDispatchBatchItem) {
    if (!detailBatchId) return;
    setBusyItemId(item.id);
    retryItemMut.reset();
    rollbackSourceMut.reset();
    try {
      await rollbackSourceMut.run(
        () => contractDispatchApi.rollbackBatchItemSource(detailBatchId, item.id),
        () => {
          message.success('已将关联原申请退回可重发状态，可前往原列表重新发起批量发送');
          detailState.reload();
          listState.reload();
        },
      );
    } finally {
      setBusyItemId(prev => (prev === item.id ? null : prev));
    }
  }

  function openCancelModal(item: ContractDispatchBatchItem) {
    cancelSigningMut.reset();
    setCancelReason('');
    setCancelTarget(item);
  }

  function closeCancelModal() {
    if (cancelSigningMut.pending) return;
    cancelSigningMut.reset();
    setCancelReason('');
    setCancelTarget(null);
  }

  async function handleConfirmCancelSigning() {
    if (!cancelTarget?.contract_id || !cancelReason.trim()) return;
    await cancelSigningMut.run(
      () => contractDispatchApi.cancelSigningTask(cancelTarget.contract_id!, cancelReason.trim()),
      res => {
        message.success(
          res.already_revoked_remotely
            ? '法大大侧已撤销/终止，已同步最新终态'
            : '已撤销法大大签署任务',
        );
        setCancelReason('');
        setCancelTarget(null);
        detailState.reload();
        listState.reload();
      },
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
          <Select
            aria-label="筛选来源入口"
            placeholder="来源入口"
            allowClear
            style={{ width: 160 }}
            value={entryFilter}
            onChange={v => {
              setEntryFilter(v);
              setPage(1);
            }}
            options={Object.entries(ENTRY_LABELS).map(([value, label]) => ({ value, label }))}
          />
          <Button onClick={listState.reload}>刷新</Button>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
          {canDispatch && onOpenExternalClaim && (
            <Button onClick={onOpenExternalClaim}>关联法大大已有合同</Button>
          )}
          {canDispatch && onOpenNewBatch && (
            <Button type="primary" onClick={onOpenNewBatch}>
              批量发送合同
            </Button>
          )}
        </div>
      </div>

      {signingUrlMut.error && (
        <Alert type="error" showIcon title={signingUrlMut.error.message} closable />
      )}

      {listState.error ? (
        <ResourceState error={listState.error} reload={listState.reload} />
      ) : (
        <Table<ContractDispatchBatchSummary>
          bordered
          size="middle"
          rowKey="id"
          loading={listState.loading}
          dataSource={listState.data?.items ?? []}
          scroll={{ x: 1080 }}
          pagination={{
            current: page,
            pageSize: 20,
            total: listState.data?.total ?? 0,
            showSizeChanger: false,
            onChange: nextPage => setPage(nextPage),
          }}
          locale={{
            emptyText: (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无批量发送记录" />
            ),
          }}
          columns={[
            { title: '批次编号', dataIndex: 'id', width: 80, render: v => `#${v}` },
            {
              title: '来源入口',
              dataIndex: 'entry_source',
              width: 112,
              render: (v: string) => ENTRY_LABELS[v] ?? v,
            },
            {
              title: '模板模式',
              dataIndex: 'selection_mode',
              width: 106,
              render: (v: string) => MODE_LABELS[v] ?? v,
            },
            {
              title: '默认模板',
              dataIndex: 'default_template_name',
              width: 152,
              ellipsis: true,
              render: (v: string) => v || '按规则匹配',
            },
            { title: '总人数', dataIndex: 'total_count', width: 72, align: 'right' },
            {
              title: '进度统计',
              width: 232,
              render: (_, row) => (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                  <Tag style={{ marginInlineEnd: 0 }}>排队 {row.queued_count}</Tag>
                  <Tag color="blue" style={{ marginInlineEnd: 0 }}>已发送 {row.dispatched_count}</Tag>
                  <Tag color="green" style={{ marginInlineEnd: 0 }}>已签 {row.signed_count}</Tag>
                  {row.failed_count > 0 && <Tag color="error" style={{ marginInlineEnd: 0 }}>失败 {row.failed_count}</Tag>}
                  {row.needs_review_count > 0 && (
                    <Tag color="warning" style={{ marginInlineEnd: 0 }}>待核对 {row.needs_review_count}</Tag>
                  )}
                  {row.skipped_count > 0 && <Tag style={{ marginInlineEnd: 0 }}>跳过 {row.skipped_count}</Tag>}
                </div>
              ),
            },
            { title: '发起人', dataIndex: 'created_by_name', width: 88, ellipsis: true },
            {
              title: '发起时间',
              dataIndex: 'created_at',
              width: 146,
              onHeaderCell: () => ({ style: { whiteSpace: 'nowrap' } }),
              onCell: () => ({ style: { whiteSpace: 'nowrap' } }),
              render: (v: string) => formatDateTime(v),
            },
            {
              title: '操作',
              key: 'actions',
              fixed: 'right',
              width: 92,
              render: (_, row) => (
                <div style={{ display: 'inline-flex', whiteSpace: 'nowrap' }}>
                  <Button
                    type="link"
                    size="small"
                    style={{ paddingInline: 4 }}
                    onClick={() => {
                      retryItemMut.reset();
                      rollbackSourceMut.reset();
                      setItemStatusFilter(undefined);
                      setDetailBatchId(row.id);
                    }}
                  >
                    查看明细
                  </Button>
                </div>
              ),
            },
          ]}
        />
      )}

      <Drawer
        open={detailBatchId !== null}
        title={detailBatchId ? `批量发合同明细 · 批次 #${detailBatchId}` : '批次明细'}
        size={1100}
        onClose={() => {
          retryItemMut.reset();
          rollbackSourceMut.reset();
          setDetailBatchId(null);
        }}
        destroyOnHidden
        extra={
          <Button onClick={detailState.reload} loading={detailState.loading}>
            刷新进度
          </Button>
        }
      >
        {detailState.error ? (
          <ResourceState error={detailState.error} reload={detailState.reload} />
        ) : detailState.data ? (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12, width: '100%', minWidth: 0 }}>
            <Descriptions size="small" column={3} bordered>
              <Descriptions.Item label="来源入口">
                {ENTRY_LABELS[detailState.data.entry_source] ?? detailState.data.entry_source}
              </Descriptions.Item>
              <Descriptions.Item label="模板模式">
                {MODE_LABELS[detailState.data.selection_mode] ?? detailState.data.selection_mode}
              </Descriptions.Item>
              <Descriptions.Item label="发起人">{detailState.data.created_by_name}</Descriptions.Item>
              <Descriptions.Item label="总计">{detailState.data.total_count} 人</Descriptions.Item>
              <Descriptions.Item label="已发送 / 已签">
                {detailState.data.dispatched_count} / {detailState.data.signed_count}
              </Descriptions.Item>
              <Descriptions.Item label="失败 / 待核对 / 跳过">
                {detailState.data.failed_count} / {detailState.data.needs_review_count} /{' '}
                {detailState.data.skipped_count}
              </Descriptions.Item>
            </Descriptions>

            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
              <Select
                aria-label="筛选明细状态"
                placeholder="全部明细状态"
                allowClear
                style={{ width: 160 }}
                value={itemStatusFilter}
                onChange={v => setItemStatusFilter(v)}
                options={Object.entries(ITEM_STATUS_META).map(([value, meta]) => ({
                  value,
                  label: meta.label,
                }))}
              />
              <Typography.Text type="secondary">
                共 {(detailState.data.items ?? []).length} 条明细
              </Typography.Text>
            </div>

            {retryItemMut.error && (
              <Alert
                type="error"
                showIcon
                title={retryItemMut.error.message}
                closable
                onClose={retryItemMut.reset}
              />
            )}
            {rollbackSourceMut.error && (
              <Alert
                type="error"
                showIcon
                title={rollbackSourceMut.error.message}
                closable
                onClose={rollbackSourceMut.reset}
              />
            )}

            <Table<ContractDispatchBatchItem>
              bordered
              size="small"
              rowKey="id"
              loading={detailState.loading}
              dataSource={detailState.data.items}
              scroll={{ x: 'max-content' }}
              pagination={false}
              locale={{
                emptyText: (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无合同明细" />
                ),
              }}
              columns={[
                { title: '姓名', dataIndex: 'person_name', width: 100 },
                {
                  title: '状态',
                  dataIndex: 'item_status',
                  width: 110,
                  render: (st: string, row: ContractDispatchBatchItem) => {
                    if (row.contract_state === 'revoked' || row.error_code === 'FADADA_REVOKED') {
                      return <Tag color="default">已撤销</Tag>;
                    }
                    const meta = ITEM_STATUS_META[st] ?? { label: '状态待识别', color: 'default' };
                    return <Tag color={meta.color}>{meta.label}</Tag>;
                  },
                },
                {
                  title: '法大大任务号',
                  dataIndex: 'task_id',
                  width: 160,
                  render: v => v || '—',
                },
                {
                  title: '原因 / 备注',
                  width: 220,
                  render: (_, row) =>
                    row.error_message ||
                    row.template_switch_reason ||
                    formatDeliveryErrorReason(row.error_code, row.error_message),
                },
                {
                  title: '员工编号',
                  dataIndex: 'employee_no',
                  width: 120,
                  render: v => v || '—',
                },
                { title: '签约主体', dataIndex: 'company_name', width: 170, render: v => v || '—' },
                {
                  title: '合同模板',
                  width: 190,
                  render: (_, row) =>
                    row.template_name
                      ? `${row.template_name}${row.template_version_no ? ` (v${row.template_version_no})` : ''}`
                      : '—',
                },
                {
                  title: '操作',
                  key: 'actions',
                  fixed: 'right',
                  width: 260,
                  render: (_, row) => {
                    const hasSigningUrl = Boolean(
                      canDispatch && row.can_get_signing_url && row.contract_id,
                    );
                    const hasCancel = Boolean(
                      canDispatch && row.can_cancel_signing && row.contract_id && row.task_id,
                    );
                    const hasRetry = Boolean(canDispatch && row.can_retry);
                    const hasRollback = Boolean(canDispatch && row.can_rollback_source);
                    if (!hasSigningUrl && !hasCancel && !hasRetry && !hasRollback) {
                      return <Typography.Text type="secondary">—</Typography.Text>;
                    }
                    return (
                      <div style={{ display: 'inline-flex', gap: 6, whiteSpace: 'nowrap' }}>
                        {hasSigningUrl && (
                          <Button
                            type="link"
                            size="small"
                            style={{ padding: 0 }}
                            loading={copyingContractId === row.contract_id}
                            onClick={() => void handleCopySigningUrl(row.contract_id!)}
                          >
                            复制催签链接
                          </Button>
                        )}
                        {hasCancel && (
                          <Button
                            type="link"
                            size="small"
                            danger
                            style={{ padding: 0 }}
                            onClick={() => openCancelModal(row)}
                          >
                            撤销签署
                          </Button>
                        )}
                        {hasRetry && (
                          <Button
                            type="link"
                            size="small"
                            style={{ padding: 0 }}
                            loading={retryItemMut.pending && busyItemId === row.id}
                            onClick={() => void handleRetryItem(row)}
                          >
                            重试发单
                          </Button>
                        )}
                        {hasRollback && (
                          <Popconfirm
                            title="确认退回原申请重发？"
                            description="将把关联的实习留任或兼职申请退回待发单状态，并作废当前失败的待发记录。"
                            okText="确认退回"
                            cancelText="取消"
                            onConfirm={() => void handleRollbackSource(row)}
                          >
                            <Button
                              type="link"
                              size="small"
                              danger
                              style={{ padding: 0 }}
                              loading={rollbackSourceMut.pending && busyItemId === row.id}
                            >
                              退回原申请
                            </Button>
                          </Popconfirm>
                        )}
                      </div>
                    );
                  },
                },
              ]}
            />
          </div>
        ) : null}
      </Drawer>

      <Modal
        open={Boolean(cancelTarget)}
        destroyOnHidden
        title="撤销法大大签署任务"
        okText="确认撤销签署"
        cancelText="取消"
        okButtonProps={{ danger: true, disabled: !cancelReason.trim() }}
        confirmLoading={cancelSigningMut.pending}
        onCancel={closeCancelModal}
        onOk={() => void handleConfirmCancelSigning()}
      >
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Alert
            type="warning"
            showIcon
            title="撤销后将同步终止法大大侧签署任务且不可恢复"
            description={
              cancelTarget
                ? `签署人：${cancelTarget.person_name || '—'} ｜ 任务编号：${cancelTarget.task_id || '—'}`
                : undefined
            }
          />
          {cancelSigningMut.error && (
            <Alert type="error" showIcon title={cancelSigningMut.error.message} />
          )}
          <label htmlFor="batch-cancel-signing-reason">撤销原因（必填）</label>
          <Input.TextArea
            id="batch-cancel-signing-reason"
            rows={3}
            maxLength={200}
            placeholder="请填写撤销原因（如模板选错、员工信息有误、暂缓入职等）"
            value={cancelReason}
            onChange={e => setCancelReason(e.target.value)}
          />
        </Space>
      </Modal>
    </div>
  );
}
