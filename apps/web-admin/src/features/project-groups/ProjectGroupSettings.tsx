import { ApprovalRoutingSettings } from "../approval-routing/ApprovalRoutingSettings";
import { QuotationPolicySettings } from "../approval-routing/QuotationPolicySettings";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Empty, Form, Select, Space, Switch, Tabs, Tag } from 'antd';
import { PageState } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { usePersistedState } from '../../shared/navigation/usePersistedState';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { groupApi, type GroupConfiguration } from './api';
import './project-groups.css';
import { OutputPersonTypeSettings } from '../output-person-types/OutputPersonTypeSettings';
import { canManageOutputPersonTypes, canViewOutputPersonTypes } from '../output-person-types/access';
import { canOpenIncentiveSettings } from '../project-incentives/access';
import { IncentiveSyncSettings } from '../project-incentives/IncentiveSyncSettings';
import { ProjectTrainingPolicySettings } from '../hr/ProjectTrainingPolicySettings';

export default function ProjectGroupSettings({ capabilities }: { capabilities: Capabilities }) {
  const group = capabilities.operations?.['integration.configure_project_groups'] === true;
  const configure = capabilities.operations?.['approval.configure_project_approval'] === true;
  const viewTypes = canViewOutputPersonTypes(capabilities);
  const incentive = canOpenIncentiveSettings(capabilities);
  const trainingPolicy = capabilities.operations?.['hr.configure_project_training'] === true;
  // 报价审批策略只作用于 flow_revision < 7 的旧流程项目；新单按 rev7 时这里的配置对任何单据都不生效，不再显示。
  // 子项目立项（含初始报价）统一由“立项审批”中的子项目策略配置。
  const legacyQuotationPolicies = (capabilities.flow_revision ?? 1) < 7;
  const [selected, setSelected] = usePersistedState<string>(
    'settings.projectGroups.tab',
    'approval',
    { normalize: (raw) => (typeof raw === 'string' && raw ? raw : 'approval') },
  );
  const items = [
    ...(configure ? [{ key: 'approval', label: '立项审批', children: <ApprovalRoutingSettings /> }] : []),
    ...(configure && legacyQuotationPolicies ? [{ key: 'quotation', label: '报价审批', children: <QuotationPolicySettings /> }] : []),
    ...(group ? [{ key: 'groups', label: '自动建群', children: <ConfigurationPage /> }] : []),
    ...(viewTypes ? [{ key: 'output-types', label: '产出人员类型', children: <OutputPersonTypeSettings allowManage={canManageOutputPersonTypes(capabilities)} /> }] : []),
    ...(incentive ? [{ key: 'incentives', label: '激励方案同步', children: <IncentiveSyncSettings capabilities={capabilities} /> }] : []),
    ...(trainingPolicy ? [{ key: 'training-policies', label: '项目培训周期', children: <ProjectTrainingPolicySettings /> }] : []),
  ];
  const activeKey = items.some(item => item.key === selected) ? selected : items[0]?.key;
  if (!group && !configure && !viewTypes && !incentive && !trainingPolicy) return <PageState state="forbidden" />;
  return <div className="project-group-settings">
    <h1 id="page-title" tabIndex={-1}>项目配置</h1>

    <Tabs className="project-settings-tabs" activeKey={activeKey} onChange={setSelected} destroyOnHidden items={items} />
  </div>;
}
const FALLBACK_AUTOMATIC_MEMBERS: Schema['GroupAutomaticMemberRule'][] = [
  { code: 'pm', label: '责任 PM', description: '立项申请指定的项目经理（子项目为子项目责任 PM）；自动入群并设为群主', group_role: 'OWNER', required: true },
  { code: 'pa', label: 'PA', description: '立项申请填写的 PA（支持多人），未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'qa_lead', label: 'QA 负责人', description: '立项申请填写的 QA 负责人（支持多人），未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'deputy_pm', label: '代理 PM', description: '立项申请填写的代理 PM，未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'mentor_pm', label: '带教 PM', description: '立项申请填写的带教 PM，未填时不拉入', group_role: 'MEMBER', required: false },
  { code: 'initiator', label: '立项发起人', description: '提交该次立项申请的操作人，与项目角色重复时自动去重', group_role: 'MEMBER', required: true },
  { code: 'bot', label: '系统建群助手', description: '自动入群并完成项目群创建', group_role: 'BOT', required: true },
];

function automaticMemberBadge(rule: Schema['GroupAutomaticMemberRule']) {
  if (rule.group_role === 'OWNER') return <Tag color="blue">自动设为群主</Tag>;
  if (rule.group_role === 'BOT') return <Tag>系统助手</Tag>;
  return rule.required ? <Tag color="cyan">必拉入</Tag> : <Tag>已填写时拉入</Tag>;
}

function ConfigurationPage() {
  const state = useResource(groupApi.configurations, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = useState<number>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data.find(row => row.sync_config_id === selected) ?? state.data[0];
  return <section className="settings-panel group-settings-panel" aria-label="自动建群设置">
    <header className="settings-panel-header">
      <div>
        <h2>自动建群设置</h2>
        <p className="group-note">立项审核通过后，自动将提交时的项目角色、发起人以及下方额外配置的部门与人员拉入飞书项目群，并设责任 PM 为群主。</p>
      </div>
    </header>
    {config ? <>
      <div className="settings-panel-toolbar group-context-toolbar">
        <div className="group-context-selector">
          <span className="group-context-label">所属公司</span>
          <Select
            aria-label="所属公司"
            className="group-context-select"
            value={config.sync_config_id}
            onChange={setSelected}
            options={state.data.map(row => ({ value: row.sync_config_id, label: [row.company_name, row.tenant_name].filter(Boolean).join(' / ') }))}
          />
        </div>
        <Space wrap size={8}>
          <Tag color={config.enabled ? 'success' : 'default'}>{config.enabled ? '已启用自动建群' : '已停用自动建群'}</Tag>
          {!config.execution_enabled && <Tag color="blue">服务暂未开通</Tag>}
        </Space>
      </div>
      <ConfigurationEditor key={`${config.sync_config_id}:${config.version}`} config={config} onSaved={state.reload} onDenied={state.deny} />
    </> : <Empty description="暂无可用的建群公司配置，请联系管理员完成飞书企业开通。" />}
  </section>;
}
function ConfigurationEditor({ config, onSaved, onDenied }: { config: GroupConfiguration; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [form] = Form.useForm();
  const [error, setError] = useState<Error>();
  const [pending, setPending] = useState(false);
  const lock = useRef(false), active = useRef(true);
  const replay = useRef<{ payload: string; key: string } | null>(null);
  useEffect(() => {
    active.current = true;
    const invalidate = () => { active.current = false; form.resetFields(); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    return () => { active.current = false; window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate); };
  }, [form]);
  const save = async () => {
    if (lock.current || !active.current) return;
    lock.current = true; setPending(true); setError(undefined);
    try {
      const values = await form.validateFields();
      if (!active.current) return;
      const body = { version: config.version, enabled: values.enabled, person_ids: [...new Set<number>(values.person_ids ?? [])].sort((a, b) => a - b), department_ids: [...new Set<number>(values.department_ids ?? [])].sort((a, b) => a - b) };
      const payload = JSON.stringify(body);
      if (replay.current?.payload !== payload) replay.current = { payload, key: createIdempotencyKey() };
      await groupApi.save(config.sync_config_id, { ...body, idempotency_key: replay.current.key });
      if (active.current) onSaved();
    } catch (cause) {
      if (!active.current || (cause && typeof cause === 'object' && 'errorFields' in cause)) return;
      const failure = cause instanceof Error ? cause : new Error('保存失败，请重试');
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) { active.current = false; form.resetFields(); onDenied(failure); }
      else setError(failure);
    } finally { lock.current = false; if (active.current) setPending(false); }
  };
  const automaticMembers = config.automatic_members?.length ? config.automatic_members : FALLBACK_AUTOMATIC_MEMBERS;
  return <div className="group-config-section">
    {!config.execution_enabled && <Alert type="info" showIcon title="自动建群服务暂未开通" description="当前可先保存设置；服务开通后，仅对新提交并审核通过的立项生效。" />}
    {error && <Alert type="error" showIcon title={error.message} action={error instanceof ApiError && error.status === 409 ? <Button onClick={onSaved}>重新加载配置</Button> : undefined} />}
    <div className="group-config-workspace">
      <div className="group-config-main">
        <Form form={form} layout="vertical" initialValues={{ enabled: config.enabled, person_ids: config.person_ids, department_ids: config.department_ids }}>
          <div className="group-enable-card">
            <div className="group-enable-row">
              <div>
                <h3>建群开关</h3>
                <p className="group-note">关闭后不再为新立项自动建群；已建成的项目群不受影响。</p>
              </div>
              <Form.Item name="enabled" label="启用自动建群" valuePropName="checked" className="group-enable-switch-item">
                <Switch aria-label="启用自动建群" />
              </Form.Item>
            </div>
          </div>
          <div className="group-extra-section">
            <h3>额外拉入成员</h3>
            <div className="group-config-grid">
              <Form.Item name="department_ids" label="额外加入的部门"><AudienceSelect syncConfigId={config.sync_config_id} kind="departments" initialOptions={config.departments} disabled={pending} onDenied={onDenied} /></Form.Item>
              <Form.Item name="person_ids" label="额外加入的人员"><AudienceSelect syncConfigId={config.sync_config_id} kind="people" initialOptions={config.people} disabled={pending} onDenied={onDenied} /></Form.Item>
            </div>
            <p className="group-note">部门仅包含本部门在职人员（不含下级子部门），重复人员自动合并；两项留空时仅拉入右侧默认人员。群成员以立项提交时为准，后续修改不影响已提交的申请。</p>
          </div>
          <footer className="group-config-actions">
            <Button aria-label="保存配置" type="primary" loading={pending} onClick={() => void save()}>保存配置</Button>
          </footer>
        </Form>
      </div>
      <section className="group-auto-members" aria-label="默认自动拉入人员">
        <div className="group-auto-members-header">
          <h3>默认自动拉入人员（无需手动选择）</h3>
          <p className="group-note">以下项目角色在立项审核通过后自动入群，创建完成后群主为项目责任 PM。</p>
        </div>
        <ul className="group-auto-member-list">
          {automaticMembers.map(rule => <li key={rule.code} className="group-auto-member-item">
            <div className="group-auto-member-title">
              <span className="group-auto-member-label">{rule.label}</span>
              {automaticMemberBadge(rule)}
            </div>
            <p className="group-auto-member-desc">{rule.description}</p>
          </li>)}
        </ul>
        <p className="group-note group-auto-members-footnote">手填的“客户经理”不自动入群；单次建群最多 50 名普通成员。若责任 PM 的飞书账号已离职或停用，将暂停建群。</p>
      </section>
    </div>
  </div>;
}


function AudienceSelect({ id, value = [], onChange, syncConfigId, kind, initialOptions = [], disabled, onDenied }: {
  id?: string; value?: number[]; onChange?: (value: number[]) => void; syncConfigId: number;
  kind: 'people' | 'departments'; initialOptions?: Schema['GroupOption'][]; disabled: boolean; onDenied: (error: Error) => void;
}) {
  const [search, setSearch] = useState('');
  const [labels, setLabels] = useState(new Map<number, string>());
  const state = useResource(useCallback((signal: AbortSignal) => groupApi.options(syncConfigId, search, signal), [syncConfigId, search]));
  useEffect(() => {
    if (state.error instanceof ApiError && [401, 403, 404].includes(state.error.status)) onDenied(state.error);
  }, [state.error, onDenied]);
  const known = new Map([...initialOptions.map(row => [row.id, row.label] as const), ...labels]);
  const choices = new Map((state.data?.[kind] ?? []).map(row => [row.id, { value: row.id, label: row.label }]));
  for (const key of value) if (!choices.has(key)) choices.set(key, { value: key, label: known.get(key) ?? '选项已失效' });
  return <Space orientation="vertical" style={{ width: '100%' }}>
    <Select<number[]> id={id} aria-label={kind === 'people' ? '额外加入的人员' : '额外加入的部门'} mode="multiple" allowClear value={value} disabled={disabled} style={{ width: '100%' }}
      showSearch={{ filterOption: false, onSearch: setSearch }} loading={state.loading} options={[...choices.values()]}
      placeholder={kind === 'people' ? '搜索姓名或工号，可选择多人' : '搜索部门名称，可选择多个部门'}
      notFoundContent={state.loading ? '正在搜索…' : '未找到匹配选项'}
      onChange={next => { setLabels(previous => new Map([...previous, ...next.map(key => [key, choices.get(key)?.label ?? known.get(key) ?? '选项已失效'] as const)])); onChange?.([...new Set(next)]); }} />
    {state.error && <Alert type="error" title="选项加载失败，已保留当前选择" action={<Button onClick={state.reload}>重新加载选项</Button>} />}
  </Space>;
}
