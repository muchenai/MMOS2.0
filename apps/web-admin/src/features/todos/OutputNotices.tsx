import { useCallback, useState } from 'react';
import { Alert, Button, Table, Tag, Typography } from 'antd';
import { outputApi } from '../output/api';
import { jobStatuses } from '../output/presentation';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { formatDateTime } from '../../shared/presentation/dateTime';
export function OutputNotices({ navigate, canViewTasks = false }: { navigate: (path: string) => void; canViewTasks?: boolean }) {
  const [page, setPage] = useState(1);
  const state = useResource(useCallback((signal: AbortSignal) => outputApi.notices((page - 1) * 20, signal), [page]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation(state.deny);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <><Typography.Paragraph type="secondary">产出同步失败或部分完成时通知当前负责人员；未读 {state.data.unread_count} 条。</Typography.Paragraph>{mutation.error && <Alert type="error" title="标记已读未完成，请重试。" />}<Table rowKey="id" size="small" scroll={{ x: 650 }} dataSource={state.data.items} pagination={{ current: page, pageSize: 20, total: state.data.count, showSizeChanger: false, onChange: setPage }} columns={[
    { title: '项目', render: (_, notice) => String(notice.summary.project_name || '—') },
    { title: '同步结果', render: (_, notice) => <Tag color={notice.summary.status === 'FAILED' ? 'error' : 'warning'}>{jobStatuses[String(notice.summary.status)] || '请查看任务'}</Tag> },
    { title: '日期范围', render: (_, notice) => `${String(notice.summary.date_from || '—')} 至 ${String(notice.summary.date_to || '—')}` },
    { title: '时间', dataIndex: 'created_at', render: formatDateTime },
    { title: '阅读状态', render: (_, notice) => notice.read_at ? '已读' : '未读' },
    { title: '操作', render: (_, notice) => <>{canViewTasks && notice.can_view_task && <Button onClick={() => navigate(`/outputs/jobs/${Number(notice.summary.job_id)}`)}>查看任务</Button>}{!notice.read_at && <Button disabled={mutation.pending} onClick={() => void mutation.run(() => outputApi.readNotice(notice.id), state.reload)}>标记已读</Button>}</> },
  ]} /></>;
}
