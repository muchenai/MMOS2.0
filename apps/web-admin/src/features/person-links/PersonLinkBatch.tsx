import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Checkbox, Pagination, Space } from 'antd';
import type { Capabilities } from '../projects/api';
import { notifyLinkAccessLost, usePersonLinkMutation, usePersonLinkResource } from './hooks';
import { ResourceState } from '../projects/ResourceState';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { personLinksApi, type LinkBatch, type LinkItem, type LinkPerson, type Profile } from './api';
import { canConfirmLinks } from './permissions';
import { batchLabels, classificationLabels, executionLabels, linkError, profileLabel, refreshLabels } from './presentation';

const progressing = (status: LinkBatch['status']) => ['READING', 'CONFIRMED', 'RUNNING'].includes(status);
export function PersonLinkBatch({ initial, people, capabilities, onApplied, onRecheck, onClose }: { initial: LinkBatch; people: LinkPerson[]; capabilities: Capabilities; onApplied: () => void; onRecheck: () => void; onClose: () => void }) {
  const [batch, setBatch] = useState(initial);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<number[]>([]);
  const [expired, setExpired] = useState(() => Date.parse(initial.expires_at) <= Date.now());
  const [pollError, setPollError] = useState<Error>();
  const mutation = usePersonLinkMutation();
  const items = usePersonLinkResource(useCallback((signal: AbortSignal) => personLinksApi.items(batch.id, (page - 1) * 20, signal), [batch.id, page]));
  const reloadItems = items.reload;
  useEffect(() => { reloadItems(); }, [batch.version, batch.status, reloadItems]);
  const notified = useRef(false);
  const confirmKey = useRef<{ basis: string; value: string } | undefined>(undefined);
  useEffect(() => {
    const timer = window.setTimeout(() => setExpired(Date.parse(batch.expires_at) <= Date.now()), Math.min(2_147_483_647, Math.max(0, Date.parse(batch.expires_at) - Date.now())));
    return () => window.clearTimeout(timer);
  }, [batch.expires_at]);
  useEffect(() => {
    if (!progressing(batch.status) || pollError) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => { void personLinksApi.batch(batch.id, controller.signal).then(row => { if (!controller.signal.aborted) setBatch(row); }, error => { if (!controller.signal.aborted) { setPollError(error as Error); notifyLinkAccessLost(error as Error); } }); }, 2000);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [batch, pollError]);
  useEffect(() => {
    if (!notified.current && batch.selected_item_ids.length > 0 && ['SUCCEEDED', 'PARTIAL', 'FAILED'].includes(batch.status)) { notified.current = true; onApplied(); }
  }, [batch.status, batch.selected_item_ids.length, onApplied]);
  const eligible = (item: LinkItem) => ['READY', 'UNCHANGED'].includes(item.classification) && !item.error_code && Object.values(item.profiles).every(result => result.classification !== 'BLOCKED' && !result.error_code) && people.some(person => person.person_id === item.person_id && !!person.employee_no && person.can_confirm);
  const editable = batch.status === 'READY' && !expired && !mutation.pending && canConfirmLinks(capabilities);
  const selectionAllowed = selected.length > 0 && selected.every(id => items.data?.items.some(item => item.id === id && eligible(item)));
  const confirm = () => {
    if (!editable || !selectionAllowed || selected.length > 100) return;
    const basis = `${batch.version}:${[...selected].sort((a, b) => a - b).join(',')}`;
    if (confirmKey.current?.basis !== basis) confirmKey.current = { basis, value: createIdempotencyKey() };
    void mutation.run(() => personLinksApi.confirm(batch.id, { version: batch.version, item_ids: selected, idempotency_key: confirmKey.current!.value }), row => { setSelected([]); setBatch(row); items.reload(); });
  };
  const submitted = batch.selected_item_ids;
  const verificationItems = items.data?.items.filter(item => selected.length ? selected.includes(item.id) : eligible(item)) ?? [];
  const verificationOnly = verificationItems.length > 0 && verificationItems.every(item => item.classification === 'UNCHANGED');
  return <div className="person-link-batch"><Space wrap><strong role="status">{batchLabels[batch.status]}</strong><span>预检有效至 {formatDateTime(batch.expires_at)}</span><span>共 {batch.count} 人</span></Space>
    {(expired || batch.status === 'EXPIRED') && <Alert type="warning" title="预检已过期，请重新预检。" />}
    {batch.error_code && <Alert type="warning" title={linkError(batch.error_code)} />}
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    {pollError && <ResourceState error={pollError} reload={() => setPollError(undefined)} />}
    {!items.data ? <ResourceState error={items.error} reload={items.reload} /> : <><div className="person-link-items">{items.data.items.map(item => {
      const person = people.find(row => row.person_id === item.person_id);
      const nameDiffers = Boolean(person && Object.values(item.profiles).some(result => result.candidate && result.candidate.name !== person.name));
      return <article className="person-link-item" key={item.id}><div className="person-link-item-heading"><Checkbox aria-label={`选择人员 ${item.person_id}`} checked={(batch.status === 'READY' ? selected : submitted).includes(item.id)} disabled={!editable || !eligible(item)} onChange={event => setSelected(current => event.target.checked ? [...current, item.id] : current.filter(id => id !== item.id))}>{person?.name ?? `人员 ${item.person_id}`}</Checkbox><span>{batch.status === 'READY' || batch.status === 'READING' ? classificationLabels[item.classification] : executionLabels[item.execution_status]}</span></div>
        {item.error_code && <Alert type="warning" title={linkError(item.error_code)} />}
        {batch.status === 'READY' && !item.error_code && nameDiffers && <Alert type="warning" showIcon title="飞书姓名与本地不一致，请核对工号后确认" />}
        <div className="person-link-comparison"><div><strong>本地人员</strong><p>{person?.name ?? `人员 ${item.person_id}`}</p><p>工号：{person?.employee_no ?? '未填写'}</p></div><div><strong>飞书核验结果</strong>{Object.entries(item.profiles).map(([profile, result]) => <div key={profile}><span>{profileLabel[profile as Profile]} · {classificationLabels[result.classification]}</span>{result.error_code && <p>{linkError(result.error_code)}</p>}{result.candidate && <><p>{result.candidate.name}</p><p>工号：{result.candidate.employee_no}</p><p>部门：{result.candidate.department_labels.join('、') || '—'}</p><p>账号状态：{result.candidate.status === 'ACTIVE' ? '有效' : '停用'}</p>{result.candidate.technical && <details><summary>技术信息</summary><p>user_id：{result.candidate.technical.user_id}</p><p>open_id：{result.candidate.technical.open_id}</p><p>app_id：{result.candidate.technical.app_id}</p><p>tenant：{result.candidate.technical.tenant_key}</p></details>}</>}</div>)}</div></div>
        {!['READY', 'READING'].includes(batch.status) && <p>审批展示刷新：{refreshLabels[item.display_refresh_status]}</p>}
      </article>;
    })}</div><Pagination current={page} pageSize={20} total={items.data.count} showSizeChanger={false} onChange={value => { setSelected([]); setPage(value); }} /></>}
    <Space wrap>{batch.status === 'READY' && <Button type="primary" disabled={!editable || !selectionAllowed} loading={mutation.pending} onClick={confirm}>{verificationOnly ? '确认核验' : '确认关联'}（{selected.length}）</Button>}{!progressing(batch.status) && <Button disabled={mutation.pending} onClick={onRecheck}>重新预检</Button>}<Button onClick={onClose}>{progressing(batch.status) ? '关闭（后台继续）' : '取消'}</Button></Space>
  </div>;
}
