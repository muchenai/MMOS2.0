import { useCallback, useState } from 'react';
import { EntityListPage, FilterPanel } from '@mmos/ui';
import { Button, Input, Select, Table, Tag, Typography } from 'antd';
import { erpApi } from '../../shared/api/client';
import { api, result, type Schema } from './api';
import { useResource } from './useResource';
import { ResourceState } from './ResourceState';
import { ProjectTrainingAssessmentDialog } from '../hr/ProjectTrainingPanel';
import { PersonnelMarkers } from './PersonnelMarkers';
import { ProjectPersonnelDetails } from './ProjectPersonnelDetails';
import { anomalyLabels, formatWorkTypes, trainingStageLabels } from './personnelPresentation';

type Row = Schema['ProjectPersonnelSummaryRow'];

export default function ProjectPersonnelSummary({ navigate }: { navigate: (path: string) => void }) {
  const [query, setQuery] = useState<{ project_id?: number; search: string; member_type: string; training_stage: string; anomaly: string; special_plan: string; work_type: string; offset: number; limit: number }>({ search: '', member_type: '', training_stage: '', anomaly: '', special_plan: '', work_type: '', offset: 0, limit: 20 });
  const [projectSearch, setProjectSearch] = useState('');
  const [projectsOpen, setProjectsOpen] = useState(false);
  const projects = useResource(useCallback((signal: AbortSignal) => projectsOpen ? api.projects({ search: projectSearch, offset: 0, limit: 30 }, signal).then(page => page.items) : Promise.resolve([]), [projectSearch, projectsOpen]));
  const [candidateId, setCandidateId] = useState<number>();
  const [selected, setSelected] = useState<Row>();
  const state = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET('/api/v1/annotation-projects/project-personnel', { params: { query }, signal })), [query]), { refreshOnPermissionsChanged: true });
  return <EntityListPage title="项目人员名册" showHeader={false} className="erp-sticky-list" filters={<FilterPanel>
    <Select aria-label="项目筛选" placeholder="全部项目" allowClear showSearch filterOption={false} style={{ width: 200 }} value={query.project_id} onOpenChange={open => { if (open) setProjectsOpen(true); }} onSearch={setProjectSearch} loading={projects.loading} options={(projects.data ?? []).map(project => ({ value: project.project_id, label: project.project_name }))} onChange={project_id => setQuery(value => ({ ...value, project_id, offset: 0 }))} />
    <Input.Search aria-label="搜索项目人员" placeholder="姓名或人员编号" allowClear onSearch={search => setQuery(value => ({ ...value, search, offset: 0 }))} />
    <Select aria-label="人员类别" placeholder="全部类别" allowClear style={{ width: 130 }} options={[{ value: 'INTERNAL', label: '内部人员' }, { value: 'EXTERNAL', label: '外部人员' }]} onChange={value => setQuery(previous => ({ ...previous, member_type: value ?? '', offset: 0 }))} />
    <Select aria-label="培训阶段" placeholder="全部培训阶段" allowClear style={{ width: 160 }} options={Object.entries(trainingStageLabels).map(([value, label]) => ({ value, label }))} onChange={value => setQuery(previous => ({ ...previous, training_stage: value ?? '', offset: 0 }))} />
    <Select aria-label="入职异常" placeholder="全部入职异常" allowClear style={{ width: 170 }} options={Object.entries(anomalyLabels).map(([value, label]) => ({ value, label }))} onChange={value => setQuery(previous => ({ ...previous, anomaly: value ?? '', offset: 0 }))} />
    <Input.Search aria-label="特殊计划" placeholder="特殊计划" allowClear onSearch={special_plan => setQuery(value => ({ ...value, special_plan, offset: 0 }))} />
    <Input.Search aria-label="工作类型" placeholder="工作类型" allowClear onSearch={work_type => setQuery(value => ({ ...value, work_type, offset: 0 }))} />
    <Button onClick={state.reload}>刷新</Button>
  </FilterPanel>}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Typography.Paragraph>共 {state.data.people_count} 人，{state.data.count} 条项目关系</Typography.Paragraph>
      <Table<Row> sticky tableLayout="fixed" rowKey={row => `${row.project_id}:${row.key}`} dataSource={state.data.items} scroll={{ x: 1200 }} pagination={{ current: query.offset / query.limit + 1, pageSize: query.limit, total: state.data.count, onChange: (page, limit) => setQuery(value => ({ ...value, offset: (page - 1) * limit, limit })) }} columns={[
        { title: '项目', width: 260, render: (_, row) => <Button type="link" style={{ padding: 0, height: 'auto', whiteSpace: 'normal', textAlign: 'left', maxWidth: '100%', overflowWrap: 'anywhere' }} onClick={() => navigate(`/projects/${row.project_id}/personnel`)}>{row.project_code} {row.project_name}</Button> },
        { title: '姓名 / 人员编号', width: 150, render: (_, row) => <div className="roster-identity"><Button type="link" style={{ padding: 0, height: 'auto', whiteSpace: 'normal', textAlign: 'left', alignSelf: 'flex-start' }} onClick={() => setSelected(row)}>{row.name}</Button><small>{row.employee_no || '—'}</small></div> },
        { title: '类别', width: 80, render: (_, row) => row.member_type === 'EXTERNAL' ? '外部' : '内部' },
        { title: '岗位', width: 130, dataIndex: 'position', ellipsis: true, render: (value?: string) => value || '—' },
        { title: '工作类型', width: 130, render: (_, row) => formatWorkTypes(row.work_types) },
        { title: '培训 / 入职 / 计划', width: 230, render: (_, row) => <PersonnelMarkers row={row} /> },
        { title: '关系', width: 90, render: (_, row) => row.relation_review_state === 'PENDING_REVIEW' ? <Tag color="orange">待核对</Tag> : '正常' },
        { title: '操作', width: 110, fixed: 'right', render: (_, row) => row.can_assess_training && row.candidate_id ? <Button type="link" style={{ padding: 0, height: 'auto' }} onClick={() => setCandidateId(row.candidate_id!)}>培训评定</Button> : null },
      ]} />
    </>}
    {candidateId !== undefined && <ProjectTrainingAssessmentDialog candidateId={candidateId} close={() => setCandidateId(undefined)} saved={() => { setCandidateId(undefined); state.reload(); }} />}
    {selected && <ProjectPersonnelDetails projectId={selected.project_id} row={selected} fromProject={false} close={() => setSelected(undefined)} navigate={navigate} />}
  </EntityListPage>;
}
