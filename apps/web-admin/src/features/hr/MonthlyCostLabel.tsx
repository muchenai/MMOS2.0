import { useState } from 'react';
import { Alert, Button, Select, Space, Tag } from 'antd';
import { erpApi } from '../../shared/api/client';
import { ApiError, result, type Schema } from '../projects/api';
import { useMutation } from '../projects/useResource';

type Label = NonNullable<Schema['PersonDetail']['monthly_cost_label']>;

export function MonthlyCostLabel({ personId, record, options, editable, reload, deny }: {
  personId: number; record: Label; options: string[]; editable: boolean;
  reload: () => void; deny: (error: Error) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [selected, setSelected] = useState(record.label);
  const mutation = useMutation(deny);
  if (!editing || !editable) return <Space>
    {record.label || (record.pending ? <Tag color="warning">待补标签</Tag> : '—')}
    {editable && <Button type="link" size="small" onClick={() => { setSelected(record.label); setEditing(true); }}>{record.label ? '纠错' : '补填'}</Button>}
  </Space>;
  const stale = mutation.error instanceof ApiError && mutation.error.status === 409;
  return <Space orientation="vertical">
    <Space wrap>
      <Select aria-label="选择成本标签" virtual={false} style={{ minWidth: 148 }} value={selected || undefined}
        onChange={setSelected} disabled={mutation.pending || stale} options={options.map(label => ({ value: label, label }))} />
      <Button type="primary" size="small" loading={mutation.pending} disabled={!selected || selected === record.label || stale}
        onClick={() => void mutation.run(() => result(erpApi.PUT('/api/v1/hr/people/{person_id}/monthly-cost-label', {
          params: { path: { person_id: personId } }, body: { month: record.month, expected_version: record.version, label: selected },
        })), () => { setEditing(false); reload(); })}>保存</Button>
      <Button size="small" disabled={mutation.pending} onClick={() => setEditing(false)}>取消</Button>
    </Space>
    {mutation.error && <Alert type="error" title={mutation.error.message}
      action={stale && <Button onClick={reload}>刷新</Button>} />}
  </Space>;
}
