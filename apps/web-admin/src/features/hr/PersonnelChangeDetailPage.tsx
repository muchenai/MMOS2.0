import { useCallback, useState } from 'react';
import { ClampedCellText, ObjectDetailPage } from '@mmos/ui';
import { Alert, Button, Descriptions, Input, Modal, Space, Table, Typography } from 'antd';
import type { Capabilities, Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { approvalPath, hrApi } from './api';
import { canReadApprovals, canReleasePastChange } from './permissions';
import { useReturnOrigin } from '../../shared/navigation/pilotNavigation';

const fields: { key: keyof Schema['PersonnelChangeSummary']; label: string }[] = [
  { key: 'company_name', label: '公司' },
  { key: 'department_name', label: '部门' },
  { key: 'position_name', label: '职位' },
  { key: 'work_location_name', label: '工作地点' },
  { key: 'manager_name', label: '主管' },
  { key: 'employment_status', label: '在职状态' },
  { key: 'conversion_date', label: '转正日期' },
];
export function PersonnelChangeDetailPage({ id, capabilities, navigate }: { id: number; capabilities: Capabilities; navigate: (path: string) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.change(id, signal), [id]), { refreshOnPermissionsChanged: true });
  const [releasing, setReleasing] = useState(false);
  const row = state.data;
  const canRelease = !!row?.can_release && canReleasePastChange(capabilities, row.change_type);
  const sourceApproval = row?.source_instance_code && canReadApprovals(capabilities)
    ? approvalPath(row.source_instance_code)
    : null;
  const origin = useReturnOrigin(`personnel-change:${id}`);
  const back = origin?.pathname === '/personnel-changes'
    ? { label: '返回人事变动', onClick: () => navigate(origin.path) }
    : origin && /^\/people\/[1-9]\d*$/.test(origin.pathname)
      ? { label: '返回人员详情', onClick: () => navigate(origin.path) }
      : origin && origin.pathname.startsWith('/hr-approvals/')
        ? { label: '返回来源审批', onClick: () => navigate(origin.path) }
        : sourceApproval
          ? { label: '返回来源审批', onClick: () => navigate(sourceApproval) }
          : { label: row ? '返回人员详情' : '返回人员主库', onClick: () => navigate(row ? `/people/${row.person_id}` : '/people') };
  const missingText = row?.status === 'WAITING' ? '待生效时确认' : '历史未采集';
  const display = (key: keyof Schema['PersonnelChangeSummary'], value: string | number | null) => value === null ? missingText : key === 'employment_status' ? enumLabel('employment', String(value)) : key === 'probation_status' ? enumLabel('probation', String(value)) : value;
  return (
    <div className="hr-detail-page">
      <ObjectDetailPage
        title="人事异动详情"
        back={back}
        status={row && <EnumTag domain="hrExecution" value={row.status} />}
      >
        {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
          <Descriptions
            bordered
            column={{ xs: 1, md: 2 }}
            styles={{ label: { width: 144, minWidth: 144 } }}
            items={[
              { key: 'id', label: '异动编号', children: row.id },
              { key: 'type', label: '异动类型', children: <EnumTag domain="hrApprovalType" value={row.change_type} /> },
              {
                key: 'person',
                label: '人员',
                children: (
                  <Button
                    type="link"
                    style={{ whiteSpace: 'normal', height: 'auto', textAlign: 'start' }}
                    onClick={() => navigate(`/people/${row.person_id}`)}
                  >
                    {row.employee_no ?? '未匹配'} · {row.person_name}
                  </Button>
                ),
              },
              { key: 'effective', label: '生效时间', children: formatDateTime(row.effective_at) },
              { key: 'applied', label: '实际执行时间', children: formatDateTime(row.applied_at) },
              { key: 'created', label: '创建时间', children: formatDateTime(row.created_at) },
            ]}
          />
          {!row.result_available && (
            row.status === 'WAITING'
              ? <Alert type="info" showIcon title="该异动尚未到生效时间（待生效）" description="下表展示当前在职信息与预计变更结果，最终记录将在生效时间自动确认。" />
              : <Alert type="info" showIcon title="尚无完整执行结果；未采集的历史信息不作推断。" />
          )}
          {row.unprocessed_reason && (
            <Alert type="warning" showIcon title="未处理原因" description={row.unprocessed_reason} />
          )}
          {canRelease && (
            <Space orientation="vertical" style={{ width: '100%' }}>
              <Alert
                type="info"
                showIcon
                title="该异动在接入启用前已获批，生效日早于系统启用时间"
                description="核对审批与人事事实后可确认放行；放行按获批日期立即执行，并保留放行依据。"
              />
              <Button type="primary" onClick={() => setReleasing(true)}>确认放行</Button>
            </Space>
          )}
          <Typography.Title level={2}>变更前后</Typography.Title>
          <Table
            bordered
            tableLayout="fixed"
            rowKey="key"
            pagination={false}
            scroll={{ x: 640 }}
            dataSource={fields.map(field => ({
              ...field,
              before: display(field.key, row.before[field.key] ?? null),
              after: display(field.key, row.after[field.key] ?? null),
            }))}
            columns={[
              { title: '项目', dataIndex: 'label', width: 140 },
              { title: '变更前', dataIndex: 'before', width: 250, render: (value: string | number) => <ClampedCellText text={value} /> },
              { title: '变更后', dataIndex: 'after', width: 250, render: (value: string | number) => <ClampedCellText text={value} /> },
            ]}
          />
        </>}
      </ObjectDetailPage>
      {row && releasing && (
        <ReleaseChangeDialog
          id={row.id}
          close={() => setReleasing(false)}
          saved={() => { setReleasing(false); state.reload(); }}
        />
      )}
    </div>
  );
}

function ReleaseChangeDialog({ id, close, saved }: { id: number; close: () => void; saved: () => void }) {
  const [reason, setReason] = useState('');
  const release = useMutation();
  return (
    <Modal
      open
      title="确认放行历史异动"
      okText="确认放行"
      confirmLoading={release.pending}
      okButtonProps={{ disabled: !reason.trim() }}
      onCancel={() => { if (!release.pending) close(); }}
      onOk={() => void release.run(() => hrApi.releaseChange(id, reason.trim()), saved)}
    >
      <Space orientation="vertical" style={{ width: '100%' }}>
        <Alert
          type="info"
          title="放行后按获批日期立即执行"
          description="如该日期之后已有新的任职记录，系统会保留现有记录并转人工核实，不会倒改历史任职段。"
        />
        {release.error && <Alert type="error" title={release.error.message} />}
        <label htmlFor="release-reason">放行依据</label>
        <Input.TextArea id="release-reason" maxLength={1000} value={reason} onChange={event => setReason(event.target.value)} />
      </Space>
    </Modal>
  );
}
