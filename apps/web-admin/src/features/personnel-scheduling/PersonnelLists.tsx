import { useState } from 'react';
import { Card } from 'antd';
import type { Project, Query, Row, View } from './api';
import type { Operation } from './SchedulingActionModal';
import { ProjectSidebar, type ProjectScope } from './ProjectSidebar';
import { ScheduleFilters } from './ScheduleFilters';
import { ScheduleTable } from './ScheduleTable';
import { isListView, titles } from './viewConfig';

type Props = {
  revision: number;
  workspaceReady: boolean;
  view: View;
  projects: Project[];
  open: (op: Operation) => void;
  navigate: (url: string) => void;
  initialProject?: number;
  caseId?: number;
  arrangementId?: number;
  canReadPerson: boolean;
  onDenied: (e: Error) => void;
};

/** 单个视图的项目栏、筛选与列表；页签由所在页面负责。 */
export function PersonnelLists(props: Props) {
  const { view, projects } = props;
  const [projectScope, setProjectScope] = useState<ProjectScope>(props.initialProject);
  const [filters, setFilters] = useState<Partial<Query>>({});
  const [drag, setDrag] = useState<Row[]>([]);
  const [managers, setManagers] = useState<{ id: number; name: string }[]>([]);
  const update = (patch: Partial<Query>) => {
    setFilters((f) => ({ ...f, ...patch }));
    setDrag([]);
  };
  const selectProjectScope = (scope?: number | 'published') => {
    setProjectScope(scope);
    setDrag([]);
  };
  const project = typeof projectScope === 'number' ? projectScope : undefined;
  const publishedShortcut = projectScope === 'published';
  const clearShortcut = () => {
    if (publishedShortcut) selectProjectScope();
  };
  const query: Query = {
    view,
    project_id: project,
    case_id: props.caseId,
    arrangement_id: props.arrangementId,
    ...filters,
    status: publishedShortcut ? 'PUBLISHED' : filters.status,
  };
  const list = isListView(view);
  return (
    <div className={list ? 'ps-columns' : 'ps-panel'}>
      {list && (
        <ProjectSidebar
          view={view}
          projects={projects}
          scope={projectScope}
          select={selectProjectScope}
          drag={drag}
          clearDrag={() => setDrag([])}
          open={props.open}
        />
      )}
      <Card title={titles[view]} size="small" className="ps-list-card">
        <ScheduleFilters
          view={view}
          filters={filters}
          status={query.status}
          update={update}
          reset={() => {
            clearShortcut();
            setFilters({});
            setDrag([]);
          }}
          managers={managers}
          projects={projects}
          project={project}
          selectProject={selectProjectScope}
          showProject={!list && !props.caseId && !props.arrangementId}
          clearShortcut={clearShortcut}
        />
        <ScheduleTable
          key={JSON.stringify(query)}
          revision={props.revision}
          workspaceReady={props.workspaceReady}
          query={query}
          projects={projects}
          open={props.open}
          navigate={props.navigate}
          canReadPerson={props.canReadPerson}
          onDenied={props.onDenied}
          setDrag={setDrag}
          setManagers={setManagers}
        />
      </Card>
    </div>
  );
}
