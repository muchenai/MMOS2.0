import { useCallback, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space } from 'antd';
import { PersonAvatar } from '@mmos/ui';
import { erpApi } from '../../shared/api/client';
import { api, result, type Schema } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';

type Action = 'retry' | 'recover_task' | 'request_non_renewal' | 'confirmer' | 'retry_notifications';
const labels: Record<Action, string> = { retry: '重试发放或归档', recover_task: '核对原签署任务', request_non_renewal: '办理撤销终止核对', confirmer: '指定确认人', retry_notifications: '重试通知' };

export function RenewalExecutionActions({ row, reload }: { row: Schema['ContractRenewalDetail']; reload: () => void }) {
  const [action, setAction] = useState<Action>();
  return <>
    <Space wrap style={{ marginTop: 16 }}>
      {row.notifications?.some(notice => ['FAILED', 'BLOCKED'].includes(notice.state)) && <Button onClick={() => setAction('retry_notifications')}>重试通知</Button>}
      {row.stage === '待PM确认' && <Button onClick={() => setAction('confirmer')}>指定确认人</Button>}
      {row.can_manage_signing && <Button onClick={() => setAction(row.signing_attempt_state === 'UNKNOWN' ? 'recover_task' : 'retry')}>{row.signing_attempt_state === 'UNKNOWN' ? labels.recover_task : labels.retry}</Button>}
      {row.stage === '签署中' && <Button onClick={() => setAction('request_non_renewal')}>办理撤销终止核对</Button>}
    </Space>
    {action && <Command key={`${row.id}:${row.round_no}:${row.version}:${action}`} row={row} action={action} close={() => setAction(undefined)} saved={() => { setAction(undefined); reload(); }} />}
  </>;
}

function Command({ row, action, close, saved }: { row: Schema['ContractRenewalDetail']; action: Action; close: () => void; saved: () => void }) {
  const [reason, setReason] = useState('');
  const [taskId, setTaskId] = useState('');
  const [personId, setPersonId] = useState<number>();
  const [search, setSearch] = useState('');
  const mutation = useMutation();
  const people = useResource(useCallback((signal: AbortSignal) => action === 'confirmer' ? api.people({ search, offset: 0, limit: 30 }, signal).then(page => page.items) : Promise.resolve([]), [action, search]));
  const valid = !!reason.trim() && (action !== 'recover_task' || !!taskId.trim()) && (action !== 'confirmer' || !!personId);
  return <Modal open title={labels[action]} onCancel={() => { if (!mutation.pending) close(); }} okText="确认办理" confirmLoading={mutation.pending} okButtonProps={{ disabled: !valid }} onOk={() => {
    if (!valid || mutation.pending) return;
    const common = { reason: reason.trim(), expected_round: row.round_no, expected_version: row.version };
    void mutation.run(() => action === 'confirmer'
      ? result(erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/confirmer', { params: { path: { renewal_id: row.id } }, body: { ...common, person_id: personId! } }))
      : result(erpApi.POST('/api/v1/hr/contract-renewals/{renewal_id}/signing', { params: { path: { renewal_id: row.id } }, body: { ...common, action, task_id: taskId.trim() || null } })), saved);
  }}>
    {action === 'request_non_renewal' && <Alert type="info" title="请先在法大大办理撤销或终止。系统读取到对应任务的确认结果后，将本轮更新为不续签。" />}
    <Form layout="vertical" disabled={mutation.pending}>
      {action === 'recover_task' && <Form.Item label="原请求实际建立的任务编号" required><Input aria-label="原签署任务编号" value={taskId} onChange={event => setTaskId(event.target.value)} maxLength={128} /></Form.Item>}
      {action === 'confirmer' && <Form.Item label="确认人" required>
        <Select aria-label="续签确认人" showSearch filterOption={false} onSearch={setSearch} value={personId} onChange={setPersonId} loading={people.loading}
          options={(people.data ?? []).filter(person => person.person_id !== row.person_id).map(person => ({
            value: person.person_id, label: `${person.name}（${person.employee_no}）`, person,
          }))}
          optionRender={({ data }) => (
            <>
              <PersonAvatar name={data.person.name} src={data.person.avatar_url} size={24} />
              <span>{data.label}</span>
            </>
          )}
        />
      </Form.Item>}
      <Form.Item label="办理依据" required><Input.TextArea aria-label="续签办理依据" value={reason} onChange={event => setReason(event.target.value)} maxLength={1000} /></Form.Item>
    </Form>
    {people.error && <Alert type="error" title="确认人读取失败" action={<Button onClick={people.reload}>重试</Button>} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
  </Modal>;
}
