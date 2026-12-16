import { useCallback, useState } from 'react';
import { Button, Card, Segmented, Space, Tag } from 'antd';
import { usePersistedState } from '../../shared/navigation/usePersistedState';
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
  digestId?: number;
  groupKey?: string;
  arrangementId?: number;
  /** 申请记录的待办筛选，与待办中心计数口径一致。 */
  initialTodo?: RequestTodo;
  canReadPerson: boolean;
  onDenied: (e: Error) => void;
};

type PersistedSchedulingViewState = {
  projectScope: ProjectScope;
  filters: Partial<Query>;
  todo: RequestTodo | undefined;
  page: number;
  pageSize: number;
};

const VALID_PAGE_SIZES = new Set([10, 20, 50]);

function normalizeSchedulingViewState(
  raw: unknown,
  fallback: PersistedSchedulingViewState,
): PersistedSchedulingViewState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const projectScope: ProjectScope =
    obj.projectScope === 'published' ||
    (typeof obj.projectScope === 'number' && Number.isSafeInteger(obj.projectScope) && obj.projectScope > 0)
      ? obj.projectScope
      : undefined;
  const filters =
    obj.filters && typeof obj.filters === 'object' && !Array.isArray(obj.filters)
      ? (obj.filters as Partial<Query>)
      : {};
  const todo: RequestTodo | undefined =
    obj.todo === 'confirm' || obj.todo === 'return' ? obj.todo : undefined;
  const page =
    typeof obj.page === 'number' && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : 1;
  const pageSize =
    typeof obj.pageSize === 'number' && VALID_PAGE_SIZES.has(obj.pageSize) ? obj.pageSize : 10;
  return { projectScope, filters, todo, page, pageSize };
}

/** 单个视图的项目栏、筛选与列表；页签由所在页面负责。 */
export function PersonnelLists(props: Props) {
  const { view, projects, initialProject, initialTodo } = props;
  const isDeepLink = Boolean(props.arrangementId || props.caseId || props.digestId || props.groupKey);
  const [viewState, setViewState] = usePersistedState<PersistedSchedulingViewState>(
    `scheduling.view.${view}`,
    () => ({
      projectScope: initialProject,
      filters: {},
      todo: initialTodo,
      page: 1,
      pageSize: 10,
    }),
    {
      enabled: !isDeepLink,
      normalize: (raw, fallback) => {
        const normalized = normalizeSchedulingViewState(raw, fallback);
        return {
          ...normalized,
          ...(initialProject !== undefined ? { projectScope: initialProject, page: 1 } : {}),
          ...(initialTodo !== undefined ? { todo: initialTodo, page: 1 } : {}),
        };
      },
    },
  );
  const { projectScope, filters, todo, page, pageSize } = viewState;
  const [drag, setDrag] = useState<Row[]>([]);
  const [managers, setManagers] = useState<{ id: number; name: string }[]>([]);
  // 单条记录深链只查这一条，不叠加待办筛选。
  const todoFilter = view === 'requests' && !props.arrangementId;
  const setPage = useCallback(
    (nextPage: number) => setViewState((current) => ({ ...current, page: nextPage })),
    [setViewState],
  );
  const setPageSize = useCallback(
    (nextSize: number) => setViewState((current) => ({ ...current, pageSize: nextSize })),
    [setViewState],
  );
  const update = (patch: Partial<Query>) => {
    setViewState((current) => ({
      ...current,
      filters: { ...current.filters, ...patch },
      page: 1,
    }));
    setDrag([]);
  };
  const selectProjectScope = (scope?: number | 'published') => {
    setViewState((current) => ({ ...current, projectScope: scope, page: 1 }));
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
    digest_id: props.digestId,
    row_key: props.groupKey,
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
          props.digestId ? (
            <Space size="small">
              <Tag color="blue">本次日报</Tag>
              <Button size="small" onClick={() => props.navigate('/project-people?view=cases')}>全部记录</Button>
            </Space>
          ) : todoFilter && (
            <Segmented<RequestTodo | 'all'>
              size="small"
              aria-label="申请记录范围"
              options={todoOptions}
              value={todo ?? 'all'}
              onChange={(value) => {
                setViewState((current) => ({
                  ...current,
                  todo: value === 'all' ? undefined : value,
                  page: 1,
                }));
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
            setViewState((current) => ({
              ...current,
              projectScope: current.projectScope === 'published' ? undefined : current.projectScope,
              filters: {},
              page: 1,
            }));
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
            revision={props.revision}
            workspaceReady={props.workspaceReady}
            query={query}
            page={page}
            onPageChange={setPage}
            pageSize={pageSize}
            onPageSizeChange={setPageSize}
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
