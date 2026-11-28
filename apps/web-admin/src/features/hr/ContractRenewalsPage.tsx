import { useCallback, useMemo, useState, type ReactNode } from 'react';
import { Alert, Button, DatePicker, Descriptions, Drawer, Empty, Input, Modal, Select, Space, Table, Tabs, Tag, Typography } from 'antd';
import type { Dayjs } from 'dayjs';
import { EntityListPage, FilterPanel } from '@mmos/ui';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { hrApi, type ContractRenewalDiscoveryResult, type ContractRenewalPage, type ContractRenewalQuery } from './api';

type RenewalTab = 'intern' | 'full-time';

const stageOptions = [
  ['待人事核对', '待人事核对'],
  ['待员工确认', '待员工确认'],
  ['待PM确认', '待PM确认'],
  ['待发放合同', '待发放合同'],
  ['签署中', '签署中'],
  ['待人事办理', '待人事办理'],
  ['人事办理中', '人事办理中'],
  ['已完成', '已完成'],
  ['不续签', '不续签'],
] as const;

function dateText(value: string | null | undefined) {
  return value || '待核对';
}

function expiryText(row: ContractRenewalPage['items'][number]) {
  const date = dateText(row.original_ends_on);
  if (row.expiry_delta_days === null || row.expiry_delta_days === undefined) return date;
  if (row.expiry_delta_days === 0) return `${date} · 今天到期`;
  return row.expiry_delta_days > 0
    ? `${date} · 还剩 ${row.expiry_delta_days} 天`
    : `${date} · 已逾期 ${Math.abs(row.expiry_delta_days)} 天`;
}

const historyActionLabels: Record<string, string> = {
  'contract_renewal.transferred_to_hr': '转人事办理',
  'contract_renewal.manual_result_recorded': '登记不续签',
  'contract_renewal.employee_decision_recorded': '员工提交续签决定',
  'contract_renewal.pm_decision_recorded': 'PM提交续签决定',
  'contract_renewal.restarted': '重新发起确认',
  'contract_renewal.discovery_created': '识别到期合同',
  'contract_renewal.discovery_updated': '更新续签来源核对',
};

function RenewalList({ tab, canManage, canViewOriginal }: { tab: RenewalTab; canManage: boolean; canViewOriginal: boolean }) {
  const [search, setSearch] = useState('');
  const [stage, setStage] = useState('');
  const [dates, setDates] = useState<[Dayjs | null, Dayjs | null] | null>(null);
  const [page, setPage] = useState(1);
  const query = useMemo<ContractRenewalQuery>(() => ({
    search,
    employee_type: tab === 'intern' ? 'INTERN' : 'FULL_TIME',
    stage: stage || undefined,
    original_ends_from: dates?.[0]?.format('YYYY-MM-DD'),
    original_ends_to: dates?.[1]?.format('YYYY-MM-DD'),
    offset: (page - 1) * 20,
    limit: 20,
  }), [dates, page, search, stage, tab]);
  const load = useCallback((signal: AbortSignal) => hrApi.contractRenewals(query, signal), [query]);
  const state = useResource(load, { refreshOnPermissionsChanged: true });
  const data = state.data;
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const discovery = useMutation();
  const [discoveryResult, setDiscoveryResult] = useState<ContractRenewalDiscoveryResult>();

  return <>
    <Alert
      type="info"
      showIcon
      title={canManage ? '续签到期检查与办理' : '当前账号仅可查看续签记录'}
      description={canManage ? '按人员当前用工主合同检查到期范围。员工确认、PM确认、转人事办理、重新发起及人工结果可在此办理。自动发放和飞书通知待接入。' : '当前账号没有办理续签的权限。'}
      action={canManage && data?.can_discover && <Button loading={discovery.pending} onClick={() => void discovery.run(
        () => hrApi.discoverContractRenewals(),
        result => { setDiscoveryResult(result); state.reload(); },
      )}>检查到期合同</Button>}
      style={{ marginBottom: 16 }}
    />
    {discovery.error && <Alert type="error" showIcon title={discovery.error.message} style={{ marginBottom: 16 }} />}
    {discoveryResult && <Alert type={discoveryResult.failed ? 'warning' : 'success'} showIcon
      title={`已检查 ${discoveryResult.scanned} 人，新增 ${discoveryResult.created} 条，更新 ${discoveryResult.updated} 条，待核对 ${discoveryResult.needs_review} 条${discoveryResult.failed ? `，处理失败 ${discoveryResult.failed} 人` : ''}`}
      style={{ marginBottom: 16 }} />}
    {!!data?.review_count && <Alert type="warning" showIcon title={`有 ${data.review_count} 条续签记录的员工类型待核对`}
      description={<Space wrap>{data.review_items?.map(item => <Button type="link" key={item.id} onClick={() => setSelectedId(item.id)}>
        {item.person_name || item.employee_no || `记录 ${item.id}`}
      </Button>)}{data.review_count > (data.review_items?.length ?? 0) && <span>可按姓名或员工编号搜索其余记录</span>}</Space>}
      style={{ marginBottom: 16 }} />}
    <FilterPanel>
      <Input
        aria-label="姓名或员工编号"
        placeholder="姓名或员工编号"
        value={search}
        onChange={event => { setPage(1); setSearch(event.target.value); }}
      />
      <Select
        allowClear
        aria-label="办理状态"
        placeholder="办理状态"
        value={stage || undefined}
        options={stageOptions.map(([value, label]) => ({ value, label }))}
        onChange={value => { setPage(1); setStage(value || ''); }}
        style={{ minWidth: 140 }}
      />
      <DatePicker.RangePicker
        aria-label="原合同到期日期"
        value={dates}
        onChange={value => { setPage(1); setDates(value as [Dayjs | null, Dayjs | null] | null); }}
        placeholder={['原合同到期起', '原合同到期止']}
      />
    </FilterPanel>
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : <Table
      bordered
      size="small"
      rowKey="id"
      loading={state.loading}
      dataSource={data.items}
      pagination={{ current: page, pageSize: 20, total: data.count, showSizeChanger: false, onChange: setPage }}
      scroll={{ x: 1050 }}
      columns={[
        {
          key: 'person',
          title: '人员',
          width: 170,
          render: (_: unknown, row: ContractRenewalPage['items'][number]) => <>
            <div>{row.person_name || '待核对'}</div>
            <SmallText>{row.employee_no || '暂无工号'}</SmallText>
          </>,
        },
        {
          key: 'originalExpiry',
          title: '原合同到期',
          dataIndex: 'original_ends_on',
          width: 150,
          render: (_: unknown, row: ContractRenewalPage['items'][number]) => expiryText(row),
        },
        {
          key: 'renewalPeriod',
          title: '续签期限',
          width: 190,
          render: (_: unknown, row: ContractRenewalPage['items'][number]) => `${dateText(row.renewal_starts_on)} 至 ${dateText(row.renewal_ends_on)}`,
        },
        {
          key: 'progress',
          title: '当前进度',
          dataIndex: 'stage',
          width: 140,
          render: (value: string) => <Tag color={value === '已完成' ? 'green' : value === '不续签' ? 'default' : 'blue'}>{value}</Tag>,
        },
        {
          key: 'assignee',
          title: '待处理人',
          width: 150,
          render: (_: unknown, row: ContractRenewalPage['items'][number]) => row.assignee_name || (row.assignee_kind === 'HR' ? '人事' : '待指定'),
        },
        {
          key: 'actions',
          title: '操作',
          width: 100,
          render: (_: unknown, row: ContractRenewalPage['items'][number]) => (
            <Button type="link" onClick={() => setSelectedId(row.id)}>查看详情</Button>
          ),
        },
      ]}
      locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无续签记录" /> }}
    />}
    {selectedId !== null && <RenewalDetailDrawer renewalId={selectedId} onClose={() => setSelectedId(null)} canManage={canManage} canViewOriginal={canViewOriginal} />}
  </>;
}

function SmallText({ children }: { children: ReactNode }) {
  return <span style={{ color: '#667085', fontSize: 12 }}>{children}</span>;
}

function reminderDueText(dueDays: number) {
  if (dueDays < 0) return `已逾期 ${Math.abs(dueDays)} 天`;
  if (dueDays === 0) return '今日到期';
  return `距到期 ${dueDays} 天`;
}

function RenewalDetailDrawer({ renewalId, onClose, canManage, canViewOriginal }: { renewalId: number; onClose: () => void; canManage: boolean; canViewOriginal: boolean }) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.contractRenewal(renewalId, signal), [renewalId]), { refreshOnPermissionsChanged: true });
  const transfer = useMutation();
  const manualResult = useMutation();
  const manualComplete = useMutation();
  const employeeDecision = useMutation();
  const pmDecision = useMutation();
  const restart = useMutation();
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferReason, setTransferReason] = useState('');
  const [manualResultOpen, setManualResultOpen] = useState(false);
  const [manualResultReason, setManualResultReason] = useState('');
  const [manualCompleteOpen, setManualCompleteOpen] = useState(false);
  const [manualCompleteContractId, setManualCompleteContractId] = useState('');
  const [manualCompleteReason, setManualCompleteReason] = useState('');
  const [employeeDecisionOpen, setEmployeeDecisionOpen] = useState(false);
  const [employeeDecisionValue, setEmployeeDecisionValue] = useState<'renew' | 'not_renewed'>('renew');
  const [pmDecisionOpen, setPmDecisionOpen] = useState(false);
  const [pmDecisionValue, setPmDecisionValue] = useState<'approve' | 'not_renewed'>('approve');
  const [confirmation, setConfirmation] = useState<{ round: number; version: number }>();
  const [restartOpen, setRestartOpen] = useState(false);
  const [restartReason, setRestartReason] = useState('');
  const row = state.data;
  const reminders = row?.reminders ?? [];
  return <Drawer open title="续签详情" size="large" onClose={onClose} destroyOnClose>
    {!row ? <ResourceState error={state.error} reload={state.reload} /> : <>
      {!!row.discovery_issues?.length && <Alert type="warning" showIcon title="续签来源待核对"
        description={row.discovery_issues.map(issue => <div key={issue}>{issue}</div>)} style={{ marginBottom: 16 }} />}
      <Descriptions bordered column={1} size="small" title="人员信息" items={[
        { key: 'person', label: '人员', children: `${row.person_name || '待核对'} · ${row.employee_no || '暂无工号'}` },
        { key: 'type', label: '员工类型', children: row.employee_type || '待核对' },
        { key: 'department', label: '部门', children: row.department_name || '待核对' },
        { key: 'position', label: '岗位', children: row.position_name || '待核对' },
        { key: 'manager', label: '归属PM', children: row.manager_name || '待核对' },
      ]} />
      <Descriptions bordered column={1} size="small" title="本次续签" style={{ marginTop: 16 }} items={[
        { key: 'original', label: '原合同', children: <Space>
          <span>{`${row.original_starts_on || '待核对'} 至 ${row.original_ends_on || '待核对'}${row.original_contract_number ? ` · ${row.original_contract_number}` : ''}`}</span>
          {canViewOriginal && row.original_contract_id && <Button
            type="link"
            href={row.original_contract_url ?? `/api/v1/hr/historical-contracts/${row.original_contract_id}/pdf?download=false`}
            target="_blank"
            rel="noopener noreferrer"
            style={{ padding: 0 }}
          >查看原合同</Button>}
        </Space> },
        { key: 'renewal', label: '续签期限', children: `${row.renewal_starts_on || '待核对'} 至 ${row.renewal_ends_on || '待核对'}` },
        { key: 'replacement', label: '合同替代关系', children: <Space orientation="vertical" size={2}>
          <span>{row.original_contract_id ? `原合同 #${row.original_contract_id}` : '原合同待核对'} → {row.new_contract_id ? `新合同 #${row.new_contract_id}` : '新合同待关联'}</span>
          <SmallText>{row.replacement_status || '待建立'}{row.replacement_effective_on ? ` · 替代生效日 ${row.replacement_effective_on}` : ''}</SmallText>
        </Space> },
        { key: 'stage', label: '当前进度', children: <Tag color={row.stage === '已完成' ? 'green' : 'blue'}>{row.stage}</Tag> },
        { key: 'assignee', label: '待处理人', children: row.assignee_name || (row.assignee_kind === 'HR' ? '人事' : '待指定') },
        { key: 'contract', label: '合同归属/签署单位', children: [row.contract_affiliation, row.signing_company].filter(Boolean).join(' / ') || '待核对' },
      ]} />
      <Descriptions bordered column={1} size="small" title="确认与签署" style={{ marginTop: 16 }} items={[
        { key: 'employee-decision', label: '员工意见', children: row.employee_decision || '待核对' },
        { key: 'pm-decision', label: 'PM意见', children: row.pm_decision || '待核对' },
        { key: 'task', label: '签署任务状态', children: row.signing_task_status || '待接入' },
        { key: 'number', label: '新合同编号', children: row.contract_number || '待核对' },
        { key: 'file', label: '合同文件', children: row.file_state || '待归档' },
      ]} />
      {row.missing_items.length > 0 && <Alert type="warning" showIcon title="当前待核对项"
        description={<div>{row.missing_items.map(item => <div key={item}>{item}</div>)}</div>}
        style={{ marginTop: 16 }} />}
      {reminders.length > 0 && <section aria-label="续签提醒记录" style={{ marginTop: 16, border: '1px solid #d9d9d9', borderRadius: 6, padding: 12 }}>
        <strong>续签提醒记录</strong>
        {reminders.map(reminder => <div key={reminder.key} style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid #f0f0f0' }}>
          <Space orientation="vertical" size={2}>
            <span>{reminderDueText(reminder.due_days)} · 原合同到期 {reminder.original_ends_on}</span>
            {reminder.reasons?.includes('initial') && <SmallText>首次纳入续签提醒{reminder.reasons.includes('expiry') ? '，已合并当日到期节点' : ''}</SmallText>}
            <SmallText>收件人：{reminder.recipient_name}（{reminder.recipient_kind}） · 计划时间：{formatDateTime(reminder.scheduled_for)}</SmallText>
            <SmallText>状态：{reminder.state === 'SCHEDULED_LOCAL' ? '本地已排期' : reminder.state}</SmallText>
          </Space>
        </div>)}
      </section>}
      {row.can_record_employee_decision && <Alert
        type="info"
        showIcon
        title="请提交本轮续签决定"
        description="提交后将进入归属 PM 确认，重复点击会复用已保存的决定。"
        action={<Space>
          <Button onClick={() => { setConfirmation({ round: row.round_no, version: row.version }); setEmployeeDecisionValue('renew'); setEmployeeDecisionOpen(true); }}>同意续签</Button>
          <Button danger onClick={() => { setConfirmation({ round: row.round_no, version: row.version }); setEmployeeDecisionValue('not_renewed'); setEmployeeDecisionOpen(true); }}>不续签</Button>
        </Space>}
        style={{ marginTop: 16 }}
      />}
      {employeeDecision.error && <Alert type="error" showIcon title={employeeDecision.error.message} style={{ marginTop: 16 }} />}
      {row.can_record_pm_decision && <Alert
        type="info"
        showIcon
        title="请提交本轮 PM 续签决定"
        description="提交后将进入合同发放或不续签处理，重复点击会复用已保存的决定。"
        action={<Space>
          <Button onClick={() => { setConfirmation({ round: row.round_no, version: row.version }); setPmDecisionValue('approve'); setPmDecisionOpen(true); }}>同意续签</Button>
          <Button danger onClick={() => { setConfirmation({ round: row.round_no, version: row.version }); setPmDecisionValue('not_renewed'); setPmDecisionOpen(true); }}>不续签</Button>
        </Space>}
        style={{ marginTop: 16 }}
      />}
      {pmDecision.error && <Alert type="error" showIcon title={pmDecision.error.message} style={{ marginTop: 16 }} />}
      {!canManage && <Alert type="info" showIcon title="当前仅支持查看" description="当前账号没有续签办理权限。" style={{ marginTop: 16 }} />}
      {canManage && <Alert type="info" showIcon title="续签外部来源待接入" description="员工确认、PM待办和本地人工办理记录已可保存。合同发放、法大大签署和通知仍需真实来源及权限核实。" style={{ marginTop: 16 }} />}
      {(row.history?.length ?? 0) > 0 && <section aria-label="办理记录" style={{ marginTop: 16, border: '1px solid #d9d9d9', borderRadius: 6, padding: 12 }}>
        <strong>办理记录</strong>
        {row.history?.map(item => <div key={item.id} style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid #f0f0f0' }}>
          <Space orientation="vertical" size={2}>
            <span>{historyActionLabels[item.action] ?? item.action} · {formatDateTime(item.created_at)}</span>
            <span>状态：{item.before_stage || '—'} → {item.after_stage || '—'}</span>
            {item.result && <span>结果：{item.result}</span>}
            {item.decision && <span>决定：{item.decision}</span>}
            <span>依据：{item.reason || '—'}</span>
          </Space>
        </div>)}
      </section>}
      {canManage && ['待员工确认', '待PM确认', '待发放合同'].includes(row.stage) && <Button
        style={{ marginTop: 16 }} onClick={() => setTransferOpen(true)}>转人事办理</Button>}
      {canManage && ['待员工确认', '待PM确认', '待发放合同'].includes(row.stage) && <Button
        style={{ marginTop: 16 }} onClick={() => setRestartOpen(true)}>重新发起确认</Button>}
      {canManage && ['待人事办理', '人事办理中'].includes(row.stage) && <Button
        style={{ marginTop: 16 }} onClick={() => setManualResultOpen(true)}>登记不续签</Button>}
      {canManage && canViewOriginal && ['待人事办理', '人事办理中'].includes(row.stage) && <Button
        style={{ marginTop: 16 }} onClick={() => setManualCompleteOpen(true)}>登记已完成</Button>}
      {transfer.error && <Alert type="error" showIcon title={transfer.error.message} style={{ marginTop: 16 }} />}
      {manualResult.error && <Alert type="error" showIcon title={manualResult.error.message} style={{ marginTop: 16 }} />}
      {manualComplete.error && <Alert type="error" showIcon title={manualComplete.error.message} style={{ marginTop: 16 }} />}
      {restart.error && <Alert type="error" showIcon title={restart.error.message} style={{ marginTop: 16 }} />}
      <Modal open={transferOpen} title="转人事办理" okText="确认转交" confirmLoading={transfer.pending}
        okButtonProps={{ disabled: !transferReason.trim() }} onCancel={() => { if (!transfer.pending) setTransferOpen(false); }}
        onOk={() => void transfer.run(
          () => hrApi.transferContractRenewalToHr(renewalId, { reason: transferReason.trim() }),
          () => { setTransferReason(''); setTransferOpen(false); state.reload(); },
        )}>
        <Input.TextArea aria-label="转人事办理原因" maxLength={200} value={transferReason}
          onChange={event => setTransferReason(event.target.value)} placeholder="请填写转人事办理原因" />
      </Modal>
      <Modal open={restartOpen} title="重新发起续签确认" okText="确认发起" confirmLoading={restart.pending}
        okButtonProps={{ disabled: !restartReason.trim() }} onCancel={() => { if (!restart.pending) setRestartOpen(false); }}
        onOk={() => void restart.run(
          () => hrApi.restartContractRenewal(renewalId, { reason: restartReason.trim() }),
          () => { setRestartReason(''); setRestartOpen(false); state.reload(); },
        )}>
        <Input.TextArea aria-label="重新发起原因" maxLength={200} value={restartReason}
          onChange={event => setRestartReason(event.target.value)} placeholder="请填写重新发起原因" />
      </Modal>
      <Modal open={manualResultOpen} title="登记不续签" okText="确认登记" confirmLoading={manualResult.pending}
        okButtonProps={{ disabled: !manualResultReason.trim() }} onCancel={() => { if (!manualResult.pending) setManualResultOpen(false); }}
        onOk={() => void manualResult.run(
          () => hrApi.recordContractRenewalManualResult(renewalId, { result: 'not_renewed', reason: manualResultReason.trim() }),
          () => { setManualResultReason(''); setManualResultOpen(false); state.reload(); },
        )}>
        <Input.TextArea aria-label="不续签原因" maxLength={200} value={manualResultReason}
          onChange={event => setManualResultReason(event.target.value)} placeholder="请填写不续签原因" />
      </Modal>
      <Modal open={manualCompleteOpen} title="登记已完成" okText="确认登记" confirmLoading={manualComplete.pending}
        okButtonProps={{ disabled: !manualCompleteContractId.trim() || !manualCompleteReason.trim() }}
        onCancel={() => { if (!manualComplete.pending) setManualCompleteOpen(false); }}
        onOk={() => void manualComplete.run(
          () => hrApi.completeContractRenewalFromContract(renewalId, {
            contract_id: Number(manualCompleteContractId), reason: manualCompleteReason.trim(),
          }),
          () => { setManualCompleteContractId(''); setManualCompleteReason(''); setManualCompleteOpen(false); state.reload(); },
        )}>
        <Space orientation="vertical" style={{ width: '100%' }}>
          <Input aria-label="人员合同记录编号" type="number" min={1} value={manualCompleteContractId}
            onChange={event => setManualCompleteContractId(event.target.value)} placeholder="请输入人员合同记录编号" />
          <Input.TextArea aria-label="完成登记依据" maxLength={200} value={manualCompleteReason}
            onChange={event => setManualCompleteReason(event.target.value)} placeholder="请填写完成登记依据" />
        </Space>
      </Modal>
      <Modal open={employeeDecisionOpen} title={employeeDecisionValue === 'renew' ? '确认同意续签' : '确认不续签'}
        okText="确认提交" confirmLoading={employeeDecision.pending}
        okButtonProps={{ disabled: !confirmation }}
        onCancel={() => { if (!employeeDecision.pending) setEmployeeDecisionOpen(false); }}
        onOk={() => void employeeDecision.run(
          () => hrApi.recordContractRenewalEmployeeDecision(renewalId, {
            decision: employeeDecisionValue,
            expected_round: confirmation!.round, expected_version: confirmation!.version,
          }),
          () => { setEmployeeDecisionOpen(false); state.reload(); },
        )}>
        <Typography.Paragraph>
          {employeeDecisionValue === 'renew' ? '提交后续签记录将进入归属 PM 确认。' : '提交后本轮续签将记录为不续签。'}
        </Typography.Paragraph>
      </Modal>
      <Modal open={pmDecisionOpen} title={pmDecisionValue === 'approve' ? '确认同意续签' : '确认不续签'}
        okText="确认提交" confirmLoading={pmDecision.pending}
        okButtonProps={{ disabled: !confirmation }}
        onCancel={() => { if (!pmDecision.pending) setPmDecisionOpen(false); }}
        onOk={() => void pmDecision.run(
          () => hrApi.recordContractRenewalPmDecision(renewalId, {
            decision: pmDecisionValue,
            expected_round: confirmation!.round, expected_version: confirmation!.version,
          }),
          () => { setPmDecisionOpen(false); state.reload(); },
        )}>
        <Typography.Paragraph>
          {pmDecisionValue === 'approve' ? '提交后续签记录将进入合同发放处理。' : '提交后本轮续签将记录为不续签。'}
        </Typography.Paragraph>
      </Modal>
    </>}
  </Drawer>;
}

export default function ContractRenewalsPage({ canManage = true, canViewOriginal = true }: { canManage?: boolean; canViewOriginal?: boolean }) {
  return <EntityListPage title="续签管理">
    <Tabs defaultActiveKey="intern" destroyOnHidden items={[
      { key: 'intern', label: '实习生续签', children: <RenewalList tab="intern" canManage={canManage} canViewOriginal={canViewOriginal} /> },
      { key: 'full-time', label: '全职员工续签', children: <RenewalList tab="full-time" canManage={canManage} canViewOriginal={canViewOriginal} /> },
    ]} />
  </EntityListPage>;
}
