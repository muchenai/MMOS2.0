import { useCallback } from 'react';
import { Alert, Button, Table, Tag, Typography } from 'antd';
import { outputApi } from '../output/api';
import { jobStatuses } from '../output/presentation';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useTodoPageRange, useTodoPagination } from './useTodoView';
export function OutputNotices({ navigate, canViewTasks = false }: { navigate: (path: string) => void; canViewTasks?: boolean }) {
  const paging = useTodoPagination('notices.output');
  const { offset, pageSize, pagination } = paging;
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.notices(offset, signal, pageSize), [offset, pageSize]), { refreshOnPermissionsChanged: true });
  useTodoPageRange(state.data?.count, paging);
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <><Typography.Paragraph type="secondary">产出同步失败或部分完成时通知当前负责人员；未读 {state.data.unread_count} 条。</Typography.Paragraph>{mutation.error && <Alert type="error" title="标记已读未完成，请重试。" />}<Table className="todo-notice-list" rowKey="id" size="small" dataSource={state.data.items} pagination={{ ...pagination, total: state.data.count }} columns={[
    { title: '通知', render: (_, notice) => <><div className="todo-notice-heading">{!notice.read_at && <span className="todo-unread" aria-label="未读" />}产出同步<Tag color={notice.summary.status === 'FAILED' ? 'error' : 'warning'}>{jobStatuses[String(notice.summary.status)] || '请查看任务'}</Tag></div><div className="todo-subject-title">{String(notice.summary.project_name || '—')}</div><div className="todo-notice-reason">{`${String(notice.summary.date_from || '—')} 至 ${String(notice.summary.date_to || '—')}`}</div><div className="todo-notice-meta"><time>{formatDateTime(notice.created_at)}</time><span>{notice.read_at ? '已读' : '未读'}</span></div>{canViewTasks && notice.can_view_task && <Button type="link" onClick={() => navigate(`/outputs/jobs/${Number(notice.summary.job_id)}`)}>查看任务</Button>}{!notice.read_at && <Button type="text" disabled={mutation.pending} onClick={() => void mutation.run(() => outputApi.readNotice(notice.id), state.reload)}>标记已读</Button>}</> },
  ]} /></>;
}
