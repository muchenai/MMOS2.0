import { Alert, Button, Form, Input, Space } from 'antd';
import { ReviewWorkspace } from '@mmos/ui';
import { ReviewFacts } from './SubmissionDetails';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { formatDateTime } from '../../shared/presentation/dateTime';
import type { Schema } from '../projects/api';
import { useMutation } from '../projects/useResource';
import { refreshTodos, todoApi } from './api';
import { jobStatuses } from '../output/presentation';
export function OutputBackfillTodo({ task, navigate, reload, deny }: { task: Schema['OutputBackfillTodoDetail']; navigate: (path: string) => void; reload: () => void; deny: (error: Error) => void }) {
  const mutation = useMutation(deny);
  const [form] = Form.useForm<{ reason: string }>();
  const job = task.output_request;
  const review = (decision: 'APPROVE' | 'RETURN') => {
    const reason = (form.getFieldValue('reason') || '').trim();
    if (decision === 'RETURN' && !reason) { form.setFields([{ name: 'reason', errors: ['请填写退回原因'] }]); return; }
    void mutation.run(() => todoApi.review(task.id, job.version, decision, reason), () => { refreshTodos(); reload(); });
  };
  return <ReviewWorkspace title={task.title} description="产出历史补采审核 · 项目与日期以本次提交为准" actions={<Button onClick={() => navigate('/todos')}>返回待办中心</Button>}
    status={<EnumTag domain="todo" value={task.status} />} metadata={[{ key: 'initiator', label: '申请人', value: task.initiator_name }, { key: 'created', label: '提交时间', value: formatDateTime(task.created_at) }]}
    stickyDecision decisionLayout={task.can_review ? 'sidebar' : 'summary'} historyExpanded={!task.can_review}
    history={<p className="review-history-empty">{task.handled_at ? `处理时间：${formatDateTime(task.handled_at)}` : '暂无处理记录'}</p>}
    decision={<>
    {mutation.error && <Alert type="error" showIcon title="审核未完成，请刷新状态后重试。" />}
    {task.can_review ? <><h2>补采审核</h2><Form form={form} layout="vertical" disabled={mutation.pending}><Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea showCount maxLength={1000} rows={3} /></Form.Item><Space wrap><Button type="primary" disabled={mutation.pending} loading={mutation.pending} onClick={() => review('APPROVE')}>通过补采</Button><Button danger disabled={mutation.pending} loading={mutation.pending} onClick={() => review('RETURN')}>退回补采</Button></Space></Form></> : <p className="review-history-empty">此待办当前不可处理，可查看本次补采申请。</p>}
    </>}>
    <ReviewFacts title="补采范围" fields={[
      { key: 'project', label: '项目', value: job.project_name, wide: true }, { key: 'dates', label: '补采日期范围', value: `${job.date_from} 至 ${job.date_to}` },
      { key: 'status', label: '任务状态', value: jobStatuses[job.status] }, { key: 'source', label: '来源版本', value: job.source_version },
      { key: 'reason', label: '申请说明', value: String(task.submitted_snapshot.reason || '—'), wide: true },
    ]} />
  </ReviewWorkspace>;
}
