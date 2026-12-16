import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Empty, Form, Input, Modal, Pagination, Select, Space, Switch, Table, Tag, Typography } from 'antd';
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

const JOB_STATE_META: Record<string, { label: string; color: string }> = {
  PENDING: { label: '待处理', color: 'blue' },
  PROCESSING: { label: '处理中', color: 'processing' },
  SUCCEEDED: { label: '已完成', color: 'success' },
  FAILED: { label: '失败', color: 'error' },
  STALE: { label: '来源已变更', color: 'warning' },
};

export function IncentiveSyncSettings({ capabilities }: { capabilities: Capabilities }) {
  const access = incentiveAccess(capabilities);
  const [epoch, setEpoch] = useState(0);
  useEffect(() => {
    const clear = () => setEpoch(value => value + 1);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  return <div className="incentive-settings" key={`${epoch}:${JSON.stringify(access)}`}>
    <Alert
      className="incentive-intro-alert"
      type="info"
      showIcon
      title="项目专项激励方案审批"
      description="最终通过后归档方案与附件。同步不计算或发放奖金，也不会修改项目启动日期。"
    />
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
  const [backfillOpen, setBackfillOpen] = useState(false);

  if (!state.data) {
    return <section className="incentive-card" aria-label="激励审批来源">
      <header className="incentive-card-header">
        <div className="incentive-card-title"><h2>审批来源</h2></div>
      </header>
      <ResourceState error={state.error} reload={state.reload} />
    </section>;
  }

  const source = state.data.find(item => item.id === selected) ?? state.data[0];

  return <section className="incentive-card" aria-label="激励审批来源">
    <header className="incentive-card-header">
      <div className="incentive-card-title">
        <h2>审批来源</h2>
        {source && <Space wrap size={6}>
          <Tag color={source.enabled ? 'success' : 'default'}>{source.enabled ? '同步已启用' : '同步未启用'}</Tag>
          {!source.live_verified && <Tag color="warning">待完成归档核验</Tag>}
        </Space>}
      </div>
      <Space wrap className="incentive-card-actions">
        {source && <Button onClick={() => setBackfillOpen(value => !value)}>{backfillOpen ? '收起历史补采' : '历史补采'}</Button>}
        <Button type={creating ? 'default' : 'primary'} onClick={() => setCreating(!creating)}>{creating ? '取消新增' : '新增来源'}</Button>
      </Space>
    </header>

    {creating && <CreateSource onSaved={() => { setCreating(false); state.reload(); }} onDenied={state.deny} />}

    {!source ? (
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未配置来源，新增后默认停用。" />
    ) : (
      <div className="incentive-source-content">
        <div className="settings-panel-toolbar incentive-source-toolbar">
          <div className="incentive-source-selector">
            <span className="incentive-toolbar-label">当前审批来源</span>
            <Select
              aria-label="审批来源"
              className="incentive-source-select"
              value={source.id}
              onChange={next => { setSelected(next); setBackfillOpen(false); }}
              options={state.data.map(item => ({ value: item.id, label: [item.company_name || '未命名公司', item.tenant_key].filter(Boolean).join(' / ') }))}
            />
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>共 {state.data.length} 个已配置来源</Typography.Text>
        </div>

        <SourceEditor key={`${source.id}:${source.generation}`} source={source} onSaved={state.reload} onDenied={state.deny} />

        {backfillOpen && (
          <IncentiveBackfill key={`backfill:${source.id}:${source.generation}`} source={source} onDenied={state.deny} open />
        )}
      </div>
    )}
  </section>;
}

type SourceValues = { company_id: number; tenant_key: string; activated_at: string };
function CreateSource({ onSaved, onDenied }: { onSaved: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(incentiveApi.sourceOptions);
  if (!state.data) return <div className="incentive-subpanel"><ResourceState error={state.error} reload={state.reload} /></div>;
  if (!state.data.companies.length || !state.data.tenant_keys.length) {
    return <div className="incentive-subpanel"><Alert type="info" showIcon title="暂无可选公司或已允许租户，请联系集成管理员" /></div>;
  }
  return <CreateSourceForm options={state.data} onSaved={onSaved} onDenied={onDenied} />;
}
function CreateSourceForm({ options, onSaved, onDenied }: { options: Schema['ProjectIncentiveSourceOptions']; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <div className="incentive-subpanel">
    <div className="incentive-subpanel-header">
      <h3>新增审批来源</h3>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>仅绑定项目应用的固定审批定义。历史数据不会自动全量导入。</Typography.Text>
    </div>
    <Form<SourceValues>
      layout="vertical"
      disabled={mutation.pending}
      initialValues={{ company_id: options.companies.length === 1 ? options.companies[0].id : undefined, tenant_key: options.tenant_keys.length === 1 ? options.tenant_keys[0] : undefined }}
      onFinish={values => void mutation.run(() => incentiveApi.createSource({ company_id: values.company_id, tenant_key: values.tenant_key, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}
    >
      <div className="incentive-form-grid">
        <Form.Item name="company_id" label="公司" rules={[{ required: true, message: '请选择公司' }]}><Select options={options.companies.map(company => ({ value: company.id, label: company.name }))} placeholder="选择权限范围内的公司" /></Form.Item>
        <Form.Item name="tenant_key" label="飞书租户" rules={[{ required: true, message: '请选择已允许的飞书租户' }]}><Select options={options.tenant_keys.map(key => ({ value: key, label: key }))} placeholder="选择已允许的飞书租户" /></Form.Item>
        <Form.Item name="activated_at" label="采集起始时间（本地时区）" rules={[{ required: true, message: '请明确采集起始时间' }]}><Input type="datetime-local" /></Form.Item>
      </div>
      <MutationError error={mutation.error} />
      <div className="incentive-form-actions">
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存来源</Button>
      </div>
    </Form>
  </div>;
}

function SourceEditor({ source, onSaved, onDenied }: { source: IncentiveSource; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <div className="incentive-source-body">
    {!source.live_verified && <Alert type="warning" showIcon title="最终通过实例与附件归档验证尚未完成" description="应用可读取审批中的实例，仍不代表归档链路已验证。需以最终通过的实例完成三类附件归档核验后再启用同步。" />}
    {source.last_error && <Alert type="warning" showIcon title="最近同步异常" description={incentiveFailure(source.last_error)} />}
    <Descriptions
      className="incentive-meta-descriptions"
      bordered
      size="small"
      column={{ xs: 1, sm: 2, lg: 3 }}
      items={[
        { key: 'app', label: '项目应用', children: <span className="incentive-code">{source.app_id}</span> },
        { key: 'definition', label: '审批定义', children: <span className="incentive-code">{source.approval_code}</span> },
        { key: 'last-poll', label: '最近补偿检查', children: source.last_poll_at ? incentiveTime(source.last_poll_at) : '尚未执行' },
      ]}
    />
    <Form<{ enabled: boolean; activated_at: string }>
      className="incentive-sync-form"
      layout="vertical"
      initialValues={{ enabled: source.enabled, activated_at: source.activated_at ? dayjs(source.activated_at).format('YYYY-MM-DDTHH:mm') : '' }}
      disabled={mutation.pending}
      onFinish={values => void mutation.run(() => incentiveApi.updateSource(source.id, { generation: source.generation, enabled: values.enabled, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}
    >
      <div className="incentive-sync-form-row">
        <Form.Item name="activated_at" label="采集起始时间（本地时区）" rules={[{ required: true, message: '请明确采集起始时间' }]} className="incentive-sync-time-item">
          <Input type="datetime-local" />
        </Form.Item>
        <Form.Item name="enabled" label="启用同步" valuePropName="checked" className="incentive-sync-switch-item">
          <Switch disabled={mutation.pending || (!source.live_verified && !source.enabled)} />
        </Form.Item>
        <div className="incentive-sync-submit">
          <Button type="primary" htmlType="submit" loading={mutation.pending}>保存同步配置</Button>
        </div>
      </div>
      <MutationError error={mutation.error} reload={onSaved} />
    </Form>
  </div>;
}

function JobPanel({ allowRetry }: { allowRetry: boolean }) {
  const [page, setPage] = useState(1);
  return <section className="incentive-card" aria-label="激励同步任务">
    <JobPage key={page} page={page} setPage={setPage} allowRetry={allowRetry} />
  </section>;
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
  return <>
    <header className="incentive-card-header">
      <div className="incentive-card-title">
        <h2>同步任务</h2>
        {state.data && <Typography.Text type="secondary" style={{ fontSize: 13 }}>共 {state.data.total} 条任务</Typography.Text>}
      </div>
      {state.data && <Button disabled={mutation.pending} onClick={state.reload}>刷新任务</Button>}
    </header>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {notice && <Alert type="success" showIcon title={notice} />}
      <MutationError error={mutation.error} reload={state.reload} />
      <Table<IncentiveJob> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 880 }} columns={[
        { title: '审批实例', dataIndex: 'instance_code', width: 220, render: (value: string) => <span className="incentive-code">{value}</span> },
        { title: '来源', key: 'source', width: 210, render: (_, row) => [row.source_company_name, row.source_tenant_key].filter(Boolean).join(' / ') || '—' },
        {
          title: '状态',
          dataIndex: 'state',
          width: 112,
          render: (value: string) => {
            const meta = JOB_STATE_META[value];
            return <Tag color={meta?.color ?? 'default'}>{meta?.label ?? '状态待核实'}</Tag>;
          },
        },
        { title: '尝试次数', dataIndex: 'attempt_count', width: 88 },
        { title: '异常原因', dataIndex: 'error_code', render: incentiveFailure },
        { title: '更新时间', dataIndex: 'updated_at', width: 160, render: incentiveTime },
        ...(allowRetry ? [{ title: '操作', key: 'action', width: 108, render: (_: unknown, row: IncentiveJob) => row.state === 'FAILED' ? <Button size="small" loading={mutation.pending} onClick={() => retry(row)}>重试同步</Button> : '—' }] : []),
      ]} />
      <div className="incentive-pagination">
        <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} disabled={mutation.pending} onChange={setPage} />
      </div>
    </>}
  </>;
}

function AssociationPanel() {
  const [page, setPage] = useState(1);
  return <section className="incentive-card" aria-label="待关联激励方案">
    <AssociationPage key={page} page={page} setPage={setPage} />
  </section>;
}
function AssociationPage({ page, setPage }: { page: number; setPage: (page: number) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.unmatched((page - 1) * 20, signal), [page]));
  const [selected, setSelected] = useState<number>();
  const [preview, setPreview] = useState<number>();
  return <>
    <header className="incentive-card-header">
      <div className="incentive-card-title-block">
        <div className="incentive-card-title">
          <h2>待关联方案</h2>
          {state.data && <Typography.Text type="secondary" style={{ fontSize: 13 }}>共 {state.data.total} 份待关联</Typography.Text>}
        </div>
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>仅可关联权限范围内的项目。请核对审批中的项目名称、日期和附件；关联后不会随名称变化自动改绑。</Typography.Text>
      </div>
    </header>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Table<IncentivePlan> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 720 }} columns={[
        { title: '审批编号', dataIndex: 'serial_number', width: 180, render: (value: string, row) => <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => setPreview(row.id)}>{value || `方案 #${row.id}`}</Button> },
        { title: '来源项目名称', dataIndex: 'source_project_name' },
        { title: '状态', key: 'state', width: 180, render: (_, row) => <IncentiveStatus plan={row} /> },
        { title: '关联异常', dataIndex: 'association_status', width: 180, render: (value: string) => value === 'COMPANY_SCOPE_UNRESOLVED' ? '公司归属范围待确认' : value === 'UNMATCHED' ? '未找到唯一同名项目' : '关联状态待核实' },
        { title: '操作', key: 'action', width: 132, render: (_, row) => <Button size="small" onClick={() => setSelected(row.id)}>选择关联项目</Button> },
      ]} />
      <div className="incentive-pagination">
        <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />
      </div>
      {preview !== undefined && <IncentivePlanDrawer planId={preview} onClose={() => setPreview(undefined)} onDenied={state.deny} />}
      {selected !== undefined && <Modal title="关联激励方案" open footer={null} destroyOnHidden onCancel={() => setSelected(undefined)} width={720}><AssociationDetails key={selected} planId={selected} onSaved={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} /></Modal>}
    </>}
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
  return <div className="incentive-association-modal">
    <Typography.Text>审批来源项目：<strong>{plan.source_project_name}</strong> / {plan.serial_number || `#${plan.id}`}</Typography.Text>
    <Input.Search aria-label="搜索关联项目" placeholder="按项目名称搜索" disabled={mutation.pending} allowClear onSearch={value => { setSearch(value.trim()); setPage(1); setTarget(undefined); }} />
    <AssociationOptions key={`${search}:${page}`} planId={plan.id} search={search} page={page} setPage={value => { setPage(value); setTarget(undefined); }} target={target?.id} onSelect={setTarget} disabled={mutation.pending} />
    {target && <Alert type="info" showIcon title={`确认关联到：${target.project_code} ${target.project_name}`} description="请确认与审批中的实际项目一致。" />}
    <MutationError error={mutation.error} reload={reload} />
    <div className="incentive-modal-actions">
      <Button type="primary" disabled={!target} loading={mutation.pending} onClick={associate}>确认关联</Button>
    </div>
  </div>;
}
function AssociationOptions({ planId, search, page, setPage, target, onSelect, disabled }: { planId: number; search: string; page: number; setPage: (page: number) => void; target?: number; onSelect: (target: { id: number; project_name: string; project_code: string }) => void; disabled: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.associationOptions(planId, search, (page - 1) * 20, signal), [planId, search, page]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <>
    <Table rowKey="id" size="small" dataSource={state.data.items} pagination={false} columns={[
      { title: '项目编号', dataIndex: 'project_code', width: 160 },
      { title: '项目名称', dataIndex: 'project_name' },
      { title: '选择', key: 'select', width: 112, render: (_, row) => <Button size="small" disabled={disabled} type={target === row.id ? 'primary' : 'default'} onClick={() => onSelect(row)}>{target === row.id ? '已选择' : '选择此项目'}</Button> },
    ]} />
    <div className="incentive-pagination">
      <Pagination size="small" current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} disabled={disabled} />
    </div>
  </>;
}
