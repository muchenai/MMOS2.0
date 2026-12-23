import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { Alert, Button, DatePicker, Descriptions, Drawer, Empty, Form, Input, Modal, Select, Space, Table, Tabs, Tag, Typography } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { ClampedCellText, EntityListPage, FilterPanel } from '@mmos/ui';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { employmentTypeLabel } from './employmentTypeLabels';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { hrApi, type ContractRenewalDetail, type ContractRenewalDiscoveryResult, type ContractRenewalManualCompleteInput, type ContractRenewalPage, type ContractRenewalQuery } from './api';
import { RenewalExecutionActions } from './RenewalExecutionActions';
import { ContractBatchDispatchModal, type BatchDispatchSeedPerson } from '../contracts/ContractBatchDispatchModal';
import { MAX_BATCH_PEOPLE } from '../contracts/contractDispatchApi';
import { contractScenariosApi, type PersonScenarioContractItem } from '../contracts/contractScenariosApi';

type RenewalTab = 'intern' | 'full-time';
type RenewalDates = [string | null, string | null] | null;
type RenewalTabFilters = {
  search: string;
  stage: string;
  dates: RenewalDates;
  page: number;
};
type RenewalsPageState = {
  activeTab: RenewalTab;
  intern: RenewalTabFilters;
  'full-time': RenewalTabFilters;
};

const DEFAULT_TAB_FILTERS: RenewalTabFilters = { search: '', stage: '', dates: null, page: 1 };
const DEFAULT_RENEWALS_STATE: RenewalsPageState = {
  activeTab: 'intern',
  intern: DEFAULT_TAB_FILTERS,
  'full-time': DEFAULT_TAB_FILTERS,
};

function isOptionalDate(value: unknown): value is string | null {
  return value === null || (typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) && dayjs(value).isValid());
}

function normalizeRenewalTabFilters(raw: unknown): RenewalTabFilters {
  if (!raw || typeof raw !== 'object') return DEFAULT_TAB_FILTERS;
  const candidate = raw as Partial<RenewalTabFilters>;
  const dates: RenewalDates =
    Array.isArray(candidate.dates) && candidate.dates.length === 2 && isOptionalDate(candidate.dates[0]) && isOptionalDate(candidate.dates[1])
      ? [candidate.dates[0], candidate.dates[1]]
      : null;
  return {
    search: typeof candidate.search === 'string' ? candidate.search : '',
    stage: typeof candidate.stage === 'string' ? candidate.stage : '',
    dates,
    page: typeof candidate.page === 'number' && Number.isInteger(candidate.page) && candidate.page >= 1 ? candidate.page : 1,
  };
}

function normalizeRenewalsState(raw: unknown, fallback: RenewalsPageState): RenewalsPageState {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<RenewalsPageState>;
  return {
    activeTab: candidate.activeTab === 'full-time' ? 'full-time' : 'intern',
    intern: normalizeRenewalTabFilters(candidate.intern),
    'full-time': normalizeRenewalTabFilters(candidate['full-time']),
  };
}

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
  'contract_renewal.manual_result_recorded': '登记人工办理结果',
  'contract_renewal.employee_decision_recorded': '员工提交续签决定',
  'contract_renewal.pm_decision_recorded': 'PM提交续签决定',
  'contract_renewal.restarted': '重新发起确认',
  'contract_renewal.discovery_created': '识别到期合同',
  'contract_renewal.discovery_updated': '更新续签来源核对',
  'contract_renewal.signing_updated': '更新签署与归档结果',
  'contract_renewal.signing_managed': '办理签署及通知恢复',
  'contract_renewal.confirmer_assigned': '指定续签确认人',
  'contract_renewal.pm_task_reassigned': '转交当前PM',
  'contract_renewal.pm_task_restored': '恢复PM待办',
  'contract_renewal.pm_task_cancelled': '关闭失效PM待办',
};

const signingIssueLabels: Record<string, string> = {
  launch_outcome_unknown: '发放请求结果待核实，请核对原任务编号',
  renewal_configuration_or_materials_missing: '签约资料或合同模板配置缺失，补齐后可重试',
  provider_read_or_archive_failed: '签署结果读取或PDF归档失败，可继续重试',
  terminal_result_conflict: '签署完成与已撤销或终止结果冲突，请人事核对',
  late_signature_requires_review: '本轮结束或人员离职后取得签署完成结果，请人事核对',
  late_provider_result_ignored: '保留已确认的完整签署事实，后到结果已记录',
  provider_terminal_requires_review: '任务已撤销或终止，请人事核对办理结果',
  salary_source_unverified: '日薪来源待核实',
  recipient_or_configuration_unverified: '接收人或通知配置待核实',
  notification_delivery_failed: '通知发送失败，请核对回执',
  delivery_outcome_unknown: '通知发送结果待核实',
  salary_snapshot_unconfirmed: '本轮日薪尚未确认，请重新发起员工确认或转人事办理',
};

const resultLabels: Record<string, string> = {
  completed: '已完成', not_renewed: '不续签', issued: '已发放合同',
  issuance_failed: '合同发放待处理', archive_failed: 'PDF归档待处理',
  signing_progress: '签署进度已更新', source_review: '来源或结果待核对',
  archived: 'PDF已归档', retry: '已安排发放或归档重试',
  recover_task: '已核对并关联原任务', retry_notifications: '已安排通知重试',
  request_non_renewal: '已登记撤销终止核对',
};

const signingStatusLabels: Record<string, string> = {
  launched: '已建立签署任务', signing: '签署中', task_finished: '全部签署完成',
  revoked: '任务已撤销', task_terminated: '任务已终止', abolishing: '任务撤销办理中',
};

const noticeStateLabels: Record<string, string> = {
  SCHEDULED_LOCAL: '本地已排期',
  QUEUED: '待发送', SENDING: '发送中', SENT: '已发送', BLOCKED: '待补齐配置',
  FAILED: '发送失败', UNKNOWN: '发送结果待核实', CANCELED: '已取消',
};

const decisionValueLabels: Record<string, string> = {
  renew: '同意续签',
  approve: '同意续签',
  not_renewed: '不续签',
};

const TERMINAL_RENEWAL_STAGES = new Set(['已完成', '不续签']);

function formatRenewalAssignee(stage: string, assigneeName?: string | null, assigneeKind?: string | null) {
  if (TERMINAL_RENEWAL_STAGES.has(stage)) return '—';
  return assigneeName || (assigneeKind === 'HR' ? '人事' : '待指定');
}

const reminderRecipientLabels: Record<string, string> = {
  HR: '人事',
  PM: 'PM',
  EMPLOYEE: '员工',
};

function RenewalList({
  tab,
  filters,
  onFiltersChange,
  onClearFilters,
  canManage,
  canViewOriginal,
  canDispatchContracts = false,
}: {
  tab: RenewalTab;
  filters: RenewalTabFilters;
  onFiltersChange: (patch: Partial<RenewalTabFilters>) => void;
  onClearFilters: () => void;
  canManage: boolean;
  canViewOriginal: boolean;
  canDispatchContracts?: boolean;
}) {
  const { search, stage, dates, page } = filters;
  const [prevSearch, setPrevSearch] = useState(search);
  const [searchInput, setSearchInput] = useState(search);
  if (search !== prevSearch) {
    setPrevSearch(search);
    setSearchInput(search);
  }
  const onFiltersChangeRef = useRef(onFiltersChange);
  useEffect(() => {
    onFiltersChangeRef.current = onFiltersChange;
  }, [onFiltersChange]);
  useEffect(() => {
    if (searchInput === search) return;
    const timer = window.setTimeout(() => {
      onFiltersChangeRef.current({ page: 1, search: searchInput });
    }, 300);
    return () => window.clearTimeout(timer);
  }, [searchInput, search]);
  const pickerDates = useMemo<[Dayjs | null, Dayjs | null] | null>(
    () => (dates && (dates[0] || dates[1]) ? [dates[0] ? dayjs(dates[0]) : null, dates[1] ? dayjs(dates[1]) : null] : null),
    [dates],
  );
  const query = useMemo<ContractRenewalQuery>(() => ({
    search,
    employee_type: tab === 'intern' ? 'INTERN' : 'FULL_TIME',
    stage: stage || undefined,
    original_ends_from: dates?.[0] ?? undefined,
    original_ends_to: dates?.[1] ?? undefined,
    offset: (page - 1) * 20,
    limit: 20,
  }), [dates, page, search, stage, tab]);
  const load = useCallback((signal: AbortSignal) => hrApi.contractRenewals(query, signal), [query]);
  const state = useResource(load, { refreshOnPermissionsChanged: true, preserveDataOnReload: true });
  const data = state.data;
  const handleClampPage = useCallback((nextPage: number) => {
    onFiltersChange({ page: nextPage });
  }, [onFiltersChange]);
  useClampPage(data?.count, page, 20, handleClampPage);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [selectedBatchRows, setSelectedBatchRows] = useState<Record<number, BatchDispatchSeedPerson>>({});
  const [batchModalOpen, setBatchModalOpen] = useState(false);
  const selectedBatchList = Object.values(selectedBatchRows);
  const discovery = useMutation();
  const [discoveryResult, setDiscoveryResult] = useState<ContractRenewalDiscoveryResult>();
  const hasFilters = Boolean(searchInput || search || stage || dates?.[0] || dates?.[1]);
  const handleClearFilters = useCallback(() => {
    setSearchInput('');
    onClearFilters();
  }, [onClearFilters]);

  return <>
    <Alert
      type="info"
      showIcon
      title={canManage ? '续签到期检查与办理' : '当前账号仅可查看续签记录'}
      description={canManage ? '按当前用工主合同检查到期，并在详情办理确认、签署跟进及人工结果登记。' : '当前账号没有办理续签的权限。'}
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
    <FilterPanel onClear={hasFilters ? handleClearFilters : undefined}>
      <Input
        allowClear
        aria-label="姓名或员工编号"
        placeholder="姓名或员工编号"
        value={searchInput}
        onChange={event => {
          const next = event.target.value;
          setSearchInput(next);
          if (!next && search) {
            onFiltersChange({ page: 1, search: '' });
          }
        }}
      />
      <Select
        allowClear
        aria-label="办理状态"
        placeholder="办理状态"
        value={stage || undefined}
        options={stageOptions.map(([value, label]) => ({ value, label }))}
        onChange={value => onFiltersChange({ page: 1, stage: value || '' })}
        style={{ minWidth: 140 }}
      />
      <DatePicker.RangePicker
        aria-label="原合同到期日期"
        value={pickerDates}
        onChange={value => {
          const next: RenewalDates =
            value && (value[0] || value[1])
              ? [value[0]?.format('YYYY-MM-DD') ?? null, value[1]?.format('YYYY-MM-DD') ?? null]
              : null;
          onFiltersChange({ page: 1, dates: next });
        }}
        placeholder={['原合同到期起', '原合同到期止']}
      />
      <Button loading={state.loading} onClick={state.reload}>刷新</Button>
      {canDispatchContracts && (
        <Button
          type="primary"
          disabled={selectedBatchList.length === 0 || selectedBatchList.length > MAX_BATCH_PEOPLE}
          onClick={() => setBatchModalOpen(true)}
        >
          {`批量发送续签合同${selectedBatchList.length > 0 ? ` (已选 ${selectedBatchList.length} 人)` : ''}`}
        </Button>
      )}
    </FilterPanel>
    {canDispatchContracts && selectedBatchList.length > MAX_BATCH_PEOPLE && (
      <Alert type="warning" showIcon title={`单批最多选择 ${MAX_BATCH_PEOPLE} 人，当前已选 ${selectedBatchList.length} 人。`} style={{ marginBottom: 12 }} />
    )}
    {!data ? <ResourceState error={state.error} reload={state.reload} /> : !state.loading && data.items.length === 0 ? (
      <div style={{ padding: '40px 0', background: '#fff', border: '1px solid #f0f0f0', borderRadius: 8 }}>
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={hasFilters ? '没有符合条件的续签记录' : (tab === 'full-time' ? '暂无全职员工续签记录' : '暂无实习生续签记录')}
        />
      </div>
    ) : <Table
      bordered
      size="small"
      rowKey="id"
      loading={state.loading}
      dataSource={data.items}
      rowSelection={canDispatchContracts ? {
        preserveSelectedRowKeys: true,
        selectedRowKeys: Object.keys(selectedBatchRows).map(Number),
        onChange: (keys, rows) => {
          const keySet = new Set(keys.map(Number));
          setSelectedBatchRows(prev => {
            const next: Record<number, BatchDispatchSeedPerson> = {};
            for (const [idStr, item] of Object.entries(prev)) {
              const id = Number(idStr);
              if (keySet.has(id)) next[id] = item;
            }
            for (const r of rows) {
              if (r && keySet.has(r.id)) {
                next[r.id] = {
                  itemKey: `renewal-${r.id}`,
                  renewalId: r.id,
                  personId: r.person_id ?? null,
                  name: r.person_name || r.employee_no || `续签#${r.id}`,
                  employeeNo: r.employee_no || '',
                  scene: 'RENEWAL',
                };
              }
            }
            return next;
          });
        },
      } : undefined}
      pagination={{ current: page, pageSize: 20, total: data.count, showSizeChanger: false, onChange: nextPage => onFiltersChange({ page: nextPage }) }}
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
          render: (_: unknown, row: ContractRenewalPage['items'][number]) =>
            formatRenewalAssignee(row.stage, row.assignee_name, row.assignee_kind),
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
    {selectedId !== null && (
      <RenewalDetailDrawer
        key={selectedId}
        renewalId={selectedId}
        onClose={() => setSelectedId(null)}
        onChanged={state.reload}
        canManage={canManage}
        canViewOriginal={canViewOriginal}
      />
    )}
    {canDispatchContracts && (
      <ContractBatchDispatchModal
        open={batchModalOpen}
        entrySource="RENEWAL_LIST"
        initialPeople={selectedBatchList}
        onClose={() => setBatchModalOpen(false)}
        onDispatched={() => {
          setSelectedBatchRows({});
          state.reload();
        }}
      />
    )}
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

type Confirmation = { round: number; version: number } & (
  | { kind: 'employee'; decision: 'renew' | 'not_renewed'; salaryBasis?: string | null }
  | { kind: 'pm'; decision: 'approve' | 'not_renewed' }
);

function RenewalDetailDrawer({ renewalId, onClose, onChanged, canManage, canViewOriginal }: {
  renewalId: number; onClose: () => void; onChanged: () => void; canManage: boolean; canViewOriginal: boolean;
}) {
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.contractRenewal(renewalId, signal), [renewalId]), {
    refreshOnPermissionsChanged: true,
    preserveDataOnReload: true,
  });
  const { reload: reloadDetail } = state;
  const refreshBoth = useCallback(() => {
    reloadDetail();
    onChanged();
  }, [reloadDetail, onChanged]);
  return <Drawer open title="续签详情" size="large" onClose={onClose} destroyOnHidden>
    {state.error ? <ResourceState error={state.error} reload={reloadDetail} /> :
      <RenewalDetail key={`${canManage}:${canViewOriginal}`} row={state.data} renewalId={renewalId}
        canManage={canManage} canViewOriginal={canViewOriginal} refreshBoth={refreshBoth} deny={state.deny} />}
  </Drawer>;
}

function RenewalDetail({ row, renewalId, canManage, canViewOriginal, refreshBoth, deny }: {
  row?: ContractRenewalDetail; renewalId: number; canManage: boolean; canViewOriginal: boolean;
  refreshBoth: () => void; deny: (error: Error) => void;
}) {
  const transfer = useMutation(deny);
  const manualResult = useMutation(deny);
  const manualComplete = useMutation(deny);
  const employeeDecision = useMutation(deny);
  const pmDecision = useMutation(deny);
  const restart = useMutation(deny);
  const [transferOpen, setTransferOpen] = useState(false);
  const [transferReason, setTransferReason] = useState('');
  const [manualResultOpen, setManualResultOpen] = useState(false);
  const [manualResultReason, setManualResultReason] = useState('');
  const [confirmation, setConfirmation] = useState<Confirmation>();
  const [restartOpen, setRestartOpen] = useState(false);
  const [restartReason, setRestartReason] = useState('');
  if (row?.id !== renewalId) return <ResourceState reload={refreshBoth} />;
  const canTransfer = canManage && ['待员工确认', '待PM确认', '待发放合同', '待人事办理'].includes(row.stage);
  const canRestart = canManage && ['待员工确认', '待PM确认', '待发放合同'].includes(row.stage);
  const canRecordResult = canManage && ['待人事办理', '人事办理中'].includes(row.stage);
  const reminders = row.reminders ?? [];
  const salary = row.salary_amount && [row.salary_amount, row.salary_unit].filter(Boolean).join(' ');
  const confirmEmployee = (decision: 'renew' | 'not_renewed') => setConfirmation({
    kind: 'employee', decision, round: row.round_no, version: row.version, salaryBasis: row.salary_basis,
  });
  const confirmPm = (decision: 'approve' | 'not_renewed') => setConfirmation({
    kind: 'pm', decision, round: row.round_no, version: row.version,
  });
  if (confirmation && !(confirmation.kind === 'employee' ? row.can_record_employee_decision : row.can_record_pm_decision)) {
    setConfirmation(undefined);
  }
  const isTerminal = TERMINAL_RENEWAL_STAGES.has(row.stage);
  const assigneeDisplay = formatRenewalAssignee(row.stage, row.assignee_name, row.assignee_kind);
  return <>
      <Typography.Title level={4}>{isTerminal ? row.stage : `${row.stage} · ${assigneeDisplay}`}</Typography.Title>
      <Typography.Paragraph strong>{row.renewal_starts_on || '待核对'} 至 {row.renewal_ends_on || '待核对'}{salary && ` · ${salary}`}</Typography.Paragraph>
      {row.salary_issue && <Alert type="warning" title={row.salary_issue} />}
      {row.signing_issue && <Alert type="warning" title="签署办理待核对" description={signingIssueLabels[row.signing_issue] || '请人事核对本轮签署记录'} />}
      {!!row.discovery_issues?.length && <Alert type="warning" showIcon title="续签来源待核对"
        description={row.discovery_issues.map(issue => <div key={issue}>{issue}</div>)} style={{ marginBottom: 16 }} />}
      <Descriptions bordered column={1} size="small" title="人员信息" items={[
        { key: 'person', label: '人员', children: `${row.person_name || '待核对'} · ${row.employee_no || '暂无工号'}` },
        { key: 'type', label: '员工类型', children: employmentTypeLabel(row.employee_type) || '待核对' },
        { key: 'department', label: '部门', children: row.department_name || '待核对' },
        { key: 'position', label: '岗位', children: row.position_name || '待核对' },
        { key: 'manager', label: '归属PM', children: row.manager_name || '待核对' },
      ]} />
      <Descriptions bordered column={1} size="small" title="本次续签" style={{ marginTop: 16 }} items={[
        { key: 'original', label: '原合同', children: <Space>
          <span>{`${row.original_starts_on || '待核对'} 至 ${row.original_ends_on || '待核对'}${row.original_contract_number ? ` · ${row.original_contract_number}` : ''}`}</span>
          {canViewOriginal && row.original_contract_id && row.original_contract_url && <Button
            type="link"
            href={row.original_contract_url}
            target="_blank"
            rel="noopener noreferrer"
            style={{ padding: 0 }}
          >查看原合同</Button>}
        </Space> },
        { key: 'renewal', label: '续签期限', children: `${row.renewal_starts_on || '待核对'} 至 ${row.renewal_ends_on || '待核对'}` },
        { key: 'salary', label: '本轮实际薪资', children: salary || '待核对或无字段查看权限' },
        { key: 'type', label: '续签合同类型', children: row.renewal_type || '待核对' },
        { key: 'replacement', label: '合同替代关系', children: <Space orientation="vertical" size={2}>
          <span>{row.original_contract_number || (row.original_contract_id ? '原合同已关联' : '原合同待核对')} → {row.contract_number || (row.new_contract_id ? '新合同已关联' : '新合同待关联')}</span>
          <SmallText>{row.replacement_status || '待建立'}{row.replacement_effective_on ? ` · 替代生效日 ${row.replacement_effective_on}` : ''}</SmallText>
        </Space> },
        { key: 'stage', label: '当前进度', children: <Tag color={row.stage === '已完成' ? 'green' : row.stage === '不续签' ? 'default' : 'blue'}>{row.stage}</Tag> },
        { key: 'assignee', label: '待处理人', children: assigneeDisplay },
        { key: 'contract', label: '合同归属/签署单位', children: [row.contract_affiliation, row.signing_company].filter(Boolean).join(' / ') || '待核对' },
      ]} />
      {(() => {
        const allFields = row.signing_fields ?? [];
        const materialFields = allFields.filter(field => !field.key.startsWith('source.'));
        const sourceFields = allFields.filter(field => field.key.startsWith('source.'));
        const renderField = (field: typeof allFields[number]) => ({
          key: field.key,
          label: field.label,
          children: field.redacted
            ? <Typography.Text type="secondary">当前无字段查看权限</Typography.Text>
            : field.value || <Typography.Text type="secondary">待来源补齐</Typography.Text>,
        });
        return <>
          {materialFields.length > 0 && (
            <Descriptions
              bordered
              column={{ xs: 1, sm: 2 }}
              size="small"
              title="签约资料 · 入职资料表"
              style={{ marginTop: 16 }}
              items={materialFields.map(renderField)}
            />
          )}
          {sourceFields.length > 0 && (
            <Descriptions
              bordered
              column={{ xs: 1, sm: 2 }}
              size="small"
              title="签约资料 · 飞书人员主库"
              style={{ marginTop: 16 }}
              items={sourceFields.map(renderField)}
            />
          )}
        </>;
      })()}
      <Descriptions bordered column={1} size="small" title="确认记录" style={{ marginTop: 16 }} items={[
        { key: 'round', label: '当前轮次', children: `第 ${row.round_no} 轮` },
        { key: 'employee-decision', label: '员工意见', children: row.employee_decision || '待核对' },
        { key: 'employee-at', label: '员工确认时间', children: row.employee_decided_at ? formatDateTime(row.employee_decided_at) : '—' },
        { key: 'pm-decision', label: 'PM意见', children: row.pm_decision || '待核对' },
        { key: 'pm-name', label: '实际确认人', children: row.pm_name || '—' },
        { key: 'pm-at', label: 'PM确认时间', children: row.pm_decided_at ? formatDateTime(row.pm_decided_at) : '—' },
      ]} />
      {(row.round_history?.length ?? 0) > 0 && <Table size="small" tableLayout="fixed" scroll={{ x: 640 }} rowKey={(_, index) => String(index)} dataSource={row.round_history} pagination={false} columns={[
        { title: '轮次', dataIndex: 'round_no', width: 72 },
        { title: '员工意见', dataIndex: 'employee_decision', width: 180, render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
        { title: 'PM意见', dataIndex: 'pm_decision', width: 180, render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
        { title: '重新发起依据', dataIndex: 'reason', width: 208, render: (value: string | null | undefined) => <ClampedCellText text={value} /> },
      ]} />}
      <Descriptions bordered column={1} size="small" title="签署与文件" style={{ marginTop: 16 }} items={[
        { key: 'task-id', label: '法大大任务', children: row.signing_task_id || '待发放' },
        { key: 'task', label: '签署任务状态', children: signingStatusLabels[row.signing_task_status || ''] || row.signing_task_status || '尚无签署任务' },
        { key: 'number', label: '新合同编号', children: row.contract_number || '待核对' },
        { key: 'completed', label: '实际签署完成时间', children: row.contract_completed_at ? formatDateTime(row.contract_completed_at) : '—' },
        { key: 'file', label: '合同文件', children: <Space>{row.file_state || '待归档'}{canViewOriginal && row.pdf_url && <Button type="link" href={row.pdf_url} target="_blank" rel="noopener noreferrer">查看已签PDF</Button>}</Space> },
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
            <SmallText>收件人：{reminder.recipient_name}（{reminderRecipientLabels[reminder.recipient_kind] ?? reminder.recipient_kind}） · 计划时间：{formatDateTime(reminder.scheduled_for)}</SmallText>
            <SmallText>状态：{noticeStateLabels[reminder.state] ?? '待核对'}</SmallText>
          </Space>
        </div>)}
      </section>}
      {row.can_record_employee_decision && <Alert
        type="info"
        showIcon
        title="请提交本轮续签决定"
        description="提交后将进入归属 PM 确认，重复点击会复用已保存的决定。"
        action={<Space>
          <Button disabled={!!row.salary_issue} onClick={() => confirmEmployee('renew')}>同意续签</Button>
          <Button danger onClick={() => confirmEmployee('not_renewed')}>不续签</Button>
        </Space>}
        style={{ marginTop: 16 }}
      />}
      {row.can_record_pm_decision && <Alert
        type="info"
        showIcon
        title="请提交本轮 PM 续签决定"
        description="提交后将进入合同发放或不续签处理，重复点击会复用已保存的决定。"
        action={<Space>
          <Button onClick={() => confirmPm('approve')}>同意续签</Button>
          <Button danger onClick={() => confirmPm('not_renewed')}>不续签</Button>
        </Space>}
        style={{ marginTop: 16 }}
      />}
      {!canManage && !row.can_record_employee_decision && !row.can_record_pm_decision && (
        <Alert type="info" showIcon title="当前仅支持查看" description="当前账号没有续签办理权限。" style={{ marginTop: 16 }} />
      )}
      {canManage && <RenewalExecutionActions row={row} reload={refreshBoth} />}
      {(row.notifications?.length ?? 0) > 0 && <Table size="small" scroll={{ x: 640 }} title={() => '处理记录 · 通知'} rowKey="id" dataSource={row.notifications} pagination={{ pageSize: 5 }} columns={[
        { title: '接收角色', dataIndex: 'recipient_role', render: value => ({ HR: '人事', PM: 'PM', EMPLOYEE: '员工' })[value as 'HR' | 'PM' | 'EMPLOYEE'] || '待核对' },
        { title: '应发时间', dataIndex: 'scheduled_for', render: formatDateTime },
        { title: '实发时间', dataIndex: 'sent_at', render: value => value ? formatDateTime(value) : '—' },
        { title: '状态', dataIndex: 'state', render: value => noticeStateLabels[value] || '待核对' },
        { title: '尝试次数', dataIndex: 'attempts' },
        { title: '异常', dataIndex: 'issue', render: value => value ? signingIssueLabels[value] || '请核对通知记录' : '—' },
      ]} />}
      {(row.history?.length ?? 0) > 0 && <section aria-label="办理记录" style={{ marginTop: 16, border: '1px solid #d9d9d9', borderRadius: 6, padding: 12 }}>
        <strong>办理记录</strong>
        {row.history?.map(item => <div key={item.id} style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid #f0f0f0' }}>
          <Space orientation="vertical" size={2}>
            <span>{historyActionLabels[item.action] ?? item.action} · {formatDateTime(item.created_at)}</span>
            <span>状态：{item.before_stage || '—'} → {item.after_stage || '—'}</span>
            {item.result && <span>结果：{resultLabels[item.result] || item.result}</span>}
            {item.decision && <span>决定：{decisionValueLabels[item.decision] ?? item.decision}</span>}
            <span>依据：{item.reason || '—'}</span>
          </Space>
        </div>)}
      </section>}
      {canManage && (
        <Space wrap style={{ marginTop: 16 }}>
          {canTransfer && <Button onClick={() => setTransferOpen(true)}>{row.stage === '待人事办理' ? '开始人事办理' : '转人事办理'}</Button>}
          {canRestart && <Button onClick={() => setRestartOpen(true)}>重新发起确认</Button>}
          {canRecordResult && <Button onClick={() => setManualResultOpen(true)}>登记不续签</Button>}
          {canRecordResult && canViewOriginal && <ManualCompletion personId={row.person_id} canRecordSalary={row.can_record_manual_salary}
            pending={manualComplete.pending} error={manualComplete.error} submit={body => void manualComplete.run(
              () => hrApi.completeContractRenewalFromContract(renewalId, body), refreshBoth,
            )} />}
        </Space>
      )}
      <Modal open={canTransfer && transferOpen} title="转人事办理" okText="确认转交" confirmLoading={transfer.pending}
        okButtonProps={{ disabled: !transferReason.trim() }} onCancel={() => { if (!transfer.pending) setTransferOpen(false); }}
        onOk={() => void transfer.run(
          () => hrApi.transferContractRenewalToHr(renewalId, { reason: transferReason.trim() }),
          () => { setTransferReason(''); setTransferOpen(false); refreshBoth(); },
        )}>
        <Form layout="vertical" disabled={transfer.pending}>
          <Form.Item label="转人事办理原因" required>
            <Input.TextArea aria-label="转人事办理原因" maxLength={200} value={transferReason}
              onChange={event => setTransferReason(event.target.value)} placeholder="请填写转人事办理原因" />
          </Form.Item>
        </Form>
        {transfer.error && <Alert type="error" showIcon title={transfer.error.message} />}
      </Modal>
      <Modal open={canRestart && restartOpen} title="重新发起续签确认" okText="确认发起" confirmLoading={restart.pending}
        okButtonProps={{ disabled: !restartReason.trim() }} onCancel={() => { if (!restart.pending) setRestartOpen(false); }}
        onOk={() => void restart.run(
          () => hrApi.restartContractRenewal(renewalId, { reason: restartReason.trim() }),
          () => { setRestartReason(''); setRestartOpen(false); refreshBoth(); },
        )}>
        <Form layout="vertical" disabled={restart.pending}>
          <Form.Item label="重新发起原因" required>
            <Input.TextArea aria-label="重新发起原因" maxLength={200} value={restartReason}
              onChange={event => setRestartReason(event.target.value)} placeholder="请填写重新发起原因" />
          </Form.Item>
        </Form>
        {restart.error && <Alert type="error" showIcon title={restart.error.message} />}
      </Modal>
      <Modal open={canRecordResult && manualResultOpen} title="登记不续签" okText="确认登记" confirmLoading={manualResult.pending}
        okButtonProps={{ disabled: !manualResultReason.trim() }} onCancel={() => { if (!manualResult.pending) setManualResultOpen(false); }}
        onOk={() => void manualResult.run(
          () => hrApi.recordContractRenewalManualResult(renewalId, { result: 'not_renewed', reason: manualResultReason.trim() }),
          () => { setManualResultReason(''); setManualResultOpen(false); refreshBoth(); },
        )}>
        <Form layout="vertical" disabled={manualResult.pending}>
          <Form.Item label="不续签原因" required>
            <Input.TextArea aria-label="不续签原因" maxLength={200} value={manualResultReason}
              onChange={event => setManualResultReason(event.target.value)} placeholder="请填写不续签原因" />
          </Form.Item>
        </Form>
        {manualResult.error && <Alert type="error" showIcon title={manualResult.error.message} />}
      </Modal>
      {row.can_record_employee_decision && confirmation?.kind === 'employee' && <Modal open title={confirmation.decision === 'renew' ? '确认同意续签' : '确认不续签'}
        okText="确认提交" confirmLoading={employeeDecision.pending}
        okButtonProps={{ disabled: confirmation.decision === 'renew' && !!row.salary_issue }}
        onCancel={() => { if (!employeeDecision.pending) setConfirmation(undefined); }}
        onOk={() => void employeeDecision.run(
          () => hrApi.recordContractRenewalEmployeeDecision(renewalId, {
            decision: confirmation.decision, expected_round: confirmation.round,
            expected_version: confirmation.version, expected_salary_basis: confirmation.salaryBasis,
          }),
          () => { setConfirmation(undefined); refreshBoth(); },
        )}>
        <Typography.Paragraph>
          {confirmation.decision === 'renew' ? '提交后续签记录将进入归属 PM 确认。' : '提交后本轮续签将记录为不续签。'}
        </Typography.Paragraph>
        {employeeDecision.error && <Alert type="error" showIcon title={employeeDecision.error.message} />}
      </Modal>}
      {row.can_record_pm_decision && confirmation?.kind === 'pm' && <Modal open title={confirmation.decision === 'approve' ? '确认同意续签' : '确认不续签'}
        okText="确认提交" confirmLoading={pmDecision.pending}
        onCancel={() => { if (!pmDecision.pending) setConfirmation(undefined); }}
        onOk={() => void pmDecision.run(
          () => hrApi.recordContractRenewalPmDecision(renewalId, {
            decision: confirmation.decision, expected_round: confirmation.round, expected_version: confirmation.version,
          }),
          () => { setConfirmation(undefined); refreshBoth(); },
        )}>
        <Typography.Paragraph>
          {confirmation.decision === 'approve' ? '提交后续签记录将进入合同发放处理。' : '提交后本轮续签将记录为不续签。'}
        </Typography.Paragraph>
        {pmDecision.error && <Alert type="error" showIcon title={pmDecision.error.message} />}
      </Modal>}
    </>;
}

const emptyCompletion = { contractId: '', reason: '', amount: '', unit: '', signingCompany: '' };

function ManualCompletion({ personId, canRecordSalary, pending, error, submit }: {
  personId?: number | null; canRecordSalary: boolean; pending: boolean; error?: Error; submit: (body: ContractRenewalManualCompleteInput) => void;
}) {
  const [draft, setDraft] = useState<typeof emptyCompletion>();
  const isOpen = draft !== undefined;
  const [contracts, setContracts] = useState<PersonScenarioContractItem[]>([]);
  const [contractsLoading, setContractsLoading] = useState(false);
  const [contractsError, setContractsError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen || !personId) return;
    const controller = new AbortController();
    Promise.resolve().then(() => {
      if (controller.signal.aborted) return;
      setContractsLoading(true);
      setContractsError(null);
      return contractScenariosApi.listPersonContracts(personId, controller.signal).then(
        res => {
          if (!controller.signal.aborted) {
            setContracts(res.items ?? []);
            setContractsLoading(false);
          }
        },
        err => {
          if (!controller.signal.aborted) {
            setContracts([]);
            setContractsError(err instanceof Error ? err.message : '读取该员工合同列表失败');
            setContractsLoading(false);
          }
        },
      );
    });
    return () => controller.abort();
  }, [isOpen, personId]);

  return <>
    <Button disabled={pending} onClick={() => setDraft(emptyCompletion)}>登记已完成</Button>
    {draft && <Modal open centered title="登记已完成" okText="确认登记" confirmLoading={pending}
      okButtonProps={{ disabled: !draft.contractId.trim() || !draft.reason.trim() }}
      onCancel={() => { if (!pending) setDraft(undefined); }}
      onOk={() => submit({
        contract_id: Number(draft.contractId), reason: draft.reason.trim(),
        ...(canRecordSalary && (draft.amount.trim() || draft.unit.trim()) ? {
          salary_amount: draft.amount.trim(), salary_unit: draft.unit.trim(),
        } : {}),
        ...(draft.signingCompany.trim() ? { signing_company: draft.signingCompany.trim() } : {}),
      })}>
      <Form layout="vertical" disabled={pending}>
        <Form.Item label="选择已签新合同" required extra={contractsError ? undefined : '仅展示该员工名下合同，按合同类型、公司主体与起止日期核对选择'}>
          {personId ? (
            <Select
              aria-label="人员合同记录编号"
              showSearch
              optionFilterProp="label"
              loading={contractsLoading}
              placeholder="请选择该员工已签署的合同"
              value={draft.contractId ? Number(draft.contractId) : undefined}
              onChange={val => {
                const picked = contracts.find(c => c.id === val);
                setDraft(prev => prev ? {
                  ...prev,
                  contractId: val ? String(val) : '',
                  signingCompany: prev.signingCompany || picked?.company_name || '',
                } : prev);
              }}
              notFoundContent={contractsLoading ? '正在加载该员工合同...' : '该员工暂无可选合同记录'}
              options={contracts.map(c => ({ value: c.id, label: c.label }))}
            />
          ) : (
            <Input aria-label="人员合同记录编号" type="number" min={1} value={draft.contractId}
              onChange={event => setDraft({ ...draft, contractId: event.target.value })} placeholder="请输入人员合同记录编号" />
          )}
        </Form.Item>
        {contractsError && <Alert type="warning" showIcon title={contractsError} style={{ marginBottom: 12 }} />}
        {canRecordSalary && <>
          <Form.Item label="实际续签薪资">
            <Input aria-label="实际续签薪资" type="number" min={0} step="0.01" value={draft.amount}
              onChange={event => setDraft({ ...draft, amount: event.target.value })} placeholder="按已签合同填写实际薪资" />
          </Form.Item>
          <Form.Item label="实际计薪单位">
            <Input aria-label="实际计薪单位" maxLength={32} value={draft.unit}
              onChange={event => setDraft({ ...draft, unit: event.target.value })} placeholder="计薪单位，例如元/天或元/月" />
          </Form.Item>
        </>}
        <Form.Item label="实际签署单位">
          <Input aria-label="实际签署单位" maxLength={200} value={draft.signingCompany}
            onChange={event => setDraft({ ...draft, signingCompany: event.target.value })} placeholder="按已签合同填写实际签署单位" />
        </Form.Item>
        <Form.Item label="完成登记依据" required>
          <Input.TextArea aria-label="完成登记依据" maxLength={200} value={draft.reason}
            onChange={event => setDraft({ ...draft, reason: event.target.value })} placeholder="请填写完成登记依据" />
        </Form.Item>
      </Form>
      {error && <Alert type="error" showIcon title={error.message} />}
    </Modal>}
  </>;
}

export default function ContractRenewalsPage({
  canManage = true,
  canViewOriginal = true,
  canDispatchContracts = false,
}: {
  canManage?: boolean;
  canViewOriginal?: boolean;
  canDispatchContracts?: boolean;
}) {
  const [pageState, setPageState] = usePersistedState<RenewalsPageState>(
    'hr.renewals',
    DEFAULT_RENEWALS_STATE,
    { normalize: normalizeRenewalsState },
  );
  const updateTabFilters = useCallback(
    (tab: RenewalTab, patch: Partial<RenewalTabFilters>) => {
      setPageState(prev => ({ ...prev, [tab]: { ...prev[tab], ...patch } }));
    },
    [setPageState],
  );
  const clearTabFilters = useCallback(
    (tab: RenewalTab) => {
      setPageState(prev => ({ ...prev, [tab]: DEFAULT_TAB_FILTERS }));
    },
    [setPageState],
  );
  return <EntityListPage title="续签管理" showHeader={false}>
    <Tabs
      activeKey={pageState.activeTab}
      onChange={key => setPageState(prev => ({ ...prev, activeTab: key === 'full-time' ? 'full-time' : 'intern' }))}
      destroyOnHidden
      items={[
        {
          key: 'intern',
          label: '实习生续签',
          children: (
            <RenewalList
              tab="intern"
              filters={pageState.intern}
              onFiltersChange={patch => updateTabFilters('intern', patch)}
              onClearFilters={() => clearTabFilters('intern')}
              canManage={canManage}
              canViewOriginal={canViewOriginal}
              canDispatchContracts={canDispatchContracts}
            />
          ),
        },
        {
          key: 'full-time',
          label: '全职员工续签',
          children: (
            <RenewalList
              tab="full-time"
              filters={pageState['full-time']}
              onFiltersChange={patch => updateTabFilters('full-time', patch)}
              onClearFilters={() => clearTabFilters('full-time')}
              canManage={canManage}
              canViewOriginal={canViewOriginal}
              canDispatchContracts={canDispatchContracts}
            />
          ),
        },
      ]}
    />
  </EntityListPage>;
}
