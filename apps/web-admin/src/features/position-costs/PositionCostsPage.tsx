import { financeAllowed, canEditField, canReadField, type FieldAccessMap } from "../../shared/finance/fieldAccess";
const Table = financeTable("position_cost");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Input, Pagination, Space, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import { FilterPanel, PageState, ScrollableListPage } from '@mmos/ui';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { formatFixedTwoDecimals } from '../../shared/presentation/formatAmount';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { positionCostApi } from './api';
import { PositionCostBatchEditor } from './PositionCostBatchEditor';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { PositionCostDelete } from './PositionCostDelete';
import { deletionCommand } from './batch';
import { errorLabel, operationLabel, statusLabel, summaryLabel } from './labels';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import { ImportHistory } from './ImportHistory';
import {
  canOpenCostGradeCenter,
  canPublishCostGradeReevaluation,
  canViewCostGradeMappings,
  canViewCostGradeStandards,
  canViewLegacyPositionCosts,
  canViewSalaryProfiles,
} from '../payroll/access';
import { CostGradeRates } from './CostGradeRates';
import { CostGradeMappingsTab } from './CostGradeMappingsTab';
import { CostGradeRecalculationsTab } from './CostGradeRecalculationsTab';
import { SpecialistMNonzeroTab } from './SpecialistMNonzeroTab';
import './position-costs.css';

type CostCenterTab = 'standards' | 'mappings' | 'recalculations' | 'specialist-m';

export default function PositionCostsPage({
  capabilities,
  navigate,
}: {
  capabilities: Capabilities;
  navigate?: (path: string) => void;
}) {
  const [history, setHistory] = usePersistedState<boolean>('finance.positionCosts.mode', false, {
    normalize: (raw, fallback) => (typeof raw === 'boolean' ? raw : fallback),
  });
  const [month, setMonth] = usePersistedState<string | undefined>('finance.positionCosts.gradeMonth', undefined, {
    normalize: (raw, fallback) => (typeof raw === 'string' && /^\d{4}-\d{2}$/.test(raw) ? raw : fallback),
  });
  const [activeTab, setActiveTab] = usePersistedState<CostCenterTab>('finance.positionCosts.centerTab', 'standards', {
    normalize: (raw, fallback) =>
      raw === 'standards' || raw === 'mappings' || raw === 'recalculations' || raw === 'specialist-m' ? raw : fallback,
  });

  if (!canOpenCostGradeCenter(capabilities)) {
    return <PageState state="forbidden" />;
  }

  const { position_costs: costs } = capabilities;
  const canOpenHistory = financeAllowed(capabilities) && costs?.view_position_costs === true;
  if (history && canOpenHistory) {
    return <HistoricalPositionCosts capabilities={capabilities} onBack={() => setHistory(false)} />;
  }

  const canViewCostStandardsPerm = canViewCostGradeStandards(capabilities);
  const canViewStandards = canViewCostStandardsPerm || canViewLegacyPositionCosts(capabilities);
  const canViewMappings = canViewCostGradeMappings(capabilities) || canViewCostStandardsPerm || canOpenHistory;
  const canViewRecalculations = canViewCostStandardsPerm || canOpenHistory;
  const canViewSalary = canViewSalaryProfiles(capabilities);
  const canPublish = canPublishCostGradeReevaluation(capabilities);
  const fields = capabilities.finance_fields?.position_cost;
  const allowMonthSelection =
    canViewCostStandardsPerm ||
    (costs?.view_position_costs === true && fields?.effective_month?.read === 'full');

  const tabs: { key: CostCenterTab; label: string }[] = [];
  if (canViewStandards) tabs.push({ key: 'standards', label: '成本级别' });
  if (canViewMappings) tabs.push({ key: 'mappings', label: '岗位映射配置' });
  if (canViewRecalculations) tabs.push({ key: 'recalculations', label: '改版与重算记录' });
  if (canViewRecalculations && canViewSalary) tabs.push({ key: 'specialist-m', label: '专员岗 M≠0 复核' });

  const resolvedTab: CostCenterTab = tabs.some(tab => tab.key === activeTab) ? activeTab : (tabs[0]?.key ?? 'standards');

  return (
    <div className="position-costs">
      <ScrollableListPage
        title="岗位成本"
        showTitle={false}
        activeKey={resolvedTab}
        onTabChange={key => setActiveTab(key as CostCenterTab)}
        tabs={tabs}
      >
        {resolvedTab === 'standards' && canViewStandards && (
          <CostGradeRates
            key={JSON.stringify([costs, fields, capabilities.operations])}
            month={month}
            onMonthChange={setMonth}
            allowMonthSelection={allowMonthSelection}
            openHistory={canOpenHistory ? () => setHistory(true) : undefined}
            canViewSalary={canViewSalary}
          />
        )}
        {resolvedTab === 'mappings' && canViewMappings && (
          <CostGradeMappingsTab
            month={month}
            onMonthChange={setMonth}
            canViewSalary={canViewSalary}
            canPublishReevaluation={canPublish}
          />
        )}
        {resolvedTab === 'recalculations' && canViewRecalculations && (
          <CostGradeRecalculationsTab
            canViewSalary={canViewSalary}
            canViewReevaluations={canViewCostStandardsPerm}
          />
        )}
        {resolvedTab === 'specialist-m' && canViewRecalculations && canViewSalary && (
          <SpecialistMNonzeroTab navigate={navigate} />
        )}
      </ScrollableListPage>
    </div>
  );
}

export function HistoricalPositionCosts({ capabilities, onBack }: { capabilities: Capabilities; onBack: () => void }) {
  if (!financeAllowed(capabilities)) return <PageState state="forbidden" />;
  const fields = capabilities.finance_fields?.position_cost;
  const costs = capabilities.position_costs;
  const create = ["position_name", "effective_month", "daily_cost"].every(key => canEditField(fields, key));
  const change = ["effective_month", "daily_cost"].every(key => canEditField(fields, key));
  const allowed = { ...costs, create_position_costs: costs?.create_position_costs === true && create, change_position_costs: costs?.change_position_costs === true && change, import_position_costs: costs?.import_position_costs === true && create, delete_position_costs: costs?.delete_position_costs === true && canEditField(fields, "effective_month") };
  if (costs?.view_position_costs) return <CostList key={JSON.stringify([costs, fields])} caps={allowed} fields={fields} onBack={onBack} />;
  return <PageState state="forbidden" />;
}

type CostListState = {
  tab: 'current' | 'monthly' | 'changes';
  month: string;
  search: string;
  position: number | undefined;
  positionName: string | undefined;
  offset: number;
};

const defaultCostListState: CostListState = {
  tab: 'current',
  month: '2026-11',
  search: '',
  position: undefined,
  positionName: undefined,
  offset: 0,
};

function normalizeCostListState(raw: unknown, fallback: CostListState): CostListState {
  if (!raw || typeof raw !== 'object') return fallback;
  const obj = raw as Record<string, unknown>;
  const position = typeof obj.position === 'number' && Number.isSafeInteger(obj.position) && obj.position > 0 ? obj.position : undefined;
  return {
    tab: obj.tab === 'current' || obj.tab === 'monthly' || obj.tab === 'changes' ? obj.tab : fallback.tab,
    month: typeof obj.month === 'string' && /^\d{4}-\d{2}$/.test(obj.month) ? obj.month : fallback.month,
    search: typeof obj.search === 'string' ? obj.search : fallback.search,
    position,
    positionName: position !== undefined && typeof obj.positionName === 'string' && obj.positionName ? obj.positionName : undefined,
    offset: typeof obj.offset === 'number' && Number.isInteger(obj.offset) && obj.offset >= 0 ? obj.offset : fallback.offset,
  };
}

function CostList({ caps, fields, onBack }: { caps: NonNullable<Capabilities['position_costs']>; fields?: FieldAccessMap; onBack: () => void }) {
  const canFilterMonth = fields?.effective_month?.read === 'full';
  const canFilterSearch = fields?.position_name?.read === 'full';
  const [listState, setListState] = usePersistedState<CostListState>('finance.positionCosts.list', defaultCostListState, {
    normalize: normalizeCostListState,
  });
  const { tab, month, search, position, positionName, offset } = listState;
  const effectiveMonth = canFilterMonth ? month || '2026-11' : '';
  const [dialog, setDialog] = useState<'batch' | 'import'>();
  const [deletion, setDeletion] = useState<Schema['PositionCostEnvelopeCommand']>();
  const [retryError, setRetryError] = useState<{ changeId: string; message: string }>();
  const [retrying, setRetrying] = useState<string>();
  const retryActive = useRef(true);
  const retryLock = useRef(false);
  const retryGeneration = useRef(0);
  useEffect(() => {
    retryActive.current = true;
    return () => { retryActive.current = false; };
  }, []);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try { return await positionCostApi.list({ mode: tab === 'monthly' ? 'history' : 'current', month: canFilterMonth ? effectiveMonth : undefined, search: canFilterSearch ? search : undefined, position_id: position, offset, limit: 20 }, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) { setDialog(undefined); setDeletion(undefined); } throw cause; }
  }, [tab, effectiveMonth, search, position, offset, canFilterMonth, canFilterSearch]), { refreshOnPermissionsChanged: true });
  const changed = useResource(useCallback(async (signal: AbortSignal) => {
    if (tab !== 'changes') return undefined;
    try { return await positionCostApi.changes({ position_id: position, offset, limit: 20 }, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) { setDialog(undefined); setDeletion(undefined); } throw cause; }
  }, [tab, position, offset]), { refreshOnPermissionsChanged: true });
  const currentPage = Math.floor(offset / 20) + 1;
  const clampPage = useCallback((nextPage: number) => {
    setListState(prev => ({ ...prev, offset: (nextPage - 1) * 20 }));
  }, [setListState]);
  useClampPage(tab === 'changes' ? changed.data?.total : state.data?.total, currentPage, 20, clampPage);
  const pollCount = useRef(0);
  const reloadChanges = changed.reload;
  useEffect(() => {
    if (tab !== 'changes' || !changed.data?.items.some(item => ['PENDING', 'RUNNING'].includes(item.recalculation_status)) || pollCount.current >= 12) return;
    const poll = () => { if (document.visibilityState === 'visible' && pollCount.current < 12) { pollCount.current++; reloadChanges(); } };
    const timer = window.setTimeout(poll, 5000);
    document.addEventListener('visibilitychange', poll);
    return () => { window.clearTimeout(timer); document.removeEventListener('visibilitychange', poll); };
  }, [tab, changed.data, reloadChanges]);
  const denyState = state.deny; const denyChanged = changed.deny;
  const denied = useCallback((error: Error) => { setDialog(undefined); setDeletion(undefined); denyState(error); denyChanged(error); }, [denyState, denyChanged]);
  const closeDialog = useCallback(() => setDialog(undefined), []);
  useEffect(() => {
    const close = () => {
      retryGeneration.current++;
      setRetryError(undefined);
      setDialog(undefined);
      setDeletion(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  const saved = () => {
    pollCount.current = 0;
    state.reload();
    changed.reload();
  };
  async function retryChange(changeId: string) {
    if (retryLock.current) return;
    retryLock.current = true;
    setRetrying(changeId);
    setRetryError(undefined);
    const generation = retryGeneration.current;
    try {
      await positionCostApi.retry(changeId);
      if (!retryActive.current || generation !== retryGeneration.current) return;
      pollCount.current = 0;
      changed.reload();
    } catch (cause) {
      if (!retryActive.current || generation !== retryGeneration.current) return;
      if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
        denied(cause);
      } else {
        setRetryError({ changeId, message: cause instanceof Error ? cause.message : '重试未完成，请稍后再试。' });
      }
    } finally {
      retryLock.current = false;
      if (retryActive.current) setRetrying(undefined);
    }
  }
  const hasFilters = (canFilterMonth && effectiveMonth !== '2026-11') || (canFilterSearch && Boolean(search)) || position !== undefined;
  const clearFilters = () => {
    state.reload();
    setListState(prev => ({ ...prev, month: '2026-11', search: '', position: undefined, positionName: undefined, offset: 0 }));
  };
  const footer = tab === 'changes'
    ? changed.data ? <>
      <Pagination size="small" current={currentPage} pageSize={20} total={changed.data.total} showSizeChanger={false} onChange={page => { pollCount.current = 0; setListState(prev => ({ ...prev, offset: (page - 1) * 20 })); }} />
      <span className="erp-scroll-list-total">共 {changed.data.total} 条</span>
    </> : undefined
    : state.data ? <>
      <Pagination size="small" current={currentPage} pageSize={20} total={state.data.total} showSizeChanger={false} onChange={page => setListState(prev => ({ ...prev, offset: (page - 1) * 20 }))} />
      <span className="erp-scroll-list-total">共 {state.data.total} 条</span>
    </> : undefined;
  return <div className="position-costs"><ScrollableListPage title="岗位成本" showTitle={false} activeKey={tab}
    onTabChange={key => { state.reload(); changed.reload(); setListState(prev => ({ ...prev, tab: key as typeof tab, position: undefined, positionName: undefined, offset: 0 })); pollCount.current = 0; }}
    tabs={[{ key: 'current', label: '适用标准' }, { key: 'monthly', label: '月度维护' }, { key: 'changes', label: '变更记录' }]}
    actions={<Space wrap>
      <Button onClick={onBack}>返回成本级别</Button>
      {(caps.create_position_costs || caps.change_position_costs) && <Button type="primary" onClick={() => setDialog('batch')}>批量维护</Button>}
      {caps.import_position_costs && <Button onClick={() => setDialog('import')}>导入历史数据</Button>}
      <Button onClick={saved}>刷新</Button>
    </Space>}
    filters={tab === 'changes'
      ? (position != null ? <FilterPanel>
          <span>当前仅查看岗位：{(canReadField(fields, 'position_name') ? positionName : undefined) ?? `岗位 ${position}`} 的变更记录</span>
          <Button onClick={() => { setListState(prev => ({ ...prev, position: undefined, positionName: undefined, offset: 0 })); pollCount.current = 0; }}>查看全部岗位</Button>
        </FilterPanel> : undefined)
      : (canFilterMonth || canFilterSearch) ? <FilterPanel onClear={hasFilters ? clearFilters : undefined}>
          {canFilterMonth && <><label htmlFor="cost-month">适用月份</label><DatePicker id="cost-month" picker="month" maxDate={dayjs('2026-11-30')} allowClear={false} value={effectiveMonth ? dayjs(`${effectiveMonth}-01`) : null} onChange={value => { state.reload(); setListState(prev => ({ ...prev, month: value ? value.format('YYYY-MM') : prev.month, offset: 0 })); }} /></>}
          {canFilterSearch && <Input aria-label="搜索岗位" placeholder="搜索岗位" allowClear value={search} onChange={event => { state.reload(); setListState(prev => ({ ...prev, search: event.target.value, position: undefined, positionName: undefined, offset: 0 })); }} />}
        </FilterPanel> : undefined}
    footer={footer}>
    {tab === 'changes' ? (!changed.data ? <ResourceState error={changed.error} reload={changed.reload} /> : <Table<Schema['PositionCostChangeRow']> rowKey="change_id" dataSource={changed.data.items} loading={changed.loading} scroll={{ x: 900 }} pagination={false} expandable={{ expandedRowRender: row => <PositionCostImpactPreview preview={{ field_access: row.field_access, digest: '', commands: row.commands, groups: [{ field_access: row.field_access, position_id: row.position_id, before_version: row.before_version, before: row.before, after: row.after, intervals: row.intervals, error: null }] }} /> }} columns={[
      { title: '岗位', render: (_, row) => row.after[0]?.position_name ?? row.before[0]?.position_name ?? `岗位 ${row.position_id}` },
      { title: '时间', dataIndex: 'created_at', render: value => dayjs(value).format('YYYY-MM-DD HH:mm') }, { title: '操作人', dataIndex: 'actor_name', render: (value: string | null) => value ?? '—' },
      { title: '适用月份', render: (_, row) => row.commands.map(command => `${command.month} ${operationLabel(command.operation)}`).join('；') },
      {
        title: '重算状态',
        render: (_, row) => <>
          {statusLabel(row.recalculation_status)}{' '}
          {row.recalculation_error_code && errorLabel(row.recalculation_error_code)}{' '}
          {Object.entries(row.recalculation_summary).map(([key, value]) => `${summaryLabel(key)}: ${value}`).join('，')}{' '}
          {caps.retry_position_cost_recalculation && row.recalculation_status === 'FAILED' &&
            <Button loading={retrying === row.change_id} disabled={Boolean(retrying)}
              onClick={() => void retryChange(row.change_id)}>重试</Button>}
          {retryError?.changeId === row.change_id && <Alert type="error" title={retryError.message} />}
        </>,
      },
    ]} />) : (!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema['PositionCostRow']> rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 760 }} pagination={false} columns={[
      { title: '岗位名称', dataIndex: 'position_name', width: 240, render: name => <span className="cost-position-name">{name}</span> },
      { title: '适用月份', dataIndex: 'effective_month', render: (value, row) => <>{value} {row.is_carried && <Tag>沿用</Tag>}</> },
      { title: '日成本(元/人天)', dataIndex: 'daily_cost', align: 'right', render: value => <span className="cost-number">{value ?? '待补齐'}</span> },
      { title: '小时成本(元/小时)', align: 'right', render: (_, row) => !canReadField(row.field_access, 'hourly_cost') ? '无权限' : row.hourly_cost === null ? '缺失' : <Tooltip title={`精确小时成本：${row.hourly_cost}`}><span className="cost-number">{formatFixedTwoDecimals(row.hourly_cost_display ?? row.hourly_cost)}</span></Tooltip> },
      { title: '操作', render: (_, row) => <>{row.position_id && <Button type="link" onClick={() => { setListState(prev => ({ ...prev, position: row.position_id!, positionName: row.position_name ?? undefined, tab: 'changes', offset: 0 })); pollCount.current = 0; }}>查看变更记录</Button>}{caps.delete_position_costs && deletionCommand(row, effectiveMonth) && <Button type="link" onClick={() => setDeletion(deletionCommand(row, effectiveMonth))}>删除</Button>}</> },
    ]} />)}
  </ScrollableListPage>
  {deletion && caps.delete_position_costs && <PositionCostDelete command={deletion} onClose={() => setDeletion(undefined)} onSaved={saved} onDenied={denied} />}
  {dialog === 'batch' && (caps.create_position_costs || caps.change_position_costs) && <PositionCostBatchEditor caps={caps} onClose={closeDialog} onSaved={saved} onDenied={denied} />}
  {dialog === 'import' && caps.import_position_costs && <ImportHistory onClose={closeDialog} onSaved={saved} onDenied={denied} />}
  </div>;
}
