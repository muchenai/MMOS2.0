import { useCallback, useEffect } from 'react';
import { Alert, Button, Descriptions } from 'antd';
import { PageState } from '@mmos/ui';
import { ApiError } from '../projects/api';
import { useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { groupApi } from './api';
import { ProjectGroupLink } from './ProjectGroupLink';
import './project-groups.css';
export function ProjectGroupResult({ projectId, onDenied }: { projectId: number; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => groupApi.project(projectId, signal), [projectId]), { refreshOnPermissionsChanged: true });
  useEffect(() => { if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error); }, [state.error, onDenied]);
  const row = state.data;
  return <section className="pd-section group-result" aria-label="飞书项目群">
    <div className="group-result-heading"><h2>飞书项目群</h2><Button aria-label="刷新建群结果" size="small" loading={state.loading} onClick={state.reload}>刷新建群结果</Button></div>
    {!row ? state.error ? <Alert type="error" showIcon title={state.error instanceof ApiError && [401, 403, 404].includes(state.error.status) ? '当前无权访问或记录不存在，已清除建群资料。' : state.error.message} /> : <PageState state="loading" /> : row.state === null ? <p className="group-note"><span>未触发自动建群</span>。历史项目与普通直接立项不会补建群。</p> : <>
      <Descriptions size="small" column={1} items={[
        { key: 'state', label: '建群状态', children: <EnumTag domain="projectGroup" value={row.state} /> },
        { key: 'name', label: '完整群名', children: <span className="group-full-value">{row.group_name || '尚未生成'}</span> },
        { key: 'id', label: row.state === 'UNKNOWN' ? '已观察到的群 ID' : '群 ID', children: <span className="group-full-value">{row.chat_id || '尚未取得'}</span> },
        ...(row.state === 'SUCCEEDED' && row.owner_name ? [{ key: 'owner', label: '群主', children: `${row.owner_name}（责任 PM）` }] : []),
        ...(row.state === 'SUCCEEDED' && row.chat_id ? [{ key: 'link', label: '项目群链接', children: <ProjectGroupLink state={row.state} chatId={row.chat_id} /> }] : []),
        ...(row.reason ? [{ key: 'reason', label: '处理说明', children: row.reason }] : []),
      ]} />
      {row.state === 'UNKNOWN' && <Alert type="warning" showIcon title="群可能已创建，结果仍待核实" description="请联系集成管理员核实已有群。刷新仅查询原结果，不能盲目重复建群。" />}

      {row.excluded_member_count > 0 && <p className="group-note">已按飞书状态排除 {row.excluded_member_count} 名已离职或冻结成员；原审批名单仍保留。</p>}
    </>}
  </section>;
}
