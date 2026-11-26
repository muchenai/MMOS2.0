import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { PieChart } from 'echarts/charts';
import { AriaComponent, GraphicComponent, TooltipComponent } from 'echarts/components';
import { SVGRenderer } from 'echarts/renderers';
import { operatingAmount } from '../operations/amountDisplay';
import type { CostCompositionSlice } from './costComposition';

echarts.use([PieChart, AriaComponent, GraphicComponent, TooltipComponent, SVGRenderer]);

export function CostCompositionChart({ slices }: { slices: CostCompositionSlice[] }) {
  const element = useRef<HTMLDivElement>(null);
  const description = `成本构成占比。${slices.map(slice => `${slice.label} ${operatingAmount(String(slice.value))} 元，占 ${slice.percentage.toFixed(1)}%`).join('；')}`;
  useEffect(() => {
    const node = element.current;
    if (!node || !slices.length) return;
    const largest = slices.reduce((first, slice) => slice.value > first.value ? slice : first);
    let chart: echarts.EChartsType | undefined;
    const resize = () => {
      // Initialize once layout is available, including when this tab becomes visible.
      if (!node.clientWidth || !node.clientHeight) return;
      if (chart) { chart.resize(); return; }
      chart = echarts.init(node, undefined, { renderer: 'svg' });
      chart.setOption({
        animation: false,
        aria: { enabled: true, description },
        tooltip: { trigger: 'item', renderMode: 'richText', confine: true, formatter: '{b}\n{c} 元 · {d}%' },
        graphic: [
          { type: 'text', left: 'center', top: 68, style: { text: `${largest.percentage.toFixed(1)}%`, font: '600 23px sans-serif', fill: '#1B2E4D' } },
          { type: 'text', left: 'center', top: 100, style: { text: largest.label, font: '12px sans-serif', fill: '#61799D' } },
        ],
        series: [{
          type: 'pie', radius: ['72%', '88%'], center: ['50%', '50%'],
          label: { show: false }, labelLine: { show: false },
          itemStyle: { borderWidth: 2, borderColor: '#FFFFFF' },
          data: slices.filter(slice => slice.value > 0).map(slice => ({ name: slice.label, value: slice.value, itemStyle: { color: slice.color } })),
        }],
      });
    };
    const observer = new ResizeObserver(resize);
    observer.observe(node);
    resize();
    return () => { observer.disconnect(); chart?.dispose(); };
  }, [slices, description]);
  if (!slices.length) return null;
  return <div ref={element} role="img" aria-label={description} style={{ width: 180, height: 180, flexShrink: 0 }} />;
}
