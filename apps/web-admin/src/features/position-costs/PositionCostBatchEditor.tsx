import { useEffect, useRef, useState } from 'react';
import { Alert, Button, DatePicker, Drawer, Input, Radio, Space, Table, Checkbox, Form } from 'antd';
import dayjs from 'dayjs';
import { ApiError, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { positionCostApi } from './api';
import { failedCommands, loadExplicitMonths, makeCommands, quarterMonths } from './batch';
import { PositionCostImpactPreview } from './PositionCostImpactPreview';
import { PositionCostBatchRows } from './PositionCostBatchRows';
import { errorLabel, statusLabel } from './labels';
import './batch-editor.css';

type Capabilities = NonNullable<Schema['Capabilities']['position_costs']>;
const DAILY_COST_RE = /^(?:0|[1-9]\d{0,15})(?:\.\d{1,2})?$/;
export function PositionCostBatchEditor({ caps, onClose, onSaved, onDenied }: {
  caps: Capabilities;
  onClose: () => void;
  onSaved: () => void;
  onDenied: (error: Error) => void;
}) {
  const [search, setSearch] = useState('');
  const [loadedOptionsKey, setLoadedOptionsKey] = useState<string>();
  const [optionRevision, setOptionRevision] = useState(0);
  const [selectionOpen, setSelectionOpen] = useState(false);
  const [attempted, setAttempted] = useState(false);
  const [optionOffset, setOptionOffset] = useState(0);
  const optionsKey = JSON.stringify([search, optionOffset, optionRevision]);
  const optionsLoading = loadedOptionsKey !== optionsKey;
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
        setError(previous => previous === "岗位加载失败" ? "" : previous);
        setLoadedOptionsKey(optionsKey);
        setNames(previous => ({
          ...previous,
          ...Object.fromEntries(data.items.map(item => [item.id, `${item.position_name} / ${item.position_code}`])),
        }));
      },
      cause => {
        if (controller.signal.aborted) return;
        if (cause instanceof ApiError && [401, 403].includes(cause.status)) onDenied(cause);
        else setError('岗位加载失败');
        setOptions(undefined);
        setLoadedOptionsKey(optionsKey);
      },
    );
    return () => controller.abort();
  }, [search, optionOffset, optionsKey, onDenied]);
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
    setAttempted(true);
    const trimmedAmount = amount.trim();
    if (!positions.length || !month || !mode || !duplicate || !DAILY_COST_RE.test(trimmedAmount) || lock.current) return;
    lock.current = true;
    setBusy(true);
    setError('');
    const token = revision.current;
    try {
      const months = period === 'quarter' ? quarterMonths(month) : [month];
      if (months.some(value => value > '2026-11')) {
        setError('历史岗位标准仅维护至 2026 年 11 月');
        return;
      }
      if (positions.length * months.length > 300) {
        setError('每次最多维护 300 个岗位月份，请拆分批次。');
        return;
      }
      const controller = new AbortController();
      contextRequest.current = controller;
      const rows = await loadExplicitMonths(months, positionCostApi.list, controller.signal);
      if (!active.current || token !== revision.current || controller.signal.aborted) return;
      const next = positions.flatMap(position => makeCommands(
        position, months, trimmedAmount, mode, duplicate, rows.filter(row => row.position_id === position),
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
      !DAILY_COST_RE.test((command.daily_cost ?? '').trim()) ||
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
  const months = month ? (period === 'quarter' ? quarterMonths(month) : [month]) : [];
  const periodLabel = months.length > 1 ? `${months[0]} ～ ${months.at(-1)}` : month ?? '未选择期间';
  const fieldIssues = {
    positions: positions.length ? undefined : '请至少选择一个岗位',
    month: month ? undefined : '请选择适用月份',
    amount: !amount.trim() ? '请填写日成本' : DAILY_COST_RE.test(amount.trim()) ? undefined : '请输入非负金额，不支持前导零，最多 16 位整数和 2 位小数',
    mode: mode ? undefined : '请选择调整方式',
    duplicate: duplicate ? undefined : '请选择已有标准的处理方式',
  };
  const issue = (field: keyof typeof fieldIssues) => attempted ? fieldIssues[field] : undefined;
  const pageIds = options?.items.map(item => item.id) ?? [];
  const selectedOnPage = pageIds.filter(id => positions.includes(id)).length;
  const selectPositions = (value: number[]) => { invalidate(); setPositions(value); if (!value.length) setSelectionOpen(false); };
  return <Drawer
    open title="批量维护岗位成本" onClose={onClose} closable={!busy} keyboard={!busy}
    mask={{ closable: !busy }} size="min(960px, 100vw)" destroyOnHidden
    classNames={{ wrapper: 'cost-batch-drawer' }}
    footer={<div className="cost-batch-footer">
      <span className="cost-batch-footer-summary">{positions.length} 个岗位 · {periodLabel}</span>
      <Space wrap>
        <Button disabled={busy} onClick={onClose}>取消</Button>
        {(preview || dirty) && <Button disabled={busy} onClick={() => {
          setPreview(undefined); setDirty(false); setCommands([]); setKey(undefined); setNeedsVersionRefresh(false);
        }}>返回修改</Button>}
        {!preview && !dirty && <Button type="primary" onClick={() => void runPreview()} loading={busy}>预览影响</Button>}
        {dirty && <Button disabled={busy} onClick={() => void repreviewEdited()}>重新预览逐月调整</Button>}
        {preview && <Button type="primary" onClick={() => void apply()} loading={busy}
          disabled={preview.groups.every(group => Boolean(group.error))}>确认保存</Button>}
      </Space>
    </div>}
  >
    <div className="cost-batch-content">
      {!preview && !dirty && <div className="cost-batch-layout">
        <section className="cost-batch-selection" aria-labelledby="cost-selection-heading">
          <h3 id="cost-selection-heading">选择岗位</h3>
          <Input.Search aria-label="搜索岗位" placeholder="搜索岗位名称或编号" allowClear disabled={busy}
            value={search} onChange={event => { setSearch(event.target.value); setOptionOffset(0); }}
            onSearch={() => setOptionRevision(value => value + 1)} />
          <div className="cost-batch-selection-toolbar">
            <span>已选 {positions.length} 个岗位</span>
            <Space size={4}>
              <Button type="link" size="small" disabled={!positions.length} onClick={() => setSelectionOpen(!selectionOpen)}>{selectionOpen ? '收起已选' : '查看已选'}</Button>
              <Button type="link" size="small" disabled={busy || !positions.length} onClick={() => selectPositions([])}>清空</Button>
            </Space>
          </div>
          {selectionOpen && positions.length > 0 && <ul className="cost-batch-selected" aria-label="已选岗位">
            {positions.map(id => <li key={id}>
              <span>{names[id] ?? `岗位 ${id}`}</span>
              <Button size="small" type="text" disabled={busy} aria-label={`移除 ${names[id] ?? `岗位 ${id}`}`}
                onClick={() => selectPositions(positions.filter(value => value !== id))}>移除</Button>
            </li>)}
          </ul>}
          <Table className="cost-batch-positions" size="small" rowKey="id" loading={optionsLoading}
            dataSource={options?.items ?? []} tableLayout="fixed" scroll={{ y: 360 }}
            locale={{ emptyText: search ? '没有匹配的岗位' : '暂无可选岗位' }}
            rowSelection={{
              selectedRowKeys: positions, preserveSelectedRowKeys: true,
              onChange: keys => selectPositions(keys.map(Number)),
              getCheckboxProps: row => ({ disabled: busy || optionsLoading, 'aria-label': `选择岗位 ${row.position_name}` }),
              columnWidth: 40,
              columnTitle: <Checkbox aria-label="全选本页" disabled={busy || optionsLoading || !pageIds.length}
                checked={pageIds.length > 0 && selectedOnPage === pageIds.length}
                indeterminate={selectedOnPage > 0 && selectedOnPage < pageIds.length}
                onChange={event => selectPositions(event.target.checked ? [...new Set([...positions, ...pageIds])] : positions.filter(id => !pageIds.includes(id)))} />,
            }}
            columns={[{ title: '岗位名称', key: 'position', render: (_, row) => <div className="cost-batch-position">
              <span>{row.position_name}</span><small>{row.position_code} · {row.company_name ?? `公司 ${row.company_id}`}</small>
            </div> }]}
            pagination={{ current: optionOffset / 20 + 1, pageSize: 20, total: options?.total ?? 0,
              size: 'small', showSizeChanger: false, hideOnSinglePage: true, disabled: busy || optionsLoading,
              showTotal: total => `共 ${total} 个岗位`, onChange: page => setOptionOffset((page - 1) * 20) }} />
          {issue('positions') && <div role="alert" className="cost-batch-field-error">{issue('positions')}</div>}
        </section>
        <section className="cost-batch-settings" aria-labelledby="cost-settings-heading">
          <h3 id="cost-settings-heading">调整设置</h3>
          <Form layout="vertical" component="div">
            <Form.Item label="适用月份" required validateStatus={issue('month') ? 'error' : undefined} help={issue('month')}>
              <Radio.Group disabled={busy} value={period} onChange={event => {
                const nextPeriod = event.target.value as 'month' | 'quarter';
                invalidate();
                setPeriod(nextPeriod);
                if (nextPeriod === 'quarter' && month && quarterMonths(month).some(value => value > '2026-11')) {
                  setMonth('2026-07');
                }
              }}
                options={[{ label: '单月', value: 'month' }, { label: '季度', value: 'quarter' }]} />
              <DatePicker id="batch-month" aria-label="月份或季度" disabled={busy}
                picker={period === 'quarter' ? 'quarter' : 'month'}
                maxDate={dayjs(period === 'quarter' ? '2026-09-30' : '2026-11-30')}
                value={month ? dayjs(`${month}-01`) : null}
                onChange={value => { invalidate(); setMonth(value?.format('YYYY-MM')); }} />
              {month && <div className="cost-batch-period" aria-label="实际月份范围">{periodLabel}</div>}
            </Form.Item>
            <Form.Item label="日成本（元/人天）" htmlFor="batch-amount" required validateStatus={issue('amount') ? 'error' : undefined} help={issue('amount')}>
              <Input id="batch-amount" disabled={busy} value={amount} inputMode="decimal" placeholder="请输入日成本"
                onChange={event => { invalidate(); setAmount(event.target.value); }} />
            </Form.Item>
            <div className="cost-batch-rules">
              <Form.Item label="调整方式" required validateStatus={issue('mode') ? 'error' : undefined} help={issue('mode')}>
                <Radio.Group className="cost-batch-rule-options" disabled={busy} value={mode}
                  onChange={event => { invalidate(); setMode(event.target.value); }}
                  options={[{ label: '从所选月份起持续生效', value: 'FORWARD' }, { label: '仅调整所选月份', value: 'MONTH_ONLY' }]} />
              </Form.Item>
              <Form.Item label="已有标准" required validateStatus={issue('duplicate') ? 'error' : undefined} help={issue('duplicate')}>
                <Radio.Group disabled={busy} value={duplicate} onChange={event => { invalidate(); setDuplicate(event.target.value); }}
                  options={[{ label: '跳过', value: 'skip' }, { label: '更新', value: 'update' }]} />
              </Form.Item>
            </div>
          </Form>
        </section>
      </div>}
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
    </div>
  </Drawer>;
}
