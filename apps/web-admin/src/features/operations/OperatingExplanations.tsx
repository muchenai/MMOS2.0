import { useCallback, useState } from 'react';
import { Alert, Button, Drawer, Empty, Pagination, Tooltip } from 'antd';
import { QuestionCircleOutlined } from '@ant-design/icons';
import { dashboardApi, type DashboardQuery } from './dashboardApi';
import { useOperatingResource } from './useOperatingResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ApiError } from '../projects/api';
import { OperatingExplanationCard } from './OperatingExplanationCard';
import './OperatingExplanations.css';

const metrics: Record<string, string> = { value: '产值', cost: '成本', profit: '利润', margin: '利润率' };
export function OperatingExplanations({ query, category, metric, navigate, onClose }: {
  query: DashboardQuery; category: string; metric?: string; navigate: (path: string) => void; onClose: () => void;
}) {
  const [page, setPage] = useState(1);
  const key = JSON.stringify({ ...query, category, metric, offset: (page - 1) * 20, limit: 20 });
  const state = useOperatingResource(useCallback(signal => dashboardApi.explanations(JSON.parse(key), signal), [key]), key);
  const data = state.data;
  const open = (path: string) => { onClose(); navigate(path); };
  return <Drawer title={<span className="operating-review-title">{category === 'unconfirmed' ? '周报待确认' : metric ? `${metrics[metric]}待核对` : category === 'incomplete' ? '项目待核对' : '项目数据核对'}<Tooltip title="周报未提交时使用来源数据预览；待核对表示计算不完整。提交周报不会自动修复同步或配置问题。"><Button type="text" size="small" aria-label="周报确认与数据核对的区别" icon={<QuestionCircleOutlined aria-hidden />} /></Tooltip></span>} open onClose={onClose} size={920}>
    {state.error && <Alert type="error" showIcon title={state.error instanceof ApiError && state.error.status === 404 ? '原因说明接口尚不可用，请同步更新后端服务' : state.error.message} description={data ? '以下为上次成功结果，当前未更新。' : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <p role="status">正在读取具体原因…</p>}
    {data && <>
      <div className="operating-review-summary"><div><strong>{data.matching_project_count} 个项目{category === 'unconfirmed' ? '待确认' : category === 'incomplete' ? '待核对' : ''}</strong><p>{data.period.start} 至 {data.period.end} · {data.total} 个项目周</p></div><Button onClick={state.reload}>刷新原因</Button></div>
      <p className="operating-review-muted">核对时间：{formatDateTime(data.checked_at)}</p>
      {!data.items.length && <Empty description="当前筛选范围暂无对应问题，数据可能已更新" />}
      {data.items.map(row => <OperatingExplanationCard key={`${row.project_id}:${row.week_start}`} row={row} open={open} />)}
      <Pagination current={page} pageSize={20} total={data.total} showSizeChanger={false} hideOnSinglePage onChange={setPage} />
    </>}
  </Drawer>;
}
