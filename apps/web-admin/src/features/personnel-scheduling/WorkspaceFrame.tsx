import type { ReactNode } from 'react';
import { Alert } from 'antd';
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
  const unavailable = !state.data || !!state.error;
  const status = <ResourceState error={state.error} reload={state.reload} />;
  if (state.error && !navigation) return status;
  return (
    <>
      {!navigation && !state.data && status}
      <section className="ps-workspace" hidden={!state.data && !navigation}>
        {navigation}
        {navigation && unavailable && status}
        {!state.error && (
          <div hidden={!state.data} className="ps-workspace-body">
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
