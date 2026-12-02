import type { ReactNode } from 'react';
import { Alert, Button } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { SchedulingActionModal } from './SchedulingActionModal';
import { label } from './labels';
import type { SchedulingWorkspace } from './useSchedulingWorkspace';
import './personnel-scheduling.css';

/** 两个页面共用的外框：加载与错误态、逐人办理结果和办理弹窗。独立名册入口在调配加载或出错时仍可用。 */
export function WorkspaceFrame({ ws, children, navigation }: {
  ws: SchedulingWorkspace;
  children: ReactNode;
  navigation?: ReactNode;
}) {
  const { state, outcomes } = ws;
  const hasData = !!state.data;
  const status = <ResourceState error={state.error} reload={state.reload} />;
  if (state.error && !hasData && !navigation) return status;
  return (
    <>
      {!navigation && !hasData && status}
      <section className="ps-workspace" hidden={!hasData && !navigation}>
        {navigation}
        {navigation && !hasData && status}
        {hasData && state.error && (
          <Alert
            className="ps-refresh-banner"
            type="error"
            showIcon
            title={state.error.message}
            description={
              state.loadedAt
                ? `已保留上次成功数据，数据截至 ${formatDateTime(state.loadedAt.toISOString())}`
                : '已保留上次成功数据，请重试。'
            }
            action={<Button size="small" onClick={state.reload}>重试</Button>}
          />
        )}
        {(hasData || !state.error) && (
          <div hidden={!hasData} className="ps-workspace-body">
            {!!outcomes.length && (
              <Alert
                className="ps-outcomes"
                type={outcomes.some((r) => r.result.status !== 'SUCCEEDED') ? 'warning' : 'success'}
                title="逐人办理结果"
                closable
                onClose={() => ws.setOutcomes([])}
                description={
                  <ul>
                    {outcomes.map(({ name, result: r }) => (
                      <li key={r.person_id}>
                        {name} · {label(r.status)}
                        {r.error_code && ` · ${label(r.error_code)}`}
                        {r.conflict &&
                          `（冲突安排：${label(r.conflict.kind)} · ${r.conflict.project_name} · ${[r.conflict.starts_on, r.conflict.ends_on].filter(Boolean).join(' 至 ')}）`}
                      </li>
                    ))}
                  </ul>
                }
              />
            )}
            {children}
            {ws.operation && (
              <SchedulingActionModal
                projects={ws.projects}
                operation={ws.operation}
                close={() => ws.setOperation(null)}
                saved={ws.saved}
                deny={ws.deny}
              />
            )}
          </div>
        )}
      </section>
    </>
  );
}
