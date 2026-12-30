import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, DatePicker, Form, Input, Modal, Table, Tooltip } from 'antd';
import dayjs from 'dayjs';
import { FilterPanel, ScrollableListPage } from '@mmos/ui';
import { usePersistedState } from '../../shared/navigation/usePersistedState';
import { formatFixedTwoDecimals } from '../../shared/presentation/formatAmount';
import { ApiError, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { positionCostApi } from './api';

type Grade = Schema['CostGradeRate'];

function GradeRateEditor({ grade, month, close, reload, deny }: {
  grade: Grade; month: string; close: () => void; reload: () => void; deny: (error: Error) => void;
}) {
  const [amount, setAmount] = useState(grade.daily_rate ?? '');
  const mutation = useMutation(deny);
  const valid = /^\d{1,10}(?:\.\d{1,2})?$/.test(amount) && Number(amount) > 0;
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  return <Modal open title={`${grade.label} · ${month} 改价`} okText="确认改价" cancelText="取消"
    onCancel={close} closable={!mutation.pending} mask={{ closable: !mutation.pending }}
    keyboard={!mutation.pending} cancelButtonProps={{ disabled: mutation.pending }}
    confirmLoading={mutation.pending} okButtonProps={{ disabled: !valid || stale }}
    onOk={() => void mutation.run(() => positionCostApi.saveGradeRate(grade.label, month, amount, grade.version), reload)}>
    <Form layout="vertical"><Form.Item label="日成本" htmlFor="grade-daily-rate"
      validateStatus={amount && !valid ? 'error' : undefined} help={amount && !valid ? '请输入大于 0 的金额，最多两位小数' : undefined}>
      <Input id="grade-daily-rate" value={amount} onChange={e => setAmount(e.target.value)} inputMode="decimal"
        suffix="元/人天" disabled={mutation.pending || stale} />
    </Form.Item></Form>
    <p>日价变更后，将重算该级别整月应计成本及后续沿用月份，更新相关项目。</p>
    {mutation.error && <Alert type="error" title={mutation.error.message}
      action={stale && <Button onClick={reload}>刷新</Button>} />}
  </Modal>;
}

export function CostGradeRates({ allowMonthSelection, openHistory }: {
  allowMonthSelection: boolean; openHistory?: () => void;
}) {
  const [month, setMonth] = usePersistedState<string | undefined>('finance.positionCosts.gradeMonth', undefined, {
    enabled: allowMonthSelection,
    normalize: (raw, fallback) => (typeof raw === 'string' && /^\d{4}-\d{2}$/.test(raw) ? raw : fallback),
  });
  const [editing, setEditing] = useState<Grade>();
  useEffect(() => {
    const close = () => setEditing(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  const state = useResource(useCallback((signal: AbortSignal) => positionCostApi.gradeRates(month, signal), [month]), { refreshOnPermissionsChanged: true });
  const page = state.data;
  const selectedMonth = month ?? page?.month;
  const reload = () => { setEditing(undefined); state.reload(); };
  const showDailyRate = (value: string | null, row: Grade) =>
    value === null ? (row.effective_month ? '无权限' : '待补价') : <span className="cost-number">{value}</span>;
  const showHourlyRate = (value: string | null, row: Grade) => {
    if (value === null) return row.effective_month ? '无权限' : '待补价';
    return (
      <Tooltip title={`精确小时成本：${value} 元/小时`}>
        <span className="cost-number">{formatFixedTwoDecimals(value)}</span>
      </Tooltip>
    );
  };
  const columns = [
    { title: '成本级别', dataIndex: 'label' },
    { title: '生效月份', dataIndex: 'effective_month', render: (value: string | null) => value || '—' },
    { title: '日成本（元/人天）', dataIndex: 'daily_rate', align: 'right' as const, render: showDailyRate },
    { title: '小时成本（元/小时）', dataIndex: 'hourly_rate', align: 'right' as const, render: showHourlyRate },
    ...(page?.can_edit ? [{ title: '操作', key: 'actions', render: (_: unknown, row: Grade) =>
      <Button type="link" onClick={() => setEditing(row)}>改价</Button> }] : []),
  ];
  return <div className="position-costs"><ScrollableListPage title="成本级别" showTitle={false}
    filters={(allowMonthSelection || openHistory) && (
      <FilterPanel>
        {allowMonthSelection && <label htmlFor="grade-month">适用月份</label>}
        {allowMonthSelection && <DatePicker id="grade-month" picker="month"
          minDate={dayjs('2026-12-01')} allowClear={false} value={selectedMonth ? dayjs(selectedMonth) : null}
          onChange={value => { if (value) { reload(); setMonth(value.format('YYYY-MM')); } }} />}
        {openHistory && <Button onClick={openHistory}>历史岗位标准</Button>}
      </FilterPanel>
    )}>
    {page ? <Table<Grade> rowKey="label" dataSource={page.items} columns={columns} pagination={false} scroll={{ x: 620 }}
      locale={{ emptyText: '暂无标准' }} /> : <ResourceState error={state.error} reload={reload} />}
  </ScrollableListPage>
  {editing && page?.can_edit && <GradeRateEditor grade={editing} month={page.month} close={() => setEditing(undefined)}
    reload={reload} deny={error => { setEditing(undefined); state.deny(error); }} />}
  </div>;
}
