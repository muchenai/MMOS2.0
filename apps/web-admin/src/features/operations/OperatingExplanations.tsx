import { useCallback, useState } from 'react';
import { Alert, Button, Drawer, Empty, Pagination, Space, Tag } from 'antd';
import { dashboardApi, type DashboardQuery } from './dashboardApi';
import { useOperatingResource } from './useOperatingResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { jobStatuses, outputError } from '../output/presentation';
import { ApiError } from '../projects/api';

const metrics: Record<string, string> = { value: '产值', cost: '成本', profit: '利润', margin: '利润率' };
export function OperatingExplanations({ query, category, metric, navigate, onClose }: {
  query: DashboardQuery; category: string; metric?: string; navigate: (path: string) => void; onClose: () => void;
}) {
  const [page, setPage] = useState(1);
  const key = JSON.stringify({ ...query, category, metric, offset: (page - 1) * 20, limit: 20 });
  const state = useOperatingResource(useCallback(signal => dashboardApi.explanations(JSON.parse(key), signal), [key]), key);
  const data = state.data;
  const open = (path: string) => { onClose(); navigate(path); };
  return <Drawer title={category === 'unconfirmed' ? '未提交周报说明' : metric ? `${metrics[metric]}待核对原因` : '统计数据说明'} open onClose={onClose} size={760}>
    <p>“未提交”表示使用来源数据预览；“待核对”表示计算不完整。两者独立判断，与是否管理员无关。</p>
    {state.error && <Alert type="error" showIcon title={state.error instanceof ApiError && state.error.status === 404 ? '原因说明接口尚不可用，请同步更新后端服务' : state.error.message} description={data ? '以下为上次成功结果，当前未更新。' : undefined} action={<Button onClick={state.reload}>重试</Button>} />}
    {!data && !state.error && <p role="status">正在读取具体原因…</p>}
    {data && <>
      <div className="operating-explanation-summary"><span>{data.period.start} 至 {data.period.end} · {data.matching_project_count}个项目 / {data.total}个项目周</span><Button onClick={state.reload}>刷新原因</Button></div>
      <p className="weekly-note">核对时间：{formatDateTime(data.checked_at)}。来源更新后数量可能变化，以本次明细为准。</p>
      {!data.items.length && <Empty description="当前筛选范围暂无对应问题，数据可能已更新" />}
      {data.items.map(row => <section className="operating-explanation-item" key={`${row.project_id}:${row.week_start}`}>
        <h3>{row.project_name}</h3><p className="weekly-note">{row.project_code} · 业务周 {row.week_start} 至 {row.week_end}</p>
        <Space wrap><Tag>{row.report_status === 'UNSUBMITTED' ? '周报未提交 · 自动预览' : '周报已提交'}</Tag>
          <span>{row.affected_metrics.length ? `待核对指标：${row.affected_metrics.map(key => metrics[key] ?? key).join('、')}` : '指标可计算，尚待周报提交确认'}</span>
        </Space>
        {row.computed_at && <p className="weekly-note">已有计算结果时间：{formatDateTime(row.computed_at)}</p>}
        <ul className="operating-explanation-reasons">{row.reasons.map(reason => <li key={reason.code}>
          <strong>{reason.message}</strong>{reason.count > 1 && <span>（{reason.count}项）</span>}
          {reason.dates.length > 0 && <div>涉及日期：{reason.dates.join('、')}</div>}
          {reason.records.map(record => <div key={record.id}>{record.date} · {record.person_name || '姓名未登记'} / {record.employee_no || '工号未登记'} · 记录 #{record.id}{record.external_category && <span> · 来源外部类别：{record.external_category}</span>}</div>)}
          {reason.records_note && <div className="weekly-note">{reason.records_note}</div>}
          {reason.job_id && <div><span>对应同步任务 #{reason.job_id}{reason.job_status ? ` · ${jobStatuses[reason.job_status] ?? reason.job_status}` : ''}</span>
            {reason.can_view_job && <Button type="link" onClick={() => open(`/outputs/jobs/${reason.job_id}`)}>查看同步任务 #{reason.job_id}</Button>}
          </div>}
          {reason.job_errors.length > 0 && <div className="weekly-note">该任务全范围异常（不只本周）：{reason.job_errors.map(error => `${outputError(error.code)}：${error.count}条（${error.code}）`).join('；')}</div>}
        </li>)}</ul>
        <Space wrap>
          <Button onClick={() => open(row.report_id ? `/workbench/reports/${row.report_id}` : `/workbench/projects/${row.project_id}/weeks/${row.week_start}`)}>{row.report_id ? '查看周报及来源核对' : '查看周报预览及来源核对'}</Button>
          {row.can_create && <Button type="primary" onClick={() => open(`/workbench/projects/${row.project_id}/weeks/${row.week_start}`)}>填写该周周报</Button>}
        </Space>
      </section>)}
      <Pagination current={page} pageSize={20} total={data.total} showSizeChanger={false} onChange={setPage} />
    </>}
  </Drawer>;
}
