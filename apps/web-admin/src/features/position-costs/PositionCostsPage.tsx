import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App, Button, DatePicker, Input, Modal, Space, Table, Tabs, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import { EntityListPage, FilterPanel, PageState } from '@mmos/ui';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { positionCostApi } from './api';
import { PositionCostBatchEditor } from './PositionCostBatchEditor';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { PositionCostDelete } from './PositionCostDelete';
import { deletionCommand } from './batch';
import { errorLabel, operationLabel, statusLabel, summaryLabel } from './labels';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import './position-costs.css';

export default function PositionCostsPage({ capabilities }: { capabilities: Capabilities }) {
  if (capabilities.position_costs?.view_position_costs) return <CostList key={JSON.stringify(capabilities.position_costs)} caps={capabilities.position_costs} />;
  if (capabilities.position_costs?.view_current_position_cost_summary) return <CurrentSummary />;
  return <PageState state="forbidden" />;
}

function CurrentSummary() {
  const [offset, setOffset] = useState(0);
  const state = useResource(useCallback((signal: AbortSignal) => positionCostApi.summary({ offset, limit: 20 }, signal), [offset]), { refreshOnPermissionsChanged: true });
  return <div className="position-costs"><EntityListPage title="岗位成本">
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema['PositionCostSummaryRow']>
      rowKey="summaryKey" dataSource={state.data.items.map((item, index) => ({ ...item, summaryKey: `${offset}-${index}` }))} loading={state.loading} scroll={{ x: 600 }}
      pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20) }}
      columns={[
        { title: '岗位名称', dataIndex: 'position_name', render: name => <span className="cost-position-name">{name}</span> },
        { title: '适用月份', dataIndex: 'month' },
        { title: '日成本(元/人天)', dataIndex: 'daily_cost', align: 'right', render: value => <span className="cost-number">{value ?? '—'}</span> },
        { title: '小时成本(元/小时)', dataIndex: 'hourly_cost', align: 'right', render: value => <span className="cost-number">{value ?? '—'}</span> },
      ]} />}
  </EntityListPage></div>;
}

function beijingMonth() {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit' }).formatToParts(new Date());
  return `${parts.find(part => part.type === 'year')!.value}-${parts.find(part => part.type === 'month')!.value}`;
}

function CostList({ caps }: { caps: NonNullable<Capabilities['position_costs']> }) {
  const [tab, setTab] = useState<'current' | 'monthly' | 'changes'>('current');
  const [month, setMonth] = useState(beijingMonth); const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0); const [position, setPosition] = useState<number>();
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
    try { return await positionCostApi.list({ mode: tab === 'monthly' ? 'history' : 'current', month, search, position_id: position, offset, limit: 20 }, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) { setDialog(undefined); setDeletion(undefined); } throw cause; }
  }, [tab, month, search, position, offset]), { refreshOnPermissionsChanged: true });
  const changed = useResource(useCallback(async (signal: AbortSignal) => {
    if (tab !== 'changes') return undefined;
    try { return await positionCostApi.changes({ position_id: position, offset, limit: 20 }, signal); }
    catch (cause) { if (!signal.aborted && cause instanceof ApiError && [401, 403].includes(cause.status)) { setDialog(undefined); setDeletion(undefined); } throw cause; }
  }, [tab, position, offset]), { refreshOnPermissionsChanged: true });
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
  return <div className="position-costs"><EntityListPage title="岗位成本" actions={<>
    {(caps.create_position_costs || caps.change_position_costs) && <Button type="primary" onClick={() => setDialog('batch')}>批量维护</Button>}
    {caps.import_position_costs && <Button onClick={() => setDialog('import')}>导入历史数据</Button>}<Button onClick={saved}>刷新</Button>
  </>} filters={<>
    <Tabs activeKey={tab} onChange={key => { state.reload(); changed.reload(); setTab(key as typeof tab); setPosition(undefined); setOffset(0); pollCount.current = 0; }} items={[{ key: 'current', label: '适用标准' }, { key: 'monthly', label: '月度维护' }, { key: 'changes', label: '变更记录' }]} />
    {tab === 'changes' && <p className="cost-note">重算状态反映技术处理；财务数据完整性以有权查看的报表问题为准。</p>}
    {tab !== 'changes' && <FilterPanel><Space wrap><label htmlFor="cost-month">适用月份</label><DatePicker id="cost-month" picker="month" allowClear={false} value={dayjs(`${month}-01`)} onChange={value => { state.reload(); if (value) setMonth(value.format('YYYY-MM')); setOffset(0); }} /><Input aria-label="搜索岗位" placeholder="搜索岗位" allowClear value={search} onChange={event => { state.reload(); setSearch(event.target.value); setPosition(undefined); setOffset(0); }} /></Space></FilterPanel>}
  </>}>
    {tab === 'changes' ? (!changed.data ? <ResourceState error={changed.error} reload={changed.reload} /> : <Table<Schema['PositionCostChangeRow']> rowKey="change_id" dataSource={changed.data.items} loading={changed.loading} scroll={{ x: 900 }} pagination={{ current: offset / 20 + 1, pageSize: 20, total: changed.data.total, showSizeChanger: false, onChange: page => { pollCount.current = 0; setOffset((page - 1) * 20); } }} expandable={{ expandedRowRender: row => <PositionCostImpactPreview preview={{ digest: '', commands: row.commands, groups: [{ position_id: row.position_id, before_version: row.before_version, before: row.before, after: row.after, intervals: row.intervals, error: null }] }} /> }} columns={[
      { title: '岗位', render: (_, row) => row.after[0]?.position_name ?? row.before[0]?.position_name ?? `岗位 ${row.position_id}` },
      { title: '时间', dataIndex: 'created_at', render: value => dayjs(value).format('YYYY-MM-DD HH:mm') }, { title: '操作人', render: (_, row) => `用户 ${row.actor_id}` },
      { title: '调整月份', render: (_, row) => row.commands.map(command => `${command.month} ${operationLabel(command.operation)}`).join('；') },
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
    ]} />) : (!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table<Schema['PositionCostRow']> rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 760 }} pagination={{ current: offset / 20 + 1, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: page => setOffset((page - 1) * 20), showTotal: total => `共 ${total} 条` }} columns={[
      { title: '岗位名称', dataIndex: 'position_name', width: 240, render: name => <span className="cost-position-name">{name}</span> },
      { title: '生效月份', dataIndex: 'effective_month', render: (value, row) => <>{value} {row.is_carried && <Tag>沿用</Tag>}</> },
      { title: '日成本(元/人天)', dataIndex: 'daily_cost', align: 'right', render: value => <span className="cost-number">{value ?? '待补齐'}</span> },
      { title: '小时成本(元/小时)', align: 'right', render: (_, row) => row.hourly_cost === null ? '缺失' : <Tooltip title={`精确小时成本：${row.hourly_cost}`}><span className="cost-number">{row.hourly_cost_display}</span></Tooltip> },
      { title: '操作', render: (_, row) => <>{row.position_id && <Button type="link" onClick={() => { setPosition(row.position_id!); setTab('changes'); setOffset(0); pollCount.current = 0; }}>查看变更记录</Button>}{caps.delete_position_costs && deletionCommand(row, month) && <Button type="link" onClick={() => setDeletion(deletionCommand(row, month))}>删除</Button>}</> },
    ]} />)}
  </EntityListPage>
  {deletion && caps.delete_position_costs && <PositionCostDelete command={deletion} onClose={() => setDeletion(undefined)} onSaved={saved} onDenied={denied} />}
  {dialog === 'batch' && (caps.create_position_costs || caps.change_position_costs) && <PositionCostBatchEditor caps={caps} onClose={closeDialog} onSaved={saved} onDenied={denied} />}
  {dialog === 'import' && caps.import_position_costs && <ImportHistory onClose={closeDialog} onSaved={() => { closeDialog(); saved(); }} onDenied={denied} />}
  </div>;
}

function ImportHistory({ onClose, onSaved, onDenied }: { onClose: () => void; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [content, setContent] = useState('');
  const [preview, setPreview] = useState<Schema['PositionCostImportOut']>();
  const [fileError, setFileError] = useState('');
  const [fileReading, setFileReading] = useState(false);
  const revision = useRef(0);
  const active = useRef(true);
  useEffect(() => {
    active.current = true;
    return () => { active.current = false; };
  }, []);
  const mutation = useMutation(onDenied);
  const { message } = App.useApp();
  const changeContent = (value: string) => { revision.current++; setContent(value); setPreview(undefined); setFileError(''); };
  const tooLarge = new TextEncoder().encode(content).length > 1024 * 1024;
  const run = (apply: boolean) => {
    if (fileReading || !content.trim() || tooLarge || fileError || (apply && !preview)) return;
    const token = revision.current;
    void mutation.run(() => positionCostApi.import({ content, apply, ...(apply && preview ? { preview_digest: preview.digest } : {}) }), result => {
      if (token !== revision.current) return;
      if (apply) { void message.success(`导入完成：新增 ${result.created_count} 条，未变更 ${result.unchanged_count} 条，待补齐 ${result.missing_count} 条`); onSaved(); }
      else setPreview(result);
    });
  };
  return <Modal open title="导入历史数据" onCancel={() => { if (!mutation.pending) onClose(); }} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: !mutation.pending }} footer={null} width={680} destroyOnHidden>
    <Space orientation="vertical" className="cost-import-fields">
      <label htmlFor="cost-csv-file">选择 CSV 文件（最大 1 MiB）</label><input id="cost-csv-file" type="file" accept=".csv,text/csv" disabled={mutation.pending} onChange={async event => {
        changeContent(''); setFileReading(false);
        const token = revision.current; const file = event.target.files?.[0]; if (!file) return;
        if (file.size > 1024 * 1024) { setFileError('CSV 文件不能超过 1 MiB'); return; }
        setFileReading(true);
        try { const value = await file.text(); if (active.current && token === revision.current) setContent(value); }
        catch { if (active.current && token === revision.current) setFileError('文件读取失败，请重新选择'); }
        finally { if (active.current && token === revision.current) setFileReading(false); }
      }} />
      <label htmlFor="cost-csv-content">CSV内容</label><Input.TextArea id="cost-csv-content" value={content} onChange={event => changeContent(event.target.value)} rows={9} disabled={mutation.pending || fileReading} />
      {fileReading && <span role="status">正在读取 CSV 文件…</span>}
      <span className="cost-note">CSV 表头：生效月份,岗位名称,日成本（元/人天）,小时成本展示值（元/小时）。历史缺失成本可留空；0 表示零成本。</span>
      {(fileError || tooLarge) && <Alert type="error" title={fileError || 'CSV内容不能超过 1 MiB'} />}
      {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
      {preview && <Alert type="info" title={`共 ${preview.total_count} 条：新增 ${preview.created_count} 条，未变更 ${preview.unchanged_count} 条，待补齐 ${preview.missing_count} 条`} />}
      <Space wrap><Button onClick={() => run(false)} loading={mutation.pending} disabled={fileReading || !content.trim() || tooLarge || Boolean(fileError)}>预览导入</Button><Button type="primary" onClick={() => run(true)} loading={mutation.pending} disabled={fileReading || !preview || tooLarge || Boolean(fileError)}>确认导入</Button><Button onClick={onClose} disabled={mutation.pending}>取消</Button></Space>
    </Space>
  </Modal>;
}
