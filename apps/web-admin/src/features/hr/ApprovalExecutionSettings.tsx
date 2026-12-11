import { useCallback, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox, Descriptions, Empty, Form, Input, Modal, Space, Table, Typography } from 'antd';
import { ClampedCellText, useStickyStack } from '@mmos/ui';
import type { Capabilities } from '../projects/api';
import { canOperate } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { createIdempotencyKey } from '../../shared/api/idempotencyKey';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedEntityState } from '../../shared/navigation/usePersistedState';
import { hrApi } from './api';
import { ApprovalExecutionMappings } from './ApprovalExecutionMappings';

type Configuration = Awaited<ReturnType<typeof hrApi.executionConfigurations>>['items'][number];
type Preflight = Awaited<ReturnType<typeof hrApi.executionPreflight>>;
const types = ['PROBATION_CONVERSION', 'POSITION_TRANSFER', 'RESIGNATION', 'PERSONAL_INFO_CHANGE'] as const;
const cutoffFormatter = new Intl.DateTimeFormat('zh-CN', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', fractionalSecondDigits: 3, hourCycle: 'h23' });
function formatCutoff(value: string) {
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '—';
  const parts = Object.fromEntries(cutoffFormatter.formatToParts(date).map(part => [part.type, part.value]));
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}.${parts.fractionalSecond}`;
}

export function ApprovalExecutionSettings({ capabilities }: { capabilities: Capabilities }) {
  if (!canOperate(capabilities, 'integration.configure_hr_approvals')) return <Alert type="info" showIcon title="当前账号无权配置人事审批自动生效。" />;
  return <ConfigurationList capabilities={capabilities} />;
}

function ConfigurationList({ capabilities }: { capabilities: Capabilities }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.executionConfigurations(signal), []), { refreshOnPermissionsChanged: true });
  if (!state.data) return <ResourceState error={state.error} reload={state.reload} />;
  return <Space vertical size="large" style={{ width: '100%' }}>
    <Alert type="info" showIcon title="只核验启用起点后新发起的审批，启用前观察记录保留查询。" description="按北京时间执行：转正、调岗在生效日零点，离职在最后工作日次日零点。未来计划到期会重新核验飞书。个人信息变更只核验该类型启用后发起、经飞书批准的本人申请。暂停后恢复沿用各自首次启用起点。" />
    {!state.data.items.length && <Empty description="暂无可配置的 HR 审批公司" />}
    {state.data.items.map(config => <ConfigurationEditor key={`${config.config_id}:${config.version}:${config.config_version}`} capabilities={capabilities} config={config} onSaved={state.reload} onDenied={state.deny} />)}
  </Space>;
}

function ConfigurationEditor({ config, capabilities, onSaved, onDenied }: { config: Configuration; capabilities: Capabilities; onSaved: () => void; onDenied: (error: Error) => void }) {
  const [enabledTypes, setEnabledTypes] = useState<Configuration['enabled_types']>(config.enabled_types);
  const initialExpiry = config.valid_until ? formatDateTime(config.valid_until).replace(' ', 'T') : '';
  const [expiry, setExpiry] = useState(initialExpiry);
  const [preflight, setPreflight] = useState<Preflight>();
  const [confirm, setConfirm] = useState<'enable' | 'pause' | 'save'>();
  const mutation = useMutation(onDenied);
  const check = useMutation(onDenied);
  const dirty = expiry !== initialExpiry || [...enabledTypes].sort().join(',') !== [...config.enabled_types].sort().join(',');
  const validExpiry = !expiry || Number.isFinite(Date.parse(`${expiry}:00+08:00`));
  const busy = mutation.pending || check.pending;
  const canEnable = config.can_manage && config.runtime_enabled && !dirty && enabledTypes.length > 0 && preflight?.can_enable === true;
  function save(enabled: boolean, pause = false) {
    if (!config.can_manage || mutation.pending || (!pause && (!validExpiry || !enabledTypes.length))) return;
    void mutation.run(() => hrApi.saveExecutionConfiguration(config.config_id, {
      version: config.version, enabled, enabled_types: pause ? config.enabled_types : enabledTypes,
      valid_until: pause || expiry === initialExpiry ? config.valid_until : expiry ? `${expiry}:00+08:00` : null,
      idempotency_key: createIdempotencyKey(),
    }), onSaved);
  }
  return <Card title={config.company_name} extra={config.enabled ? '自动生效已开启' : '自动生效已暂停'}>
    {!config.runtime_enabled && <Alert type="warning" showIcon title="运行开关未开启，当前无法开启自动生效。" />}
    <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={[
      { key: 'start', label: '首次启用起点（北京时间）', children: config.started_at ? formatCutoff(config.started_at) : '尚未启用，由服务器在首次开启时确定' },
      ...(config.personal_info_started_at ? [{ key: 'personal-info-start', label: '个人信息变更启用起点（北京时间）', children: formatCutoff(config.personal_info_started_at) }] : []),
      { key: 'scan', label: '最近核查时间', children: formatDateTime(config.last_scan_at) },
      { key: 'mapping', label: '目标映射', children: `部门 ${config.department_mapping_count} 项 · 职位 ${config.position_mapping_count} 项` },
    ]} />
    {config.last_scan_error && <Alert type="warning" showIcon title="最近核查未完成" description={config.last_scan_error} />}
    <Form layout="vertical" style={{ marginTop: 16 }}>
      <Form.Item label="自动生效的审批类型" validateStatus={enabledTypes.length ? undefined : 'error'} help={enabledTypes.length ? undefined : '至少选择一种审批类型'}>
        <Checkbox.Group disabled={!config.can_manage || busy} value={enabledTypes} options={types.map(value => ({ value, label: enumLabel('hrApprovalType', value) }))} onChange={values => { setEnabledTypes(types.filter(type => values.includes(type))); setPreflight(undefined); }} />
      </Form.Item>
      <Form.Item label="授权有效期（北京时间）" extra="到期后停止执行；留空时是否可开启由预检判断。" validateStatus={validExpiry ? undefined : 'error'} help={validExpiry ? undefined : '请填写有效的北京时间'}>
        <Input aria-label="授权有效期（北京时间）" type="datetime-local" value={expiry} disabled={!config.can_manage || busy} onChange={event => { setExpiry(event.target.value); setPreflight(undefined); }} />
      </Form.Item>
      {dirty && <Alert type="info" title="开启前须保存配置并重新预检。" />}
      {(check.error || (!confirm && mutation.error)) && <Alert type="error" showIcon title={(mutation.error ?? check.error)?.message} description="输入已保留；重新读取将丢弃未保存修改。" action={<Button disabled={busy} onClick={onSaved}>重新读取配置</Button>} />}
      <Space wrap>
        <Button disabled={!config.can_manage || !dirty || busy || !validExpiry || !enabledTypes.length} loading={mutation.pending} onClick={() => config.enabled ? setConfirm('save') : save(false)}>保存配置</Button>
        <Button disabled={!config.can_manage || !enabledTypes.length || busy} loading={check.pending} onClick={() => { setPreflight(undefined); void check.run(() => hrApi.executionPreflight(config.config_id, new AbortController().signal, enabledTypes), setPreflight); }}>运行预检</Button>
        {config.enabled ? <Button danger disabled={!config.can_manage || busy} onClick={() => setConfirm('pause')}>暂停自动生效</Button> : <Button type="primary" disabled={!canEnable || busy} onClick={() => setConfirm('enable')}>开启自动生效</Button>}
      </Space>
    </Form>
    {preflight && <><Typography.Title level={3}>开启预检</Typography.Title><Table rowKey="code" size="small" tableLayout="fixed" scroll={{ x: 640 }} pagination={false} dataSource={preflight.checks} columns={[
      { title: '检查项', dataIndex: 'label', width: 200 },
      { title: '结果', width: 110, render: (_, row) => row.ok ? '通过' : row.blocking ? '阻止开启' : '需注意' },
      { title: '说明', dataIndex: 'detail', render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
    ]} /></>}
    <ApprovalExecutionMappings configId={config.config_id} configVersion={config.config_version} capabilities={capabilities} enabled={config.can_manage} onSaved={onSaved} onDenied={onDenied} />
    {canOperate(capabilities, 'integration.view_approval_events') && canOperate(capabilities, 'hr.view_people') && <ExecutionJobs configId={config.config_id} onDenied={onDenied} />}
    <Modal open={confirm !== undefined} title={confirm === 'pause' ? '暂停人事审批自动生效' : confirm === 'save' ? '更新正在执行的审批配置' : '开启人事审批自动生效'} okText={confirm === 'pause' ? '确认暂停' : confirm === 'save' ? '确认保存' : '确认开启'} cancelText="取消" confirmLoading={mutation.pending} closable={!mutation.pending} keyboard={!mutation.pending} mask={{ closable: false }} onCancel={() => { if (!mutation.pending) setConfirm(undefined); }} onOk={() => {
      if (confirm === 'enable' && !canEnable) return;
      save(confirm !== 'pause', confirm === 'pause');
    }}>
      <p>{confirm === 'pause' ? '暂停人员变更，已生效异动保留；恢复后继续处理首次启用后的审批。' : confirm === 'save' ? '更新审批类型和授权有效期？后续按新配置执行。' : config.started_at ? '恢复处理首次启用后的审批？' : '仅处理开启后新发起的审批，通过后按生效日期更新人员、任职或访问权限。'}</p>
      {mutation.error && <Alert type="error" title={mutation.error.message} />}
    </Modal>
  </Card>;
}

type ExecutionJob = Awaited<ReturnType<typeof hrApi.executionJobs>>['items'][number];

const jobLayers = [':scope > .approval-job-filters'];

type ExecutionJobsViewState = { q: string; page: number };
const DEFAULT_EXECUTION_JOBS_VIEW: ExecutionJobsViewState = { q: '', page: 1 };

function ExecutionJobs({ configId, onDenied }: { configId: number; onDenied: (error: Error) => void }) {
  const list = useRef<HTMLElement>(null);
  useStickyStack(list, jobLayers);
  const [view, setView, resetView] = usePersistedEntityState<ExecutionJobsViewState>(
    'hr.directorySync.executionJobs',
    configId,
    DEFAULT_EXECUTION_JOBS_VIEW,
    {
      normalize: (raw, fallback) => {
        if (!raw || typeof raw !== 'object') return fallback;
        const candidate = raw as Partial<ExecutionJobsViewState>;
        return {
          q: typeof candidate.q === 'string' ? candidate.q : '',
          page: typeof candidate.page === 'number' && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
        };
      },
    },
  );
  const { q, page } = view;
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.executionJobs(configId, q, (page - 1) * 20, signal), [configId, q, page]), { refreshOnPermissionsChanged: true });
  const handleClampPage = useCallback((nextPage: number) => {
    setView(prev => (prev.page === nextPage ? prev : { ...prev, page: nextPage }));
  }, [setView]);
  useClampPage(state.data?.total, page, 20, handleClampPage);
  function deny(error: Error) { state.deny(error); onDenied(error); }
  return <section ref={list} aria-label="审批执行任务">
    <Typography.Title level={3}>审批执行任务</Typography.Title>
    <Space wrap className="approval-job-filters" style={{ width: '100%', marginBottom: 12 }}>
      <ControlledSearchInput
        aria-label="搜索审批执行任务"
        placeholder="搜索审批实例编号"
        maxLength={128}
        value={q}
        onSearch={value => setView({ q: value, page: 1 })}
      />
      {q && <Button onClick={resetView}>清除条件</Button>}
      <Button onClick={state.reload} disabled={state.loading}>刷新执行任务</Button>
    </Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <Table sticky rowKey="job_id" dataSource={state.data.items} scroll={{ x: 1100 }} pagination={{ current: page, pageSize: 20, total: state.data.total, showSizeChanger: false, onChange: nextPage => setView(prev => ({ ...prev, page: nextPage })) }} columns={[
      { title: '审批实例编号', dataIndex: 'instance_code' },
      { title: '审批类型', dataIndex: 'approval_type', render: value => <EnumTag domain="hrApprovalType" value={value} /> },
      { title: '系统生效状态', dataIndex: 'state', render: value => <EnumTag domain="hrExecution" value={value} /> },
      { title: '执行说明', dataIndex: 'execution_error', width: 240, render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
      { title: '飞书发起时间', dataIndex: 'source_created_at', render: formatDateTime },
      { title: '生效时间', dataIndex: 'effective_at', render: formatDateTime },
      { title: '最近核验时间', dataIndex: 'last_checked_at', render: formatDateTime },
      { title: '操作', render: (_, row) => row.can_retry ? <RetryJob key={`${row.job_id}:${row.state}`} job={row} reload={state.reload} deny={deny} /> : '—' },
    ]} />}
  </section>;
}

function RetryJob({ job, reload, deny }: { job: ExecutionJob; reload: () => void; deny: (error: Error) => void }) {
  const mutation = useMutation(deny);
  return <Space vertical>
    <Button loading={mutation.pending} onClick={() => void mutation.run(() => hrApi.retryExecution(job.instance_code, createIdempotencyKey()), reload)}>重新核验</Button>
    {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
  </Space>;
}
