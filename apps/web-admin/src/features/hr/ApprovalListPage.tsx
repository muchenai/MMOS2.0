import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ClampedCellText, DateRangePicker, EntityListPage, FilterPanel, SummaryCards, clickableRow } from '@mmos/ui';
import { Alert, App, Button, DatePicker, Modal, Select, Space, Table, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import type { Schema } from '../projects/api';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { EnumTag } from '../../shared/presentation/EnumTag';
import { enumLabel } from '../../shared/presentation/enumPresentation';
import { formatDate, formatDateTime } from '../../shared/presentation/dateTime';
import { approvalPath, hrApi, type ApprovalQuery } from './api';
import { approvalCategoryPath, clearApprovalReturnPath, hasApprovalCategoryPage, rememberApprovalReturnPath } from './approvalSections';
import { AttendanceApprovalBackfillModal } from './AttendanceApprovalBackfillModal';
import { formatBackfillProgressText } from './approvalBackfillProgress';
import { formatApprovalEmployeeNo, formatApprovalPersonName, unmatchedReasonText } from './approvalUnmatched';
import { formSummary } from './approvalFormDetail';
import { usePilotFilters, type HrFilterSlot } from '../../shared/navigation/pilotNavigation';
import { ControlledSearchInput } from '../../shared/navigation/ControlledSearchInput';
import { useClampPage, usePersistedEntityState, usePersistedState } from '../../shared/navigation/usePersistedState';
import './approval-list.css';

const filterSlots: Partial<Record<NonNullable<ApprovalQuery['approval_type']>, HrFilterSlot>> = {
  PROBATION_CONVERSION: 'hrProbation', POSITION_TRANSFER: 'hrTransfer', RESIGNATION: 'hrResignation',
};

const DEFAULT_APPROVAL_QUERY: ApprovalQuery = { q: '', offset: 0, limit: 20 };

function normalizeApprovalQuery(raw: unknown, fallback: ApprovalQuery): ApprovalQuery {
  if (!raw || typeof raw !== 'object') return fallback;
  const candidate = raw as Partial<ApprovalQuery>;
  const limit = typeof candidate.limit === 'number' && Number.isInteger(candidate.limit) && candidate.limit > 0 ? candidate.limit : 20;
  const offset = typeof candidate.offset === 'number' && Number.isInteger(candidate.offset) && candidate.offset >= 0 ? candidate.offset : 0;
  const next: ApprovalQuery = {
    q: typeof candidate.q === 'string' ? candidate.q : '',
    offset,
    limit,
  };
  if (typeof candidate.approval_type === 'string') next.approval_type = candidate.approval_type;
  if (typeof candidate.form_kind === 'string' && candidate.form_kind) next.form_kind = candidate.form_kind;
  if (typeof candidate.feishu_status === 'string') next.feishu_status = candidate.feishu_status;
  if (typeof candidate.erp_status === 'string') next.erp_status = candidate.erp_status;
  if (typeof candidate.received_from === 'string' && candidate.received_from) next.received_from = candidate.received_from;
  if (typeof candidate.received_to === 'string' && candidate.received_to) next.received_to = candidate.received_to;
  if (typeof candidate.occurred_from === 'string' && candidate.occurred_from) next.occurred_from = candidate.occurred_from;
  if (typeof candidate.occurred_to === 'string' && candidate.occurred_to) next.occurred_to = candidate.occurred_to;
  return next;
}
const READ_ONLY_APPROVAL_TYPES = new Set<NonNullable<ApprovalQuery['approval_type']>>([
  'BUSINESS_TRIP',
  'REMOTE_WORK',
  'SALARY_ADJUSTMENT',
  'LEAVE',
  'OVERTIME',
]);

const EFFECTIVE_COLUMN_LABELS: Partial<Record<NonNullable<ApprovalQuery['approval_type']>, string>> = {
  POSITION_TRANSFER: '调岗生效时间',
  PROBATION_CONVERSION: '转正生效时间',
  RESIGNATION: '离职生效时间',
  SALARY_ADJUSTMENT: '调薪生效时间',
};

const FORM_COLUMN_TITLES: Partial<Record<NonNullable<ApprovalQuery['approval_type']>, string>> = {
  BUSINESS_TRIP: '行程与事由',
  REMOTE_WORK: '居家办公时段与事由',
  SALARY_ADJUSTMENT: '变动摘要',
  PERSONAL_INFO_CHANGE: '变更内容',
  POSITION_TRANSFER: '变动去向',
  PROBATION_CONVERSION: '转正概况',
  LEAVE: '请假内容',
  OVERTIME: '加班内容',
};

const FORM_KIND_LABELS: Partial<Record<NonNullable<ApprovalQuery['approval_type']>, string>> = {
  LEAVE: '假期类型',
  OVERTIME: '加班类型',
  BUSINESS_TRIP: '出差类型',
  REMOTE_WORK: '申请类型',
  POSITION_TRANSFER: '变动类型',
  SALARY_ADJUSTMENT: '薪资变动类型',
  PROBATION_CONVERSION: '转正/评定',
  PERSONAL_INFO_CHANGE: '变更项目',
};

const typeOptions = [
  'RESIGNATION',
  'PROBATION_CONVERSION',
  'POSITION_TRANSFER',
  'BUSINESS_TRIP',
  'SALARY_ADJUSTMENT',
  'REMOTE_WORK',
  'PERSONAL_INFO_CHANGE',
  'LEAVE',
  'OVERTIME',
] as const;
const feishuOptions = ['PENDING', 'APPROVED', 'REJECTED', 'CANCELED', 'DELETED', 'REVERTED'] as const;
const erpOptions = ['OBSERVED', 'RECEIVED', 'PROCESSING', 'PROCESSED', 'BEFORE_CUTOFF', 'PENDING_APPROVAL', 'FAILED', 'IGNORED_STALE', 'CONFLICT', 'WAITING', 'APPLIED', 'REVIEW_REQUIRED', 'CANCELED', 'COMPENSATION_REQUIRED', 'UNCHANGED'] as const;

const EFFECTIVE_DATE_ONLY_TYPES = new Set([
  'RESIGNATION',
  'PROBATION_CONVERSION',
  'POSITION_TRANSFER',
  'SALARY_ADJUSTMENT',
]);

function formatEffectiveValue(row: Schema['ApprovalDisplayEntry']): string {
  const raw =
    row.effective_at ??
    row.form_detail?.effective_date ??
    row.form_detail?.conversion_date ??
    row.form_detail?.last_workday ??
    null;
  if (!raw) return '—';
  const dt = formatDateTime(raw);
  if (EFFECTIVE_DATE_ONLY_TYPES.has(row.approval_type) || dt.endsWith(' 00:00')) {
    return formatDate(raw);
  }
  return dt;
}

export function ApprovalTable({
  data,
  navigate,
  page = 1,
  onPage,
  sticky = false,
  approvalType,
  embedded = false,
  loading = false,
}: {
  sticky?: boolean;
  data: Schema['ApprovalDisplayPage'];
  navigate: (path: string) => void;
  page?: number;
  onPage?: (page: number) => void;
  approvalType?: ApprovalQuery['approval_type'];
  embedded?: boolean;
  loading?: boolean;
}) {
  const isReadOnlyCategory = Boolean(approvalType && READ_ONLY_APPROVAL_TYPES.has(approvalType));
  const showForm = data.items.some(row => row.form_detail) || isReadOnlyCategory || approvalType === 'PERSONAL_INFO_CHANGE';
  const showEffective = !approvalType || Boolean(EFFECTIVE_COLUMN_LABELS[approvalType]);
  const showErpStatus = !isReadOnlyCategory;
  const effectiveTitle = (approvalType && EFFECTIVE_COLUMN_LABELS[approvalType]) || '生效时间';
  const formTitle = (approvalType && FORM_COLUMN_TITLES[approvalType]) || '申请内容';
  const openRowDetail = useCallback(
    (row: Schema['ApprovalDisplayEntry']) => {
      if (!row.instance_code) return;
      if (!embedded) {
        const targetCategory = approvalType ?? row.approval_type;
        if (hasApprovalCategoryPage(targetCategory)) {
          rememberApprovalReturnPath(approvalCategoryPath(targetCategory));
        } else {
          clearApprovalReturnPath();
        }
      }
      navigate(approvalPath(row.instance_code));
    },
    [approvalType, embedded, navigate],
  );
  const columns = [
    {
      title: '审批编号',
      dataIndex: 'serial_number',
      width: 124,
      ellipsis: true,
      render: (value: string | null, row: Schema['ApprovalDisplayEntry']) => (
        <>
          {row.instance_code.startsWith('LOCAL-TEST-') && <Tag color="blue">本地测试</Tag>}{' '}
          {row.instance_code ? (
            <Button
              type="link"
              size="small"
              style={{ paddingInline: 0, height: 'auto' }}
              onClick={event => {
                event.stopPropagation();
                openRowDetail(row);
              }}
            >
              {value ?? '待读取'}
            </Button>
          ) : (
            value ?? '待读取'
          )}
        </>
      ),
    },
    ...(!approvalType ? [{ title: '审批类型', dataIndex: 'approval_type', width: 112, render: (value: string) => <EnumTag domain="hrApprovalType" value={value} /> }] : []),
    { title: '工号', dataIndex: 'employee_no', width: 104, ellipsis: true, onCell: () => ({ style: { whiteSpace: 'nowrap' } }), render: (_: string | null, row: Schema['ApprovalDisplayEntry']) => formatApprovalEmployeeNo(row) },
    { title: '姓名', dataIndex: 'person_name', width: 104, ellipsis: true, render: (_: string | null, row: Schema['ApprovalDisplayEntry']) => formatApprovalPersonName(row) },
    ...(showForm ? [{
      title: formTitle, key: 'form_detail', width: 152,
      render: (_: unknown, row: Schema['ApprovalDisplayEntry']) => {
        if (!row.form_detail) return '—';
        const summary = formSummary(row.form_detail);
        const content = (
          <div className="hr-approval-form-cell">
            <div className="hr-approval-form-headline">{summary.headline}</div>
            {summary.note && <div className="ant-typography-secondary hr-approval-form-note">{summary.note}</div>}
          </div>
        );
        if (!summary.fullText) return content;
        return (
          <Tooltip
            styles={{ root: { maxWidth: 420 } }}
            title={<div className="hr-approval-form-tooltip">{summary.fullText}</div>}
          >
            {content}
          </Tooltip>
        );
      },
    }] : []),
    { title: '飞书审批状态', dataIndex: 'feishu_status', width: 96, render: (value: string) => <EnumTag domain="feishuApproval" value={value} /> },
    ...(showErpStatus ? [{ title: '系统同步状态', dataIndex: 'erp_status', width: 114, render: (value: string) => <EnumTag domain="hrExecution" value={value} /> }] : []),
    { title: '接收时间', dataIndex: 'received_at', width: 118, render: formatDateTime },
    ...(showEffective ? [{ title: effectiveTitle, dataIndex: 'effective_at', width: 98, render: (_: unknown, row: Schema['ApprovalDisplayEntry']) => formatEffectiveValue(row) }] : []),
    {
      title: '处理说明',
      key: 'processing',
      width: 156,
      ellipsis: { showTitle: false },
      render: (_: unknown, row: Schema['ApprovalDisplayEntry']) => (
        <ClampedCellText
          text={
            row.execution_error ||
            unmatchedReasonText(row) ||
            ({
              approval_subject_unmatched: '飞书身份与人员主库关联待核对',
              approval_subject_missing: '来源业务人员身份待核对',
              approval_subject_ambiguous: '来源包含多名业务人员，归属待核对',
            } as Record<string, string>)[row.metadata_error_code] ||
            (row.metadata_status === 'FAILED' ? '来源资料读取失败' : null)
          }
        />
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 84,
      fixed: 'right' as const,
      render: (_: unknown, row: Schema['ApprovalDisplayEntry']) =>
        row.instance_code ? (
          <Button
            type="link"
            size="small"
            style={{ paddingInline: 0 }}
            onClick={event => {
              event.stopPropagation();
              openRowDetail(row);
            }}
          >
            查看详情
          </Button>
        ) : (
          '—'
        ),
    },
  ];
  const scrollWidth = columns.reduce((total, column) => total + column.width, 0);
  return (
    <Table
      className="hr-approval-table"
      loading={loading}
      sticky={sticky}
      bordered
      rowKey="instance_code"
      tableLayout="fixed"
      dataSource={data.items}
      locale={{ emptyText: '暂无符合条件的审批记录' }}
      scroll={{ x: scrollWidth }}
      pagination={{ current: page, pageSize: 20, total: data.count, showSizeChanger: false, onChange: onPage }}
      onRow={row => (row.instance_code ? clickableRow(() => openRowDetail(row)) : {})}
      columns={columns}
    />
  );
}
export function ApprovalListPage({ navigate, personId, embedded = false, approvalType, title = '人事审批', description }: { navigate: (path: string) => void; personId?: number; embedded?: boolean; approvalType?: ApprovalQuery['approval_type']; title?: string; description?: string }) {
  const filterSlot = approvalType ? filterSlots[approvalType] : undefined;
  const isPilotStandalone = Boolean(filterSlot && !embedded && personId === undefined);
  const isOtherStandalone = Boolean(approvalType && !filterSlot && !embedded && personId === undefined);
  const isEmbeddedPerson = Boolean(embedded && personId !== undefined);
  const [pilotQuery, setPilotQuery] = usePilotFilters(filterSlot ?? 'hrTransfer', isPilotStandalone);
  const [categoryQuery, setCategoryQuery] = usePersistedState<ApprovalQuery>(
    `hr.approvals.${approvalType ?? 'generic'}`,
    DEFAULT_APPROVAL_QUERY,
    { enabled: isOtherStandalone, normalize: normalizeApprovalQuery },
  );
  const [personQuery, setPersonQuery] = usePersistedEntityState<ApprovalQuery>(
    'detail.person.approvals',
    personId,
    DEFAULT_APPROVAL_QUERY,
    { enabled: isEmbeddedPerson, normalize: normalizeApprovalQuery },
  );
  const [localQuery, setLocalQuery] = useState<ApprovalQuery>(DEFAULT_APPROVAL_QUERY);
  const query: ApprovalQuery = isPilotStandalone
    ? pilotQuery
    : isOtherStandalone
      ? categoryQuery
      : isEmbeddedPerson
        ? personQuery
        : localQuery;
  const setQuery = useCallback(
    (updater: (value: ApprovalQuery) => ApprovalQuery) => {
      if (isPilotStandalone) {
        setPilotQuery(updater);
      } else if (isOtherStandalone) {
        setCategoryQuery(updater);
      } else if (isEmbeddedPerson) {
        setPersonQuery(updater);
      } else {
        setLocalQuery(updater);
      }
    },
    [isPilotStandalone, isOtherStandalone, isEmbeddedPerson, setPilotQuery, setCategoryQuery, setPersonQuery],
  );
  const { message } = App.useApp();
  const attendance = approvalType === 'LEAVE' || approvalType === 'OVERTIME';
  const isReadOnlyCategory = Boolean(approvalType && READ_ONLY_APPROVAL_TYPES.has(approvalType));
  const state = useResource(useCallback((signal: AbortSignal) => hrApi.approvals({ ...query, person_id: personId, ...(approvalType ? { approval_type: approvalType } : {}) }, signal), [query, personId, approvalType]), { refreshOnPermissionsChanged: true, preserveDataOnReload: true, preserveDataOnPermissionRefresh: true, resetKey: `${approvalType ?? ''}:${personId ?? ''}` });
  const currentPage = Math.floor((query.offset ?? 0) / 20) + 1;
  const handleClampPage = useCallback((nextPage: number) => {
    const nextOffset = (nextPage - 1) * 20;
    setQuery(value => ((value.offset ?? 0) === nextOffset ? value : { ...value, offset: nextOffset }));
  }, [setQuery]);
  useClampPage(state.data?.count, currentPage, 20, handleClampPage);
  const sync = useMutation(state.deny);
  const { reset: resetSyncError } = sync;
  useEffect(() => {
    resetSyncError();
  }, [approvalType, resetSyncError]);
  const [backfillOpen, setBackfillOpen] = useState(false);
  const [failureModalOpen, setFailureModalOpen] = useState(false);
  const isBackfillActive = Boolean(
    state.data && (state.data.history_read_state === 'READING' || (state.data.pending_reads ?? 0) > 0),
  );
  const wasBackfillActive = useRef(false);
  useEffect(() => {
    if (wasBackfillActive.current && !isBackfillActive && state.data && !state.error) {
      const progress = state.data.history_progress;
      const hasFailures =
        state.data.history_read_state === 'FAILED' ||
        (state.data.read_failures ?? 0) > 0 ||
        (progress?.failed_count ?? 0) > 0;
      if (hasFailures) {
        void message.warning?.('历史审批补读存在失败项，请查看顶部提示');
      } else {
        const countText =
          progress && progress.discovered_count > 0
            ? `（已读取 ${progress.completed_count} / 共发现 ${progress.discovered_count} 条）`
            : '';
        void message.success?.(`历史审批同步/补读已完成${countText}`);
      }
    }
    wasBackfillActive.current = isBackfillActive;
  }, [isBackfillActive, message, state.data, state.error]);
  const { reload } = state;
  useEffect(() => {
    if (!isBackfillActive || state.loading) return;
    const timer = window.setInterval(() => {
      reload();
    }, 5000);
    return () => window.clearInterval(timer);
  }, [isBackfillActive, state.loading, reload]);
  const canBackfill = Boolean(!embedded && approvalType && state.data?.can_backfill);
  const formKindLabel = (approvalType && FORM_KIND_LABELS[approvalType]) || '表单选项';
  const formKindOptions = state.data?.form_kind_options ?? [];
  const visibleFormKindOptions = [...new Set(query.form_kind ? [query.form_kind, ...formKindOptions] : formKindOptions)];
  const update = (patch: Partial<ApprovalQuery>) => setQuery((value: ApprovalQuery) => ({ ...value, offset: 0, ...patch }));
  const selectedMonth = useMemo(() => {
    if (!query.occurred_from || !query.occurred_to) return null;
    const start = dayjs(query.occurred_from);
    if (!start.isValid()) return null;
    if (
      query.occurred_from === start.startOf('month').format('YYYY-MM-DD') &&
      query.occurred_to === start.endOf('month').format('YYYY-MM-DD')
    ) {
      return start;
    }
    return null;
  }, [query.occurred_from, query.occurred_to]);
  const hasFilters = Boolean(
    query.q ||
    (!approvalType && query.approval_type) ||
    (approvalType !== 'RESIGNATION' && query.form_kind) ||
    query.feishu_status ||
    (!isReadOnlyCategory && query.erp_status) ||
    query.received_from ||
    query.received_to ||
    query.occurred_from ||
    query.occurred_to,
  );
  const filters = <div className="hr-approval-filters"><FilterPanel onClear={hasFilters ? () => setQuery(() => DEFAULT_APPROVAL_QUERY) : undefined}>
    <ControlledSearchInput
      aria-label="搜索审批"
      placeholder="审批编号、工号或姓名"
      maxLength={128}
      value={query.q ?? ''}
      trim={false}
      submitOnEmptyChange
      onSearch={q => update({ q })}
    />
    {!approvalType && <Select aria-label="审批类型" placeholder="审批类型" value={query.approval_type} allowClear style={{ minWidth: 140 }} options={typeOptions.map(value => ({ value, label: enumLabel('hrApprovalType', value) }))} onChange={approval_type => update({ approval_type, form_kind: undefined })} />}
    {approvalType !== 'RESIGNATION' && visibleFormKindOptions.length > 0 && (
      <Select
        aria-label={formKindLabel}
        placeholder={formKindLabel}
        value={query.form_kind}
        allowClear
        showSearch={{ optionFilterProp: 'label' }}
        style={{ minWidth: 150 }}
        options={visibleFormKindOptions.map(value => ({ value, label: value }))}
        onChange={form_kind => update({ form_kind })}
      />
    )}
    <Select aria-label="飞书审批状态" placeholder="飞书审批状态" value={query.feishu_status} allowClear style={{ minWidth: 150 }} options={feishuOptions.map(value => ({ value, label: enumLabel('feishuApproval', value) }))} onChange={feishu_status => update({ feishu_status })} />
    {!isReadOnlyCategory && <Select aria-label="系统同步状态" placeholder="系统同步状态" showSearch={{ optionFilterProp: 'label' }} value={query.erp_status} allowClear style={{ minWidth: 150 }} options={erpOptions.map(value => ({ value, label: enumLabel('hrExecution', value) }))} onChange={erp_status => update({ erp_status })} />}
    <Button loading={state.loading} onClick={state.reload}>刷新</Button>
    {!embedded && (
      <Tooltip title="仅快速同步近 24 小时内的飞书审批变动；如需补拉更早历史记录，请点击右侧「补读历史审批」">
        <Button
          loading={sync.pending}
          onClick={() =>
            void sync.run(
              () => hrApi.syncApprovals(approvalType),
              (result) => {
                void message.success?.(
                  result.queued
                    ? '已提交近 24 小时飞书审批同步任务，后台正在异步拉取并自动刷新…'
                    : '飞书审批记录同步完成',
                );
                state.reload();
              },
            )
          }
        >
          同步近24小时
        </Button>
      </Tooltip>
    )}
    {canBackfill && <Button onClick={() => setBackfillOpen(true)}>补读历史审批</Button>}
    {attendance ? <>
      <DatePicker aria-label="审批实际发生月份" picker="month" value={selectedMonth} onChange={value => update({ occurred_from: value?.startOf('month').format('YYYY-MM-DD'), occurred_to: value?.endOf('month').format('YYYY-MM-DD') })} />
      <DateRangePicker aria-label="审批实际发生日期区间" allowEmpty={[true, true]} placeholder={['发生日期起', '发生日期止']} value={query.occurred_from || query.occurred_to ? [query.occurred_from ? dayjs(query.occurred_from) : null, query.occurred_to ? dayjs(query.occurred_to) : null] : null} onChange={value => update({ occurred_from: value?.[0]?.format('YYYY-MM-DD'), occurred_to: value?.[1]?.format('YYYY-MM-DD') })} />
    </> : (
      <DateRangePicker
        aria-label="接收日期区间"
        allowEmpty={[true, true]}
        placeholder={['接收日期起', '接收日期止']}
        value={query.received_from || query.received_to ? [query.received_from ? dayjs(query.received_from) : null, query.received_to ? dayjs(query.received_to) : null] : null}
        onChange={value => update({ received_from: value?.[0]?.format('YYYY-MM-DD'), received_to: value?.[1]?.format('YYYY-MM-DD') })}
      />
    )}
  </FilterPanel></div>;
  const showProgressBanner = Boolean(
    state.data &&
      ((state.data.history_read_state && state.data.history_read_state !== 'COMPLETED') ||
        (state.data.pending_reads ?? 0) > 0),
  );
  const readFailuresCount = state.data?.read_failures ?? 0;
  const readFailureItems = state.data?.read_failure_items ?? [];
  const mergeFailureIntoProgress = Boolean(
    showProgressBanner &&
      state.data?.history_read_state === 'FAILED' &&
      readFailuresCount > 0,
  );
  const progressTitle = state.data
    ? formatBackfillProgressText(
        state.data.history_read_state,
        state.data.history_progress,
        state.data.pending_reads,
      )
    : '';
  const mergedProgressTitle = mergeFailureIntoProgress
    ? `${progressTitle}（共 ${readFailuresCount} 条读取失败，当前结果可能尚未完整）`
    : progressTitle;
  const isClampingPage = Boolean(
    state.data &&
    state.data.count > 0 &&
    state.data.items.length === 0 &&
    (query.offset ?? 0) >= state.data.count,
  );
  const content = !state.data || isClampingPage ? <ResourceState error={isClampingPage ? undefined : state.error} reload={state.reload} errorTitle="审批记录读取失败" /> : <>
    {sync.error && <Alert type="error" showIcon title={sync.error.message} />}
    {showProgressBanner && (
      <Alert
        type={state.data.history_read_state === 'FAILED' ? 'warning' : 'info'}
        showIcon
        title={mergedProgressTitle}
        action={
          <Space size="small" wrap>
            {(mergeFailureIntoProgress || state.data.history_read_state === 'FAILED') && (
              <Button size="small" onClick={() => setFailureModalOpen(true)}>查看失败明细</Button>
            )}
            {canBackfill && !isBackfillActive && (
              <Button size="small" onClick={() => setBackfillOpen(true)}>补读历史审批</Button>
            )}
          </Space>
        }
      />
    )}
    {readFailuresCount > 0 && !mergeFailureIntoProgress && (
      <Alert
        type="warning"
        showIcon
        title={`部分审批读取失败（${readFailuresCount} 条），当前结果可能尚未完整`}
        action={
          <Space size="small" wrap>
            <Button size="small" onClick={() => setFailureModalOpen(true)}>查看失败明细</Button>
            {canBackfill && !isBackfillActive && (
              <Button size="small" onClick={() => setBackfillOpen(true)}>补读历史审批</Button>
            )}
          </Space>
        }
      />
    )}
    <ApprovalTable sticky={!embedded} embedded={embedded} approvalType={approvalType} data={state.data} loading={state.loading} navigate={navigate} page={currentPage} onPage={page => update({ offset: (page - 1) * 20 })} />
    <Modal
      open={failureModalOpen}
      centered
      width={680}
      title={
        readFailureItems.length > 0
          ? `审批读取失败明细（共 ${Math.max(readFailuresCount, readFailureItems.length)} 条，展示最近 ${readFailureItems.length} 条）`
          : '审批读取失败说明'
      }
      onCancel={() => setFailureModalOpen(false)}
      footer={
        <Space>
          {canBackfill && !isBackfillActive && (
            <Button
              type="primary"
              onClick={() => {
                setFailureModalOpen(false);
                setBackfillOpen(true);
              }}
            >
              重新补读历史审批
            </Button>
          )}
          <Button onClick={() => setFailureModalOpen(false)}>关闭</Button>
        </Space>
      }
    >
      {readFailureItems.length > 0 ? (
        <Table
          rowKey="instance_code"
          size="small"
          pagination={false}
          scroll={{ x: 560, y: 360 }}
          dataSource={readFailureItems}
          columns={[
            {
              title: '审批编号 / 实例编号',
              width: 200,
              render: (_, item) => item.serial_number || item.instance_code,
            },
            {
              title: '失败原因',
              dataIndex: 'reason',
            },
          ]}
        />
      ) : (
        <Alert
          type="warning"
          showIcon
          title="暂未定位到具体失败单据明细"
          description="可能是飞书审批列表接口拉取超时、限流或应用读取权限受限导致整批读取未完成。请确认飞书同步配置与权限后，点击下方「重新补读历史审批」或稍后重试。"
        />
      )}
    </Modal>
  </>;
  const backfillModal = canBackfill && backfillOpen ? (
    <AttendanceApprovalBackfillModal
      open
      approvalType={approvalType ?? undefined}
      initialFrom={query.occurred_from ?? query.received_from}
      initialThrough={query.occurred_to ?? query.received_to}
      onClose={() => setBackfillOpen(false)}
      onQueued={state.reload}
      onDeny={state.deny}
    />
  ) : null;
  if (embedded) return <>{filters}{content}{backfillModal}</>;
  const stats = state.data?.statistics;
  const summary = stats && <SummaryCards items={isReadOnlyCategory ? [
    { label: '待审批', value: stats?.pending },
    { label: '已通过', value: stats?.approved },
    { label: '需关注', value: stats?.needs_attention },
    { label: '仅作记录展示（不自动改档案）', value: stats?.observed },
  ] : [
    { label: '待审批', value: stats?.pending },
    { label: '已通过', value: stats?.approved },
    { label: '待生效', value: stats?.waiting },
    { label: '需关注', value: stats?.needs_attention },
    { label: '仅作记录展示（不自动改档案）', value: stats?.observed },
  ]} />;
  return (
    <>
      <EntityListPage
        title={title}
        description={description}
        showHeader={false}
        className="erp-sticky-list"
        filters={filters}
        summary={summary}
      >
        {content}
      </EntityListPage>
      {backfillModal}
    </>
  );
}
