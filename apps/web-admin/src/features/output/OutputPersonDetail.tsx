import { useCallback, useState } from 'react';
import { Card } from 'antd';
import { DetailPageHeader } from '@mmos/ui';
import { outputApi } from './api';
import { OutputFacts } from './OutputFacts';
import { useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
export function OutputPersonDetail({ projectId, personKey, logicalSourceId, navigate }: { projectId: number; personKey: string; logicalSourceId?: string; navigate: (path: string) => void }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback(async (signal: AbortSignal) => { const [project, records] = await Promise.all([outputApi.project(projectId, signal), outputApi.person(projectId, personKey, { offset: (page - 1) * 20, limit: 20, ...(logicalSourceId ? { logical_source_id: logicalSourceId } : {}) }, signal)]); return { project, records }; }, [projectId, personKey, logicalSourceId, page]), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const { project, records } = state.data;
  return <Card><div className="erp-workspace"><DetailPageHeader title={`${project.project_name} · 人员产出历史`} back={{ label: "返回项目产出", onClick: () => navigate(`/outputs/projects/${projectId}`) }} description={<>当前项目中已定位人员的普通产出历史，按日期和更新时间倒序；包含待确认及已确认记录{logicalSourceId ? "，限定所选来源" : ""}。</>} /><OutputFacts rows={records.items} count={records.count} page={page} onPage={setPage} currentSource={project.logical_source_id} /></div></Card>;
}
