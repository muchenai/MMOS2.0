import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Form, Input, Modal, Pagination, Select, Space, Switch, Table, Tag, Typography } from 'antd';
import dayjs from 'dayjs';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import type { Capabilities, Schema } from '../projects/api';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { useMutation, useResource } from '../projects/useResource';
import { ResourceState } from '../projects/ResourceState';
import { incentiveAccess } from './access';
import { incentiveApi, type IncentiveJob, type IncentivePlan, type IncentiveSource } from './api';
import { IncentivePlanDrawer, IncentiveStatus } from './ProjectIncentivePlans';
import { incentiveFailure, incentiveTime } from './presentation';
import { IncentiveBackfill } from './IncentiveBackfill';
import './project-incentives.css';

export function IncentiveSyncSettings({ capabilities }: { capabilities: Capabilities }) {
  const access = incentiveAccess(capabilities);
  const [epoch, setEpoch] = useState(0);
  useEffect(() => {
    const clear = () => setEpoch(value => value + 1);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  return <div className="incentive-settings" key={`${epoch}:${JSON.stringify(access)}`}>
    <Alert type="info" showIcon title="项目专项激励方案审批" description="最终通过后归档方案与附件。同步不计算或发放奖金，也不会修改项目启动日期。" />
    {access.configure && <SourcePanel />}
    {(access.configure || access.retry) && <JobPanel allowRetry={access.retry} />}
    {access.link && <AssociationPanel />}
  </div>;
}

function MutationError({ error, reload }: { error?: Error; reload?: () => void }) {
  return error ? <Alert showIcon type="error" title={incentiveFailure(error.message)} action={error instanceof ApiError && error.status === 409 && reload ? <Button onClick={reload}>重新加载最新状态</Button> : undefined} /> : null;
}

function SourcePanel() {
  const state = useResource(incentiveApi.sources);
  const [selected, setSelected] = useState<number>();
  const [creating, setCreating] = useState(false);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const source = state.data.find(item => item.id === selected) ?? state.data[0];
  return <section className="incentive-panel" aria-label="激励审批来源">
    <Space wrap><Typography.Title level={3}>审批来源</Typography.Title><Button onClick={() => setCreating(!creating)}>{creating ? '取消新增' : '新增来源'}</Button></Space>
    {creating && <CreateSource onSaved={() => { setCreating(false); state.reload(); }} onDenied={state.deny} />}
    {!source ? <Typography.Text type="secondary">尚未配置来源，新增后默认停用。</Typography.Text> : <>
      <Select aria-label="审批来源" value={source.id} onChange={setSelected} options={state.data.map(item => ({ value: item.id, label: [item.company_name || '未命名公司', item.tenant_key].filter(Boolean).join(' / ') }))} />
      <SourceEditor key={`${source.id}:${source.generation}`} source={source} onSaved={state.reload} onDenied={state.deny} />
      <IncentiveBackfill key={`backfill:${source.id}:${source.generation}`} source={source} onDenied={state.deny} />
    </>}
  </section>;
}

type SourceValues = { company_id: number; tenant_key: string; activated_at: string };
function CreateSource({ onSaved, onDenied }: { onSaved: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(incentiveApi.sourceOptions);
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data.companies.length || !state.data.tenant_keys.length) return <Alert type="info" showIcon title="暂无可选公司或已允许租户，请联系集成管理员" />;
  return <CreateSourceForm options={state.data} onSaved={onSaved} onDenied={onDenied} />;
}
function CreateSourceForm({ options, onSaved, onDenied }: { options: Schema['ProjectIncentiveSourceOptions']; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <Form<SourceValues> layout="vertical" disabled={mutation.pending} initialValues={{ company_id: options.companies.length === 1 ? options.companies[0].id : undefined, tenant_key: options.tenant_keys.length === 1 ? options.tenant_keys[0] : undefined }} onFinish={values => void mutation.run(() => incentiveApi.createSource({ company_id: values.company_id, tenant_key: values.tenant_key, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}>
    <div className="incentive-form-grid">
      <Form.Item name="company_id" label="公司" rules={[{ required: true, message: '请选择公司' }]}><Select options={options.companies.map(company => ({ value: company.id, label: company.name }))} placeholder="选择权限范围内的公司" /></Form.Item>
      <Form.Item name="tenant_key" label="飞书租户" rules={[{ required: true, message: '请选择已允许的飞书租户' }]}><Select options={options.tenant_keys.map(key => ({ value: key, label: key }))} placeholder="选择已允许的飞书租户" /></Form.Item>
      <Form.Item name="activated_at" label="采集起始时间（本地时区）" rules={[{ required: true, message: '请明确采集起始时间' }]}><Input type="datetime-local" /></Form.Item>
    </div>
    <Typography.Paragraph type="secondary">仅绑定项目应用的固定审批定义。历史数据不会自动全量导入。</Typography.Paragraph>
    <MutationError error={mutation.error} />
    <Button type="primary" htmlType="submit" loading={mutation.pending}>保存来源</Button>
  </Form>;
}

function SourceEditor({ source, onSaved, onDenied }: { source: IncentiveSource; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <div className="incentive-panel">
    {!source.live_verified && <Alert type="warning" showIcon title="最终通过实例与附件归档验证尚未完成" description="应用可读取审批中的实例，仍不代表归档链路已验证。需以最终通过的实例完成三类附件归档核验后再启用同步。" />}
    <Descriptions size="small" column={1} items={[
      { key: 'app', label: '项目应用', children: source.app_id },
      { key: 'definition', label: '审批定义', children: source.approval_code },
      { key: 'last-poll', label: '最近补偿检查', children: source.last_poll_at ? incentiveTime(source.last_poll_at) : '尚未执行' },
    ]} />
    {source.last_error && <Alert type="warning" showIcon title="最近同步异常" description={incentiveFailure(source.last_error)} />}
    <Form<{ enabled: boolean; activated_at: string }> layout="vertical" initialValues={{ enabled: source.enabled, activated_at: source.activated_at ? dayjs(source.activated_at).format('YYYY-MM-DDTHH:mm') : '' }} disabled={mutation.pending}
      onFinish={values => void mutation.run(() => incentiveApi.updateSource(source.id, { generation: source.generation, enabled: values.enabled, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}>
      <Form.Item name="activated_at" label="采集起始时间（本地时区）" rules={[{ required: true, message: '请明确采集起始时间' }]}><Input type="datetime-local" /></Form.Item>
      <Form.Item name="enabled" label="启用同步" valuePropName="checked"><Switch disabled={mutation.pending || (!source.live_verified && !source.enabled)} /></Form.Item>
      <MutationError error={mutation.error} reload={onSaved} />
      <Button type="primary" htmlType="submit" loading={mutation.pending}>保存同步配置</Button>
    </Form>
  </div>;
}

function JobPanel({ allowRetry }: { allowRetry: boolean }) {
  const [page, setPage] = useState(1);
  return <section className="incentive-panel" aria-label="激励同步任务"><Typography.Title level={3}>同步任务</Typography.Title><JobPage key={page} page={page} setPage={setPage} allowRetry={allowRetry} /></section>;
}
function JobPage({ page, setPage, allowRetry }: { page: number; setPage: (page: number) => void; allowRetry: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.jobs((page - 1) * 20, signal), [page]));
  const mutation = useMutation(state.deny);
  const commands = useRef(new Map<number, string>());
  const [notice, setNotice] = useState('');
  const retry = (job: IncentiveJob) => {
    const key = commands.current.get(job.id) ?? createIdempotencyKey();
    commands.current.set(job.id, key);
    void mutation.run(() => incentiveApi.retry(job.id, key), () => { commands.current.delete(job.id); setNotice('已提交重试，请刷新查看处理结果'); state.reload(); });
  };
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  const labels: Record<string, string> = { PENDING: '待处理', PROCESSING: '处理中', SUCCEEDED: '已完成', FAILED: '失败', STALE: '来源已变更' };
  return <>
    {notice && <Alert type="success" showIcon title={notice} />}
    <MutationError error={mutation.error} reload={state.reload} />
    <Space><Typography.Text type="secondary">共 {state.data.total} 条任务</Typography.Text><Button disabled={mutation.pending} onClick={state.reload}>刷新任务</Button></Space>
    <Table<IncentiveJob> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 880 }} columns={[
      { title: '审批实例', dataIndex: 'instance_code' },
      { title: '来源', key: 'source', width: 200, render: (_, row) => [row.source_company_name, row.source_tenant_key].filter(Boolean).join(' / ') || '—' },
      { title: '状态', dataIndex: 'state', render: (value: string) => <Tag color={value === 'FAILED' ? 'error' : 'default'}>{labels[value] ?? '状态待核实'}</Tag> },
      { title: '尝试次数', dataIndex: 'attempt_count', width: 90 }, { title: '异常原因', dataIndex: 'error_code', render: incentiveFailure },
      { title: '更新时间', dataIndex: 'updated_at', render: incentiveTime },
      ...(allowRetry ? [{ title: '操作', key: 'action', render: (_: unknown, row: IncentiveJob) => row.state === 'FAILED' ? <Button loading={mutation.pending} onClick={() => retry(row)}>重试同步</Button> : '—' }] : []),
    ]} />
    <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} disabled={mutation.pending} onChange={setPage} />
  </>;
}

function AssociationPanel() {
  const [page, setPage] = useState(1);
  return <section className="incentive-panel" aria-label="待关联激励方案"><Typography.Title level={3}>待关联方案</Typography.Title><Typography.Text type="secondary">仅可关联权限范围内的项目。请核对审批中的项目名称、日期和附件；关联后不会随名称变化自动改绑。</Typography.Text><AssociationPage key={page} page={page} setPage={setPage} /></section>;
}
function AssociationPage({ page, setPage }: { page: number; setPage: (page: number) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.unmatched((page - 1) * 20, signal), [page]));
  const [selected, setSelected] = useState<number>();
  const [preview, setPreview] = useState<number>();
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    <Table<IncentivePlan> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 660 }} columns={[
      { title: '审批编号', dataIndex: 'serial_number', render: (value: string, row) => <Button type="link" onClick={() => setPreview(row.id)}>{value || `方案 #${row.id}`}</Button> },
      { title: '来源项目名称', dataIndex: 'source_project_name' }, { title: '状态', key: 'state', render: (_, row) => <IncentiveStatus plan={row} /> },
      { title: '关联异常', dataIndex: 'association_status', render: (value: string) => value === 'COMPANY_SCOPE_UNRESOLVED' ? '公司归属范围待确认' : value === 'UNMATCHED' ? '未找到唯一同名项目' : '关联状态待核实' },
      { title: '操作', key: 'action', render: (_, row) => <Button onClick={() => setSelected(row.id)}>选择关联项目</Button> },
    ]} />
    <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />
    {preview !== undefined && <IncentivePlanDrawer planId={preview} onClose={() => setPreview(undefined)} onDenied={state.deny} />}
    {selected !== undefined && <Modal title="关联激励方案" open footer={null} destroyOnHidden onCancel={() => setSelected(undefined)} width={700}><AssociationDetails key={selected} planId={selected} onSaved={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} /></Modal>}
  </>;
}

function AssociationDetails({ planId, onSaved, onDenied }: { planId: number; onSaved: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.detail(planId, signal), [planId]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data.can_link) return <Alert type="info" showIcon title="当前方案不可关联，请刷新方案状态或联系管理员" />;
  return <AssociationEditor plan={state.data} onSaved={onSaved} onDenied={onDenied} reload={state.reload} />;
}
function AssociationEditor({ plan, onSaved, onDenied, reload }: { plan: IncentivePlan; onSaved: () => void; onDenied: (error: Error) => void; reload: () => void }) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [target, setTarget] = useState<{ id: number; project_name: string; project_code: string }>();
  const mutation = useMutation(onDenied);
  const command = useRef<{ signature: string; key: string } | null>(null);
  const associate = () => {
    if (!target) return;
    const signature = `${plan.id}:${plan.version}:${target.id}`;
    if (command.current?.signature !== signature) command.current = { signature, key: createIdempotencyKey() };
    const body = { project_id: target.id, version: plan.version, request_id: command.current.key };
    void mutation.run(() => incentiveApi.associate(plan.id, body), onSaved);
  };
  return <div className="incentive-panel">
    <Typography.Text>审批来源项目：{plan.source_project_name} / {plan.serial_number || `#${plan.id}`}</Typography.Text>
    <Input.Search aria-label="搜索关联项目" placeholder="按项目名称搜索" disabled={mutation.pending} allowClear onSearch={value => { setSearch(value.trim()); setPage(1); setTarget(undefined); }} />
    <AssociationOptions key={`${search}:${page}`} planId={plan.id} search={search} page={page} setPage={value => { setPage(value); setTarget(undefined); }} target={target?.id} onSelect={setTarget} disabled={mutation.pending} />
    {target && <Alert type="info" title={`确认关联到：${target.project_code} ${target.project_name}`} description="请确认与审批中的实际项目一致。" />}
    <MutationError error={mutation.error} reload={reload} />
    <Button type="primary" disabled={!target} loading={mutation.pending} onClick={associate}>确认关联</Button>
  </div>;
}
function AssociationOptions({ planId, search, page, setPage, target, onSelect, disabled }: { planId: number; search: string; page: number; setPage: (page: number) => void; target?: number; onSelect: (target: { id: number; project_name: string; project_code: string }) => void; disabled: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.associationOptions(planId, search, (page - 1) * 20, signal), [planId, search, page]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <><Table rowKey="id" size="small" dataSource={state.data.items} pagination={false} columns={[{ title: '项目编号', dataIndex: 'project_code' }, { title: '项目名称', dataIndex: 'project_name' }, { title: '选择', key: 'select', render: (_, row) => <Button disabled={disabled} type={target === row.id ? 'primary' : 'default'} onClick={() => onSelect(row)}>{target === row.id ? '已选择' : '选择此项目'}</Button> }]} />
    <Pagination size="small" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} disabled={disabled} /></>;
}
