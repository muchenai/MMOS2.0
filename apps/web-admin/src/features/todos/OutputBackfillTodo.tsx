import { Alert, Button, Descriptions, Form, Input, Space } from 'antd';
import { ObjectDetailPage } from '@mmos/ui';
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
  return <ObjectDetailPage title={task.title} description="产出历史补采审核 · 项目与日期以本次提交为准" actions={<Button onClick={() => navigate('/todos')}>返回待办中心</Button>}>
    <Descriptions bordered column={1} items={[
      { key: 'project', label: '项目', children: job.project_name }, { key: 'dates', label: '补采日期范围', children: `${job.date_from} 至 ${job.date_to}` },
      { key: 'source', label: '来源版本', children: job.source_version }, { key: 'initiator', label: '申请人', children: task.initiator_name },
      { key: 'status', label: '任务状态', children: jobStatuses[job.status] }, { key: 'reason', label: '申请说明', children: String(task.submitted_snapshot.reason || '—') },
    ]} />
    {mutation.error && <Alert type="error" showIcon title="审核未完成，请刷新状态后重试。" />}
    {task.can_review && <Form form={form} layout="vertical" disabled={mutation.pending} style={{ marginTop: 16 }}><Form.Item name="reason" label="处理原因" extra="退回时必填；通过时可填写审核意见。"><Input.TextArea showCount maxLength={1000} rows={3} /></Form.Item><Space><Button type="primary" disabled={mutation.pending} loading={mutation.pending} onClick={() => review('APPROVE')}>通过补采</Button><Button danger disabled={mutation.pending} loading={mutation.pending} onClick={() => review('RETURN')}>退回补采</Button></Space></Form>}
  </ObjectDetailPage>;
}
