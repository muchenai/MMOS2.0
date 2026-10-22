import { ApprovalRoutingSettings } from "../approval-routing/ApprovalRoutingSettings";
import { QuotationPolicySettings } from "../approval-routing/QuotationPolicySettings";
import { RoutingTaskQueue } from "../approval-routing/RoutingAssignment";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, App, Button, Empty, Form, Select, Space, Switch, Tabs } from 'antd';
import { PageState } from '@mmos/ui';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useResource } from '../projects/useResource';
import { groupApi, type GroupConfiguration } from './api';
import './project-groups.css';

export default function ProjectGroupSettings({ capabilities }: { capabilities: Capabilities }) {
  const group = capabilities.operations?.['integration.configure_project_groups'] === true;
  const configure = capabilities.operations?.['approval.configure_project_approval'] === true;
  const reassign = capabilities.operations?.['approval.reassign_project_approval'] === true;
  const [selected, setSelected] = useState('approval');
  const items = [
    ...(configure ? [{ key: 'approval', label: '立项审批', children: <ApprovalRoutingSettings /> }] : []),
    ...(configure ? [{ key: 'quotation', label: '报价审批', children: <QuotationPolicySettings /> }] : []),
    ...(group ? [{ key: 'groups', label: '自动建群', children: <ConfigurationPage /> }] : []),
    ...(reassign ? [{ key: 'tasks', label: '待办改派', children: <RoutingTaskQueue /> }] : []),
  ];
  const activeKey = items.some(item => item.key === selected) ? selected : items[0]?.key;
  if (!group && !configure && !reassign) return <PageState state="forbidden" />;
  return <div className="project-group-settings">
    <h1 id="page-title" tabIndex={-1}>项目配置</h1>
    <p className="group-note settings-intro">集中管理项目审批规则、自动建群与待办分派。</p>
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
    <p className="group-note">审核立项通过后，按提交时冻结的项目人员、CEO 与 PMO 部门成员创建飞书项目群。</p>
    {config ? <>
      <Form layout="vertical"><Form.Item label="已验证的公司与租户"><Select aria-label="已验证的公司与租户" value={config.sync_config_id} onChange={setSelected} options={state.data.map(row => ({ value: row.sync_config_id, label: `${row.company_name} / ${row.tenant_name}` }))} /></Form.Item></Form>
      <ConfigurationEditor key={`${config.sync_config_id}:${config.version}`} config={config} onSaved={state.reload} onDenied={state.deny} />
    </> : <Empty description="暂无已验证的同步配置，请联系集成管理员完成公司与租户验证。" />}
  </div>;
}
function ConfigurationEditor({ config, onSaved, onDenied }: { config: GroupConfiguration; onSaved: () => void; onDenied: (error: Error) => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [search, setSearch] = useState('');
  const options = useResource(useCallback((signal: AbortSignal) => groupApi.options(config.sync_config_id, search, signal), [config.sync_config_id, search]));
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
  useEffect(() => {
    if (options.error instanceof ApiError && [401, 403, 404].includes(options.error.status)) { active.current = false; onDenied(options.error); }
  }, [options.error, onDenied]);
  const save = async () => {
    if (lock.current || !active.current) return;
    lock.current = true; setPending(true); setError(undefined);
    try {
      const values = await form.validateFields();
      if (!active.current) return;
      const body = { version: config.version, enabled: values.enabled, ceo_person_id: values.ceo_person_id ?? null, pmo_department_id: values.pmo_department_id ?? null };
      const payload = JSON.stringify(body);
      if (replay.current?.payload !== payload) replay.current = { payload, key: createIdempotencyKey() };
      await groupApi.save(config.sync_config_id, { ...body, idempotency_key: replay.current.key });
      if (active.current) { void message.success('配置已保存'); onSaved(); }
    } catch (cause) {
      if (!active.current || (cause && typeof cause === 'object' && 'errorFields' in cause)) return;
      const failure = cause instanceof Error ? cause : new Error('保存失败，请重试');
      if (failure instanceof ApiError && [401, 403, 404].includes(failure.status)) { active.current = false; form.resetFields(); onDenied(failure); }
      else setError(failure);
    } finally { lock.current = false; if (active.current) setPending(false); }
  };
  const selectedOptions = (rows: Schema['GroupOption'][] | undefined, id: number | null | undefined, label: string) => {
    const values = (rows ?? []).map(row => ({ value: row.id, label: row.label }));
    if (id && !values.some(row => row.value === id)) values.unshift({ value: id, label });
    return values;
  };
  return <section className="group-config-section" aria-label="自动建群设置">
    {!config.execution_enabled && <Alert type="info" showIcon title="当前暂不执行自动建群" description="配置可以保存。服务启用后，仅对新提交并审核通过的立项生效。" />}
    {error && <Alert type="error" showIcon title={error.message} action={error instanceof ApiError && error.status === 409 ? <Button onClick={onSaved}>重新加载配置</Button> : undefined} />}
    {options.error && <Alert type="error" title="可选人员与部门加载失败，已保留当前选择" action={<Button onClick={options.reload}>重新加载选项</Button>} />}
    <Form form={form} layout="vertical" initialValues={{ enabled: config.enabled, ceo_person_id: config.ceo_person_id, pmo_department_id: config.pmo_department_id }}>
      <div className="group-config-grid">
        <Form.Item name="ceo_person_id" label="CEO" dependencies={['enabled']} rules={[({ getFieldValue }) => ({ required: getFieldValue('enabled'), message: '请选择 CEO' })]}><Select aria-label="CEO" showSearch filterOption={false} onSearch={setSearch} allowClear loading={options.loading} options={selectedOptions(options.data?.people, config.ceo_person_id, config.ceo_label)} /></Form.Item>
        <Form.Item name="pmo_department_id" label="PMO 部门" dependencies={['enabled']} rules={[({ getFieldValue }) => ({ required: getFieldValue('enabled'), message: '请选择 PMO 部门' })]}><Select aria-label="PMO 部门" showSearch filterOption={false} onSearch={setSearch} allowClear loading={options.loading} options={selectedOptions(options.data?.departments, config.pmo_department_id, config.pmo_department_label)} /></Form.Item>
      </div>
      <Form.Item name="enabled" label="启用自动建群" valuePropName="checked"><Switch /></Form.Item>
      <p className="group-note">仅包含所选 PMO 部门在职且主任职有效的人员。成员范围在立项提交时冻结，后续配置变更不会替换已提交的成员。</p>
      <Space wrap><Button aria-label="保存配置" type="primary" loading={pending} onClick={() => void save()}>保存配置</Button><span className="group-note">配置版本 {config.version}</span></Space>
    </Form>
  </section>;
}
