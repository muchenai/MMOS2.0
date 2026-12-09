import { useCallback, useState } from 'react';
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
import { anomalyLabels, formatWorkTypes, trainingStageLabels } from './personnelPresentation';
import './project-personnel-summary.css';

type Row = Schema['ProjectPersonnelSummaryRow'];

type DirectoryQuery = {
  project_id?: number;
  search: string;
  member_type: string;
  training_stage: string;
  anomaly: string;
  special_plan: string;
  work_type: string;
  offset: number;
  limit: number;
};

type DirectoryProjectOption = { value: number; label: string };

type PersistedDirectoryState = {
  query: DirectoryQuery;
  selectedProjectOption?: DirectoryProjectOption;
};

const DEFAULT_DIRECTORY_STATE: PersistedDirectoryState = {
  query: {
    search: '',
    member_type: '',
    training_stage: '',
    anomaly: '',
    special_plan: '',
    work_type: '',
    offset: 0,
    limit: 20,
  },
  selectedProjectOption: undefined,
};

function normalizeDirectoryState(
  raw: unknown,
  fallback: PersistedDirectoryState,
): PersistedDirectoryState {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return fallback;
  const obj = raw as Record<string, unknown>;
  const rawQuery = obj.query && typeof obj.query === 'object' && !Array.isArray(obj.query)
    ? (obj.query as Record<string, unknown>)
    : {};
  const project_id =
    typeof rawQuery.project_id === 'number' && Number.isSafeInteger(rawQuery.project_id) && rawQuery.project_id > 0
      ? rawQuery.project_id
      : undefined;
  const limit =
    typeof rawQuery.limit === 'number' && Number.isInteger(rawQuery.limit) && rawQuery.limit > 0
      ? rawQuery.limit
      : 20;
  const offset =
    typeof rawQuery.offset === 'number' && Number.isInteger(rawQuery.offset) && rawQuery.offset >= 0
      ? rawQuery.offset
      : 0;
  const query: DirectoryQuery = {
    ...(project_id !== undefined ? { project_id } : {}),
    search: typeof rawQuery.search === 'string' ? rawQuery.search : '',
    member_type: typeof rawQuery.member_type === 'string' ? rawQuery.member_type : '',
    training_stage: typeof rawQuery.training_stage === 'string' ? rawQuery.training_stage : '',
    anomaly: typeof rawQuery.anomaly === 'string' ? rawQuery.anomaly : '',
    special_plan: typeof rawQuery.special_plan === 'string' ? rawQuery.special_plan : '',
    work_type: typeof rawQuery.work_type === 'string' ? rawQuery.work_type : '',
    offset,
    limit,
  };
  const rawOption = obj.selectedProjectOption;
  const selectedProjectOption =
    rawOption &&
    typeof rawOption === 'object' &&
    !Array.isArray(rawOption) &&
    typeof (rawOption as DirectoryProjectOption).value === 'number' &&
    typeof (rawOption as DirectoryProjectOption).label === 'string'
      ? {
          value: (rawOption as DirectoryProjectOption).value,
          label: (rawOption as DirectoryProjectOption).label,
        }
      : undefined;
  return { query, selectedProjectOption };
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
  const { query, selectedProjectOption } = directoryState;
  const setQuery = useCallback(
    (updater: (current: DirectoryQuery) => DirectoryQuery) => {
      setDirectoryState((current) => ({ ...current, query: updater(current.query) }));
    },
    [setDirectoryState],
  );
  const [projectSearch, setProjectSearch] = useState('');
  const [projectsOpen, setProjectsOpen] = useState(false);
  const projects = useResource(useCallback((signal: AbortSignal) => projectsOpen ? api.projects({ search: projectSearch, offset: 0, limit: 30 }, signal).then(page => page.items) : Promise.resolve([]), [projectSearch, projectsOpen]));
  const [candidateId, setCandidateId] = useState<number>();
  const [selected, setSelected] = useState<Row>();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/project-personnel', { params: { query }, signal })), [query]), { refreshOnPermissionsChanged: true });

  const currentPage = Math.floor(query.offset / query.limit) + 1;
  const handleClampPage = useCallback(
    (nextPage: number) => setQuery((value) => ({ ...value, offset: (nextPage - 1) * value.limit })),
    [setQuery],
  );
  useClampPage(state.data?.count, currentPage, query.limit, handleClampPage);

  const fetchedProjectOptions = (projects.data ?? []).map(project => ({ value: project.project_id, label: project.project_name }));
  const projectOptions =
    selectedProjectOption &&
    selectedProjectOption.value === query.project_id &&
    !fetchedProjectOptions.some(option => option.value === selectedProjectOption.value)
      ? [selectedProjectOption, ...fetchedProjectOptions]
      : fetchedProjectOptions;

  const hasFilters = Boolean(
    query.project_id !== undefined ||
    query.search ||
    query.member_type ||
    query.training_stage ||
    query.anomaly ||
    query.special_plan ||
    query.work_type,
  );

  return <EntityListPage title="项目人员名册" showHeader={false} className="erp-sticky-list" filters={<FilterPanel>
    <Select
      aria-label="项目筛选"
      placeholder="全部项目"
      allowClear
      showSearch
      filterOption={false}
      style={{ width: 200 }}
      value={query.project_id}
      onOpenChange={open => { if (open) setProjectsOpen(true); }}
      onSearch={setProjectSearch}
      loading={projects.loading}
      options={projectOptions}
      onChange={project_id => {
        const option = projectOptions.find(item => item.value === project_id);
        setDirectoryState(current => ({
          query: { ...current.query, project_id, offset: 0 },
          selectedProjectOption: option,
        }));
      }}
    />
    <ControlledSearchInput aria-label="搜索项目人员" placeholder="姓名或人员编号" value={query.search} onSearch={search => setQuery(value => ({ ...value, search, offset: 0 }))} />
    <Select aria-label="人员类别" placeholder="全部类别" allowClear style={{ width: 130 }} value={query.member_type || undefined} options={[{ value: 'INTERNAL', label: '内部人员' }, { value: 'EXTERNAL', label: '外部人员' }]} onChange={value => setQuery(previous => ({ ...previous, member_type: value ?? '', offset: 0 }))} />
    <Select aria-label="培训阶段" placeholder="全部培训阶段" allowClear style={{ width: 160 }} value={query.training_stage || undefined} options={Object.entries(trainingStageLabels).map(([value, label]) => ({ value, label }))} onChange={value => setQuery(previous => ({ ...previous, training_stage: value ?? '', offset: 0 }))} />
    <Select aria-label="入职异常" placeholder="全部入职异常" allowClear style={{ width: 170 }} value={query.anomaly || undefined} options={Object.entries(anomalyLabels).map(([value, label]) => ({ value, label }))} onChange={value => setQuery(previous => ({ ...previous, anomaly: value ?? '', offset: 0 }))} />
    <ControlledSearchInput aria-label="特殊计划" placeholder="特殊计划" value={query.special_plan} onSearch={special_plan => setQuery(value => ({ ...value, special_plan, offset: 0 }))} />
    <ControlledSearchInput aria-label="工作类型" placeholder="工作类型" value={query.work_type} onSearch={work_type => setQuery(value => ({ ...value, work_type, offset: 0 }))} />
    {hasFilters && <Button onClick={resetDirectoryState}>清除条件</Button>}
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
          {
            title: '操作',
            width: DIRECTORY_COLUMN_WIDTHS.actions,
            fixed: 'right',
            render: (_, row) => row.can_assess_training && row.candidate_id ? (
              <Button
                type="link"
                className="project-personnel-link"
                onClick={() => setCandidateId(row.candidate_id!)}
              >
                培训评定
              </Button>
            ) : null,
          },
        ]}
      />
    </>}
    {candidateId !== undefined && <ProjectTrainingAssessmentDialog candidateId={candidateId} close={() => setCandidateId(undefined)} saved={() => { setCandidateId(undefined); state.reload(); }} />}
    {selected && <ProjectPersonnelDetails projectId={selected.project_id} row={selected} fromProject={false} close={() => setSelected(undefined)} navigate={navigate} />}
  </EntityListPage>;
}
