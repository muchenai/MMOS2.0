import { Button, Collapse, Tag } from 'antd';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { jobStatuses, outputError } from '../output/presentation';
import { explanationJobs, groupReasons, type ExplanationRow } from './explanationPresentation';

const metrics: Record<string, string> = { value: '产值', cost: '成本', profit: '利润', margin: '利润率' };
const reportStatuses: Record<string, string> = { UNSUBMITTED: '周报未提交', SUBMITTED: '周报已提交', RECONCILIATION_REQUIRED: '来源待核对', NOT_REQUIRED: '本周无需填报' };
export function OperatingExplanationCard({ row, open }: { row: ExplanationRow; open: (path: string) => void }) {
  const groups = groupReasons(row.reasons);
  const jobs = explanationJobs(row.reasons);
  const summaryJobIds = new Set(groups.flatMap(group => group.jobId ? [group.jobId] : []));
  const reportPath = row.report_id ? `/workbench/reports/${row.report_id}` : `/workbench/projects/${row.project_id}/weeks/${row.week_start}`;
  return <section className="operating-review-card" aria-label={`${row.project_name} ${row.week_start}`}>
    <header className="operating-review-heading">
      <h3>{row.project_name}</h3>
      <Tag>{reportStatuses[row.report_status] ?? '周报状态待核对'}</Tag>
    </header>
    <p className="operating-review-meta">{row.project_code} · 业务周 {row.week_start} 至 {row.week_end}</p>
    <p className="operating-review-impact">{row.report_status === 'RECONCILIATION_REQUIRED' ? '先核对产出来源，当前不产生周报提交要求' : row.affected_metrics.length ? `影响指标：${row.affected_metrics.map(key => metrics[key] ?? key).join('、')}` : row.report_status === 'UNSUBMITTED' ? '指标可计算，待提交确认' : '指标可计算'}</p>
    {groups.length > 0 && <div className="operating-review-problems" aria-label="主要问题">
      {groups.map(group => {
        const job = jobs.find(item => item.id === group.jobId);
        return <div className="operating-review-problem" key={group.key}>
          <Tag color={group.topic === 'sync' || group.reasons.some(reason => reason.code === 'calculation:failed') ? 'error' : group.reasons.some(reason => reason.code === 'calculation:pending') ? 'processing' : 'warning'}>{group.label}</Tag>
          <div className="operating-review-problem-copy"><strong>{group.title}</strong><p>{group.advice}</p></div>
          {job ? job.canView ? <Button size="small" onClick={() => open(`/outputs/jobs/${job.id}`)}>查看同步任务 #{job.id}</Button> : <span className="operating-review-muted">无任务查看权限</span>
            : group.topic === 'source' && row.can_view_output ? <Button size="small" onClick={() => open(`/outputs/projects/${row.project_id}`)}>查看项目产出</Button>
            : null}
        </div>;
      })}
    </div>}
    {!groups.length && row.affected_metrics.length > 0 && <p>暂未定位具体原因，请查看来源核对。</p>}
    <footer className="operating-review-actions">
      <Button onClick={() => open(reportPath)}>{groups.some(group => group.topic === 'calculation') ? '查看计算与来源核对' : '查看来源核对'}</Button>
      {row.can_create && <Button type={row.affected_metrics.length ? 'default' : 'primary'} onClick={() => open(`/workbench/projects/${row.project_id}/weeks/${row.week_start}`)}>填写该周周报</Button>}
    </footer>
    {groups.length > 0 && <Collapse ghost className="operating-review-details" items={[{
      key: 'details', label: '展开明细', children: <>
        {row.computed_at && <p className="operating-review-muted">计算结果时间：{formatDateTime(row.computed_at)}</p>}
        {groups.map(group => <section className="operating-review-evidence" key={group.key}>
          <h4>{group.label}</h4>
          <ul>{group.reasons.map(reason => <li key={reason.code}>
            <div>{reason.message}{reason.count > 1 ? `（${reason.count} 项）` : ''}</div>
            {reason.dates.length > 0 && <p>涉及日期：{reason.dates.join('、')}</p>}
            {reason.records.map(record => <div className="operating-review-person" key={record.id}>{record.date} · {record.person_name || '姓名未登记'} / {record.employee_no || '工号未登记'} · 记录 #{record.id}{record.external_category ? ` · 外部类别：${record.external_category}` : ''}</div>)}
            {reason.records_note && <p className="operating-review-muted">{reason.records_note}</p>}
          </li>)}</ul>
        </section>)}
        {jobs.map(job => <section className="operating-review-evidence" key={job.id}>
          <div className="operating-review-job"><h4>同步任务 #{job.id}</h4><Tag>{jobStatuses[job.status || ''] || '状态未知'}</Tag>
            {!summaryJobIds.has(job.id) && (job.canView ? <Button type="link" onClick={() => open(`/outputs/jobs/${job.id}`)}>查看同步任务 #{job.id}</Button> : <span className="operating-review-muted">无任务查看权限</span>)}
          </div>
          {job.errors.size > 0 && <><p className="operating-review-scope">整个同步任务，非仅本周</p>
            <ul>{[...job.errors].map(([code, count]) => <li key={code}>{outputError(code)}：{count} 条</li>)}</ul></>}
        </section>)}
        <Collapse ghost size="small" items={[{ key: 'technical', label: '技术信息', children: <ul className="operating-review-technical">{row.reasons.map(reason => <li key={reason.code}><code>{reason.code}</code> · {reason.message}</li>)}</ul> }]} />
      </>,
    }]} />}
  </section>;
}
