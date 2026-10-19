import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import { Alert, Button, Checkbox, Modal, Space } from 'antd';
import type { Capabilities } from '../projects/api';
import { EMPTY_CAPABILITIES } from '../projects/permissions';
import { usePersonLinkMutation, usePersonLinkResource } from './hooks';
import { ResourceState } from '../projects/ResourceState';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { personLinksApi, type LinkBatch, type LinkPerson, type Profile } from './api';
import { PersonLinkBoundary } from './access';
import { canPreviewLinks } from './permissions';
import { profileLabel } from './presentation';
import { PersonLinkBatch } from './PersonLinkBatch';
import './person-links.css';

type Props = { personIds: number[]; people?: LinkPerson[]; capabilities?: Capabilities; onClose: () => void; onApplied: () => void };
function trapTab(event: KeyboardEvent<HTMLDivElement>) {
  if (event.key !== 'Tab' || event.ctrlKey || event.altKey || event.metaKey) return;
  const controls = Array.from(event.currentTarget.querySelectorAll<HTMLElement>('button,input,select,textarea,a[href],summary,[tabindex]')).filter(element => element.tabIndex >= 0 && !element.matches(':disabled') && element.getAttribute('aria-disabled') !== 'true' && !element.closest('[hidden],[aria-hidden="true"]'));
  const first = controls[0];
  const last = controls.at(-1);
  if ((!event.shiftKey && document.activeElement === last) || (event.shiftKey && document.activeElement === first)) {
    event.preventDefault();
    (event.shiftKey ? last : first)?.focus();
  }
}
const renderDialog = (node: ReactNode) => <div onKeyDownCapture={trapTab}>{node}</div>;
export function PersonLinkPreview(props: Props) {
  const trigger = useRef(document.activeElement instanceof HTMLElement ? document.activeElement : null);
  useEffect(() => () => { if (trigger.current?.isConnected) trigger.current.focus(); }, []);
  const invalid = props.personIds.length === 0 || props.personIds.length > 100 || new Set(props.personIds).size !== props.personIds.length;
  return <PersonLinkBoundary>{invalid ? <Modal open title="身份关联预检" modalRender={renderDialog} footer={<Button onClick={props.onClose}>取消</Button>} onCancel={props.onClose}><Alert type="warning" title="请明确选择人员，每批最多 100 人，不能重复。" /></Modal> : <Preview {...props} />}</PersonLinkBoundary>;
}
function Preview({ personIds, people, capabilities = EMPTY_CAPABILITIES, onClose, onApplied }: Props) {
  const state = usePersonLinkResource(useCallback((signal: AbortSignal) => {
    if (people && personIds.every(id => people.some(row => row.person_id === id))) return Promise.resolve(people.filter(row => personIds.includes(row.person_id)));
    if (personIds.length === 1) return personLinksApi.person(personIds[0], signal).then(row => [row]);
    return Promise.reject(new Error('请从人员主库重新选择人员后预检。'));
  }, [personIds, people]));
  return <Modal open title={`身份关联预检 · ${personIds.length} 人`} width={960} modalRender={renderDialog} footer={null} onCancel={onClose} destroyOnHidden><Alert type="info" showIcon title="仅关联身份，不开通登录" description="按同租户稳定身份和准确工号核验；不会覆盖人员资料、替换已有绑定或授予权限。预检 10 分钟有效。" />
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <LoadedPreview people={state.data} capabilities={capabilities} onClose={onClose} onApplied={onApplied} />}
  </Modal>;
}
function LoadedPreview({ people, capabilities, onClose, onApplied }: { people: LinkPerson[]; capabilities: Capabilities; onClose: () => void; onApplied: () => void }) {
  const [profiles, setProfiles] = useState<Profile[]>(() => (['login', 'hr'] as Profile[]).filter(profile => people.some(row => row.links[profile].state !== 'LINKED' && row.links[profile].state !== 'CONFIG_UNAVAILABLE')));
  const [batch, setBatch] = useState<LinkBatch>();
  const mutation = usePersonLinkMutation();
  const key = useRef<{ basis: string; value: string } | undefined>(undefined);
  const canPreview = canPreviewLinks(capabilities) && people.every(row => row.can_preview);
  const create = () => {
    if (!canPreview || !profiles.length) return;
    const basis = profiles.join(',');
    if (key.current?.basis !== basis) key.current = { basis, value: createIdempotencyKey() };
    void mutation.run(() => personLinksApi.preview({ person_ids: people.map(row => row.person_id), profiles, idempotency_key: key.current!.value }), row => { key.current = undefined; setBatch(row); });
  };
  return <div className="person-link-preview">{!batch ? <><Space wrap>{(['login', 'hr'] as Profile[]).map(profile => <Checkbox key={profile} disabled={mutation.pending || !canPreview || people.every(row => row.links[profile].state === 'CONFIG_UNAVAILABLE')} checked={profiles.includes(profile)} onChange={event => setProfiles(current => event.target.checked ? [...current, profile] : current.filter(value => value !== profile))}>{profileLabel[profile]}</Checkbox>)}</Space>
    {mutation.error && <Alert type="error" title={mutation.error.message} />}
    <Space wrap><Button type="primary" disabled={!canPreview || !profiles.length || mutation.pending} loading={mutation.pending} onClick={create}>生成预检</Button><Button onClick={onClose}>取消</Button></Space></> : <PersonLinkBatch key={batch.id} initial={batch} people={people} capabilities={capabilities} onApplied={onApplied} onRecheck={() => setBatch(undefined)} onClose={onClose} />}</div>;
}
