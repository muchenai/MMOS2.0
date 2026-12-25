import { useCallback, useState } from 'react';
import { Table } from 'antd';
import { usePersonLinkResource } from './hooks';
import { ResourceState } from '../projects/ResourceState';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { personLinksApi } from './api';
import { PersonLinkBoundary } from './access';
import { linkHistoryAction, linkHistoryResult, profileLabel } from './presentation';

export function PersonLinkHistory({ personId }: { personId: number }) { return <PersonLinkBoundary><History personId={personId} /></PersonLinkBoundary>; }
function History({ personId }: { personId: number }) {
  const [page, setPage] = useState(1);
  const state = usePersonLinkResource(useCallback((signal: AbortSignal) => personLinksApi.history(personId, (page - 1) * 20, signal), [personId, page]));
  return !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table rowKey="id" dataSource={state.data.items} scroll={{ x: 600 }} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: '时间', dataIndex: 'created_at', render: formatDateTime },
    { title: '动作', dataIndex: 'action', render: linkHistoryAction },
    { title: '身份', render: (_, row) => row.summary.profile.map(profile => profileLabel[profile]).join('、') },
    { title: '结果', render: (_, row) => linkHistoryResult(row.summary.result, row.summary.error_code) },
    { title: '批次', render: (_, row) => row.summary.batch },
  ]} />;
}
