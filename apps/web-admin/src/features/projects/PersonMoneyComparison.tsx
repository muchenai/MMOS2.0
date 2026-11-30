import { lazy, Suspense } from 'react';
import { Empty } from 'antd';
import dayjs from 'dayjs';
import { group, personKey, moneyTotal, type LoadMoneyRows, type MoneyRow } from './personMoney';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';

const Chart = lazy(() => import('../operations/OperatingChart').then(module => ({ default: module.OperatingChart })));

type DailySeries = {
  name: string;
  amounts: ReturnType<typeof moneyTotal>[];
  color: string;
  symbol: string;
};

function DailyMoneyChart({ title, dates, lines, lossColor }: { title: string; dates: string[]; lines: DailySeries[]; lossColor?: string }) {
  return <Chart title={title} option={{
    aria: { enabled: true, label: { description: title } },
    visualMap: lossColor ? {
      type: 'piecewise', show: false, seriesIndex: 0, dimension: 1,
      outOfRange: { color: lossColor },
      pieces: [
        // A finite interval gives ECharts a stroke color stop at zero as well as coloring the points.
        { gte: lines[0].amounts.reduce((min, { value }) => Math.min(min, Number(value)), -1), lt: 0, color: lossColor },
        { gte: 0, color: lines[0].color },
      ],
    } : undefined,
    legend: { top: 4 }, grid: { top: 55, left: 12, right: 18, bottom: 12, containLabel: true },
    xAxis: { type: 'category', data: dates, axisLine: { show: true, onZero: true, lineStyle: { color: '#66778a' } }, axisLabel: { hideOverlap: true } },
    yAxis: { type: 'value', name: '元' },
    tooltip: { trigger: 'axis', confine: true, renderMode: 'richText', formatter: params => {
      const index = (Array.isArray(params) ? params[0] : params)?.dataIndex;
      return index == null ? '' : [dates[index], ...lines.map(line => line.name + '  ' + line.amounts[index].label)].join('\n');
    } },
    series: lines.map(({ name, amounts, color, symbol }) => ({
      name, type: 'line', symbol, itemStyle: { color }, connectNulls: false,
      data: amounts.map(({ value }) => value === null ? null : Number(value)),
    })),
  }} />;
}

export function PersonMoneyComparison({ lines, metric, loadOther }: {
  lines: MoneyRow<unknown>[]; metric: '产值' | '成本'; loadOther: LoadMoneyRows;
}) {
  const state = useResource(loadOther, { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const key = personKey(lines[0]);
  const other = state.data.filter(row => personKey(row) === key);
  const values = group(metric === '产值' ? lines : other, row => row.date);
  const costs = group(metric === '成本' ? lines : other, row => row.date);
  const observed = [...new Set([...values.keys(), ...costs.keys()])].sort();
  const dates: string[] = [];
  for (let day = dayjs(observed[0]); day.format('YYYY-MM-DD') <= observed[observed.length - 1]; day = day.add(1, 'day')) {
    dates.push(day.format('YYYY-MM-DD'));
  }
  const dailyValues = dates.map(date => moneyTotal(values.get(date) ?? []));
  const dailyCosts = dates.map(date => moneyTotal(costs.get(date) ?? []));
  const profits = dailyValues.map(({ value }, index) => {
    const cost = dailyCosts[index].value;
    if (value === null || cost === null) return { value: null, label: '—' };
    return moneyTotal([{ amount: value }, { amount: cost, subtract: true }]);
  });
  const comparison = [
    { name: '产值', amounts: dailyValues, color: '#316be8', symbol: 'circle' },
    { name: '成本', amounts: dailyCosts, color: '#b76a24', symbol: 'diamond' },
  ];
  if (!comparison.some(line => line.amounts.some(({ value }) => value !== null))) {
    return <Empty description="所选期间暂无可对比的完整日金额" />;
  }
  return <div className="person-money-charts" role="region" aria-label="人员每日经营趋势" tabIndex={0}>
    <Suspense fallback={null}>
      <DailyMoneyChart title="个人每日产值与成本" dates={dates} lines={comparison} />
      <section>
        <h4>每日利润趋势</h4>
        {profits.some(({ value }) => value !== null)
          ? <DailyMoneyChart title="个人每日利润趋势" dates={dates} lossColor="#cf3030"
              lines={[{ name: '利润', amounts: profits, color: '#087c68', symbol: 'triangle' }]} />
          : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="所选期间暂无同日完整的个人产值和成本" />}
        <p>每日利润 = 当日不含税产值 − 当日人员成本。任一金额缺失或未完整分摊到个人时，当日利润留空。</p>
      </section>
    </Suspense>
  </div>;
}
