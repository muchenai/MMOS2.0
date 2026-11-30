import { lazy, Suspense, useMemo, useState } from 'react';
import { Button, Empty } from 'antd';
import { LeftOutlined, RightOutlined } from '@ant-design/icons';
import type { OutputFact } from '../output/api';
import { aggregatePersonOutput, summarizeOutput } from './projectPersonOutput';
import type { Schema } from './api';
import './project-output-overview.css';

const Trend = lazy(() => import('./ProjectOutputTrend').then(module => ({ default: module.ProjectOutputTrend })));

function groupRows(rows: OutputFact[], key: (row: OutputFact) => string) {
  const groups = new Map<string, OutputFact[]>();
  for (const row of rows) {
    const name = key(row);
    const group = groups.get(name);
    if (group) group.push(row);
    else groups.set(name, [row]);
  }
  return groups;
}

const efficiencyReasons: Record<string, string> = {
  INCOMPLETE_EFFICIENCY: '产量或工时数据不完整，无法计算人效',
  MIXED_UNITS: '计量单位不一致', ZERO_HOURS: '出勤工时为零', WORK_TYPE_MISSING: '缺少工作类型',
  NO_DATA: '暂无产出明细', MISSING_FIELD: '缺少计算字段',
};

function buildOverview(rows: OutputFact[], output: Schema["ProjectOutputMetrics"]) {
  const details = rows.filter(row => row.record_kind === 'DETAIL');
  const dates = [...new Set(details.map(row => row.work_date))].sort();
  const types = groupRows(details, row => row.work_type.trim() || '未指定工作类型');
  const lines = [...types].sort(([a], [b]) => a.localeCompare(b, 'zh-CN')).map(([name, records]) => {
    const summary = summarizeOutput(records);
    const days = new Map([...groupRows(records, row => row.work_date)].map(([date, group]) => {
      const day = summarizeOutput(group);
      return [date, { total: day.output.value, effective: day.effectiveOutput.value }];
    }));
    const hours = Number(summary.attendanceHours.value);
    const efficiency = output.metrics.efficiency;
    const quantity = output.quantity_basis === 'EFFECTIVE' ? summary.effectiveOutput : summary.output;
    // The metrics and detail endpoints already exclude rejected source records.
    let reason = efficiency?.reason ?? '';
    let rate: number | null = null;
    if (types.size === 1) {
      if (!reason && efficiency?.value != null && !efficiency.partial) rate = Number(efficiency.value);
    } else if (reason === 'MIXED_WORK_TYPES') {
      if (!quantity.complete || !summary.attendanceHours.complete) reason = 'INCOMPLETE_EFFICIENCY';
      else if (name === '未指定工作类型') reason = 'WORK_TYPE_MISSING';
      else if (hours <= 0) reason = 'ZERO_HOURS';
      else {
        rate = Number(quantity.value) / hours;
        reason = '';
      }
    }
    return { name, days, rate, reason };
  });
  const pending = details.filter(row => row.confirmation_status === '待确认');
  const hours = (subset: OutputFact[]) => summarizeOutput(subset).attendanceHours.value ?? '—';
  return { dates, lines, pending, pendingPeople: aggregatePersonOutput(pending).length,
    earliest: pending.reduce((first, row) => !first || row.work_date < first ? row.work_date : first, ''),
    hours: hours(details), internal: hours(details.filter(row => row.person_category === 'internal')),
    external: hours(details.filter(row => row.person_category === 'external')) };
}

export function ProjectOutputOverview({ rows, people, output, onPending }: {
  rows: OutputFact[]; people: number; output: Schema["ProjectOutputMetrics"];
  onPending: () => void;
}) {
  const model = useMemo(() => buildOverview(rows, output), [rows, output]);
  const [index, setIndex] = useState(0);
  const count = model.lines.length;
  const selected = count ? model.lines[index % count] : undefined;
  const reason = selected?.reason ?? output.metrics.efficiency?.reason;
  return <div className="output-overview">
    <section className="output-trend"><h3>每日有效产量</h3>{count
      ? <Suspense fallback={<p>加载趋势图…</p>}><Trend dates={model.dates} lines={model.lines} /></Suspense>
      : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前范围暂无产出明细" />}</section>
    <div className="output-cards">
      <section><h3>{output.quantity_basis === 'EFFECTIVE' ? '总有效产量' : '总产量'}</h3>
        <strong>{output.metrics.total_output?.value ?? '—'}</strong>
        <p>{output.metrics.total_output?.partial ? '已知数据小计' : output.metrics.total_output?.value == null ? '暂无可汇总产量' : output.basis === 'DETAIL_ONLY' ? '按人员明细汇总' : '按源表汇总口径'}</p></section>
      <section><h3>人力投入</h3><strong>{model.hours} <small>小时</small></strong>
        <p>内部 {model.internal} · 外部 {model.external} 小时 · {people} 人</p></section>
      <section><h3>{output.quantity_basis === 'EFFECTIVE' ? '有效人效' : '人效'}</h3><strong>{selected?.rate?.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) ?? '—'} <small>{output.quantity_basis === 'EFFECTIVE' ? '有效产量' : '产量'} / 小时</small></strong>
        {reason && <p>{efficiencyReasons[reason] ?? '缺少可用的人效数据'}</p>}
        <div className="output-type-switch">{count > 1 && <Button size="small" type="text" aria-label="上一个工作类型" icon={<LeftOutlined />} onClick={() => setIndex((index + count - 1) % count)} />}
        {selected?.name ?? '暂无工作类型'}
        {count > 1 && <Button size="small" type="text" aria-label="下一个工作类型" icon={<RightOutlined />} onClick={() => setIndex((index + 1) % count)} />}</div></section>
      <section><h3>待确认产出</h3>{model.pending.length
        ? <button className="output-number-action pending" onClick={onPending} aria-label="查看待确认产出">{model.pending.length} <small>条 ›</small></button>
        : <strong>0 <small>条</small></strong>}
        <p>{model.earliest ? model.pendingPeople + ' 人 · 最早 ' + model.earliest : '当前范围暂无待确认记录'}</p></section>
    </div>
  </div>;
}
