import { lazy, Suspense } from 'react';
import { Empty } from 'antd';
import { amountAllowed, metricPermitted } from '../operations/amountVisibility';
import { operatingAmount } from '../operations/amountDisplay';
import type { Schema } from './api';

const Chart = lazy(() => import('../operations/OperatingChart').then(module => ({ default: module.OperatingChart })));
const metrics = [
  { key: 'value', label: '产值', color: '#316be8' },
  { key: 'cost', label: '理论成本', color: '#b76a24' },
  { key: 'profit', label: '利润', color: '#168884' },
] as const;

export function ProjectCostTrend({ summary }: { summary: Schema['ProjectCostProfitOut'] }) {
  const points = summary.daily ?? [];
  const visible = metrics.filter(({ key }) => amountAllowed(summary, key) && metricPermitted(summary.totals[key]));
  const series = visible.map(({ key, label, color }) => ({
    name: label, type: 'line' as const, itemStyle: { color }, symbolSize: 5, showSymbol: points.length < 60,
    data: points.map(point => point[key]),
  }));
  if (!series.some(line => line.data.some(value => value != null))) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可展示的趋势数据" />;
  }
  return <Suspense fallback={null}><Chart title="每日产值、理论成本与利润趋势" option={{
    aria: { enabled: true, label: { description: '每日产值、理论成本与利润趋势' } },
    tooltip: { trigger: 'axis', renderMode: 'richText', confine: true, formatter: params => {
      const items = Array.isArray(params) ? params : [params];
      const index = items[0]?.dataIndex;
      return index == null ? '' : [points[index].day, ...series.map(line => line.name + '  ' + operatingAmount(line.data[index]))].join('\n');
    } },
    legend: { top: 8 }, grid: { left: 8, right: 18, top: 60, bottom: 12, containLabel: true },
    xAxis: { type: 'category', data: points.map(point => point.day), axisLabel: { hideOverlap: true } },
    yAxis: { type: 'value', name: '元', splitNumber: 4 }, series,
  }} /></Suspense>;
}
