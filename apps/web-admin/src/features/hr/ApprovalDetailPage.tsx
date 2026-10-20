import { useCallback } from 'react';
import { ObjectDetailPage } from '@mmos/ui';
import { Alert, Button, Descriptions, Space, Table, Typography } from 'antd';
import type { Capabilities } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { hrApi } from './api';
import { canReadChanges } from './permissions';
import { approvalSectionForType } from './approvalSections';

export function ApprovalDetailPage({ instanceCode, capabilities, navigate }: { instanceCode: string; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.approval(instanceCode, signal), [instanceCode]), { refreshOnPermissionsChanged: true });
  const row = state.data;
  return <div className="hr-detail-page"><ObjectDetailPage title="人事审批详情" actions={<Button onClick={() => navigate(row ? approvalSectionForType(row.approval_type)?.path ?? '/hr-approvals' : '/hr-approvals')}>返回审批列表</Button>}>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {row.erp_status === 'OBSERVED' && <Alert type="info" showIcon title="仅观察未产生人事业务变更。" />}
      {row.erp_status === 'PROCESSED' && <Alert type="info" showIcon title="事件处理完成不代表人员异动已生效，请以真实异动结果为准。" />}
      {row.metadata_status !== 'READ' && <Alert type={row.metadata_status === 'FAILED' ? 'warning' : 'info'} showIcon title={row.metadata_status === 'FAILED' ? '审批展示资料读取失败' : '审批展示资料待读取'} description={row.metadata_error_code || '审批编号、人员和生效信息尚未完整读取。'} />}
      <Descriptions bordered column={{ xs: 1, md: 2 }} items={[
        { key: 'serial', label: '审批编号', children: row.serial_number ?? '待读取' }, { key: 'type', label: '审批类型', children: <EnumTag domain="hrApprovalType" value={row.approval_type} /> },
        { key: 'employee', label: '工号', children: row.employee_no ?? '未匹配' }, { key: 'person', label: '姓名', children: row.person_id ? <Button type="link" onClick={() => navigate(`/people/${row.person_id}`)}>{row.person_name ?? '未匹配'}</Button> : '未匹配' },
        { key: 'feishu', label: '飞书审批状态', children: <EnumTag domain="feishuApproval" value={row.feishu_status} /> }, { key: 'erp', label: 'ERP同步状态', children: <EnumTag domain="hrExecution" value={row.erp_status} /> },
        { key: 'metadata', label: '展示资料', children: <EnumTag domain="approvalMetadata" value={row.metadata_status} /> },
        { key: 'received', label: '接收时间', children: formatDateTime(row.received_at) }, { key: 'effective', label: '生效时间', children: formatDateTime(row.effective_at) },
        { key: 'department', label: '目标部门', children: row.target.department_name ?? '未匹配' }, { key: 'position', label: '目标职位', children: row.target.position_name ?? '未匹配' },
      ]} />
      {row.unprocessed_reason && <Alert type="warning" showIcon title="未处理原因" description={row.unprocessed_reason} />}
      {canReadChanges(capabilities) && <><Typography.Title level={2}>关联人事异动</Typography.Title><Space wrap>{row.personnel_change_ids.length ? row.personnel_change_ids.map(id => <Button key={id} type="link" onClick={() => navigate(`/personnel-changes/${id}`)}>异动 #{id}</Button>) : '暂无可见人事异动'}</Space></>}
      <Typography.Title level={2}>事件时间线</Typography.Title>
      <Table bordered rowKey="id" dataSource={row.timeline} pagination={false} scroll={{ x: 760 }} columns={[
        { title: '事件版本', dataIndex: 'event_version' }, { title: '飞书审批状态', dataIndex: 'feishu_status', render: value => <EnumTag domain="feishuApproval" value={value} /> },
        { title: 'ERP接收处理状态', dataIndex: 'erp_status', render: value => <EnumTag domain="hrExecution" value={value} /> },
        { title: '事件时间', dataIndex: 'occurred_at', render: formatDateTime }, { title: '接收时间', dataIndex: 'received_at', render: formatDateTime }, { title: '接收方式', dataIndex: 'transport' },
      ]} />
    </>}
  </ObjectDetailPage></div>;
}
