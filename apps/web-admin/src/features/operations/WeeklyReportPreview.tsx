import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Descriptions, Space, Tag } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { previewApi } from './previewApi';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { WeeklyAmount, WeeklyCalculationTables, WeeklyCostBreakdown, WeeklyMetricAmount, WeeklyQuality, WeeklySourceVerification } from './WeeklyCalculation';
import { calculationDetail } from './weeklyCalculationModel';

export default function WeeklyReportPreview({ projectId, weekStart, navigate }: { projectId: number; weekStart: string; navigate: (path: string) => void }) {
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => previewApi.detail(projectId, weekStart, signal), [projectId, weekStart]));
  const [creating, setCreating] = useState(false);
  useEffect(() => { const close = () => setCreating(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, []);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const row = state.data;
  const detail = calculationDetail(row);
  function back() {
    let query = `?tab=reports&project=${projectId}&start=${row.week_start}&end=${row.week_end}`;
    try { const raw: unknown = JSON.parse(sessionStorage.getItem('mmos:operating-report-return') ?? '{}'); if (raw && typeof raw === 'object' && 'query' in raw && typeof raw.query === 'string' && raw.query.startsWith('?')) query = raw.query; } catch { /* Direct preview links have no prior filters. */ }
    navigate('/' + query);
  }
  return <article className="weekly-report-detail">
    <WeeklyRefreshWarning error={state.error} />
    <div className="weekly-report-toolbar"><Space><Button onClick={back}>返回</Button><h2>{row.project_name}</h2><Tag>未提交</Tag><Tag>来源预览</Tag><WeeklyQuality report={row} issues={row.issues} /></Space><Space><Button onClick={state.reload}>刷新</Button>{row.can_create && <Button type="primary" onClick={() => setCreating(true)}>填写本周周补充</Button>}</Space></div>
    <p>{row.week_start} 至 {row.week_end} · {row.pm_name || '未指定PM'}</p>
    <Alert type="info" showIcon title="本项目周尚未提交" description={row.can_create ? '以下仅为系统来源预览，首次提交时间将在成功保存时记录。' : '本页为来源预览。目前不开放新建历史周报，也不会改为提交本周。'} />
    <section className="weekly-report-section"><h3>经营数据预览</h3><Descriptions column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'automatic', label: '自动参考量', children: <WeeklyAmount report={row} metricKey="automatic_quantity" /> },
      { key: 'value', label: '产值（元）', children: <WeeklyAmount report={row} metricKey="value" /> },
      { key: 'cost', label: '成本（元）', children: <WeeklyAmount report={row} metricKey="cost" /> },
      { key: 'profit', label: '利润（元）', children: <WeeklyAmount report={row} metricKey="profit" /> },
      { key: 'margin', label: '利润率', children: <WeeklyAmount report={row} metricKey="margin" /> },
      { key: 'first', label: '首次提交时间', children: '尚未提交' },
      ...row.metrics.filter(metric => metric.section !== 'staffing' && !(detail && ['automatic_quantity', 'value', 'cost', 'profit', 'margin', 'internal_cost', 'external_cost', 'external_trial_cost'].includes(metric.key))).map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={row} metric={metric} /> })),
    ]} /><WeeklyCostBreakdown report={row} /></section>
    <WeeklyCalculationTables detail={detail} />
    <section className="weekly-report-section"><h3>人员与出勤</h3>{row.metrics.some(metric => metric.section === 'staffing') ? <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} items={row.metrics.filter(metric => metric.section === 'staffing').map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={row} metric={metric} /> }))} /> : <p className="weekly-note">尚无完整的人员与出勤结果，请核对来源。</p>}</section>
    <section className="weekly-report-section"><h3>周补充</h3><p className="weekly-note">核对有效量、项目补贴、额外成本与计划说明尚未提交。费用须由项目经理明确确认；空值不代表零。</p></section>
    <WeeklySourceVerification detail={detail} issues={[...row.issues, ...row.warnings]} warnings={row.warnings} projectId={projectId} navigate={navigate} />
    {creating && row.can_create && <WeeklySupplementDrawer projectId={projectId} projectName={row.project_name} preview={row} onClose={() => setCreating(false)} onSaved={saved => { setCreating(false); navigate(`/workbench/reports/${saved.id}`); }} />}
  </article>;
}
