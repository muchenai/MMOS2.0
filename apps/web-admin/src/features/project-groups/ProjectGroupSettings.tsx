import { ApprovalRoutingSettings } from "../approval-routing/ApprovalRoutingSettings";
import { QuotationPolicySettings } from "../approval-routing/QuotationPolicySettings";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Empty, Form, Select, Space, Switch, Tabs } from 'antd';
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
  const [selected, setSelected] = usePersistedState<string>(
    'settings.projectGroups.tab',
    'approval',
    { normalize: (raw) => (typeof raw === 'string' && raw ? raw : 'approval') },
  );
  const items = [
    ...(configure ? [{ key: 'approval', label: '立项审批', children: <ApprovalRoutingSettings /> }] : []),
    ...(configure ? [{ key: 'quotation', label: '报价审批', children: <QuotationPolicySettings /> }] : []),
    ...(group ? [{ key: 'groups', label: '自动建群', children: <ConfigurationPage /> }] : []),
    ...(viewTypes ? [{ key: 'output-types', label: '产出人员类型', children: <OutputPersonTypeSettings allowManage={canManageOutputPersonTypes(capabilities)} /> }] : []),
    ...(incentive ? [{ key: 'incentives', label: '激励审批同步', children: <IncentiveSyncSettings capabilities={capabilities} /> }] : []),
    ...(trainingPolicy ? [{ key: 'training-policies', label: '项目培训周期', children: <ProjectTrainingPolicySettings /> }] : []),
  ];
  const activeKey = items.some(item => item.key === selected) ? selected : items[0]?.key;
  if (!group && !configure && !viewTypes && !incentive && !trainingPolicy) return <PageState state="forbidden" />;
  return <div className="project-group-settings">
    <h1 id="page-title" tabIndex={-1}>项目配置</h1>

    <Tabs className="project-settings-tabs" activeKey={activeKey} onChange={setSelected} destroyOnHidden items={items} />
  </div>;
}
function ConfigurationPage() {
  const state = useResource(groupApi.configurations, { refreshOnPermissionsChanged: true });
  const [selected, setSelected] = useState<number>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const config = state.data.find(row => row.sync_config_id === selected) ?? state.data[0];
  return <div className="settings-panel">
    <h2>自动建群设置</h2>
    <p className="group-note">审核立项通过后，按提交时冻结的项目人员及配置的额外部门、人员创建飞书项目群。</p>
    {config ? <>
      <Form layout="vertical"><Form.Item label="已验证的公司与租户"><Select aria-label="已验证的公司与租户" value={config.sync_config_id} onChange={setSelected} options={state.data.map(row => ({ value: row.sync_config_id, label: [row.company_name, row.tenant_name].filter(Boolean).join(' / ') }))} /></Form.Item></Form>
      <ConfigurationEditor key={`${config.sync_config_id}:${config.version}`} config={config} onSaved={state.reload} onDenied={state.deny} />
    </> : <Empty description="暂无已验证的同步配置，请联系集成管理员完成公司与租户验证。" />}
  </div>;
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
  return <section className="group-config-section" aria-label="自动建群设置">
    {!config.execution_enabled && <Alert type="info" showIcon title="当前暂不执行自动建群" description="配置可以保存。服务启用后，仅对新提交并审核通过的立项生效。" />}
    {error && <Alert type="error" showIcon title={error.message} action={error instanceof ApiError && error.status === 409 ? <Button onClick={onSaved}>重新加载配置</Button> : undefined} />}
    <Form form={form} layout="vertical" initialValues={{ enabled: config.enabled, person_ids: config.person_ids, department_ids: config.department_ids }}>
      <div className="group-config-grid">
        <Form.Item name="department_ids" label="额外加入的部门"><AudienceSelect syncConfigId={config.sync_config_id} kind="departments" initialOptions={config.departments} disabled={pending} onDenied={onDenied} /></Form.Item>
        <Form.Item name="person_ids" label="额外加入的人员"><AudienceSelect syncConfigId={config.sync_config_id} kind="people" initialOptions={config.people} disabled={pending} onDenied={onDenied} /></Form.Item>
      </div>
      <Form.Item name="enabled" label="启用自动建群" valuePropName="checked"><Switch /></Form.Item>
      <p className="group-note">部门、人员均可单选、多选或留空。部门仅包含本部门在职且主任职有效的人员，不包含下级部门；与项目角色重复的人员只加入一次。两项留空时仅加入项目角色人员和发起人。成员在立项提交时冻结，后续配置变更不替换已提交的成员。</p>
      <Space wrap><Button aria-label="保存配置" type="primary" loading={pending} onClick={() => void save()}>保存配置</Button></Space>
    </Form>
  </section>;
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
