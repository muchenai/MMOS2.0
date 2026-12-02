import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';

echarts.use([LineChart, GridComponent, LegendComponent, TooltipComponent, SVGRenderer]);

export type TrendLine = { name: string; days: Map<string, { total: string | null; effective: string | null }> };

export function ProjectOutputTrend({ dates, lines, showTotal = false }: { dates: string[]; lines: TrendLine[]; showTotal?: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const node = ref.current;
    if (!node || !dates.length) return;
    let chart: echarts.ECharts | undefined;
    const metrics = showTotal ? ['effective', 'total'] as const : ['effective'] as const;
    const series = lines.flatMap(line => metrics.map(metric => {
      const label = metric === 'total' ? '总产量' : '有效产量';
      const name = showTotal ? (lines.length === 1 ? label : line.name + ' · ' + label) : line.name;
      return { line, metric, name };
    }));
    const resize = () => {
      if (!node.clientWidth || !node.clientHeight) return;
      if (chart) { chart.resize(); return; }
      chart = echarts.init(node, undefined, { renderer: 'svg' });
      chart.setOption({
        animation: false, color: ['#316be8', '#168884', '#8453b4', '#c37222'],
        grid: { left: 46, right: 22, top: 54, bottom: 32 },
        legend: { type: 'scroll', left: 6, top: 4, icon: showTotal ? undefined : 'roundRect', itemWidth: showTotal ? 26 : 14, itemHeight: 5 },
        tooltip: { trigger: 'axis', renderMode: 'richText', confine: true,
          formatter: (items: { seriesIndex: number; dataIndex: number }[]) => {
            if (!items.length) return '';
            const date = dates[items[0].dataIndex];
            return [date, ...items.map(({ seriesIndex }) => {
              const { line, name, metric } = series[seriesIndex];
              const day = line.days.get(date);
              if (showTotal) return name + '    ' + (day?.[metric] ?? '—');
              return line.name + '    有效 ' + (day?.effective ?? '—') + '  /  总量 ' + (day?.total ?? '—');
            })].join('\n');
          } },
        xAxis: { type: 'category', data: dates, axisLabel: { hideOverlap: true, formatter: (s: string) => s.slice(5) } },
        yAxis: { type: 'value', splitNumber: 4, splitLine: { lineStyle: { color: '#e8eef5' } } },
        series: series.map(({ line, metric, name }) => ({ type: 'line', name, symbolSize: 5, showSymbol: dates.length < 45,
          lineStyle: { type: metric === 'total' ? 'dashed' : 'solid' }, symbol: metric === 'total' ? 'diamond' : 'circle',
          data: dates.map(date => line.days.get(date)?.[metric] ?? null) })),
      });
    };
    const observer = new ResizeObserver(resize);
    observer.observe(node);
    resize();
    return () => { observer.disconnect(); chart?.dispose(); };
  }, [dates, lines, showTotal]);
  return <div className="output-trend-plot" ref={ref} role="img" aria-label={showTotal ? '每日总产量与有效产量趋势' : '每日有效产量趋势：' + lines.map(line => line.name).join('、')} />;
}
