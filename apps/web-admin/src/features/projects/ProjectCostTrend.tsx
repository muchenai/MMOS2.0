import { lazy, Suspense, useCallback } from 'react';
import { Empty } from 'antd';
import dayjs from 'dayjs';
import { dashboardApi } from '../operations/dashboardApi';
import { amountAllowed, metricPermitted } from '../operations/amountVisibility';
import { operatingAmount } from '../operations/amountDisplay';
import type { Schema } from './api';
import { ResourceState } from './ResourceState';
import { useResource } from './useResource';

const Chart = lazy(() => import('../operations/OperatingChart').then(module => ({ default: module.OperatingChart })));
const metrics = [
  { key: 'value', label: '产值', color: '#316be8' },
  { key: 'cost', label: '理论成本', color: '#b76a24' },
  { key: 'profit', label: '利润', color: '#168884' },
] as const;

type Props = { projectId: number; from: string; to: string; summary: Schema['ProjectCostProfitOut'] };

export function ProjectCostTrend({ projectId, from, to, summary }: Props) {
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    const points: Schema['OperatingTrendPoint'][] = [];
    const end = dayjs(to);
    const allowed = new Set(metrics.map(metric => metric.key));
    // The trend endpoint accepts up to 367 inclusive dates per request.
    for (let start = dayjs(from); !start.isAfter(end); start = start.add(367, 'day')) {
      const chunkEnd = start.add(366, 'day');
      const response = await dashboardApi.trend({
        project_ids: String(projectId), kind: 'custom', selected_date: start.format('YYYY-MM-DD'),
        custom_end: chunkEnd.isBefore(end) ? chunkEnd.format('YYYY-MM-DD') : to, granularity: 'day',
      }, signal);
      for (const { key } of metrics) if (!amountAllowed(response, key)) allowed.delete(key);
      points.push(...response.points);
    }
    return { points, allowed };
  }, [from, to, projectId]), { refreshOnPermissionsChanged: true });

  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { points, allowed } = state.data;
  const visible = metrics.filter(({ key }) => allowed.has(key) && amountAllowed(summary, key) && metricPermitted(summary.totals[key]));
  const series = visible.map(({ key, label, color }) => ({
    name: label, type: 'line' as const, itemStyle: { color }, symbolSize: 5, showSymbol: points.length < 60,
    data: points.map(point => metricPermitted(point.metrics[key]) ? point.metrics[key].value : null),
  }));
  if (!series.some(line => line.data.some(value => value != null))) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可展示的趋势数据" />;
  }
  return <Suspense fallback={null}><Chart title="每日产值、理论成本与利润趋势" option={{
    aria: { enabled: true, label: { description: '每日产值、理论成本与利润趋势' } },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, formatter: params => {
      const items = Array.isArray(params) ? params : [params];
      const index = items[0]?.dataIndex;
      return index == null ? '' : [points[index].start, ...series.map(line => line.name + '  ' + operatingAmount(line.data[index]))].join('\n');
    } },
    legend: { top: 8 }, grid: { left: 8, right: 18, top: 60, bottom: 12, containLabel: true },
    xAxis: { type: 'category', data: points.map(point => point.start), axisLabel: { hideOverlap: true } },
    yAxis: { type: 'value', name: '元', splitNumber: 4 }, series,
  }} /></Suspense>;
}
