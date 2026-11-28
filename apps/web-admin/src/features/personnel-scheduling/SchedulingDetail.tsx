import { useCallback, useEffect, useRef } from 'react';
import { Alert, Button, Descriptions, Space } from 'antd';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { ReconciliationEvidence } from './ReconciliationPanel';
import { schedulingApi, type Query, type Row } from './api';
import { label } from './labels';
import { displayActions } from './access';
const outputStatus = {
  NEEDS_VERIFICATION: '待核实，当前可见范围内没有有效出勤证据',
  TARGET_ATTENDANCE: '目标项目有有效出勤',
  PROJECT_DIFFERENCE: '实际出勤项目与计划有差异，待核实',
  ACTUAL_ATTENDANCE: '有实际出勤，目标归属待核实',
};
export function SchedulingDetail({
  query,
  rowKey,
  navigate,
  canReadPerson,
  act,
  onDenied,
}: {
  query: Query;
  rowKey: string;
  navigate: (p: string) => void;
  canReadPerson: boolean;
  onDenied: (error: Error) => void;
  act: (a: string, rows: Row[]) => void;
}) {
  const scope = useRef({ view: query.view, project_id: query.project_id, case_id: query.case_id, arrangement_id: query.arrangement_id });
  const state = useResource(
    useCallback((signal) => schedulingApi.rows({ ...scope.current, row_key: rowKey }, signal), [rowKey]),
    { refreshOnPermissionsChanged: true },
  );
  useEffect(() => {
    if (state.error && 'status' in state.error && [401, 403].includes(Number(state.error.status))) onDenied(state.error);
  }, [state.error, onDenied]);
  const record = state.data?.items[0];
  if (!record)
    return (
      <ResourceState
        error={state.error ?? (state.data ? new Error('记录已更新，请刷新列表。') : undefined)}
        reload={state.reload}
      />
    );
  return (
    <>
      {record.overdue && (
        <Alert
          type="warning"
          title="短期使用已到期待归还：到期不会自动结束，须由借入 PM 或其项目 PA 归还，归还前此人继续被占用。"
        />
      )}
      <Descriptions
        column={1}
        items={[
          ['人员', record.name],
          ['员工编号', record.employee_no],
          ['项目', record.project_name],
          ['业务编号', record.case_id ?? record.arrangement_id ?? record.person_id],
          ['所属或办理 PM', record.manager_name],
          [
            query.view === 'roster' ? '预计释放' : '状态',
            query.view === 'history' && record.status === 'PENDING' ? '待投递' : label(record.status) || '—',
          ],
          ...(query.view === 'history' ? [['实际办理人', record.actor_name], ['授权人', record.authorizer_name], ['本人投递次数', record.delivery_attempts ?? '—']] : []),
          ['开始日期', record.starts_on],
          ['截止日期', record.ends_on],
        ].map(([k, v]) => ({ key: String(k), label: k, children: v ?? '—' }))}
      />
      {record.output_check && (
        <p>
          生效日出勤核实 · {record.output_check.work_date} · {outputStatus[record.output_check.status]}
          {record.output_check.projects.length > 0 && (
            <> · 实际项目 {record.output_check.projects.map((p) => p.name).join('、')}</>
          )}
        </p>
      )}
      {record.kind === 'CASE' && <ReconciliationEvidence row={record} />}
      {!!record.timeline?.length && (
        <>
          <h3>办理记录</h3>
          {record.timeline.map((entry, i) => (
            <section key={i}>
              <strong>{label(entry.action)}</strong>
              <p>
                {entry.actor_name} · {entry.recorded_at}
              </p>
              <Descriptions
                column={1}
                size="small"
                items={Object.entries(entry.after).map(([key, value]) => ({
                  key,
                  label: label(key),
                  children: [entry.before[key], value].filter(Boolean).map(label).join(' → '),
                }))}
              />
            </section>
          ))}
        </>
      )}
      <Space wrap>
        {canReadPerson && record.person_id && (
          <Button onClick={() => navigate(`/people/${record.person_id}`)}>人员主库详情</Button>
        )}
        {displayActions(record.actions, query.view).map((a) => (
          <Button key={a} onClick={() => act(a, [record])}>
            {label(a)}
          </Button>
        ))}
      </Space>
    </>
  );
}
