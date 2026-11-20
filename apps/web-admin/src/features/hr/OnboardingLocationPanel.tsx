import { useCallback, useState } from 'react';
import { Alert, Button, Popconfirm, Select, Space, Typography } from 'antd';
import { erpApi } from '../../shared/api/client';
import { result, type Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';

type RecordLocation = Schema['OnboardingWorkLocationOut'];
type Location = Schema['WorkLocationOut'];

function OnboardingLocationRow({ row, locations, onSaved, onDenied, navigate }: {
  row: RecordLocation; locations: Location[]; onSaved: () => void; onDenied: (error: Error) => void; navigate: (path: string) => void;
}) {
  const [selected, setSelected] = useState<number | undefined>(row.work_location_id ?? undefined);
  const mutation = useMutation(onDenied);
  const options = locations.filter(item => item.selectable || item.id === row.work_location_id)
    .map(item => ({ value: item.id, label: item.name, disabled: !item.selectable }));
  return <Space orientation="vertical">
    <Space wrap><Typography.Text>入职记录 #{row.onboarding_id}</Typography.Text><Button type="link" onClick={() => navigate(`/hr/onboarding/${row.onboarding_id}`)}>查看入职清单</Button></Space>
    <Space wrap>
      <Select aria-label={`入职记录 ${row.onboarding_id} 的工作地点`} placeholder="选择工作地点"
        style={{ minWidth: 220 }} options={options} value={selected} onChange={setSelected} disabled={mutation.pending || !!row.applied_at} />
      <Button type="primary" loading={mutation.pending} disabled={!!row.applied_at || !selected || selected === row.work_location_id}
        onClick={() => {
          if (!selected || mutation.pending) return;
          void mutation.run(() => result(erpApi.PUT('/api/v1/hr/onboarding/{onboarding_id}/work-location', {
            params: { path: { onboarding_id: row.onboarding_id } },
            body: { work_location_id: selected, expected_version: row.version },
          })), onSaved);
        }}>保存地点</Button>
      {row.applied_at ? <Typography.Text>已登记到人员主库</Typography.Text> : (
        <Popconfirm title="将已保存的地点登记到人员主库？" okText="确认登记" cancelText="取消"
          disabled={!row.work_location_id || selected !== row.work_location_id || mutation.pending}
          onConfirm={() => mutation.run(() => result(erpApi.POST('/api/v1/hr/onboarding/{onboarding_id}/work-location/apply', {
            params: { path: { onboarding_id: row.onboarding_id } },
            body: { expected_version: row.version },
          })), onSaved)}>
          <Button disabled={!row.work_location_id || selected !== row.work_location_id || mutation.pending}>登记到人员主库</Button>
        </Popconfirm>
      )}
    </Space>
    {mutation.error && <Alert type="error" title={mutation.error.message} action={<Button onClick={onSaved}>重新读取</Button>} />}
  </Space>;
}

export function OnboardingLocationPanel({ personId, onApplied, navigate }: { personId: number; onApplied: () => void; navigate: (path: string) => void }) {
  const records = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    '/api/v1/hr/people/{person_id}/onboarding-work-locations', { params: { path: { person_id: personId } }, signal },
  )), [personId]), { refreshOnPermissionsChanged: true });
  const locations = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    '/api/v1/organization/work-locations', { signal },
  )), []), { refreshOnPermissionsChanged: true });
  if (!records.data) return <ResourceState error={records.error} reload={records.reload} />;
  if (!records.data.length) return <Alert type="info" title="暂无已关联的办理中入职记录" />;
  if (!locations.data) return <ResourceState error={locations.error} reload={locations.reload} />;
  const options = locations.data.items;
  return <Space orientation="vertical" size="middle">
    {records.data.map(row => <OnboardingLocationRow navigate={navigate} key={`${row.onboarding_id}:${row.version}`} row={row}
      locations={options} onSaved={() => { records.reload(); onApplied(); }} onDenied={records.deny} />)}
  </Space>;
}
