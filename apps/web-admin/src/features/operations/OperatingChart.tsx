import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { BarChart, LineChart, PieChart } from 'echarts/charts';
import { AriaComponent, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent, VisualMapPiecewiseComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import type { EChartsOption } from 'echarts';

echarts.use([BarChart, LineChart, PieChart, AriaComponent, DataZoomComponent, GridComponent, LegendComponent, TooltipComponent, VisualMapPiecewiseComponent, SVGRenderer]);

export function OperatingChart({ title, option, onSelect, height = 300 }: { title: string; option: EChartsOption; onSelect?: (name: string, index: number, seriesName?: string) => void; height?: number }) {
  const element = useRef<HTMLDivElement>(null);
  const selected = useRef(onSelect);
  useEffect(() => { selected.current = onSelect; }, [onSelect]);
  useEffect(() => {
    const node = element.current;
    if (!node) return;
    const chart = echarts.init(node, undefined, { renderer: 'svg' });
    chart.setOption({ aria: { enabled: true }, animation: false, ...option });
    chart.on('click', params => { selected.current?.(params.name, params.dataIndex, params.seriesName); });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(node);
    return () => { observer.disconnect(); chart.dispose(); };
  }, [option]);
  return <div ref={element} role="img" aria-label={title} className="operating-chart" style={{ height, width: '100%', minWidth: 0 }} />;
}
