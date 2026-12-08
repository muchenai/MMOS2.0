import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Empty, Form, Input, Modal, Pagination, Select, Space, Switch, Table, Tabs, Tag, TimePicker } from 'antd';
import dayjs from 'dayjs';
import customParseFormat from 'dayjs/plugin/customParseFormat';
import { ApiError, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { contractsApi } from './api';
import { formatDateTime } from '../../shared/presentation/dateTime';

type Caps = Record<string, boolean>;
dayjs.extend(customParseFormat);

export function ContractSyncPanel({ caps, onDenied }: { caps: Caps; onDenied: (error: Error) => void }) {
  const canReadConfiguration = caps.configure || caps.delete;
  const [creating, setCreating] = useState(false);
  const [detail, setDetail] = useState<Schema['ContractSourceConfiguration']>();
  const [deleting, setDeleting] = useState<Schema['ContractSourceConfiguration']>();
  const [deleteReason, setDeleteReason] = useState('');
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
    (signal: AbortSignal) => canReadConfiguration
      ? guarded(contractsApi.sources(signal, configOffset), signal) : Promise.resolve(undefined),
    [canReadConfiguration, guarded, configOffset],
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
  const historySourceId = sourceId ?? historySources.data?.items[0]?.id;
  const history = useResource(useCallback(
    (signal: AbortSignal) => caps.history && historySourceId
      ? guarded(contractsApi.history(historySourceId, signal, jobOffset), signal) : Promise.resolve(undefined),
    [caps.history, historySourceId, guarded, jobOffset],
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
      setEditing(undefined); setCreating(false); setDetail(undefined);
      setDeleting(undefined); setDeleteReason('');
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
  const remove = () => {
    if (!deleting) return;
    void mutation.run(() => contractsApi.remove(deleting.id, {
      expected_version: deleting.mapping_version, reason: deleteReason,
    }), () => {
      setDeleting(undefined); setDeleteReason(''); setSourceId(undefined);
      setEditing(undefined); setDetail(undefined); setJobOffset(0); setConfigOffset(0); setSyncOffset(0);
      setMessage('同步配置已删除，合同和附件已保留');
      sources.reload(); options.reload(); historySources.reload(); retryOptions.reload();
    });
  };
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
      setCreating(false);
      setCompanyId(undefined); setTenant(''); setApp(''); setBase(''); setTable(''); setView(''); setMapping(undefined);
      sources.reload(); options.reload(); historySources.reload();
    });
  };
  const editSchedule = (source: Schema['ContractSourceConfiguration']) => {
    mutation.reset();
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
  const sourceRows = canReadConfiguration ? sources.data : options.data;
  const sourceTab = <section aria-label="合同来源">
    <div className="contract-sync-toolbar"><span>管理合同同步，合同台账保留最近成功读取的数据。</span><Space wrap>
      <Button onClick={() => { sources.reload(); options.reload(); }}>刷新配置</Button>
      {caps.configure && sources.data?.count === 0 && <Button type="primary" onClick={() => { mutation.reset(); setCreating(true); }}>配置同步</Button>}
    </Space></div>
    <Table rowKey="id" size="small" dataSource={sourceRows?.items ?? []} loading={canReadConfiguration ? sources.loading : options.loading}
      scroll={{ x: 640 }} pagination={{ current: (canReadConfiguration ? configOffset : syncOffset) / 20 + 1, pageSize: 20,
        total: sourceRows?.count ?? 0, showSizeChanger: false, onChange: page => { setConfigOffset((page - 1) * 20); setSyncOffset((page - 1) * 20); } }}
      columns={[
        ...(canReadConfiguration && (sourceRows?.count ?? 0) > 1 ? [{ title: '表格配置', render: (_: unknown, row: { id: number }) => {
          const source = sources.data?.items.find(item => item.id === row.id);
          return source ? `${source.base_id} / ${source.table_id}` : '—';
        } }] : []),
        { title: '所属公司', render: (_, row) => companies.data?.find(company => company.id === row.company_id)?.name ?? `公司 ${row.company_id}` },
        ...(caps.configure ? [{ title: '周同步', render: (_: unknown, row: { id: number }) => {
          const source = sources.data?.items.find(item => item.id === row.id);
          return <Tag color={source?.sync_enabled ? 'blue' : 'default'}>{source?.sync_enabled ? '已开启' : '已关闭'}</Tag>;
        } }] : []),
        { title: '操作', render: (_, row) => { const source = sources.data?.items.find(item => item.id === row.id); return <Space wrap>
          {caps.sync && options.data?.items.some(item => item.id === row.id) && <Button onClick={() => request(row.id)} loading={mutation.pending}>手动同步</Button>}
          {source && caps.configure && <><Button onClick={() => editSchedule(source)}>编辑调度</Button><Button onClick={() => setDetail(source)}>配置详情</Button></>}
          {source && caps.delete && <Button danger onClick={() => { mutation.reset(); setDeleteReason(''); setDeleting(source); }}>删除配置</Button>}
        </Space>; } },
      ]} />
  </section>;
  const historyTab = <section className="contract-sync-history">
    {caps.history && <section aria-label="同步记录查询">
      {(historySources.data?.count ?? 0) > 1 && <Select aria-label="历史配置" style={{ minWidth: 220 }} value={historySourceId}
        onChange={value => { pollCount.current = 0; setJobOffset(0); setSourceId(value); }}
        options={(historySources.data?.items ?? []).map(source => ({ value: source.id, label: source.last_success_at ? `上次成功：${formatDateTime(source.last_success_at)}` : '尚无成功记录' }))} />}
      {historySources.data && <Pagination current={historyOffset / 20 + 1} pageSize={20} total={historySources.data.count}
        showSizeChanger={false} onChange={page => setHistoryOffset((page - 1) * 20)} />}
      {history.data?.items.map(job => <article className="contract-sync-job" key={job.id}>
        <h4>{statusLabels[job.state] ?? job.state}</h4>
        <p>累计新增 {job.created_count}，更新 {job.updated_count}，未变 {job.unchanged_count}；本次失败 {job.failed_count}</p>
        <p>上次完整成功（北京时间）：{job.last_success_at ? formatDateTime(job.last_success_at) : '无'}</p>
        <details><summary>查看诊断详情</summary><p>本次错误：{job.error_code || '无'}；当前诊断 {job.diagnostics_total} 条
          {job.diagnostics_truncated ? '（已截断）' : ''}：{job.diagnostics.map(item => item.code).join('、') || '无'}</p>
        <p>历史诊断 {job.history_diagnostics_total} 条{job.history_diagnostics_truncated ? '（已截断）' : ''}：
          {job.history_diagnostics.map(item => `第 ${item.attempt_serial} 次 ${item.code}`).join('、') || '无'}</p></details>
      </article>)}
      {history.data && <Pagination current={jobOffset / 20 + 1} pageSize={20} total={history.data.count}
        showSizeChanger={false} onChange={page => { pollCount.current = 0; setJobOffset((page - 1) * 20); }} />}

      {!historySourceId && <Empty description="暂无同步配置" />}
      {historySourceId && history.data?.items.length === 0 && <Empty description="暂无同步记录" />}
    </section>}
    {caps.retry && <section aria-label="失败任务重试"><h3>可重试任务</h3>
      <Table rowKey="id" size="small" loading={retryOptions.loading} dataSource={retryOptions.data?.items ?? []}
        pagination={{ current: retryOffset / 20 + 1, pageSize: 20, total: retryOptions.data?.count ?? 0, showSizeChanger: false, onChange: page => setRetryOffset((page - 1) * 20) }}
        columns={[
          { title: '状态', render: (_, job) => statusLabels[job.state] ?? job.state },
          { title: '操作', render: (_, job) => <Button loading={mutation.pending} onClick={() => retry(job)}>重试</Button> },
        ]} />
    </section>}
  </section>;
  return <section className="contract-sync">
    {mutation.error && !creating && !editing && !deleting && <Alert type="error" showIcon title={mutation.error.message} />}
    {[companies, sources, options, historySources, retryOptions, history].map((resource, index) =>
      resource.error && <Alert key={index} type="error" title={resource.error.message}
        action={<Button onClick={resource.reload}>重试读取</Button>} />)}
    {message && <p role="status">{message}</p>}
    <Tabs items={[
      ...(canReadConfiguration || caps.sync ? [{ key: 'sources', label: '同步设置', children: sourceTab }] : []),
      ...(caps.history || caps.retry ? [{ key: 'history', label: '同步记录', children: historyTab }] : []),
    ]} />
    {caps.delete && <Modal title="删除同步配置" open={Boolean(deleting)} onCancel={() => { if (!mutation.pending) { mutation.reset(); setDeleting(undefined); } }}
      onOk={remove} okText="删除配置" cancelText="取消" okButtonProps={{ danger: true }} confirmLoading={mutation.pending} destroyOnHidden>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
      <p>删除后停止同步，已同步合同和附件保留。</p>
      {deleting && <p>表格：{deleting.base_id} / {deleting.table_id}</p>}
      <Input.TextArea aria-label="删除原因" placeholder="删除原因（选填）" value={deleteReason} onChange={event => setDeleteReason(event.target.value)} maxLength={1000} showCount />
    </Modal>}
    {caps.configure && <><Modal title="配置合同同步" open={creating} onCancel={() => { if (!mutation.pending) { presetAbort.current?.abort(); mutation.reset(); setCreating(false); } }} footer={null} destroyOnHidden>
      <div className="contract-source-form">
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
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
      </div>
    </Modal>
    <Modal title="编辑调度（北京时间）" open={Boolean(editing)} onCancel={() => { if (!mutation.pending) { mutation.reset(); setEditing(undefined); } }} footer={null} destroyOnHidden>
      <Form layout="vertical" component="div" className="contract-source-form">
        {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
        <Form.Item label="启用每周同步">
          <Switch aria-label="启用每周同步" checked={enabled} disabled={mutation.pending} onChange={setEnabled} />
        </Form.Item>
        <Form.Item label="星期">
          <Select
            aria-label="星期"
            allowClear
            placeholder="请选择"
            disabled={mutation.pending}
            value={weekday}
            onChange={value => setWeekday(value)}
            options={['一', '二', '三', '四', '五', '六', '日'].map((day, index) => ({ value: index, label: `星期${day}` }))}
          />
        </Form.Item>
        <Form.Item label="时间">
          <TimePicker
            aria-label="时间"
            format="HH:mm"
            needConfirm={false}
            disabled={mutation.pending}
            style={{ width: '100%' }}
            value={scheduledTime ? dayjs(scheduledTime, 'HH:mm') : null}
            onChange={value => setScheduledTime(value ? value.format('HH:mm') : '')}
          />
        </Form.Item>
        <Space>
          <Button type="primary" onClick={saveSchedule} loading={mutation.pending}
            disabled={enabled && (weekday === undefined || !scheduledTime)}>保存调度</Button>
          <Button disabled={mutation.pending} onClick={() => { mutation.reset(); setEditing(undefined); }}>取消</Button>
        </Space>
      </Form>
    </Modal>
    <Modal title="配置详情" open={Boolean(detail)} onCancel={() => setDetail(undefined)} footer={null} destroyOnHidden>
      {detail && <div className="contract-source-detail"><p>映射版本 {detail.mapping_version}</p>
        <p>租户 {detail.tenant_key} · 应用 {detail.app_id} · 表格 {detail.base_id} · 数据表 {detail.table_id} · 视图 {detail.view_id}</p>
        <details><summary>字段映射</summary><dl>{Object.entries(detail.field_mapping).map(([name, field]) => <div key={name}><dt>{name}</dt><dd>{field}</dd></div>)}</dl></details>
      </div>}
    </Modal></>}
  </section>;
}
