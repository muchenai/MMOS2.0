import { useCallback, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Select,
  Space,
  Table,
  Tag,
  Typography,
  message,
  type TableColumnsType,
} from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApiError } from '../projects/api';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import {
  costGradeCenterApi,
  formatRecalcError,
  RECALC_STATUS_META,
  REEVAL_BATCH_MODE_LABELS,
  REEVAL_BATCH_STATUS_META,
  type CostGradeRecalculationRowOut,
  type CostGradeReevaluationBatchOut,
} from './costGradeCenterApi';
import { CostGradeReevaluationModal } from './CostGradeReevaluationModal';

export function CostGradeRecalculationsTab({
  canViewSalary,
  canViewReevaluations = true,
}: {
  canViewSalary: boolean;
  canViewReevaluations?: boolean;
}) {
  const [recalcPage, setRecalcPage] = useState(1);
  const [recalcStatus, setRecalcStatus] = useState<'PENDING' | 'RUNNING' | 'SUCCEEDED' | 'FAILED' | undefined>(undefined);
  const [retryingId, setRetryingId] = useState<string | null>(null);
  const [retryError, setRetryError] = useState<string | null>(null);

  const [batchPage, setBatchPage] = useState(1);
  const [viewingBatchId, setViewingBatchId] = useState<number | null>(null);

  const recalcState = useResource(
    useCallback(
      (signal: AbortSignal) =>
        costGradeCenterApi.recalculations(
          { page: recalcPage, limit: 10, ...(recalcStatus ? { status: recalcStatus } : {}) },
          signal,
        ),
      [recalcPage, recalcStatus],
    ),
    { refreshOnPermissionsChanged: true },
  );

  const batchesState = useResource(
    useCallback(
      (signal: AbortSignal) =>
        canViewReevaluations
          ? costGradeCenterApi.listReevaluations({ page: batchPage, limit: 10 }, signal)
          : Promise.resolve(undefined),
      [canViewReevaluations, batchPage],
    ),
    { refreshOnPermissionsChanged: true },
  );

  async function handleRetry(changeId: string) {
    setRetryingId(changeId);
    setRetryError(null);
    try {
      await costGradeCenterApi.retryRecalculation(changeId);
      message.success('已重新发起项目成本异步重算任务');
      recalcState.reload();
      if (canViewReevaluations) batchesState.reload();
    } catch (err) {
      if (err instanceof ApiError && [401, 403].includes(err.status)) {
        recalcState.deny(err);
      } else {
        setRetryError(err instanceof Error ? err.message : '发起重算重试失败，请稍后重试');
      }
    } finally {
      setRetryingId(null);
    }
  }

  const recalcColumns: TableColumnsType<CostGradeRecalculationRowOut> = [
    {
      title: '触发时间',
      dataIndex: 'created_at',
      width: 155,
      render: (val: string) => formatDateTime(val),
    },
    {
      title: '重算状态',
      dataIndex: 'status',
      width: 140,
      render: (val: string) => {
        const meta = RECALC_STATUS_META[val] ?? { label: '处理中', color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '影响范围汇总',
      key: 'summary',
      width: 260,
      render: (_, row) => (
        <span>
          涉及项目 {row.affected_project_ids.length} 个 · 已更新周报 {row.saved_report_count} 份 · 未提交周{' '}
          {row.unsubmitted_week_count} 个
          {row.failed_project_ids.length > 0 ? ` · 失败项目 ${row.failed_project_ids.length} 个` : ''}
        </span>
      ),
    },
    {
      title: '失败原因',
      dataIndex: 'error_code',
      width: 240,
      render: (val: string) => (val ? <Typography.Text type="danger">{formatRecalcError(val)}</Typography.Text> : '—'),
    },
    {
      title: '最近更新',
      dataIndex: 'updated_at',
      width: 155,
      render: (val: string) => formatDateTime(val),
    },
    ...(recalcState.data?.can_retry
      ? [
          {
            title: '操作',
            key: 'actions',
            width: 100,
            render: (_: unknown, row: CostGradeRecalculationRowOut) =>
              row.status === 'FAILED' ? (
                <Button
                  type="link"
                  size="small"
                  loading={retryingId === row.change_id}
                  disabled={Boolean(retryingId)}
                  onClick={() => void handleRetry(row.change_id)}
                >
                  重试
                </Button>
              ) : (
                '—'
              ),
          },
        ]
      : []),
  ];

  const batchColumns: TableColumnsType<CostGradeReevaluationBatchOut> = [
    { title: '生效月', dataIndex: 'target_month', width: 95 },
    {
      title: '重评模式',
      dataIndex: 'mode',
      width: 155,
      render: (val: string) => REEVAL_BATCH_MODE_LABELS[val] ?? '规则改版重评',
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 135,
      render: (val: string) => {
        const meta = REEVAL_BATCH_STATUS_META[val] ?? { label: '处理中', color: 'default' };
        return <Tag color={meta.color}>{meta.label}</Tag>;
      },
    },
    {
      title: '变动统计',
      key: 'stats',
      width: 300,
      render: (_, row) => (
        <span>
          评估 {row.total_evaluated} 人（升 {row.upgraded_count} / 降 {row.downgraded_count} / 增 {row.added_count} /
          消 {row.cancelled_count} / 特殊保留 {row.special_preserved_count}）
        </span>
      ),
    },
    {
      title: '发布人 / 时间',
      key: 'publisher',
      width: 185,
      render: (_, row) =>
        row.published_at ? (
          <span>
            {row.published_by_name || '系统'} · {formatDateTime(row.published_at)}
          </span>
        ) : (
          <Typography.Text type="secondary">试算未发布</Typography.Text>
        ),
    },
    {
      title: '变更原因',
      dataIndex: 'reason',
      width: 220,
      ellipsis: true,
      render: (val: string) => val || '—',
    },
    {
      title: '操作',
      key: 'actions',
      width: 95,
      render: (_, row) => (
        <Button type="link" size="small" onClick={() => setViewingBatchId(row.id)}>
          查看明细
        </Button>
      ),
    },
  ];

  return (
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Card
        size="small"
        title="项目成本异步重算记录"
        extra={
          <Space wrap>
            <Select
              allowClear
              style={{ width: 160 }}
              placeholder="按重算状态筛选"
              aria-label="按重算状态筛选"
              value={recalcStatus}
              onChange={val => {
                setRecalcStatus(val);
                setRecalcPage(1);
              }}
              options={[
                { value: 'PENDING', label: '排队中' },
                { value: 'RUNNING', label: '执行中' },
                { value: 'SUCCEEDED', label: '已完成' },
                { value: 'FAILED', label: '部分失败待重试' },
              ]}
            />
            <Button onClick={recalcState.reload}>刷新</Button>
          </Space>
        }
      >
        {retryError && <Alert type="error" showIcon style={{ marginBottom: 12 }} title={retryError} />}
        {!recalcState.data ? (
          <ResourceState error={recalcState.error} reload={recalcState.reload} />
        ) : (
          <Table<CostGradeRecalculationRowOut>
            rowKey="change_id"
            bordered
            size="small"
            loading={recalcState.loading}
            dataSource={recalcState.data.items}
            scroll={{ x: 1020 }}
            locale={{ emptyText: '暂无项目成本重算记录' }}
            columns={recalcColumns}
            expandable={{
              rowExpandable: row => row.targets.length > 0,
              expandedRowRender: row => (
                <Table
                  rowKey={item => `${item.project_id}:${item.week_start}`}
                  size="small"
                  pagination={false}
                  dataSource={row.targets}
                  columns={[
                    { title: '受影响项目', dataIndex: 'project_name' },
                    { title: '统计周起始', dataIndex: 'week_start', width: 130 },
                    {
                      title: '状态',
                      dataIndex: 'status',
                      width: 130,
                      render: (v: string) => {
                        const meta = RECALC_STATUS_META[v] ?? { label: '处理中', color: 'default' };
                        return <Tag color={meta.color}>{meta.label}</Tag>;
                      },
                    },
                    {
                      title: '异常说明',
                      dataIndex: 'error_code',
                      render: (v: string) => (v ? formatRecalcError(v) : '—'),
                    },
                  ]}
                />
              ),
            }}
            pagination={{
              current: recalcPage,
              pageSize: 10,
              total: recalcState.data.total,
              showSizeChanger: false,
              showTotal: total => `共 ${total} 条重算记录`,
              onChange: setRecalcPage,
            }}
          />
        )}
      </Card>

      {canViewReevaluations && (
        <Card
          size="small"
          title="规则改版与存量校准批次历史"
          extra={<Button onClick={batchesState.reload}>刷新</Button>}
        >
          {!batchesState.data ? (
            <ResourceState error={batchesState.error} reload={batchesState.reload} />
          ) : (
            <Table<CostGradeReevaluationBatchOut>
              rowKey="id"
              bordered
              size="small"
              loading={batchesState.loading}
              dataSource={batchesState.data.items}
              scroll={{ x: 1120 }}
              locale={{ emptyText: '暂无规则改版或存量校准批次记录' }}
              columns={batchColumns}
              pagination={{
                current: batchPage,
                pageSize: 10,
                total: batchesState.data.total,
                showSizeChanger: false,
                showTotal: total => `共 ${total} 个批次`,
                onChange: setBatchPage,
              }}
            />
          )}
        </Card>
      )}

      <CostGradeReevaluationModal
        open={viewingBatchId !== null}
        readOnlyBatchId={viewingBatchId}
        targetMonth=""
        mode="RULE_CHANGE"
        canViewSalary={canViewSalary}
        canPublish={false}
        onClose={() => setViewingBatchId(null)}
      />
    </Space>
  );
}
