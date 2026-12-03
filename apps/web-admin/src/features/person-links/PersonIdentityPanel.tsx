import { useCallback, useState } from 'react';
import { IdentityRows } from '@mmos/ui';
import { Button, Space, Typography } from 'antd';
import type { Capabilities } from '../projects/api';
import { usePersonLinkResource } from './hooks';
import { ResourceState } from '../projects/ResourceState';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { personLinksApi, type Profile } from './api';
import { PersonLinkBoundary } from './access';
import { canPreviewLinks, canReadLinks } from './permissions';
import { accessLabels, linkLabels, profileLabel } from './presentation';
import { PersonLinkPreview } from './PersonLinkPreview';
import { PersonLinkHistory } from './PersonLinkHistory';

const technicalFieldLabels: Record<string, string> = {
  open_id: '飞书 Open ID',
  union_id: '飞书 Union ID',
  user_id: '飞书 User ID',
  app_id: '应用 ID',
  tenant_key: '租户标识',
  employee_no: '工号',
};

export function PersonIdentityPanel(props: { personId: number; capabilities: Capabilities; onApplied?: () => void; compact?: boolean }) {
  return canReadLinks(props.capabilities) ? <PersonLinkBoundary><IdentityPanel {...props} /></PersonLinkBoundary> : null;
}
function IdentityPanel({ personId, capabilities, onApplied, compact }: { personId: number; capabilities: Capabilities; onApplied?: () => void; compact?: boolean }) {
  const state = usePersonLinkResource(useCallback((signal: AbortSignal) => personLinksApi.person(personId, signal), [personId]), { preserveDataOnReload: true });
  const [preview, setPreview] = useState(false);
  const [history, setHistory] = useState(false);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const person = state.data;
  return <section className="person-identity" aria-label="飞书身份关联"><Space wrap>{!compact && <Typography.Title level={2}>飞书关联</Typography.Title>}{canPreviewLinks(capabilities) && person.can_preview && <Button onClick={() => setPreview(true)}>核验关联</Button>}<Button onClick={() => setHistory(value => !value)}>{history ? '收起关联记录' : '查看关联记录'}</Button></Space>
    <IdentityRows rows={[...(['login', 'hr'] as Profile[]).map(profile => ({ key: profile, label: profileLabel[profile], status: linkLabels[person.links[profile].state], detail: <>{person.links[profile].reason || (compact ? '' : '已通过身份核验')}{person.links[profile].verified_at && ` · 上次核验 ${formatDateTime(person.links[profile].verified_at)}`}</> })), { key: 'access', label: '登录访问', status: accessLabels[person.login_access], detail: compact ? null : '仅关联身份，不开通登录' }]} />
    {(['login', 'hr'] as Profile[]).some(profile => person.links[profile].technical) && <details><summary>技术信息</summary>{(['login', 'hr'] as Profile[]).map(profile => person.links[profile].technical && <dl key={profile}><dt>{profileLabel[profile]}</dt>{Object.entries(person.links[profile].technical!).map(([key, value]) => <dd key={key}>{technicalFieldLabels[key] ?? key}：{value ?? '—'}</dd>)}</dl>)}</details>}
    {history && <PersonLinkHistory personId={personId} />}
    {preview && <PersonLinkPreview personIds={[personId]} people={[person]} capabilities={capabilities} onClose={() => setPreview(false)} onApplied={() => { state.reload(); onApplied?.(); }} />}
  </section>;
}
