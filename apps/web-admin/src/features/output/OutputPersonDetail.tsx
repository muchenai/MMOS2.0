import { useCallback, useState } from 'react';
import { Button, Card, Typography } from 'antd';
import { outputApi } from './api';
import { OutputFacts } from './OutputFacts';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
export function OutputPersonDetail({ projectId, personKey, navigate }: { projectId: number; personKey: string; navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(async (signal: AbortSignal) => { const [project, records] = await Promise.all([outputApi.project(projectId, signal), outputApi.person(projectId, personKey, { offset: (page - 1) * 20, limit: 20 }, signal)]); return { project, records }; }, [projectId, personKey, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { project, records } = state.data;
  return <Card title={`${project.project_name} · 人员产出历史`} extra={<Button onClick={() => navigate(`/outputs/projects/${projectId}`)}>返回项目产出</Button>}><Typography.Paragraph type="secondary">当前项目全部普通产出历史，按日期和更新时间倒序；包含待确认、已确认及历史来源记录。</Typography.Paragraph><OutputFacts rows={records.items} count={records.count} page={page} onPage={setPage} currentSource={project.logical_source_id} /></Card>;
}
