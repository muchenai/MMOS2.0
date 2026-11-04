import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Input, Pagination, Select, Space } from 'antd';
import { ApiError, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { contractsApi } from './api';
import { formatDateTime } from '../../shared/presentation/dateTime';

type Caps = Record<string, boolean>;

export function ContractSyncPanel({ caps, onDenied }: { caps: Caps; onDenied: (error: Error) => void }) {
  const [configOffset, setConfigOffset] = useState(0);
  const [syncOffset, setSyncOffset] = useState(0);
  const [historyOffset, setHistoryOffset] = useState(0);
  const [jobOffset, setJobOffset] = useState(0);
  const [retryOffset, setRetryOffset] = useState(0);
  const guarded = useCallback(async <T,>(promise: Promise<T>, signal: AbortSignal) => {
    try { return await promise; }
    catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403].includes(error.status)) onDenied(error);
      throw error;
    }
  }, [onDenied]);
  const companies = useResource(useCallback(
    (signal: AbortSignal) => caps.configure
      ? guarded(contractsApi.companies(signal), signal) : Promise.resolve([]),
    [caps.configure, guarded],
  ), { refreshOnPermissionsChanged: true });
  const sources = useResource(useCallback(
    (signal: AbortSignal) => caps.configure
      ? guarded(contractsApi.sources(signal, configOffset), signal) : Promise.resolve(undefined),
    [caps.configure, guarded, configOffset],
  ), { refreshOnPermissionsChanged: true });
  const options = useResource(useCallback(
    (signal: AbortSignal) => caps.sync
      ? guarded(contractsApi.syncOptions(signal, syncOffset), signal) : Promise.resolve(undefined),
    [caps.sync, guarded, syncOffset],
  ), { refreshOnPermissionsChanged: true });
  const historySources = useResource(useCallback(
    (signal: AbortSignal) => caps.history
      ? guarded(contractsApi.historySources(signal, historyOffset), signal) : Promise.resolve(undefined),
    [caps.history, guarded, historyOffset],
  ), { refreshOnPermissionsChanged: true });
  const retryOptions = useResource(useCallback(
    (signal: AbortSignal) => caps.retry
      ? guarded(contractsApi.retryOptions(signal, retryOffset), signal) : Promise.resolve(undefined),
    [caps.retry, guarded, retryOffset],
  ), { refreshOnPermissionsChanged: true });
  const [sourceId, setSourceId] = useState<number>();
  const history = useResource(useCallback(
    (signal: AbortSignal) => caps.history && sourceId
      ? guarded(contractsApi.history(sourceId, signal, jobOffset), signal) : Promise.resolve(undefined),
    [caps.history, sourceId, guarded, jobOffset],
  ), { refreshOnPermissionsChanged: true });
  const { data: historyData, reload: reloadHistory } = history;
  const [companyId, setCompanyId] = useState<number>();
  const [tenant, setTenant] = useState('');
  const [app, setApp] = useState('');
  const [base, setBase] = useState('');
  const [table, setTable] = useState('');
  const [view, setView] = useState('');
  const [mapping, setMapping] = useState<Record<string, string>>();
  const [message, setMessage] = useState('');
  const [editing, setEditing] = useState<Schema['ContractSourceConfiguration']>();
  const [enabled, setEnabled] = useState(false);
  const [weekday, setWeekday] = useState<number>();
  const [scheduledTime, setScheduledTime] = useState('');
  const presetAbort = useRef<AbortController | undefined>(undefined);
  const requestKeys = useRef(new Map<number, string>());
  const retryKeys = useRef(new Map<string, string>());
  const pollCount = useRef(0);
  useEffect(() => {
    const clear = () => {
      presetAbort.current?.abort();
      setEditing(undefined);
      setSourceId(undefined);
      setMapping(undefined);
      setMessage('');
      requestKeys.current.clear();
      retryKeys.current.clear();
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => { presetAbort.current?.abort(); window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); };
  }, []);
  useEffect(() => {
    if (!historyData?.items.some(job => job.state === 'PENDING' || job.state === 'RUNNING') || pollCount.current >= 12) return;
    let requested = false;
    const poll = () => {
      if (requested || document.visibilityState !== 'visible' || pollCount.current >= 12) return;
      requested = true;
      pollCount.current++;
      reloadHistory();
    };
    const timer = window.setTimeout(poll, 5000);
    const resume = () => {
      if (document.visibilityState === 'visible') {
        window.clearTimeout(timer);
        poll();
      }
    };
    document.addEventListener('visibilitychange', resume);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', resume);
    };
  }, [historyData, reloadHistory]);
  const mutation = useMutation(onDenied);
  const request = (id: number) => {
    const key = requestKeys.current.get(id) ?? createIdempotencyKey();
    requestKeys.current.set(id, key);
    void mutation.run(() => contractsApi.sync(id, key), () => {
      setMessage('已排队');
      requestKeys.current.delete(id);
      pollCount.current = 0;
      history.reload();
    });
  };
  const create = () => {
    if (!companyId || !mapping) return;
    const body: Schema['ContractSourceInput'] = {
      company_id: companyId, tenant_key: tenant, app_id: app,
      base_id: base, table_id: table, view_id: view, field_mapping: mapping,
    };
    void mutation.run(() => contractsApi.create(body), () => {
      setMessage('来源已配置，周同步默认关闭');
      sources.reload();
    });
  };
  const editSchedule = (source: Schema['ContractSourceConfiguration']) => {
    setEditing(source);
    setEnabled(source.sync_enabled);
    setWeekday(source.weekday ?? undefined);
    setScheduledTime(source.scheduled_time?.slice(0, 5) ?? '');
  };
  const saveSchedule = () => {
    if (!editing || (enabled && (weekday === undefined || !scheduledTime))) return;
    void mutation.run(() => contractsApi.configure(editing.id, {
      expected_version: editing.mapping_version,
      field_mapping: editing.field_mapping,
      sync_enabled: enabled,
      weekday: weekday ?? null,
      scheduled_time: scheduledTime || null,
    }), () => {
      setEditing(undefined);
      setMessage('调度配置已保存');
      sources.reload();
    });
  };
  const preset = () => {
    if (mutation.pending || presetAbort.current) return;
    const controller = new AbortController();
    presetAbort.current = controller;
    void mutation.run(() => contractsApi.preset(controller.signal), setMapping).finally(() => {
      if (presetAbort.current === controller) presetAbort.current = undefined;
    });
  };
  const retry = (job: Schema['ContractRetryOption']) => {
    const key = retryKeys.current.get(job.id) ?? createIdempotencyKey();
    retryKeys.current.set(job.id, key);
    void mutation.run(() => contractsApi.retry(job.id, key), () => {
      retryKeys.current.delete(job.id);
      setMessage('已排队');
      pollCount.current = 0;
      retryOptions.reload();
      history.reload();
    });
  };
  const statusLabels: Record<string, string> = {
    PENDING: '已排队', RUNNING: '同步中', SUCCEEDED: '同步成功',
    PARTIAL: '部分成功，保留已有数据', FAILED: '同步失败，保留已有数据',
  };
  return <section className="contract-sync">
    <h2>来源与同步</h2>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    {[companies, sources, options, historySources, retryOptions, history].map((resource, index) =>
      resource.error && <Alert key={index} type="error" title={resource.error.message}
        action={<Button onClick={resource.reload}>重试读取</Button>} />)}
    {message && <p role="status">{message}</p>}
    {caps.configure && <section>
      <h3>来源配置</h3>
      <p>选择预设并确认后才会配置；5 个未提供字段保留缺失标记。周同步默认关闭。</p>
      <label>公司 <Select aria-label="公司" style={{ minWidth: 220 }} value={companyId}
        onChange={setCompanyId}
        options={(companies.data ?? []).map(item => ({ value: item.id, label: item.name }))} />
      </label>
      <Space wrap>
        <Input aria-label="租户标识" placeholder="租户标识" value={tenant} onChange={e => setTenant(e.target.value)} />
        <Input aria-label="应用标识" placeholder="应用标识" value={app} onChange={e => setApp(e.target.value)} />
        <Input aria-label="表格标识" placeholder="表格标识" value={base} onChange={e => setBase(e.target.value)} />
        <Input aria-label="数据表标识" placeholder="数据表标识" value={table} onChange={e => setTable(e.target.value)} />
        <Input aria-label="视图标识" placeholder="视图标识" value={view} onChange={e => setView(e.target.value)} />
        <Button onClick={preset}>选择 35 字段预设</Button>
        <span>{mapping ? '已选择预设' : '未选择映射'}</span>
        <Button onClick={create} disabled={!companyId || !mapping || !tenant || !app || !base || !table || !view}
          loading={mutation.pending}>确认配置</Button>
      </Space>
      <Button onClick={sources.reload}>刷新来源</Button>
      <ul className="contract-source-list">{sources.data?.items.map(source => <li key={source.id}>
        <div>来源 {source.id} · {companies.data?.find(company => company.id === source.company_id)?.name ?? `公司 ${source.company_id}`}
          {' '}· 映射版本 {source.mapping_version} · 周同步{source.sync_enabled ? '开启' : '关闭'}</div>
        <div>租户 {source.tenant_key} · 应用 {source.app_id} · 表格 {source.base_id} · 数据表 {source.table_id} · 视图 {source.view_id}</div>
        <Button onClick={() => editSchedule(source)}>编辑调度</Button>
      </li>)}</ul>
      {sources.data && <Pagination current={configOffset / 20 + 1} pageSize={20} total={sources.data.count}
        showSizeChanger={false} onChange={page => setConfigOffset((page - 1) * 20)} />}
      {editing && <div>
        <h4>来源 {editing.id} 调度（Asia/Shanghai）</h4>
        <label><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.target.checked)} />启用每周同步</label>
        <label>星期 <select aria-label="星期" value={weekday ?? ''}
          onChange={event => setWeekday(event.target.value === '' ? undefined : Number(event.target.value))}>
          <option value="">请选择</option>
          {['一', '二', '三', '四', '五', '六', '日'].map((day, index) =>
            <option key={day} value={index}>星期{day}</option>)}
        </select></label>
        <label>时间 <input type="time" aria-label="时间" value={scheduledTime}
          onChange={event => setScheduledTime(event.target.value)} /></label>
        <Button onClick={saveSchedule} loading={mutation.pending}
          disabled={enabled && (weekday === undefined || !scheduledTime)}>保存调度</Button>
        <Button onClick={() => setEditing(undefined)}>取消</Button>
      </div>}
    </section>}
    {caps.sync && <section>
      <h3>手动同步</h3>
      {options.data?.items.map(source => <p key={source.id}>
        来源 {source.id} <Button onClick={() => request(source.id)} loading={mutation.pending}>手动同步</Button>
      </p>)}
    </section>}
      {options.data && <Pagination current={syncOffset / 20 + 1} pageSize={20} total={options.data.count}
        showSizeChanger={false} onChange={page => setSyncOffset((page - 1) * 20)} />}
    {caps.retry && <section>
      <h3>可重试任务</h3>
      {retryOptions.data?.items.map(job => <p key={job.id}>
        来源 {job.source_id} · {job.state} <Button loading={mutation.pending} onClick={() => retry(job)}>重试</Button>
      </p>)}
      {retryOptions.data && <Pagination current={retryOffset / 20 + 1} pageSize={20} total={retryOptions.data.count}
        showSizeChanger={false} onChange={page => setRetryOffset((page - 1) * 20)} />}
    </section>}
    {caps.history && <section>
      <h3>同步记录</h3>
      <Select aria-label="同步来源" style={{ minWidth: 220 }} value={sourceId}
        onChange={value => { pollCount.current = 0; setJobOffset(0); setSourceId(value); }}
        options={(historySources.data?.items ?? []).map(source => ({ value: source.id, label: `来源 ${source.id}` }))} />
      {historySources.data && <Pagination current={historyOffset / 20 + 1} pageSize={20} total={historySources.data.count}
        showSizeChanger={false} onChange={page => setHistoryOffset((page - 1) * 20)} />}
      {history.data?.items.map(job => <div key={job.id}>
        <h4>{statusLabels[job.state] ?? job.state}</h4>
        <p>累计新增 {job.created_count}，更新 {job.updated_count}，未变 {job.unchanged_count}；本次失败 {job.failed_count}</p>
        <p>上次完整成功（北京时间）：{job.last_success_at ? formatDateTime(job.last_success_at) : '无'}</p>
        <p>本次错误：{job.error_code || '无'}；当前诊断 {job.diagnostics_total} 条
          {job.diagnostics_truncated ? '（已截断）' : ''}：{job.diagnostics.map(item => item.code).join('、') || '无'}</p>
        <p>历史诊断 {job.history_diagnostics_total} 条{job.history_diagnostics_truncated ? '（已截断）' : ''}：
          {job.history_diagnostics.map(item => `第 ${item.attempt_serial} 次 ${item.code}`).join('、') || '无'}</p>
      </div>)}
      {history.data && <Pagination current={jobOffset / 20 + 1} pageSize={20} total={history.data.count}
        showSizeChanger={false} onChange={page => { pollCount.current = 0; setJobOffset((page - 1) * 20); }} />}
    </section>}
  </section>;
}
