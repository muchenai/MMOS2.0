import { useState } from 'react';
import { Card, Segmented } from 'antd';
import type { Project, Query, Row, View } from './api';
import type { Operation } from './SchedulingActionModal';
import { ProjectSidebar, type ProjectScope } from './ProjectSidebar';
import { ScheduleFilters } from './ScheduleFilters';
import { ScheduleTable } from './ScheduleTable';
import { isListView, titles } from './viewConfig';

export type RequestTodo = NonNullable<Query['todo']>;
const todoOptions: { label: string; value: RequestTodo | 'all' }[] = [
  { label: '全部记录', value: 'all' },
  { label: '待我确认', value: 'confirm' },
  { label: '待归还', value: 'return' },
];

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
  /** 申请记录的待办筛选，与待办中心计数口径一致。 */
  initialTodo?: RequestTodo;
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
  const [todo, setTodo] = useState<RequestTodo | undefined>(props.initialTodo);
  // 单条记录深链只查这一条，不叠加待办筛选。
  const todoFilter = view === 'requests' && !props.arrangementId;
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
    todo: todoFilter ? todo : undefined,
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
      <Card
        title={titles[view]}
        size="small"
        className="ps-list-card"
        extra={
          todoFilter && (
            <Segmented<RequestTodo | 'all'>
              size="small"
              aria-label="申请记录范围"
              options={todoOptions}
              value={todo ?? 'all'}
              onChange={(value) => {
                setTodo(value === 'all' ? undefined : value);
                setDrag([]);
              }}
            />
          )
        }
      >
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
        <div className="ps-records">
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
        </div>
      </Card>
    </div>
  );
}
