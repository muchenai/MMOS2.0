import { useCallback, useState } from 'react';
import { Button, Drawer, Space, Table, Tag, Typography, type TableColumnsType, type TablePaginationConfig } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { COST_SOURCE_LABELS } from '../payroll/presentation';
import {
  costGradeCenterApi,
  formatLabelWithStatus,
  type CostGradeTimelineItemOut,
} from '../position-costs/costGradeCenterApi';

const TIMELINE_COLUMNS: TableColumnsType<CostGradeTimelineItemOut> = [
  { title: '生效月份', dataIndex: 'effective_month', width: 98 },
  {
    title: '变更前',
    key: 'before',
    width: 145,
    render: (_, row) => formatLabelWithStatus(row.before_label, row.before_status),
  },
  {
    title: '变更后',
    key: 'after',
    width: 155,
    render: (_, row) => {
      const text = formatLabelWithStatus(row.after_label, row.after_status);
      return row.after_label ? <Tag color="cyan">{text}</Tag> : <Tag>{text}</Tag>;
    },
  },
  {
    title: '变更来源',
    key: 'source',
    width: 165,
    render: (_, row) => row.source_mode_label || COST_SOURCE_LABELS[row.source_mode] || '自动更新',
  },
  {
    title: '触发依据 / 说明',
    key: 'reason',
    width: 240,
    render: (_, row) => (
      <Space orientation="vertical" size={2}>
        {row.trigger_ref && <Typography.Text strong>{row.trigger_ref}</Typography.Text>}
        <Typography.Text type="secondary">{row.reason || '—'}</Typography.Text>
        {(row.specialist_m_nonzero || row.location_conflict) && (
          <Space size={4} wrap>
            {row.specialist_m_nonzero && <Tag color="gold">专员岗 M≠0 提示</Tag>}
            {row.location_conflict && <Tag color="red">地点冲突待核</Tag>}
          </Space>
        )}
      </Space>
    ),
  },
  {
    title: '操作人 / 触发源',
    key: 'actor',
    width: 115,
    render: (_, row) => (row.is_system ? '系统自动执行' : row.actor_name || '系统'),
  },
  {
    title: '记录时间',
    dataIndex: 'created_at',
    width: 150,
    render: (val: string) => formatDateTime(val),
  },
];

export function CostGradeTimelineTable({
  items,
  loading = false,
  pagination = false,
}: {
  items: CostGradeTimelineItemOut[];
  loading?: boolean;
  pagination?: false | TablePaginationConfig;
}) {
  return (
    <Table<CostGradeTimelineItemOut>
      rowKey="id"
      bordered
      size="small"
      loading={loading}
      dataSource={items}
      scroll={{ x: 1080 }}
      locale={{ emptyText: '暂无成本等级变更记录' }}
      columns={TIMELINE_COLUMNS}
      pagination={pagination}
    />
  );
}

interface CostGradeTimelineDrawerProps {
  open: boolean;
  personId: number | null;
  personName?: string;
  onClose: () => void;
}

export function CostGradeTimelineDrawer(props: CostGradeTimelineDrawerProps) {
  if (!props.open || props.personId == null) return null;
  return <CostGradeTimelineDrawerBody key={props.personId} {...props} personId={props.personId} />;
}

function CostGradeTimelineDrawerBody({
  open,
  personId,
  personName,
  onClose,
}: Omit<CostGradeTimelineDrawerProps, 'personId'> & { personId: number }) {
  const [page, setPage] = useState(1);

  const state = useResource(
    useCallback(
      (signal: AbortSignal) => costGradeCenterApi.personTimeline(personId, page, 20, signal),
      [personId, page],
    ),
    { refreshOnPermissionsChanged: true },
  );

  const data = state.data;
  const titleName = data?.person_name || personName;

  return (
    <Drawer
      open={open}
      zIndex={1050}
      title={titleName ? `人员成本等级变更时间轴 · ${titleName}` : '人员成本等级变更时间轴'}
      size="large"
      styles={{ wrapper: { width: 980, maxWidth: '95vw' } }}
      onClose={onClose}
      extra={
        <Button onClick={state.reload} loading={state.loading}>
          刷新
        </Button>
      }
      footer={
        <div style={{ textAlign: 'right' }}>
          <Button onClick={onClose}>关闭</Button>
        </div>
      }
    >
      {!data ? (
        <ResourceState error={state.error} reload={state.reload} />
      ) : (
        <CostGradeTimelineTable
          items={data.items}
          loading={state.loading}
          pagination={{
            current: page,
            pageSize: 20,
            total: data.total,
            showSizeChanger: false,
            showTotal: total => `共 ${total} 条变更记录`,
            onChange: setPage,
          }}
        />
      )}
    </Drawer>
  );
}
