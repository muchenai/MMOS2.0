import { useCallback, useMemo, useState } from 'react';
import { EntityListPage, FilterPanel } from '@mmos/ui';
import { Button, Select, Table, Tag, Typography } from 'antd';
import { erpApi } from '../../shared/api/client';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { api, result, type Schema } from './api';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';
import { ProjectTrainingAssessmentDialog } from '../hr/ProjectTrainingPanel';
import { PersonnelMarkers } from './PersonnelMarkers';
import { ProjectPersonnelDetails } from './ProjectPersonnelDetails';
import {
  anomalyLabels,
  formatWorkTypes,
  trainingStageLabels,
  workTypeLabel,
  workTypeLabels,
} from './personnelPresentation';
import './project-personnel-summary.css';

type Row = Schema['ProjectPersonnelSummaryRow'];

type DirectoryQuery = {
  project_ids?: number[];
  search: string;
  member_types?: string[];
  training_stages?: string[];
  anomalies?: string[];
  special_plans?: string[];
  work_types?: string[];
  offset: number;
  limit: number;
};

type DirectoryProjectOption = { value: number; label: string };

type PersistedDirectoryState = {
  query: DirectoryQuery;
  selectedProjectOptions: DirectoryProjectOption[];
};

const DEFAULT_DIRECTORY_STATE: PersistedDirectoryState = {
  query: {
    search: '',
    offset: 0,
    limit: 20,
  },
  selectedProjectOptions: [],
};

const STANDARD_WORK_TYPE_OPTIONS = [...new Set(Object.values(workTypeLabels))];

function parsePositiveId(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isSafeInteger(value) && value > 0 ? value : undefined;
}

function parseStringArray(plural: unknown, legacy: unknown): string[] | undefined {
  const fromPlural = Array.isArray(plural)
    ? [
        ...new Set(
          plural
            .filter((item): item is string => typeof item === 'string')
            .map((item) => item.trim())
            .filter(Boolean),
        ),
      ]
    : [];
  if (fromPlural.length) return fromPlural;
  if (typeof legacy === 'string' && legacy.trim()) return [legacy.trim()];
  return undefined;
}

function isValidProjectOption(raw: unknown): raw is DirectoryProjectOption {
  return Boolean(
    raw &&
      typeof raw === 'object' &&
      !Array.isArray(raw) &&
      parsePositiveId((raw as DirectoryProjectOption).value) !== undefined &&
      typeof (raw as DirectoryProjectOption).label === 'string',
  );
}

function normalizeDirectoryState(
  raw: unknown,
  fallback: PersistedDirectoryState,
): PersistedDirectoryState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const rawQuery =
    obj.query && typeof obj.query === 'object' && !Array.isArray(obj.query)
      ? (obj.query as Record<string, unknown>)
      : {};
  const pluralProjectIds = Array.isArray(rawQuery.project_ids)
    ? [
        ...new Set(
          rawQuery.project_ids
            .map(parsePositiveId)
            .filter((id): id is number => id !== undefined),
        ),
      ]
    : [];
  const legacyProjectId = parsePositiveId(rawQuery.project_id);
  const project_ids = pluralProjectIds.length
    ? pluralProjectIds
    : legacyProjectId !== undefined
      ? [legacyProjectId]
      : undefined;
  const limit =
    typeof rawQuery.limit === 'number' && Number.isInteger(rawQuery.limit) && rawQuery.limit > 0
      ? rawQuery.limit
      : 20;
  const offset =
    typeof rawQuery.offset === 'number' && Number.isInteger(rawQuery.offset) && rawQuery.offset >= 0
      ? rawQuery.offset
      : 0;
  const member_types = parseStringArray(rawQuery.member_types, rawQuery.member_type);
  const training_stages = parseStringArray(rawQuery.training_stages, rawQuery.training_stage);
  const anomalies = parseStringArray(rawQuery.anomalies, rawQuery.anomaly);
  const special_plans = parseStringArray(rawQuery.special_plans, rawQuery.special_plan);
  const work_types = parseStringArray(rawQuery.work_types, rawQuery.work_type);

  const query: DirectoryQuery = {
    ...(project_ids ? { project_ids } : {}),
    search: typeof rawQuery.search === 'string' ? rawQuery.search : '',
    ...(member_types ? { member_types } : {}),
    ...(training_stages ? { training_stages } : {}),
    ...(anomalies ? { anomalies } : {}),
    ...(special_plans ? { special_plans } : {}),
    ...(work_types ? { work_types } : {}),
    offset,
    limit,
  };

  const selectedSet = new Set(project_ids ?? []);
  const rawOptions = Array.isArray(obj.selectedProjectOptions)
    ? obj.selectedProjectOptions
    : obj.selectedProjectOption !== undefined
      ? [obj.selectedProjectOption]
      : [];
  const seenOptionIds = new Set<number>();
  const selectedProjectOptions: DirectoryProjectOption[] = [];
  for (const item of rawOptions) {
    if (isValidProjectOption(item) && selectedSet.has(item.value) && !seenOptionIds.has(item.value)) {
      seenOptionIds.add(item.value);
      selectedProjectOptions.push({ value: item.value, label: item.label });
    }
  }
  return { query, selectedProjectOptions };
}

const DIRECTORY_COLUMN_WIDTHS = {
  project: 235,
  identity: 140,
  memberType: 70,
  position: 155,
  workTypes: 115,
  markers: 180,
  relation: 90,
  actions: 95,
} as const;

const DIRECTORY_TABLE_SCROLL_X = Object.values(DIRECTORY_COLUMN_WIDTHS).reduce((sum, width) => sum + width, 0);

export default function ProjectPersonnelSummary({ navigate }: { navigate: (path: string) => void }) {
  const [directoryState, setDirectoryState, resetDirectoryState] = usePersistedState<PersistedDirectoryState>(
    'scheduling.directory',
    DEFAULT_DIRECTORY_STATE,
    { normalize: normalizeDirectoryState },
  );
  const { query, selectedProjectOptions } = directoryState;
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/project-personnel', { params: { query }, signal })), [query]), { refreshOnPermissionsChanged: true });
  // 用户主动修正失效筛选时允许重查，权限后台刷新本身不触发重试。
  const retry = state.error ? state.reload : undefined;
  const setQuery = useCallback(
    (updater: (current: DirectoryQuery) => DirectoryQuery) => {
      retry?.();
      setDirectoryState((current) => ({ ...current, query: updater(current.query) }));
    },
    [retry, setDirectoryState],
  );
  const [projectSearch, setProjectSearch] = useState('');
  const [projectsOpen, setProjectsOpen] = useState(false);
  const projects = useResource(useCallback((signal: AbortSignal) => projectsOpen ? api.projects({ search: projectSearch, offset: 0, limit: 30 }, signal).then(page => page.items) : Promise.resolve([]), [projectSearch, projectsOpen]));
  const [candidateId, setCandidateId] = useState<number>();
  const [selected, setSelected] = useState<Row>();

  const currentPage = Math.floor(query.offset / query.limit) + 1;
  const handleClampPage = useCallback(
    (nextPage: number) => setQuery((value) => ({ ...value, offset: (nextPage - 1) * value.limit })),
    [setQuery],
  );
  useClampPage(state.data?.count, currentPage, query.limit, handleClampPage);

  const fetchedProjectOptions = useMemo(
    () =>
      (projects.data ?? []).map((project) => ({
        value: project.project_id,
        label: project.project_code
          ? `${project.project_name} · ${project.project_code}`
          : project.project_name,
      })),
    [projects.data],
  );

  const projectOptions = useMemo(() => {
    const selectedIdSet = new Set(query.project_ids ?? []);
    const fetchedIdSet = new Set(fetchedProjectOptions.map((opt) => opt.value));
    const preserved = selectedProjectOptions.filter(
      (opt) => selectedIdSet.has(opt.value) && !fetchedIdSet.has(opt.value),
    );
    return [...preserved, ...fetchedProjectOptions];
  }, [fetchedProjectOptions, query.project_ids, selectedProjectOptions]);

  const specialPlanOptions = useMemo(() => {
    const observed = (state.data?.items ?? []).flatMap((row) => row.special_plans ?? []);
    const unique = [
      ...new Set(
        [...observed, ...(query.special_plans ?? [])]
          .map((v) => v.trim())
          .filter(Boolean),
      ),
    ];
    return unique.map((value) => ({ value, label: value }));
  }, [state.data?.items, query.special_plans]);

  const workTypeOptions = useMemo(() => {
    const observed = (state.data?.items ?? []).flatMap((row) =>
      (row.work_types ?? []).map(workTypeLabel),
    );
    const unique = [
      ...new Set(
        [...STANDARD_WORK_TYPE_OPTIONS, ...observed, ...(query.work_types ?? [])]
          .map((v) => v.trim())
          .filter(Boolean),
      ),
    ];
    return unique.map((value) => ({ value, label: value }));
  }, [state.data?.items, query.work_types]);

  const hasFilters = Boolean(
    query.project_ids?.length ||
    query.search ||
    query.member_types?.length ||
    query.training_stages?.length ||
    query.anomalies?.length ||
    query.special_plans?.length ||
    query.work_types?.length,
  );

  return <EntityListPage title="项目人员名册" showHeader={false} className="erp-sticky-list" filters={<FilterPanel>
    <Select
      mode="multiple"
      maxTagCount="responsive"
      aria-label="项目筛选"
      placeholder="全部项目"
      allowClear
      showSearch
      filterOption={false}
      style={{ width: 220 }}
      value={query.project_ids ?? []}
      onOpenChange={open => { if (open) setProjectsOpen(true); }}
      onSearch={setProjectSearch}
      loading={projects.loading}
      options={projectOptions}
      onChange={(nextIds: number[]) => {
        const optionById = new Map<number, DirectoryProjectOption>();
        for (const opt of selectedProjectOptions) optionById.set(opt.value, opt);
        for (const opt of projectOptions) optionById.set(opt.value, opt);
        const nextSelectedOptions = nextIds
          .map((id) => optionById.get(id))
          .filter((opt): opt is DirectoryProjectOption => opt !== undefined);
        retry?.();
        setDirectoryState((current) => ({
          query: {
            ...current.query,
            project_ids: nextIds.length ? nextIds : undefined,
            offset: 0,
          },
          selectedProjectOptions: nextSelectedOptions,
        }));
      }}
    />
    <ControlledSearchInput aria-label="搜索项目人员" placeholder="姓名或人员编号" value={query.search} onSearch={search => setQuery(value => ({ ...value, search, offset: 0 }))} />
    <Select
      mode="multiple"
      maxTagCount="responsive"
      aria-label="人员类别"
      placeholder="全部类别"
      allowClear
      style={{ width: 155 }}
      value={query.member_types ?? []}
      options={[{ value: 'INTERNAL', label: '内部人员' }, { value: 'EXTERNAL', label: '外部人员' }]}
      onChange={(next: string[]) => setQuery(previous => ({ ...previous, member_types: next.length ? next : undefined, offset: 0 }))}
    />
    <Select
      mode="multiple"
      maxTagCount="responsive"
      aria-label="培训阶段"
      placeholder="全部培训阶段"
      allowClear
      style={{ width: 175 }}
      value={query.training_stages ?? []}
      options={Object.entries(trainingStageLabels).map(([value, label]) => ({ value, label }))}
      onChange={(next: string[]) => setQuery(previous => ({ ...previous, training_stages: next.length ? next : undefined, offset: 0 }))}
    />
    <Select
      mode="multiple"
      maxTagCount="responsive"
      aria-label="入职异常"
      placeholder="全部入职异常"
      allowClear
      style={{ width: 180 }}
      value={query.anomalies ?? []}
      options={Object.entries(anomalyLabels).map(([value, label]) => ({ value, label }))}
      onChange={(next: string[]) => setQuery(previous => ({ ...previous, anomalies: next.length ? next : undefined, offset: 0 }))}
    />
    <Select
      mode="tags"
      maxTagCount="responsive"
      aria-label="特殊计划"
      placeholder="特殊计划"
      allowClear
      style={{ width: 170 }}
      value={query.special_plans ?? []}
      options={specialPlanOptions}
      onChange={(next: string[]) => {
        const cleaned = [...new Set(next.map(v => v.trim()).filter(Boolean))];
        setQuery(previous => ({ ...previous, special_plans: cleaned.length ? cleaned : undefined, offset: 0 }));
      }}
    />
    <Select
      mode="tags"
      maxTagCount="responsive"
      aria-label="工作类型"
      placeholder="工作类型"
      allowClear
      style={{ width: 170 }}
      value={query.work_types ?? []}
      options={workTypeOptions}
      onChange={(next: string[]) => {
        const cleaned = [...new Set(next.map(v => v.trim()).filter(Boolean))];
        setQuery(previous => ({ ...previous, work_types: cleaned.length ? cleaned : undefined, offset: 0 }));
      }}
    />
    {hasFilters && <Button onClick={() => { retry?.(); resetDirectoryState(); }}>清除条件</Button>}
    <Button onClick={state.reload}>刷新</Button>
  </FilterPanel>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Typography.Paragraph>共 {state.data.people_count} 人，{state.data.count} 条项目关系</Typography.Paragraph>
      <Table<Row>
        className="project-personnel-summary-table"
        sticky
        tableLayout="fixed"
        rowKey={row => `${row.project_id}:${row.key}`}
        dataSource={state.data.items}
        scroll={{ x: DIRECTORY_TABLE_SCROLL_X }}
        pagination={{ current: currentPage, pageSize: query.limit, total: state.data.count, onChange: (page, limit) => setQuery(value => ({ ...value, offset: (page - 1) * limit, limit })) }}
        columns={[
          {
            title: '项目',
            width: DIRECTORY_COLUMN_WIDTHS.project,
            render: (_, row) => (
              <Button
                type="link"
                className="project-personnel-link"
                onClick={() => navigate(`/projects/${row.project_id}/personnel`)}
              >
                {[row.project_code, row.project_name].filter(Boolean).join(' ')}
              </Button>
            ),
          },
          {
            title: '姓名 / 人员编号',
            width: DIRECTORY_COLUMN_WIDTHS.identity,
            render: (_, row) => (
              <div className="roster-identity">
                <Button
                  type="link"
                  className="project-personnel-link"
                  onClick={() => setSelected(row)}
                >
                  {row.name}
                </Button>
                <small>{row.employee_no || '—'}</small>
              </div>
            ),
          },
          { title: '类别', width: DIRECTORY_COLUMN_WIDTHS.memberType, render: (_, row) => row.member_type === 'EXTERNAL' ? '外部' : '内部' },
          { title: '岗位', width: DIRECTORY_COLUMN_WIDTHS.position, dataIndex: 'position', render: (value?: string) => value || '—' },
          { title: '工作类型', width: DIRECTORY_COLUMN_WIDTHS.workTypes, render: (_, row) => formatWorkTypes(row.work_types) },
          { title: '培训 / 入职 / 计划', width: DIRECTORY_COLUMN_WIDTHS.markers, render: (_, row) => <PersonnelMarkers row={row} /> },
          { title: '关系', width: DIRECTORY_COLUMN_WIDTHS.relation, render: (_, row) => row.relation_review_state === 'PENDING_REVIEW' ? <Tag color="orange">待核对</Tag> : '正常' },
          ...(state.data.items.some(row => row.can_assess_training && row.candidate_id)
            ? [{
                title: '操作',
                width: DIRECTORY_COLUMN_WIDTHS.actions,
                fixed: 'right' as const,
                render: (_: unknown, row: Schema['ProjectPersonnelSummaryRow']) => row.can_assess_training && row.candidate_id ? (
                  <Button
                    type="link"
                    className="project-personnel-link"
                    onClick={() => setCandidateId(row.candidate_id!)}
                  >
                    培训评定
                  </Button>
                ) : '—',
              }]
            : []),
        ]}
      />
    </>}
    {candidateId !== undefined && <ProjectTrainingAssessmentDialog candidateId={candidateId} close={() => setCandidateId(undefined)} saved={() => { setCandidateId(undefined); state.reload(); }} />}
    {selected && <ProjectPersonnelDetails projectId={selected.project_id} row={selected} fromProject={false} close={() => setSelected(undefined)} navigate={navigate} />}
  </EntityListPage>;
}
