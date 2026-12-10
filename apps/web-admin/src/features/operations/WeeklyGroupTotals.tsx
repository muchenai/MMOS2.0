import { Button, Table } from 'antd';
import { useCallback, useState } from 'react';
import { ResourceState } from '../projects/ResourceState';
import type { Schema } from '../projects/api';
import { dashboardApi } from './dashboardApi';
import { useWeeklyResource } from './useWeeklyResource';
import { operatingAmount } from './amountDisplay';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { StaleAmountNotice } from './StaleAmountNotice';

const PAGE_SIZE = 20;

type Row = { key: string; label: string; totals: Schema['OperatingTotals']; source?: string; url?: string; branches?: Row[] };
export default function WeeklyGroupTotals({ start, end, pmId, projectId, groupId, navigate }: { start?: string; end?: string; pmId?: number; projectId?: number; groupId?: number; navigate: (url: string) => void }) {
  const [page, setPage] = useState(1);
  const offset = (page - 1) * PAGE_SIZE;
  const state = useWeeklyResource(
    useCallback(
      (signal: AbortSignal) => dashboardApi.weeklyGroups({ start, end, pm_id: pmId, project_ids: projectId?.toString(), group_ids: groupId?.toString(), offset, limit: PAGE_SIZE }, signal),
      [start, end, pmId, projectId, groupId, offset],
    ),
  );
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const total = state.data.total;
  const rows: Row[] = state.data.items.map(w => ({
    key: w.week_start,
    label: `${w.week_start} 至 ${w.week_end}`,
    totals: w.totals,
    branches: w.groups.map(g => ({
      key: `${w.week_start}:${g.group_id}`,
      label: g.group_name ?? '授权成员所在组',
      totals: g.totals,
      branches: g.members.map(m => ({
        key: `${w.week_start}:p${m.project_id}`,
        label: m.project_name,
        totals: m.totals,
        source: m.source === 'REPORT' ? '周报' : '产量表预估（未提交）',
        url: m.report_id ? `/workbench/reports/${m.report_id}` : `/workbench/projects/${m.project_id}/weeks/${w.week_start}`,
      })),
    })),
  }));
  return <>
    <WeeklyRefreshWarning error={state.error} />
    <Table<Row>
      aria-label="业务周合计"
      size="small"
      rowKey="key"
      loading={state.loading}
      dataSource={rows}
      expandable={{ childrenColumnName: 'branches' }}
      pagination={{
        current: page,
        pageSize: PAGE_SIZE,
        total,
        showSizeChanger: false,
        hideOnSinglePage: total <= PAGE_SIZE,
        onChange: nextPage => setPage(nextPage),
        showTotal: count => `共 ${count} 个业务周`,
      }}
      scroll={{ x: 620 }}
      columns={[
        { title: '业务周 / 项目组 / 项目', render: (_, r) => r.url ? <Button type="link" onClick={() => navigate(r.url!)}>{r.label}</Button> : r.label },
        ...(['value', 'cost', 'profit'] as const).map(k => ({
          title: { value: '产值', cost: '理论成本', profit: '利润' }[k],
          render: (_: unknown, r: Row) => {
            const m = r.totals[k];
            if (m.permitted === false) return '无权限';
            const formatted = operatingAmount(m.value ?? m.subtotal);
            return <>{formatted}{formatted !== '—' && m.scope_label && m.scope_label !== '完整合计' ? `（${m.scope_label}）` : ''}<StaleAmountNotice metric={m} /></>;
          },
        })),
        { title: '来源', dataIndex: 'source' },
      ]}
    />
  </>;
}
