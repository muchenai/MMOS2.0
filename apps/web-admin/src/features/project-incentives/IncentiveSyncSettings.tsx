import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Empty, Form, Input, Modal, Pagination, Select, Space, Switch, Table, Tag, Typography } from 'antd';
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
import { formatCompanyTenant, incentiveFailure, incentiveTime } from './presentation';
import { IncentiveBackfill } from './IncentiveBackfill';
import './project-incentives.css';

const JOB_STATE_META: Record<string, { label: string; color: string }> = {
  PENDING: { label: '等待同步', color: 'blue' },
  PROCESSING: { label: '同步中', color: 'processing' },
  SUCCEEDED: { label: '已同步', color: 'success' },
  FAILED: { label: '同步失败', color: 'error' },
  STALE: { label: '配置已更新（无需处理）', color: 'default' },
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
      title="自动同步飞书中已通过的激励方案与附件"
      description="仅作存档查看，不会自动核算或发放奖金，也不会修改项目启动日期。"
    />
    {access.link && <AssociationPanel />}
    {access.configure && <SourcePanel />}
    {(access.configure || access.retry) && <JobPanel allowRetry={access.retry} />}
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
    return <section className="incentive-card" aria-label="同步设置">
      <header className="incentive-card-header">
        <div className="incentive-card-title"><h2>同步设置</h2></div>
      </header>
      <ResourceState error={state.error} reload={state.reload} />
    </section>;
  }

  const source = state.data.find(item => item.id === selected) ?? state.data[0];

  return <section className="incentive-card" aria-label="同步设置">
    <header className="incentive-card-header">
      <div className="incentive-card-title">
        <h2>同步设置</h2>
        {source && <Space wrap size={6}>
          <Tag color={source.enabled ? 'success' : 'default'}>{source.enabled ? '自动同步已开启' : '自动同步未开启'}</Tag>
          {!source.live_verified && <Tag color="warning">待管理员开通</Tag>}
        </Space>}
      </div>
      <Space wrap className="incentive-card-actions">
        {source && <Button onClick={() => setBackfillOpen(value => !value)}>{backfillOpen ? '收起历史同步' : '补同步历史审批'}</Button>}
        <Button type={creating ? 'default' : 'primary'} onClick={() => setCreating(!creating)}>{creating ? '取消添加' : '添加公司'}</Button>
      </Space>
    </header>

    {creating && <CreateSource onSaved={() => { setCreating(false); state.reload(); }} onDenied={state.deny} />}

    {!source ? (
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂未添加同步公司，添加后默认关闭自动同步。" />
    ) : (
      <div className="incentive-source-content">
        <div className="settings-panel-toolbar incentive-source-toolbar">
          <div className="incentive-source-selector">
            <span className="incentive-toolbar-label">所属公司</span>
            <Select
              aria-label="所属公司"
              className="incentive-source-select"
              value={source.id}
              onChange={next => { setSelected(next); setBackfillOpen(false); }}
              options={state.data.map(item => ({ value: item.id, label: formatCompanyTenant(item.company_name, item.tenant_name) }))}
            />
          </div>
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>
            {source.last_poll_at ? `上次自动同步：${incentiveTime(source.last_poll_at)}` : `共 ${state.data.length} 家公司`}
          </Typography.Text>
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
    return <div className="incentive-subpanel"><Alert type="info" showIcon title="暂无可添加的公司或飞书企业，请联系管理员开通" /></div>;
  }
  return <CreateSourceForm options={state.data} onSaved={onSaved} onDenied={onDenied} />;
}
function CreateSourceForm({ options, onSaved, onDenied }: { options: Schema['ProjectIncentiveSourceOptions']; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  const tenantItems = options.tenants?.length
    ? options.tenants.map(item => ({ value: item.tenant_key, label: item.name?.trim() || item.tenant_key }))
    : options.tenant_keys.map(key => ({ value: key, label: key }));
  const singleTenant = tenantItems.length === 1;
  return <div className="incentive-subpanel">
    <div className="incentive-subpanel-header">
      <h3>添加同步公司</h3>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>仅同步起始时间之后新通过的激励审批，更早的历史审批可单独补同步。</Typography.Text>
    </div>
    <Form<SourceValues>
      layout="vertical"
      disabled={mutation.pending}
      initialValues={{ company_id: options.companies.length === 1 ? options.companies[0].id : undefined, tenant_key: singleTenant ? tenantItems[0].value : undefined }}
      onFinish={values => void mutation.run(() => incentiveApi.createSource({ company_id: values.company_id, tenant_key: values.tenant_key, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}
    >
      {singleTenant && <Form.Item name="tenant_key" hidden><Input /></Form.Item>}
      <div className={singleTenant ? 'incentive-form-grid incentive-form-grid--two' : 'incentive-form-grid'}>
        <Form.Item name="company_id" label="公司" rules={[{ required: true, message: '请选择公司' }]}><Select options={options.companies.map(company => ({ value: company.id, label: company.name }))} placeholder="选择公司" /></Form.Item>
        {!singleTenant && (
          <Form.Item name="tenant_key" label="飞书企业" rules={[{ required: true, message: '请选择飞书企业' }]}><Select options={tenantItems} placeholder="选择飞书企业" /></Form.Item>
        )}
        <Form.Item name="activated_at" label="从何时起同步" rules={[{ required: true, message: '请选择同步起始时间' }]}><Input type="datetime-local" /></Form.Item>
      </div>
      <MutationError error={mutation.error} />
      <div className="incentive-form-actions">
        <Button type="primary" htmlType="submit" loading={mutation.pending}>保存设置</Button>
      </div>
    </Form>
  </div>;
}

function SourceEditor({ source, onSaved, onDenied }: { source: IncentiveSource; onSaved: () => void; onDenied: (error: Error) => void }) {
  const mutation = useMutation(onDenied);
  return <div className="incentive-source-body">
    {!source.live_verified && <Alert type="warning" showIcon title="首次开启前需由管理员完成飞书附件联通确认" description="管理员完成首次联通确认后，即可开启自动同步。" />}
    {source.last_error && <Alert type="warning" showIcon title="最近一次同步出现异常" description={incentiveFailure(source.last_error)} />}
    <Form<{ enabled: boolean; activated_at: string }>
      className="incentive-sync-form"
      layout="vertical"
      initialValues={{ enabled: source.enabled, activated_at: source.activated_at ? dayjs(source.activated_at).format('YYYY-MM-DDTHH:mm') : '' }}
      disabled={mutation.pending}
      onFinish={values => void mutation.run(() => incentiveApi.updateSource(source.id, { generation: source.generation, enabled: values.enabled, activated_at: new Date(values.activated_at).toISOString() }), onSaved)}
    >
      <div className="incentive-sync-form-row">
        <Form.Item name="activated_at" label="从何时起同步" extra="仅同步此时间之后通过的审批" rules={[{ required: true, message: '请选择同步起始时间' }]} className="incentive-sync-time-item">
          <Input type="datetime-local" />
        </Form.Item>
        <Form.Item name="enabled" label="自动同步" valuePropName="checked" className="incentive-sync-switch-item">
          <Switch aria-label="自动同步" disabled={mutation.pending || (!source.live_verified && !source.enabled)} />
        </Form.Item>
        <div className="incentive-sync-submit">
          <Button type="primary" htmlType="submit" loading={mutation.pending}>保存设置</Button>
        </div>
      </div>
      <MutationError error={mutation.error} reload={onSaved} />
    </Form>
  </div>;
}

function formatJobRecord(row: IncentiveJob) {
  const label = [row.source_project_name, row.serial_number].filter(Boolean).join(' · ');
  if (label) return <span>{label}</span>;
  return <span className="incentive-code">{row.instance_code}</span>;
}

function JobPanel({ allowRetry }: { allowRetry: boolean }) {
  const [page, setPage] = useState(1);
  const [onlyIncomplete, setOnlyIncomplete] = useState(false);
  return <section className="incentive-card" aria-label="同步记录">
    <JobPage
      key={`${onlyIncomplete}:${page}`}
      page={page}
      setPage={setPage}
      onlyIncomplete={onlyIncomplete}
      setOnlyIncomplete={next => { setOnlyIncomplete(next); setPage(1); }}
      allowRetry={allowRetry}
    />
  </section>;
}
function JobPage({
  page,
  setPage,
  onlyIncomplete,
  setOnlyIncomplete,
  allowRetry,
}: {
  page: number;
  setPage: (page: number) => void;
  onlyIncomplete: boolean;
  setOnlyIncomplete: (next: boolean) => void;
  allowRetry: boolean;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.jobs((page - 1) * 20, signal, onlyIncomplete), [page, onlyIncomplete]));
  const mutation = useMutation(state.deny);
  const commands = useRef(new Map<number, string>());
  const [notice, setNotice] = useState('');
  const retry = (job: IncentiveJob) => {
    const key = commands.current.get(job.id) ?? createIdempotencyKey();
    commands.current.set(job.id, key);
    void mutation.run(() => incentiveApi.retry(job.id, key), () => { commands.current.delete(job.id); setNotice('已重新提交同步，稍后刷新可查看最新状态'); state.reload(); });
  };
  return <>
    <header className="incentive-card-header">
      <div className="incentive-card-title">
        <h2>同步记录</h2>
        {state.data && <Typography.Text type="secondary" style={{ fontSize: 13 }}>共 {state.data.total} 条</Typography.Text>}
      </div>
      <Space wrap size={12}>
        <Space size={6}>
          <Switch size="small" aria-label="仅看异常或处理中" checked={onlyIncomplete} disabled={mutation.pending} onChange={setOnlyIncomplete} />
          <Typography.Text type="secondary" style={{ fontSize: 13 }}>仅看异常 / 处理中</Typography.Text>
        </Space>
        {state.data && <Button disabled={mutation.pending} onClick={state.reload}>刷新</Button>}
      </Space>
    </header>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {notice && <Alert type="success" showIcon title={notice} />}
      <MutationError error={mutation.error} reload={state.reload} />
      <Table<IncentiveJob> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 760 }} columns={[
        { title: '审批单 / 项目', key: 'record', width: 220, render: (_, row) => formatJobRecord(row) },
        { title: '所属公司', key: 'source', width: 180, render: (_, row) => formatCompanyTenant(row.source_company_name, row.source_tenant_name) },
        {
          title: '状态',
          dataIndex: 'state',
          width: 150,
          render: (value: string) => {
            const meta = JOB_STATE_META[value];
            return <Tag color={meta?.color ?? 'default'}>{meta?.label ?? '状态待确认'}</Tag>;
          },
        },
        { title: '说明', dataIndex: 'error_code', render: incentiveFailure },
        { title: '更新时间', dataIndex: 'updated_at', width: 160, render: incentiveTime },
        ...(allowRetry ? [{ title: '操作', key: 'action', width: 108, render: (_: unknown, row: IncentiveJob) => row.state === 'FAILED' ? <Button size="small" loading={mutation.pending} onClick={() => retry(row)}>重新同步</Button> : '—' }] : []),
      ]} />
      <div className="incentive-pagination">
        <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} disabled={mutation.pending} onChange={setPage} />
      </div>
    </>}
  </>;
}

function AssociationPanel() {
  const [page, setPage] = useState(1);
  return <section className="incentive-card" aria-label="待匹配项目的方案">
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
          <h2>待匹配项目的方案</h2>
          {state.data && <Typography.Text type="secondary" style={{ fontSize: 13 }}>共 {state.data.total} 份待匹配</Typography.Text>}
        </div>
        <Typography.Text type="secondary" style={{ fontSize: 13 }}>以下审批未能自动匹配到项目，请核对项目名称与日期后手动匹配（匹配后固定不变）。</Typography.Text>
      </div>
    </header>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <>
      <Table<IncentivePlan> size="small" rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 720 }} columns={[
        { title: '审批编号', dataIndex: 'serial_number', width: 180, render: (value: string, row) => <Button type="link" size="small" style={{ paddingInline: 0 }} onClick={() => setPreview(row.id)}>{value || `方案 #${row.id}`}</Button> },
        { title: '审批单中的项目名', dataIndex: 'source_project_name' },
        { title: '状态', key: 'state', width: 180, render: (_, row) => <IncentiveStatus plan={row} /> },
        { title: '未匹配原因', dataIndex: 'association_status', width: 200, render: (value: string) => value === 'COMPANY_SCOPE_UNRESOLVED' ? '所属公司待确认' : value === 'UNMATCHED' ? '未找到同名项目（或存在重名）' : '待人工确认' },
        { title: '操作', key: 'action', width: 112, render: (_, row) => <Button size="small" onClick={() => setSelected(row.id)}>匹配项目</Button> },
      ]} />
      <div className="incentive-pagination">
        <Pagination current={page} total={state.data.total} pageSize={20} showSizeChanger={false} onChange={setPage} />
      </div>
      {preview !== undefined && <IncentivePlanDrawer planId={preview} onClose={() => setPreview(undefined)} onDenied={state.deny} />}
      {selected !== undefined && <Modal title="匹配对应项目" open footer={null} destroyOnHidden onCancel={() => setSelected(undefined)} width={720}><AssociationDetails key={selected} planId={selected} onSaved={() => { setSelected(undefined); state.reload(); }} onDenied={state.deny} /></Modal>}
    </>}
  </>;
}

function AssociationDetails({ planId, onSaved, onDenied }: { planId: number; onSaved: () => void; onDenied: (error: Error) => void }) {
  const state = useResource(useCallback((signal: AbortSignal) => incentiveApi.detail(planId, signal), [planId]));
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  if (!state.data.can_link) return <Alert type="info" showIcon title="当前方案暂不可匹配，请刷新状态或联系管理员" />;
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
    <Typography.Text>审批单项目名：<strong>{plan.source_project_name}</strong>（{plan.serial_number || `#${plan.id}`}）</Typography.Text>
    <Input.Search aria-label="搜索匹配项目" placeholder="按项目名称搜索" disabled={mutation.pending} allowClear onSearch={value => { setSearch(value.trim()); setPage(1); setTarget(undefined); }} />
    <AssociationOptions key={`${search}:${page}`} planId={plan.id} search={search} page={page} setPage={value => { setPage(value); setTarget(undefined); }} target={target?.id} onSelect={setTarget} disabled={mutation.pending} />
    {target && <Alert type="info" showIcon title={`确认匹配到：${target.project_code} ${target.project_name}`} description="请确认与审批单中的实际项目一致。" />}
    <MutationError error={mutation.error} reload={reload} />
    <div className="incentive-modal-actions">
      <Button type="primary" disabled={!target} loading={mutation.pending} onClick={associate}>确认匹配</Button>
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
