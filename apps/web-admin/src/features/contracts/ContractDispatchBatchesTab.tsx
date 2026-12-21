import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Descriptions,
  Drawer,
  Select,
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
            <Button onClick={onOpenExternalClaim}>认领法大大外部合同</Button>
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
          scroll={{ x: 'max-content' }}
          pagination={{
            current: page,
            pageSize: 20,
            total: listState.data?.total ?? 0,
            showSizeChanger: false,
            onChange: nextPage => setPage(nextPage),
          }}
          locale={{ emptyText: '暂无批量发送批次记录' }}
          columns={[
            { title: '批次编号', dataIndex: 'id', width: 96, render: v => `#${v}` },
            {
              title: '来源入口',
              dataIndex: 'entry_source',
              width: 130,
              render: (v: string) => ENTRY_LABELS[v] ?? v,
            },
            {
              title: '模板模式',
              dataIndex: 'selection_mode',
              width: 130,
              render: (v: string) => MODE_LABELS[v] ?? v,
            },
            {
              title: '默认模板',
              dataIndex: 'default_template_name',
              width: 180,
              render: (v: string) => v || '按规则匹配',
            },
            { title: '总人数', dataIndex: 'total_count', width: 84 },
            {
              title: '进度统计',
              width: 300,
              render: (_, row) => (
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                  <Tag>排队 {row.queued_count}</Tag>
                  <Tag color="blue">已发送 {row.dispatched_count}</Tag>
                  <Tag color="green">已签 {row.signed_count}</Tag>
                  {row.failed_count > 0 && <Tag color="error">失败 {row.failed_count}</Tag>}
                  {row.needs_review_count > 0 && (
                    <Tag color="warning">待核对 {row.needs_review_count}</Tag>
                  )}
                  {row.skipped_count > 0 && <Tag>跳过 {row.skipped_count}</Tag>}
                </div>
              ),
            },
            { title: '发起人', dataIndex: 'created_by_name', width: 110 },
            {
              title: '发起时间',
              dataIndex: 'created_at',
              width: 165,
              render: (v: string) => formatDateTime(v),
            },
            {
              title: '操作',
              key: 'actions',
              fixed: 'right',
              width: 110,
              render: (_, row) => (
                <div style={{ display: 'inline-flex', whiteSpace: 'nowrap' }}>
                  <Button
                    type="link"
                    size="small"
                    onClick={() => {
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
        size="large"
        onClose={() => setDetailBatchId(null)}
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

            <Table<ContractDispatchBatchItem>
              bordered
              size="small"
              rowKey="id"
              loading={detailState.loading}
              dataSource={detailState.data.items}
              scroll={{ x: 'max-content' }}
              pagination={false}
              columns={[
                { title: '姓名', dataIndex: 'person_name', width: 100 },
                {
                  title: '员工编号',
                  dataIndex: 'employee_no',
                  width: 120,
                  render: v => v || '—',
                },
                { title: '签约主体', dataIndex: 'company_name', width: 170, render: v => v || '—' },
                {
                  title: '合同模板',
                  width: 170,
                  render: (_, row) =>
                    row.template_name
                      ? `${row.template_name}${row.template_version_no ? ` (v${row.template_version_no})` : ''}`
                      : '—',
                },
                {
                  title: '状态',
                  dataIndex: 'item_status',
                  width: 110,
                  render: (st: string) => {
                    const meta = ITEM_STATUS_META[st] ?? { label: st, color: 'default' };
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
                    row.error_message || row.template_switch_reason || '—',
                },
                {
                  title: '操作',
                  key: 'actions',
                  fixed: 'right',
                  width: 130,
                  render: (_, row) => (
                    <div style={{ display: 'inline-flex', whiteSpace: 'nowrap' }}>
                      {canDispatch && row.can_get_signing_url && row.contract_id ? (
                        <Button
                          type="link"
                          size="small"
                          loading={copyingContractId === row.contract_id}
                          onClick={() => void handleCopySigningUrl(row.contract_id!)}
                        >
                          复制催签链接
                        </Button>
                      ) : (
                        <Typography.Text type="secondary">—</Typography.Text>
                      )}
                    </div>
                  ),
                },
              ]}
            />
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
