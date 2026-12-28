import { useCallback, useState } from 'react';
import { Alert, Button, DatePicker, Select, Space, Tag } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';

type Label = NonNullable<Schema['PersonDetail']['monthly_cost_label']>;
export type MonthlyCostLabelDisplay = Pick<Label, 'label' | 'pending'> | null | undefined;

export function MonthlyCostLabelValue({ record }: { record?: MonthlyCostLabelDisplay }) {
  return <>{record?.label || (record?.pending ? <Tag color="warning">待补标签</Tag> : '—')}</>;
}

type Props = {
  personId: number; record: Label; options: string[]; editable: boolean;
  reload: () => void; deny: (error: Error) => void;
};

export function MonthlyCostLabel(props: Props) {
  const { record, editable } = props;
  const [editing, setEditing] = useState(false);
  if (!editing || !editable) return <Space>
    <MonthlyCostLabelValue record={record} />
    {editable && <Button type="link" size="small" onClick={() => setEditing(true)}>{record.label ? '纠错' : '补填'}</Button>}
  </Space>;
  return <LabelEditor {...props} close={() => setEditing(false)} />;
}

function LabelEditor({ personId, record, options, reload, deny, close }: Props & { close: () => void }) {
  const [month, setMonth] = useState(record.month.slice(0, 7));
  const [selection, setSelection] = useState<string>();
  const date = `${month}-01`;
  const validMonth = /^\d{4}-(0[1-9]|1[0-2])$/.test(month) && month >= '2026-12';
  const history = useResource(useCallback((signal: AbortSignal) => validMonth && date !== record.month
    ? result(erpApi.GET('/api/v1/hr/people/{person_id}/monthly-cost-label', {
      params: { path: { person_id: personId }, query: { month: date } }, signal,
    }))
    : Promise.resolve(undefined), [personId, record.month, date, validMonth]), { refreshOnPermissionsChanged: true });
  const effective = date === record.month ? record : history.data?.month === date ? history.data : undefined;
  const selected = selection ?? effective?.label;
  const mutation = useMutation(deny);
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  const refresh = () => { close(); reload(); };
  return <Space orientation="vertical">
    <Space wrap>
      <DatePicker
        aria-label="生效月份"
        picker="month"
        format="YYYY-MM"
        placeholder="请选择生效月份"
        allowClear={false}
        value={month && dayjs(`${month}-01`).isValid() ? dayjs(`${month}-01`) : null}
        disabled={mutation.pending || stale}
        disabledDate={current => Boolean(current && current.isBefore(dayjs('2026-12-01'), 'month'))}
        style={{ width: 150 }}
        onChange={value => {
          setMonth(value ? value.format('YYYY-MM') : '');
          setSelection(undefined);
        }}
      />
      <Select aria-label="选择成本标签" placeholder="请选择成本级别" virtual={false} style={{ minWidth: 156 }} value={selected || undefined}
        onChange={setSelection} disabled={!effective || mutation.pending || stale} options={options.map(label => ({ value: label, label }))} />
      <Button type="primary" size="small" loading={mutation.pending} disabled={!effective || !selected || selected === effective.label || stale}
        onClick={() => effective && selected && void mutation.run(() => result(erpApi.PUT('/api/v1/hr/people/{person_id}/monthly-cost-label', {
          params: { path: { person_id: personId } }, body: { month: date, expected_version: effective.version, label: selected },
        })), refresh)}>保存</Button>
      <Button size="small" disabled={mutation.pending} onClick={close}>取消</Button>
    </Space>
    {date !== record.month && history.error && <Alert type="error" title={history.error.message} action={<Button onClick={history.reload}>重试</Button>} />}
    {mutation.error && <Alert type="error" title={mutation.error.message}
      action={stale && <Button onClick={refresh}>刷新</Button>} />}
  </Space>;
}
