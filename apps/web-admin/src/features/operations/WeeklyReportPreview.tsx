import { useCallback, useContext, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Space, Tag } from 'antd';
import { DetailPageHeader, useStickyStack } from '@mmos/ui';
import { PilotNavigationContext, useReturnOrigin } from '../../shared/navigation/pilotNavigation';
import { ResourceState } from '../projects/ResourceState';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useWeeklyResource } from './useWeeklyResource';
import { WeeklyRefreshWarning } from './WeeklyRefreshWarning';
import { previewApi } from './previewApi';
import { legacyWeeklyReturnPath, resolveWeeklyReturnTarget } from './reportLink';
import WeeklySupplementDrawer from './WeeklySupplementDrawer';
import './weekly-reports.css';
import { WeeklyAmount, WeeklyCalculationTables, WeeklyCostBreakdown, WeeklyMetricAmount, WeeklyReportStatus, WeeklySourceVerification, WeeklyStaffing } from './WeeklyCalculation';
import { calculationDetail } from './weeklyCalculationModel';
import { WeeklyBillingBasis, WeeklySystemQuantity } from './WeeklyBillingQuantities';

const previewLayers = [':scope > .erp-detail-header'];

export default function WeeklyReportPreview({ projectId, weekStart, navigate }: { projectId: number; weekStart: string; navigate: (path: string, options?: { replace?: boolean }) => void }) {
  const inPilot = useContext(PilotNavigationContext) !== null;
  const origin = useReturnOrigin(`weekly-preview:${projectId}:${weekStart}`);
  const state = useWeeklyResource(useCallback((signal: AbortSignal) => previewApi.detail(projectId, weekStart, signal), [projectId, weekStart]));
  const root = useRef<HTMLElement>(null);
  useStickyStack(root, state.data ? previewLayers : undefined);
  const [creating, setCreating] = useState(false);
  useEffect(() => { const close = () => setCreating(false); window.addEventListener(PERMISSIONS_CHANGED_EVENT, close); return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close); }, []);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const row = state.data;
  const detail = calculationDetail(row);
  const required = row.confirmation_status === 'UNSUBMITTED';
  const reconciliation = row.confirmation_status === 'RECONCILIATION_REQUIRED';
  const fallbackPath = `/?tab=reports&project=${projectId}&start=${row.week_start}&end=${row.week_end}`;
  const backTarget = resolveWeeklyReturnTarget(
    origin,
    inPilot ? fallbackPath : legacyWeeklyReturnPath(fallbackPath),
    '返回',
  );
  return <article ref={root} className="weekly-report-detail erp-sticky-list">
    <WeeklyRefreshWarning error={state.error} />
    <DetailPageHeader
      title={row.project_name}
      back={{ label: backTarget.label, onClick: () => navigate(backTarget.path) }}
      status={<WeeklyReportStatus report={row} submitted={false} />}
      description={`${row.week_start} 至 ${row.week_end} · ${row.pm_name || '未指定PM'}`}
      actions={<Space wrap><Button onClick={state.reload}>刷新</Button>{required && row.can_create && <Button type="primary" onClick={() => setCreating(true)}>填写周报</Button>}</Space>}
    />
    <Space wrap>{row.inclusion_reasons?.map(reason => <Tag key={reason}>{reason}</Tag>)}</Space>
    {row.scope_issues?.map(issue => <Alert key={issue.code} type="warning" showIcon title={issue.message} />)}
    <Alert type="info" showIcon title={required ? '本项目周尚未提交' : reconciliation ? '请先核对产出来源' : '未纳入本周填报范围'} description={required ? row.can_create ? '以下为系统来源预览。提交后归入页面所示业务周，并记录实际提交时间。' : '本页仅为来源预览；当前无提交权限，不会自动提交到其他业务周。' : reconciliation ? '同步状态尚不能确认，没有按零成本处理，也不会催交空周报。' : '本周没有应纳入的产出明细，不需要提交空周报。已有历史周报不会被删除。'} />
    {required && <><section className="weekly-report-section"><h3>经营数据预览</h3><Descriptions column={{ xs: 1, sm: 2, lg: 3 }} items={[
      { key: 'automatic', label: '系统产值计费量', children: <WeeklySystemQuantity report={row} /> },
      { key: 'value', label: '产值（元）', children: <WeeklyAmount report={row} metricKey="value" /> },
      { key: 'cost', label: '理论成本（元）', children: <WeeklyAmount report={row} metricKey="cost" /> },
      { key: 'profit', label: '利润（元）', children: <WeeklyAmount report={row} metricKey="profit" /> },
      { key: 'margin', label: '利润率', children: <WeeklyAmount report={row} metricKey="margin" /> },
      { key: 'first', label: '首次提交时间', children: '尚未提交' },
      ...row.metrics.filter(metric => metric.section !== 'staffing' && !(detail && ['automatic_quantity', 'value', 'cost', 'profit', 'margin', 'internal_cost', 'external_cost', 'external_trial_cost'].includes(metric.key))).map(metric => ({ key: metric.key, label: metric.label, children: <WeeklyMetricAmount report={row} metric={metric} /> })),
    ]} /><WeeklyBillingBasis report={{ ...row, checked_quantity: null }} /><WeeklyCostBreakdown report={row} /></section>
    <WeeklyCalculationTables detail={detail} />
    <WeeklyStaffing report={row} />
    <section className="weekly-report-section"><h3>周补充</h3><p className="weekly-note">核对有效量尚未填写，产值采用系统统计；项目补贴和额外成本留空按0计算，计划说明待提交。</p></section></>}
    <WeeklySourceVerification detail={detail} issues={[...row.issues, ...row.warnings]} warnings={row.warnings} projectId={projectId} navigate={navigate} />
    {creating && required && row.can_create && <WeeklySupplementDrawer projectId={projectId} projectName={row.project_name} preview={row} onClose={() => setCreating(false)} onSaved={saved => { setCreating(false); navigate(`/workbench/reports/${saved.id}`, { replace: true }); }} />}
  </article>;
}
