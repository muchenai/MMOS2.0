import { useCallback, useState } from 'react';
import { FilterPanel, clickableRow } from '@mmos/ui';
import { Button, Input, Select, Table } from 'antd';
import type { Capabilities } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { approvalPath, hrApi, type ChangeQuery } from './api';
import { canReadApprovals } from './permissions';

export function PersonnelChangesPage({ navigate, capabilities, personId }: { navigate: (path: string) => void; capabilities: Capabilities; personId: number }) {
  const [query, setQuery] = useState<ChangeQuery>({ q: '', offset: 0, limit: 20 });
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.changes({ ...query, person_id: personId }, signal), [query, personId]), { refreshOnPermissionsChanged: true });
  const update = (patch: Partial<ChangeQuery>) => setQuery(value => ({ ...value, offset: 0, ...patch }));
  const filters = <FilterPanel><Input.Search aria-label="搜索人事异动" placeholder="工号或姓名" maxLength={128} onSearch={q => update({ q })} />
    <Select aria-label="异动类型" placeholder="异动类型" allowClear style={{ minWidth: 140 }} options={(['RESIGNATION', 'PROBATION_CONVERSION', 'POSITION_TRANSFER', 'WORK_LOCATION_CHANGE', 'ASSIGNMENT'] as const).map(value => ({ value, label: enumLabel('hrApprovalType', value) }))} onChange={change_type => update({ change_type })} />
    <Select aria-label="异动状态" placeholder="异动状态" allowClear style={{ minWidth: 140 }} options={(['WAITING', 'APPLIED', 'REVIEW_REQUIRED', 'CONFLICT', 'CANCELED', 'COMPENSATION_REQUIRED', 'UNCHANGED'] as const).map(value => ({ value, label: enumLabel('hrExecution', value) }))} onChange={status => update({ status })} />
  </FilterPanel>;
  const content = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table sticky bordered rowKey="id" dataSource={state.data.items} scroll={{ x: 1020 }} onRow={row => clickableRow(() => navigate(`/personnel-changes/${row.id}`))} pagination={{ current: (query.offset ?? 0) / 20 + 1, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: page => update({ offset: (page - 1) * 20 }) }} columns={[
    { title: '异动编号', dataIndex: 'id', width: 96 }, { title: '工号', dataIndex: 'employee_no', width: 172, onCell: () => ({ style: { whiteSpace: 'nowrap' } }), render: value => value ?? '未匹配' }, { title: '姓名', dataIndex: 'person_name', width: 96 },
    { title: '类型', dataIndex: 'change_type', width: 124, render: value => <EnumTag domain="hrApprovalType" value={value} /> }, { title: '状态', dataIndex: 'status', width: 116, render: value => <EnumTag domain="hrExecution" value={value} /> },
    { title: '生效时间', dataIndex: 'effective_at', width: 152, render: formatDateTime }, { title: '实际执行时间', dataIndex: 'applied_at', width: 152, render: formatDateTime },
    ...(canReadApprovals(capabilities) ? [{ title: '来源审批', dataIndex: 'source_instance_code', width: 104, render: (code: string | null) => code ? <Button type="link" onClick={() => navigate(approvalPath(code))}>来源审批</Button> : '—' }] : []),
  ]} />;
  return <>{filters}{content}</>;
}
