import { useCallback } from 'react';
import { ObjectDetailPage } from '@mmos/ui';
import { Alert, Button, Descriptions, Table, Typography } from 'antd';
import type { Capabilities, Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { approvalPath, hrApi } from './api';
import { canReadApprovals } from './permissions';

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
  const row = state.data;
  const sourceApproval = row?.source_instance_code && canReadApprovals(capabilities)
    ? approvalPath(row.source_instance_code)
    : null;
  const back = sourceApproval
    ? { label: '返回来源审批', onClick: () => navigate(sourceApproval) }
    : { label: row ? '返回人员详情' : '返回人员主库', onClick: () => navigate(row ? `/people/${row.person_id}` : '/people') };
  const display = (key: keyof Schema['PersonnelChangeSummary'], value: string | number | null) => value === null ? '历史未采集' : key === 'employment_status' ? enumLabel('employment', String(value)) : value;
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
            <Alert type="info" showIcon title="尚无完整执行结果；未采集的历史信息不作推断。" />
          )}
          {row.unprocessed_reason && (
            <Alert type="warning" showIcon title="未处理原因" description={row.unprocessed_reason} />
          )}
          <Typography.Title level={2}>变更前后</Typography.Title>
          <Table
            bordered
            rowKey="key"
            pagination={false}
            dataSource={fields.map(field => ({
              ...field,
              before: display(field.key, row.before[field.key] ?? null),
              after: display(field.key, row.after[field.key] ?? null),
            }))}
            columns={[
              { title: '项目', dataIndex: 'label' },
              { title: '变更前', dataIndex: 'before' },
              { title: '变更后', dataIndex: 'after' },
            ]}
          />
        </>}
      </ObjectDetailPage>
    </div>
  );
}
