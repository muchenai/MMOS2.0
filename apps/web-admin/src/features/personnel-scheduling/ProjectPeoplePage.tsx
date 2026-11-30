import { useState } from 'react';
import { Tabs } from 'antd';
import { PersonnelLists, type RequestTodo } from './PersonnelLists';
import type { View } from './api';
import { useLocationSearch, useSchedulingWorkspace } from './useSchedulingWorkspace';
import { WorkspaceFrame } from './WorkspaceFrame';

type Props = { navigate: (path: string) => void; canReadPerson?: boolean };
type PeopleView = Extract<View, 'roster' | 'requests' | 'rests' | 'cases' | 'history'>;
const linkedViews: PeopleView[] = ['requests', 'rests', 'history'];
const requestTodos: RequestTodo[] = ['confirm', 'return'];

/** 在项人员：本人项目的人员列表，以及申请、调休、补办和日志等共用记录。 */
export default function ProjectPeoplePage(props: Props) {
  const search = useLocationSearch();
  return <ProjectPeople key={search} {...props} search={search} />;
}

function ProjectPeople({ navigate, canReadPerson = false, search }: Props & { search: string }) {
  const params = new URLSearchParams(search);
  const arrangementId = Number(params.get('arrangement_id')) || undefined,
    caseId = Number(params.get('case_id')) || undefined;
  const linked = params.get('view');
  const todo = requestTodos.find((t) => t === params.get('todo'));
  const [view, setView] = useState<PeopleView>(
    caseId || linked === 'cases'
      ? 'cases'
      : arrangementId
        ? linked === 'rests'
          ? 'rests'
          : 'requests'
        : (linkedViews.find((v) => v === linked) ?? 'roster'),
  );
  const ws = useSchedulingWorkspace(navigate);
  const changeView = (v: PeopleView) => {
    setView(v);
    ws.setOperation(null);
    if (caseId || arrangementId) ws.go(window.location.pathname + (v !== 'roster' ? `?view=${v}` : ''));
  };
  return (
    <WorkspaceFrame ws={ws}>
      <Tabs
        activeKey={view}
        onChange={(v) => changeView(v as PeopleView)}
        items={[
          { key: 'roster', label: '人员列表' },
          { key: 'requests', label: '申请记录' },
          { key: 'rests', label: '调休记录' },
          { key: 'cases', label: ws.reviews ? '产出核实与补办 · 待处理' : '产出核实与补办' },
          { key: 'history', label: '通知与日志' },
        ]}
      />
      <PersonnelLists
        key={`${view}:${ws.permissionsRevision}`}
        workspaceReady={!!ws.state.data}
        revision={ws.revision}
        view={view}
        projects={ws.projects}
        navigate={ws.go}
        open={ws.setOperation}
        onDenied={ws.deny}
        initialProject={Number(params.get('project_id')) || undefined}
        arrangementId={arrangementId}
        caseId={caseId}
        initialTodo={todo}
        canReadPerson={canReadPerson}
      />
    </WorkspaceFrame>
  );
}
