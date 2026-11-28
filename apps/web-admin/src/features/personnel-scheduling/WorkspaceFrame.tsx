import type { ReactNode } from 'react';
import { Alert } from 'antd';
import { ResourceState } from '../projects/ResourceState';
import { SchedulingActionModal } from './SchedulingActionModal';
import { label } from './labels';
import type { SchedulingWorkspace } from './useSchedulingWorkspace';
import './personnel-scheduling.css';

/** 两个页面共用的外框：加载与错误态、逐人办理结果和办理弹窗。页签须是 section 的直接子元素。 */
export function WorkspaceFrame({ ws, children }: { ws: SchedulingWorkspace; children: ReactNode }) {
  const { state, outcomes } = ws;
  if (state.error) return <ResourceState error={state.error} reload={state.reload} />;
  return (
    <>
      {!state.data && <ResourceState reload={state.reload} />}
      <section className="ps-workspace" hidden={!state.data}>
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
      </section>
    </>
  );
}
