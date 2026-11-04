import { useEffect, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Drawer, Input, Radio, Select, Space } from 'antd';
import dayjs from 'dayjs';
import { ApiError, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { positionCostApi } from './api';
import { failedCommands, loadExplicitMonths, makeCommands, quarterMonths } from './batch';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import { PositionCostBatchRows } from './PositionCostBatchRows';
import { errorLabel, statusLabel } from './labels';

type Capabilities = NonNullable<Schema['Capabilities']['position_costs']>;
export function PositionCostBatchEditor({ caps, onClose, onSaved, onDenied }: {
  caps: Capabilities;
  onClose: () => void;
  onSaved: () => void;
  onDenied: (error: Error) => void;
}) {
  const [search, setSearch] = useState('');
  const [optionOffset, setOptionOffset] = useState(0);
  const [options, setOptions] = useState<Schema['PositionCostOptionsOut']>();
  const [names, setNames] = useState<Record<number, string>>({});
  const [positions, setPositions] = useState<number[]>([]);
  const [month, setMonth] = useState<string>();
  const [period, setPeriod] = useState<'month' | 'quarter'>('month');
  const [amount, setAmount] = useState('');
  const [mode, setMode] = useState<'FORWARD' | 'MONTH_ONLY'>();
  const [duplicate, setDuplicate] = useState<'skip' | 'update'>();
  const [commands, setCommands] = useState<Schema['PositionCostEnvelopeCommand'][]>([]);
  const [dirty, setDirty] = useState(false);
  const [needsVersionRefresh, setNeedsVersionRefresh] = useState(false);
  const [preview, setPreview] = useState<Schema['PositionCostBatchPreviewOut']>();
  const [key, setKey] = useState<string>();
  const [results, setResults] = useState<Schema['PositionCostGroupResult'][]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const active = useRef(true);
  const contextRequest = useRef<AbortController | null>(null);
  const revision = useRef(0);
  const lock = useRef(false);

  const invalidate = () => {
    revision.current++;
    contextRequest.current?.abort();
    setPreview(undefined);
    setKey(undefined);
    setCommands([]);
    setDirty(false);
    setNeedsVersionRefresh(false);
    setResults([]);
    setError('');
  };
  useEffect(() => {
    active.current = true;
    const revoke = () => onClose();
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    return () => {
      active.current = false;
      contextRequest.current?.abort();
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    };
  }, [onClose]);
  useEffect(() => {
    const controller = new AbortController();
    void positionCostApi.options({ search, offset: optionOffset, limit: 20 }, controller.signal).then(
      data => {
        if (controller.signal.aborted) return;
        setOptions(data);
        setNames(previous => ({
          ...previous,
          ...Object.fromEntries(data.items.map(item => [item.id, `${item.position_name} / ${item.position_code}`])),
        }));
      },
      cause => {
        if (controller.signal.aborted) return;
        if (cause instanceof ApiError && [401, 403].includes(cause.status)) onDenied(cause);
        else setError('岗位加载失败');
      },
    );
    return () => controller.abort();
  }, [search, optionOffset, onDenied]);
  const handleError = (cause: unknown) => {
    if (cause instanceof ApiError && [401, 403].includes(cause.status)) {
      onDenied(cause);
      return;
    }
    if (cause instanceof ApiError && cause.status === 409) {
      setPreview(undefined);
      setKey(undefined);
      setDirty(true);
      setNeedsVersionRefresh(true);
      setError('数据已变更，请重新预览。');
      return;
    }
    setError(cause instanceof Error ? cause.message : '请求未完成，请重试。');
  };
  async function runPreview() {
    if (!positions.length || !month || !mode || !duplicate || !/^\d+(\.\d{1,2})?$/.test(amount) || lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    const token = revision.current;
    try {
      const months = period === 'quarter' ? quarterMonths(month) : [month];
      if (positions.length * months.length > 300) {
        setError('每次最多维护 300 个岗位月份，请拆分批次。');
        return;
      }
      const controller = new AbortController();
      contextRequest.current = controller;
      const rows = await loadExplicitMonths(months, positionCostApi.list, controller.signal);
      if (!active.current || token !== revision.current || controller.signal.aborted) return;
      const next = positions.flatMap(position => makeCommands(
        position, months, amount, mode, duplicate, rows.filter(row => row.position_id === position),
      ));
      if (!next.length) {
        setError('所选月份均已存在，已按选择跳过。');
        return;
      }
      if (next.some(row => row.operation === 'CREATE' ? !caps.create_position_costs : !caps.change_position_costs)) {
        setError('所选操作缺少新增或修改权限。');
        return;
      }
      setCommands(next);
      const data = await positionCostApi.preview({ commands: next });
      if (!active.current || token !== revision.current) return;
      setPreview(data);
      setDirty(false);
      setKey(createIdempotencyKey());
    } catch (cause) {
      if (active.current && token === revision.current) handleError(cause);
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function repreviewEdited() {
    const invalid = commands.some(command =>
      !/^\d+(\.\d{1,2})?$/.test(command.daily_cost ?? '') ||
      !['FORWARD', 'MONTH_ONLY'].includes(command.mode ?? ''),
    );
    if (lock.current || !commands.length || invalid) {
      setError('请检查每月金额和调整方式。');
      return;
    }
    lock.current = true;
    setBusy(true);
    setError('');
    const token = revision.current;
    try {
      let next = commands;
      if (needsVersionRefresh) {
        const controller = new AbortController();
        contextRequest.current = controller;
        const months = [...new Set(commands.map(command => command.month))];
        const rows = await loadExplicitMonths(months, positionCostApi.list, controller.signal);
        if (!active.current || token !== revision.current || controller.signal.aborted) return;
        const changedExistence = commands.some(command => {
          const row = rows.find(item => item.position_id === command.position_id && item.effective_month === command.month);
          return command.operation === 'CREATE' ? Boolean(row) : !row;
        });
        if (changedExistence) {
          setError('岗位月份的已存状态已变化，请返回修改并重新选择跳过或更新。');
          return;
        }
        next = commands.map(command => {
          const row = rows.find(item => item.position_id === command.position_id && item.effective_month === command.month);
          return { ...command, expected_version: row?.version ?? 0 };
        });
        setCommands(next);
      }
      const data = await positionCostApi.preview({ commands: next });
      if (!active.current || token !== revision.current) return;
      setPreview(data);
      setDirty(false);
      setNeedsVersionRefresh(false);
      setKey(createIdempotencyKey());
    } catch (cause) {
      if (active.current && token === revision.current) handleError(cause);
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function retryFailed() {
    const failed = failedCommands(commands, results);
    if (!failed.length || lock.current || !duplicate) return;
    lock.current = true;
    setBusy(true);
    setError('');
    const token = revision.current;
    try {
      const controller = new AbortController();
      contextRequest.current = controller;
      const months = [...new Set(failed.map(command => command.month))];
      const rows = await loadExplicitMonths(months, positionCostApi.list, controller.signal);
      if (!active.current || token !== revision.current || controller.signal.aborted) return;
      const next = failed.flatMap(command => makeCommands(
        command.position_id, [command.month], command.daily_cost ?? '',
        command.mode === 'MONTH_ONLY' ? 'MONTH_ONLY' : 'FORWARD', duplicate,
        rows.filter(row => row.position_id === command.position_id),
      ));
      if (!next.length) {
        setError('失败岗位的所选月份均已存在，已按选择跳过。');
        return;
      }
      if (next.some(row => row.operation === 'CREATE' ? !caps.create_position_costs : !caps.change_position_costs)) {
        setError('所选操作缺少新增或修改权限。');
        return;
      }
      setCommands(next);
      const data = await positionCostApi.preview({ commands: next });
      if (!active.current || token !== revision.current) return;
      setPreview(data);
      setDirty(false);
      setNeedsVersionRefresh(false);
      setKey(createIdempotencyKey());
    } catch (cause) {
      if (active.current && token === revision.current) handleError(cause);
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  }
  async function apply() {
    if (!preview || !key || lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    try {
      const data = await positionCostApi.apply({ commands, preview_digest: preview.digest, idempotency_key: key });
      if (!active.current) return;
      setResults(previous => [
        ...previous.filter(item => !data.groups.some(group => group.position_id === item.position_id)),
        ...data.groups,
      ]);
      setPreview(undefined);
      setKey(undefined);
      onSaved();
    } catch (cause) {
      if (active.current) handleError(cause);
    } finally {
      lock.current = false;
      if (active.current) setBusy(false);
    }
  }
  return <Drawer
    open title="批量维护岗位成本" onClose={onClose} closable={!busy} keyboard={!busy}
    mask={{ closable: !busy }} size="min(736px, 100vw)" destroyOnHidden
    footer={<Space wrap>
      {(preview || dirty) && <Button disabled={busy} onClick={() => {
        setPreview(undefined);
        setDirty(false);
        setCommands([]);
        setKey(undefined);
        setNeedsVersionRefresh(false);
      }}>返回修改</Button>}
      {!preview && !dirty && <Button onClick={() => void runPreview()} loading={busy}
        disabled={!positions.length || !month || !mode || !duplicate || !/^\d+(\.\d{1,2})?$/.test(amount)}>
        预览影响
      </Button>}
      {dirty && <Button disabled={busy} onClick={() => void repreviewEdited()}>重新预览逐月调整</Button>}
      {preview && <Button type="primary" onClick={() => void apply()} loading={busy}
        disabled={preview.groups.every(group => Boolean(group.error))}>确认保存</Button>}
    </Space>}
  >
    <Space orientation="vertical" style={{ width: '100%' }}>
      {!preview && !dirty && <>
        <label htmlFor="cost-options">岗位（可搜索）</label>
        <Select id="cost-options" disabled={busy} mode="multiple" showSearch filterOption={false} value={positions}
          onSearch={value => { setSearch(value); setOptionOffset(0); }}
          onChange={value => { invalidate(); setPositions(value); }}
          options={options?.items.map(item => ({ value: item.id, label: `${item.position_name} / ${item.position_code} / 公司 ${item.company_id}` }))} />
        <Space wrap>
          <Button disabled={!optionOffset || busy} onClick={() => setOptionOffset(Math.max(0, optionOffset - 20))}>上一页</Button>
          <span>岗位 {optionOffset + 1}–{Math.min(optionOffset + 20, options?.total ?? 0)} / {options?.total ?? 0}</span>
          <Button disabled={!options || optionOffset + 20 >= options.total || busy} onClick={() => setOptionOffset(optionOffset + 20)}>下一页</Button>
        </Space>
        <label htmlFor="batch-month">月份或季度</label>
        <Space wrap>
          <DatePicker id="batch-month" disabled={busy} picker="month" value={month ? dayjs(`${month}-01`) : null}
            onChange={value => { invalidate(); setMonth(value?.format('YYYY-MM')); }} />
          <Radio.Group disabled={busy} value={period} onChange={event => { invalidate(); setPeriod(event.target.value); }}
            options={[{ label: '单月', value: 'month' }, { label: '季度（三个月）', value: 'quarter' }]} />
        </Space>
        <label htmlFor="batch-amount">日成本（元/人天）</label>
        <Input id="batch-amount" disabled={busy} value={amount} inputMode="decimal"
          onChange={event => { invalidate(); setAmount(event.target.value); }} />
        <span>调整方式（必选）</span>
        <Radio.Group disabled={busy} value={mode} onChange={event => { invalidate(); setMode(event.target.value); }}
          options={[{ label: '从某月起调整', value: 'FORWARD' }, { label: '仅调整某个月', value: 'MONTH_ONLY' }]} />
        <span>已存在的月份（必选）</span>
        <Radio.Group disabled={busy} value={duplicate} onChange={event => { invalidate(); setDuplicate(event.target.value); }}
          options={[{ label: '跳过', value: 'skip' }, { label: '更新', value: 'update' }]} />
      </>}
      {error && <Alert type="error" title={error} />}
      {(preview || dirty) && <>
        <h3>逐月调整</h3>
        <PositionCostBatchRows commands={commands} names={names} disabled={busy} onChange={(index, command) => {
          setCommands(previous => previous.map((item, i) => i === index ? command : item));
          setPreview(undefined);
          setKey(undefined);
          setDirty(true);
          setError('');
        }} />
      </>}
      {preview && <PositionCostImpactPreview preview={preview} names={names} />}
      {results.some(group => group.status === 'FAILED') &&
        <Button disabled={busy} onClick={() => void retryFailed()}>仅重新预览失败岗位</Button>}
      {results.map(group => <Alert key={group.position_id} type={group.status === 'APPLIED' ? 'info' : 'error'}
        title={`${names[group.position_id] ?? `岗位 ${group.position_id}`}：${group.status === 'APPLIED' ? `已保存，${statusLabel(group.recalculation_status)}` : errorLabel(group.error)}`} />)}
    </Space>
  </Drawer>;
}
