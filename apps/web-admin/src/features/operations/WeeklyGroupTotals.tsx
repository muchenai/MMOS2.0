import { Button, Table } from 'antd';
import { useCallback } from 'react';
import { ResourceState } from '../projects/ResourceState';
import type { Schema } from '../projects/api';
import { dashboardApi } from './dashboardApi';
import { useWeeklyResource } from './useWeeklyResource';
import { operatingAmount } from './amountDisplay';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { StaleAmountNotice } from './StaleAmountNotice';

type Row = { key: string; label: string; totals: Schema['OperatingTotals']; source?: string; url?: string; branches?: Row[] };
export default function WeeklyGroupTotals({ start, end, pmId, projectId, groupId, navigate }: { start?: string; end?: string; pmId?: number; projectId?: number; groupId?: number; navigate: (url:string)=>void }) {
  const state = useWeeklyResource(useCallback((signal:AbortSignal) => dashboardApi.weeklyGroups({ start,end,pm_id:pmId,project_ids:projectId?.toString(),group_ids:groupId?.toString(),limit:53 },signal),[start,end,pmId,projectId,groupId]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const rows: Row[] = state.data.items.map(w => ({key:w.week_start,label:`${w.week_start} 至 ${w.week_end}`,totals:w.totals,branches:w.groups.map(g => ({key:`${w.week_start}:${g.group_id}`, label:g.group_name ?? '授权成员所在组', totals:g.totals,branches:g.members.map(m => ({ key:`${w.week_start}:p${m.project_id}`,label:m.project_name,totals:m.totals, source:m.source === 'REPORT' ? '周报' : '产量表预估（未提交）',url:m.report_id ? `/workbench/reports/${m.report_id}` : `/workbench/projects/${m.project_id}/weeks/${w.week_start}` }))})) }));
  return <><WeeklyRefreshWarning error={state.error}/><Table<Row> aria-label="业务周合计" size="small" rowKey="key" dataSource={rows} expandable={{childrenColumnName:'branches'}} pagination={false} scroll={{x:620}} columns={[{title:'业务周 / 项目组 / 项目',render:(_,r)=>r.url ? <Button type="link" onClick={()=>navigate(r.url!)}>{r.label}</Button> : r.label}, ...(['value','cost','profit'] as const).map(k=>({title:{value:'产值',cost:'理论成本',profit:'利润'}[k],render:(_:unknown,r:Row)=>{const m=r.totals[k];return m.permitted===false ? '无权限' : <>{operatingAmount(m.value ?? m.subtotal)}{m.scope_label && m.scope_label !== '完整合计' ? `（${m.scope_label}）` : ''}<StaleAmountNotice metric={m} /></>;}})),{title:'来源',dataIndex:'source'}]}/></>;
}
