import { useCallback, useState } from 'react';
import { DateInput, EntityListPage, FilterPanel, SummaryCards, clickableRow } from '@mmos/ui';
import { Alert, Input, Select, Table } from 'antd';
import type { Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { approvalPath, hrApi, type ApprovalQuery } from './api';

const typeOptions = ['RESIGNATION', 'PROBATION_CONVERSION', 'POSITION_TRANSFER'] as const;
const feishuOptions = ['PENDING', 'APPROVED', 'REJECTED', 'CANCELED', 'DELETED', 'REVERTED'] as const;
const erpOptions = ['OBSERVED', 'RECEIVED', 'PROCESSING', 'PROCESSED', 'BEFORE_CUTOFF', 'PENDING_APPROVAL', 'FAILED', 'IGNORED_STALE', 'CONFLICT', 'WAITING', 'APPLIED', 'REVIEW_REQUIRED', 'CANCELED', 'COMPENSATION_REQUIRED', 'UNCHANGED'] as const;

export function ApprovalTable({ data, navigate, page = 1, onPage }: { data: Schema['ApprovalDisplayPage']; navigate: (path: string) => void; page?: number; onPage?: (page: number) => void }) {
  return (
    <Table
      bordered
      rowKey="instance_code"
      dataSource={data.items}
      scroll={{ x: 1100 }}
      pagination={{ current: page, pageSize: 20, total: data.count, showSizeChanger: false, onChange: onPage }}
      onRow={row => clickableRow(() => navigate(approvalPath(row.instance_code)))}
      columns={[
        { title: '审批编号', dataIndex: 'serial_number', render: value => value ?? '待读取' },
        { title: '审批类型', dataIndex: 'approval_type', render: value => <EnumTag domain="hrApprovalType" value={value} /> },
        { title: '工号', dataIndex: 'employee_no', render: value => value ?? '未匹配' },
        { title: '姓名', dataIndex: 'person_name', render: value => value ?? '未匹配' },
        { title: '飞书审批状态', dataIndex: 'feishu_status', render: value => <EnumTag domain="feishuApproval" value={value} /> },
        { title: 'ERP同步状态', dataIndex: 'erp_status', render: value => <EnumTag domain="hrExecution" value={value} /> },
        { title: '接收时间', dataIndex: 'received_at', render: formatDateTime },
        { title: '生效时间', dataIndex: 'effective_at', render: formatDateTime },
        { title: '执行说明', dataIndex: 'execution_error', render: value => value || '—' },
      ]}
    />
  );
}
export function ApprovalListPage({ navigate, personId, embedded = false, approvalType, title = '人事审批' }: { navigate: (path: string) => void; personId?: number; embedded?: boolean; approvalType?: ApprovalQuery['approval_type']; title?: string }) {
  const [query, setQuery] = useState<ApprovalQuery>({ q: '', offset: 0, limit: 20 });
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.approvals({ ...query, person_id: personId, ...(approvalType ? { approval_type: approvalType } : {}) }, signal), [query, personId, approvalType]), { refreshOnPermissionsChanged: true });
  const update = (patch: Partial<ApprovalQuery>) => setQuery(value => ({ ...value, offset: 0, ...patch }));
  const filters = <FilterPanel>
    <Input.Search aria-label="搜索审批" placeholder="审批编号、工号或姓名" maxLength={128} onSearch={q => update({ q })} />
    {!approvalType && <Select aria-label="审批类型" placeholder="审批类型" allowClear style={{ minWidth: 140 }} options={typeOptions.map(value => ({ value, label: enumLabel('hrApprovalType', value) }))} onChange={approval_type => update({ approval_type })} />}
    <Select aria-label="飞书审批状态" placeholder="飞书审批状态" allowClear style={{ minWidth: 150 }} options={feishuOptions.map(value => ({ value, label: enumLabel('feishuApproval', value) }))} onChange={feishu_status => update({ feishu_status })} />
    <Select aria-label="ERP同步状态" placeholder="ERP同步状态" allowClear style={{ minWidth: 150 }} options={erpOptions.map(value => ({ value, label: enumLabel('hrExecution', value) }))} onChange={erp_status => update({ erp_status })} />
    <label>接收日期起<DateInput aria-label="接收日期起" value={query.received_from ?? ''} onChange={value => update({ received_from: value || undefined })} /></label>
    <label>接收日期止<DateInput aria-label="接收日期止" value={query.received_to ?? ''} onChange={value => update({ received_to: value || undefined })} /></label>
  </FilterPanel>;
  const content = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <ApprovalTable data={state.data} navigate={navigate} page={(query.offset ?? 0) / 20 + 1} onPage={page => update({ offset: (page - 1) * 20 })} />;
  if (embedded) return <>{filters}{content}</>;
  const stats = state.data?.statistics;
  const summary = <SummaryCards items={[
    { label: '待审批', value: stats?.pending },
    { label: '已通过', value: stats?.approved },
    { label: '待生效', value: stats?.waiting },
    { label: '需关注', value: stats?.needs_attention },
    { label: '仅观察', value: stats?.observed },
  ]} />;
  const notice = <Alert type="info" showIcon
    title="仅观察未产生人事业务变更；事件处理完成也不代表人员异动已生效。"
    description="启用前的观察记录保留查询；自动生效仅核验启用起点后新发起的审批。" />;
  return (
    <EntityListPage
      title={title}
      description="已接收的飞书审批实例；接收日期按北京时间筛选，结束日包含整天。"
      filters={filters}
      summary={summary}
    >
      {notice}
      {content}
    </EntityListPage>
  );
}
