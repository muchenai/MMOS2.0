import { useCallback, useState } from 'react';
import { Button, Card, Segmented, Space, Tag } from 'antd';
import { usePersistedState } from '../../shared/navigation/usePersistedState';
import type { Project, ProjectOption, Query, View } from './api';
import type { Operation } from './SchedulingActionModal';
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
  projectId: number | undefined;
  filters: Partial<Query>;
  todo: RequestTodo | undefined;
  page: number;
  pageSize: number;
};

const VALID_PAGE_SIZES = new Set([10, 20, 50]);

function parsePositiveId(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

function parsePositiveIdList(value: unknown): number[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const ids = [...new Set(value.map(parsePositiveId).filter((v): v is number => v !== undefined))];
  return ids.length ? ids : undefined;
}

function parseStringList(value: unknown): string[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const items = [
    ...new Set(
      value
        .filter((v): v is string => typeof v === 'string')
        .map((v) => v.trim())
        .filter(Boolean),
    ),
  ];
  return items.length ? items : undefined;
}

function normalizePersistedFilters(
  rawFilters: Record<string, unknown>,
  migratedProjectId?: number,
): Partial<Query> {
  const next: Partial<Query> = {};
  if (typeof rawFilters.search === 'string' && rawFilters.search) {
    next.search = rawFilters.search;
  }
  const projectIds =
    parsePositiveIdList(rawFilters.project_ids) ??
    (migratedProjectId !== undefined ? [migratedProjectId] : undefined);
  if (projectIds) next.project_ids = projectIds;

  const managerIds =
    parsePositiveIdList(rawFilters.manager_ids) ??
    (parsePositiveId(rawFilters.manager_id) !== undefined
      ? [parsePositiveId(rawFilters.manager_id)!]
      : undefined);
  if (managerIds) next.manager_ids = managerIds;

  const stringArrayPairs: [keyof Query, string | undefined][] = [
    ['statuses', 'status'],
    ['ability_tags', undefined],
    ['educations', undefined],
    ['majors', 'major'],
    ['classifications', 'classification'],
    ['relations', 'relation'],
    ['availabilities', 'availability'],
  ];
  for (const [pluralKey, legacyKey] of stringArrayPairs) {
    const plural = parseStringList(rawFilters[pluralKey]);
    const legacy =
      legacyKey && typeof rawFilters[legacyKey] === 'string' && rawFilters[legacyKey].trim()
        ? [rawFilters[legacyKey].trim()]
        : undefined;
    const resolved = plural ?? legacy;
    if (resolved) {
      (next as Record<string, unknown>)[pluralKey] = resolved;
    }
  }
  if (typeof rawFilters.starts_from === 'string' && rawFilters.starts_from) {
    next.starts_from = rawFilters.starts_from;
  }
  if (typeof rawFilters.starts_to === 'string' && rawFilters.starts_to) {
    next.starts_to = rawFilters.starts_to;
  }
  return next;
}

function normalizeSchedulingViewState(
  raw: unknown,
  fallback: PersistedSchedulingViewState,
  restoreProject: boolean,
): PersistedSchedulingViewState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const legacyProjectId = restoreProject
    ? parsePositiveId(obj.projectId) ?? parsePositiveId(obj.projectScope)
    : undefined;
  const rawFilters =
    obj.filters && typeof obj.filters === 'object' && !Array.isArray(obj.filters)
      ? (obj.filters as Record<string, unknown>)
      : {};
  const filters = normalizePersistedFilters(rawFilters, legacyProjectId);
  const todo: RequestTodo | undefined =
    obj.todo === 'confirm' || obj.todo === 'return' ? obj.todo : undefined;
  const page =
    typeof obj.page === 'number' && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : 1;
  const pageSize =
    typeof obj.pageSize === 'number' && VALID_PAGE_SIZES.has(obj.pageSize) ? obj.pageSize : 10;
  return { projectId: undefined, filters, todo, page, pageSize };
}

/** 单个视图的筛选与列表；页签由所在页面负责。 */
export function PersonnelLists(props: Props) {
  const { view, projects, initialProject, initialTodo } = props;
  const list = isListView(view);
  const isDeepLink = Boolean(props.arrangementId || props.caseId || props.digestId || props.groupKey);
  const [viewState, setViewState] = usePersistedState<PersistedSchedulingViewState>(
    `scheduling.view.${view}`,
    () => ({
      projectId: initialProject,
      filters: {},
      todo: initialTodo,
      page: 1,
      pageSize: 10,
    }),
    {
      enabled: !isDeepLink,
      normalize: (raw, fallback) => {
        const normalized = normalizeSchedulingViewState(raw, fallback, !list);
        return {
          ...normalized,
          ...(initialProject !== undefined ? { projectId: initialProject, page: 1 } : {}),
          ...(initialTodo !== undefined ? { todo: initialTodo, page: 1 } : {}),
        };
      },
    },
  );
  const { projectId, filters, todo, page, pageSize } = viewState;
  const [managers, setManagers] = useState<{ id: number; name: string }[]>([]);
  const [projectOptions, setProjectOptions] = useState<ProjectOption[]>([]);
  const [educationOptions, setEducationOptions] = useState<string[]>([]);
  const [abilityTagOptions, setAbilityTagOptions] = useState<string[]>([]);
  const [majorOptions, setMajorOptions] = useState<string[]>([]);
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
    setViewState((current) => {
      const nextFilters: Record<string, unknown> = { ...current.filters, ...patch };
      for (const [key, value] of Object.entries(nextFilters)) {
        if (value === undefined || value === '' || (Array.isArray(value) && value.length === 0)) {
          delete nextFilters[key];
        }
      }
      return {
        ...current,
        filters: nextFilters as Partial<Query>,
        page: 1,
      };
    });
  };
  const selectProject = (next?: number) => {
    setViewState((current) => ({ ...current, projectId: next, page: 1 }));
  };
  const query: Query = {
    view,
    project_id: projectId,
    case_id: props.caseId,
    arrangement_id: props.arrangementId,
    ...filters,
    digest_id: props.digestId,
    row_key: props.groupKey,
    todo: todoFilter ? todo : undefined,
  };
  return (
    <div className="ps-panel">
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
              }}
            />
          )
        }
      >
        <ScheduleFilters
          view={view}
          filters={filters}
          update={update}
          reset={() => {
            setViewState((current) => ({
              ...current,
              projectId: undefined,
              filters: {},
              page: 1,
            }));
          }}
          managers={managers}
          projectOptions={projectOptions}
          educationOptions={educationOptions}
          abilityTagOptions={abilityTagOptions}
          majorOptions={majorOptions}
          projects={projects}
          project={projectId}
          selectProject={selectProject}
          showProject={!props.caseId && !props.arrangementId}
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
            setManagers={setManagers}
            setProjectOptions={setProjectOptions}
            setEducationOptions={setEducationOptions}
            setAbilityTagOptions={setAbilityTagOptions}
            setMajorOptions={setMajorOptions}
          />
        </div>
      </Card>
    </div>
  );
}
