import { lazy, Suspense, useEffect, type ReactNode } from 'react';
import { Tabs } from 'antd';
import { PageState } from '@mmos/ui';
import { PersonnelLists, type RequestTodo } from './PersonnelLists';
import type { View } from './api';
import { useLocationSearch, useSchedulingWorkspace } from './useSchedulingWorkspace';
import { WorkspaceFrame } from './WorkspaceFrame';

const ProjectPersonnelSummary = lazy(() => import('../projects/ProjectPersonnelSummary'));
type Props = {
  navigate: (path: string) => void;
  canReadSchedule: boolean;
  canViewDirectory: boolean;
  canReadPerson?: boolean;
};
type ScheduleView = Extract<View, 'roster' | 'requests' | 'rests' | 'cases' | 'history'>;
type SchedulePanelProps = {
  view: ScheduleView;
  tabs: (reviews?: number) => ReactNode;
  hasDirectory: boolean;
  navigate: Props['navigate'];
  canReadPerson: boolean;
  search: string;
  projectId?: number;
  arrangementId?: number;
  caseId?: number;
  todo?: RequestTodo;
};

const recordViews: ScheduleView[] = ['requests', 'rests', 'cases', 'history'];
const requestTodos: RequestTodo[] = ['confirm', 'return'];

/** 名册和调配有独立的授权及数据源，只有当前选中的业务视图会发起查询。 */
export default function ProjectPeoplePage({ navigate, canReadSchedule, canViewDirectory, canReadPerson }: Props) {
  const search = useLocationSearch();
  const params = new URLSearchParams(search);
  const arrangementId = Number(params.get('arrangement_id')) || undefined;
  const caseId = Number(params.get('case_id')) || undefined;
  const projectId = Number(params.get('project_id')) || undefined;
  const linked = params.get('view');
  const todo = requestTodos.find((t) => t === params.get('todo'));
  const record = recordViews.find((v) => v === linked);
  let view: ScheduleView | 'directory';
  if (caseId || linked === 'cases') view = 'cases';
  else if (arrangementId) view = linked === 'rests' ? 'rests' : 'requests';
  else if (linked === 'directory') view = 'directory';
  else if (record) view = record;
  else if (linked === 'roster' || projectId || todo || canReadSchedule) view = 'roster';
  else view = 'directory';

  if (view === 'directory' ? !canViewDirectory : !canReadSchedule) return <PageState state="forbidden" />;

  const changeTab = (key: string) => {
    const path = key === 'roster' ? '/project-people' : '/project-people?view=' + key;
    navigate(path);
    if (window.location.pathname + window.location.search === path) window.dispatchEvent(new PopStateEvent('popstate'));
  };
  const tabs = (reviews = 0) => (
    <Tabs activeKey={view} onChange={changeTab} items={[
      ...(canReadSchedule ? [{ key: 'roster', label: '人员调配' }] : []),
      ...(canViewDirectory ? [{ key: 'directory', label: '项目人员名册' }] : []),
      ...(canReadSchedule ? [
        { key: 'requests', label: '申请记录' }, { key: 'rests', label: '调休记录' },
        { key: 'cases', label: reviews ? '产出核实与补办 · 待处理' : '产出核实与补办' },
        { key: 'history', label: '通知与日志' },
      ] : []),
    ]} />
  );
  if (view === 'directory') return (
    <section className="ps-directory-page">
      {tabs()}
      <Suspense fallback={<PageState state="loading" />}>
        <ProjectPersonnelSummary navigate={navigate} />
      </Suspense>
    </section>
  );
  return (
    <SchedulePanel
      key={caseId || arrangementId ? search : undefined}
      search={search}
      view={view}
      tabs={tabs}
      hasDirectory={canViewDirectory}
      navigate={navigate}
      canReadPerson={canReadPerson ?? false}
      projectId={projectId}
      arrangementId={arrangementId}
      caseId={caseId}
      todo={todo}
    />
  );
}

function SchedulePanel({
  search, view, tabs, hasDirectory, navigate, canReadPerson, projectId, arrangementId, caseId, todo,
}: SchedulePanelProps) {
  const ws = useSchedulingWorkspace(navigate);
  const { setOperation } = ws;
  useEffect(() => setOperation(null), [view, setOperation]);
  const navigation = tabs(ws.reviews);
  const showSummary =
    !!ws.state.data &&
    (ws.projects.length > 0 || ws.todoConfirm > 0 || ws.returns > 0 || ws.backfill > 0 || (ws.reviews ?? 0) > 0);
  return (
    <WorkspaceFrame ws={ws} navigation={hasDirectory ? navigation : undefined}>
      {!hasDirectory && navigation}
      {showSummary && (
        <div className="ps-summary-strip" role="region" aria-label="人员调配待办汇总">
          <button
            type="button"
            className="ps-summary-card"
            onClick={() => ws.go('/project-people?view=requests&todo=confirm')}
          >
            <span className="ps-summary-card-label">待我确认</span>
            <strong>{ws.todoConfirm} 项</strong>
          </button>
          <button
            type="button"
            className="ps-summary-card"
            onClick={() => ws.go('/project-people?view=requests&todo=return')}
          >
            <span className="ps-summary-card-label">短期使用待归还</span>
            <strong>{ws.returns} 项</strong>
          </button>
          <button
            type="button"
            className="ps-summary-card"
            onClick={() => ws.go('/project-people?view=cases')}
          >
            <span className="ps-summary-card-label">实际用人待补办</span>
            <strong>{ws.backfill} 项</strong>
          </button>
          <button
            type="button"
            className="ps-summary-card"
            onClick={() => ws.go('/project-people?view=cases')}
          >
            <span className="ps-summary-card-label">产出待核实</span>
            <strong>{ws.reviews ?? 0} 项</strong>
          </button>
        </div>
      )}
      <PersonnelLists
        key={`${search}:${ws.permissionsRevision}`}
        workspaceReady={!!ws.state.data}
        revision={ws.revision}
        view={view}
        projects={ws.projects}
        navigate={ws.go}
        open={ws.setOperation}
        onDenied={ws.deny}
        initialProject={projectId}
        arrangementId={arrangementId}
        caseId={caseId}
        initialTodo={todo}
        canReadPerson={canReadPerson}
      />
    </WorkspaceFrame>
  );
}
