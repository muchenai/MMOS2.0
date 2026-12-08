import { useCallback } from 'react';
import { FilterPanel, clickableRow } from '@mmos/ui';
import { Button, Select, Table } from 'antd';
import type { Capabilities } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedEntityState, usePersistedState } from '../../shared/navigation/usePersistedState';
import { approvalPath, hrApi, type ChangeQuery } from './api';
import { canReadApprovals } from './permissions';

const DEFAULT_CHANGE_QUERY: ChangeQuery = { q: '', offset: 0, limit: 20 };

function normalizeChangeQuery(raw: unknown, fallback: ChangeQuery): ChangeQuery {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<ChangeQuery>;
  const limit = typeof candidate.limit === 'number' && Number.isInteger(candidate.limit) && candidate.limit > 0 ? candidate.limit : 20;
  const offset = typeof candidate.offset === 'number' && Number.isInteger(candidate.offset) && candidate.offset >= 0 ? candidate.offset : 0;
  const next: ChangeQuery = {
    q: typeof candidate.q === 'string' ? candidate.q : '',
    offset,
    limit,
  };
  if (typeof candidate.change_type === 'string') next.change_type = candidate.change_type;
  if (typeof candidate.status === 'string') next.status = candidate.status;
  return next;
}

export function PersonnelChangesPage({
  navigate,
  capabilities,
  personId,
  embedded = false,
}: {
  navigate: (path: string) => void;
  capabilities: Capabilities;
  personId: number;
  embedded?: boolean;
}) {
  const [standaloneQuery, setStandaloneQuery] = usePersistedState<ChangeQuery>(
    'hr.personnelChanges',
    DEFAULT_CHANGE_QUERY,
    { enabled: !embedded, normalize: normalizeChangeQuery },
  );
  const [embeddedQuery, setEmbeddedQuery] = usePersistedEntityState<ChangeQuery>(
    'detail.person.changes',
    personId,
    DEFAULT_CHANGE_QUERY,
    { enabled: embedded, normalize: normalizeChangeQuery },
  );
  const query = embedded ? embeddedQuery : standaloneQuery;
  const setQuery = embedded ? setEmbeddedQuery : setStandaloneQuery;
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.changes({ ...query, person_id: personId }, signal), [query, personId]), { refreshOnPermissionsChanged: true });
  const currentPage = Math.floor((query.offset ?? 0) / 20) + 1;
  const handleClampPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setQuery(value => ((value.offset ?? 0) === nextOffset ? value : { ...value, offset: nextOffset }));
  }, [setQuery]);
  useClampPage(state.data?.count, currentPage, 20, handleClampPage);
  const update = (patch: Partial<ChangeQuery>) => setQuery(value => ({ ...value, offset: 0, ...patch }));
  const hasFilters = Boolean(query.q || query.change_type || query.status);
  const filters = <FilterPanel onClear={hasFilters ? () => setQuery(DEFAULT_CHANGE_QUERY) : undefined}>
    <ControlledSearchInput
      aria-label="搜索人事异动"
      placeholder="工号或姓名"
      maxLength={128}
      value={query.q ?? ''}
      submitOnEmptyChange
      onSearch={q => update({ q })}
    />
    <Select aria-label="异动类型" placeholder="异动类型" value={query.change_type} allowClear style={{ minWidth: 140 }} options={(['RESIGNATION', 'PROBATION_CONVERSION', 'POSITION_TRANSFER', 'WORK_LOCATION_CHANGE', 'ASSIGNMENT'] as const).map(value => ({ value, label: enumLabel('hrApprovalType', value) }))} onChange={change_type => update({ change_type })} />
    <Select aria-label="异动状态" placeholder="异动状态" value={query.status} allowClear style={{ minWidth: 140 }} options={(['WAITING', 'APPLIED', 'REVIEW_REQUIRED', 'CONFLICT', 'CANCELED', 'COMPENSATION_REQUIRED', 'UNCHANGED'] as const).map(value => ({ value, label: enumLabel('hrExecution', value) }))} onChange={status => update({ status })} />
  </FilterPanel>;
  const content = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table sticky bordered rowKey="id" dataSource={state.data.items} scroll={{ x: 1020 }} onRow={row => clickableRow(() => navigate(`/personnel-changes/${row.id}`))} pagination={{ current: currentPage, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: page => update({ offset: (page - 1) * 20 }) }} columns={[
    { title: '异动编号', dataIndex: 'id', width: 96 }, { title: '工号', dataIndex: 'employee_no', width: 172, onCell: () => ({ style: { whiteSpace: 'nowrap' } }), render: value => value ?? '未匹配' }, { title: '姓名', dataIndex: 'person_name', width: 96 },
    { title: '类型', dataIndex: 'change_type', width: 124, render: value => <EnumTag domain="hrApprovalType" value={value} /> }, { title: '状态', dataIndex: 'status', width: 116, render: value => <EnumTag domain="hrExecution" value={value} /> },
    { title: '生效时间', dataIndex: 'effective_at', width: 152, render: formatDateTime }, { title: '实际执行时间', dataIndex: 'applied_at', width: 152, render: formatDateTime },
    ...(canReadApprovals(capabilities) ? [{ title: '来源审批', dataIndex: 'source_instance_code', width: 104, render: (code: string | null) => code ? <Button type="link" onClick={() => navigate(approvalPath(code))}>来源审批</Button> : '—' }] : []),
  ]} />;
  return <>{filters}{content}</>;
}
