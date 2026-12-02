import { useCallback, useState } from 'react';
import { Button, Descriptions, Drawer, Select, Space, Typography } from 'antd';
import { erpApi } from '../../shared/api/client';
import { hrApi } from '../hr/api';
import { personnelSourceValue } from '../hr/personnelSourceValues';
import { OutputFacts } from '../output/OutputFacts';
import { result, type Schema } from './api';
import { PersonnelMarkers } from './PersonnelMarkers';
import { ResourceState } from './ResourceState';
import { useResource } from './useResource';

export function ProjectPersonnelDetails({ projectId, row, fromProject, close, navigate }: {
  projectId: number;
  row: Schema['ProjectPersonnelOut'];
  fromProject: boolean;
  close: () => void;
  navigate?: (path: string) => void;
}) {
  const [project, setProject] = useState<number | undefined>(fromProject ? projectId : undefined);
  const [page, setPage] = useState(1);
  const history = useResource(useCallback((signal: AbortSignal) => result(erpApi.GET(
    '/api/v1/annotation-projects/projects/{project_id}/personnel/{key}/output-history',
    { params: { path: { project_id: projectId, key: row.key }, query: { output_project_id: project, offset: (page - 1) * 20, limit: 20 } }, signal },
  )), [projectId, row.key, project, page]), { refreshOnPermissionsChanged: true });
  const profile = useResource(useCallback((signal: AbortSignal) => row.person_id
    ? hrApi.person(row.person_id, signal)
    : Promise.resolve(undefined), [row.person_id]), { refreshOnPermissionsChanged: true });
  const person = profile.data;
  const source = person?.feishu_source;
  const outputProjects = history.data?.projects ?? [];
  return <Drawer title={row.name} open size="min(1100px, 100vw)" onClose={close}>
    <Space orientation="vertical" size={16} style={{ width: '100%' }}>
      <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
        { key: 'employee', label: '人员编号', children: row.employee_no || '—' },
        { key: 'role', label: '项目角色', children: row.roles?.join('、') || '—' },
        { key: 'position', label: '岗位', children: row.position || '—' },
        ...(person ? [
          { key: 'department', label: '所属部门', children: person.current_department?.name ?? '—' },
          { key: 'contact', label: '联系方式', children: person.dossier?.values?.phone ?? personnelSourceValue(source, '联系电话') ?? '—' },
          { key: 'account', label: '企业飞书账号', children: personnelSourceValue(source, '飞书账号') ?? personnelSourceValue(source, '工作号') ?? '—' },
        ] : []),
        { key: 'markers', label: '培训及入职', children: <PersonnelMarkers row={row} /> },
        ...(row.onboarding_id ? [{ key: 'onboarding', label: '入职清单', children: navigate
          ? <Button type="link" onClick={() => navigate(`/hr/onboarding/${row.onboarding_id}`)}>查看本次办理</Button>
          : <Typography.Link href={`/hr/onboarding/${row.onboarding_id}`}>查看本次办理</Typography.Link> }] : []),
      ]} />
      <Typography.Title level={5}>历史产出</Typography.Title>
      {outputProjects.length > 0 && <Select aria-label="历史产出项目" placeholder="全部有权项目"
        style={{ minWidth: 220 }} allowClear value={project} onChange={id => { setProject(id); setPage(1); }}
        options={outputProjects.map(item => ({ value: item.id, label: item.name }))} />}
      {history.data ? <OutputFacts rows={history.data.items} count={history.data.count}
        page={page} onPage={setPage} projects={new Map(outputProjects.map(item => [item.id, item]))} />
        : history.error && fromProject && project === projectId
          ? <><ResourceState error={history.error} reload={history.reload} /><Button onClick={() => setProject(undefined)}>查看其他有权项目</Button></>
          : <ResourceState error={history.error} reload={history.reload} />}
    </Space>
  </Drawer>;
}
