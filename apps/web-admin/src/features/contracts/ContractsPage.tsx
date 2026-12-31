import { canReadField } from "../../shared/finance/fieldAccess";
const Table = financeTable("contract");
import { financeTable } from "../../shared/finance/FinanceTable";
import { useCallback, useEffect, useRef, useState } from 'react';
import { Alert, Button, Descriptions, Drawer, Empty, Input, Modal, Pagination, Select, Space, Table as AntTable, Tooltip, message } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import { DateRangePicker, EntityListPage, FilterPanel, PageState, ScrollableListPage, SummaryCards } from '@mmos/ui';
import { formatAmount } from '../../shared/presentation/formatAmount';
import { formatDateTime } from '../../shared/presentation/dateTime';
import { useClampPage, usePersistedState } from '../../shared/navigation/usePersistedState';
import { withheld } from '../../shared/finance/totals';
import { ApiError, type Capabilities, type Schema } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { useMutation, useResource } from '../projects/useResource';
import { contractsApi } from './api';
import { ContractDetail } from './ContractDetail';
import { ContractFilterSelect } from './ContractFilterSelect';
import { ContractSyncPanel } from './ContractSyncPanel';
import { hrApi, onboardingContractPdfPath, type LocalOnboardingContractRow } from '../hr/api';
import { ContractTermsDialog } from './ContractTermsDialog';
import { contractDispatchApi } from './contractDispatchApi';
import { HistoricalContractsDrawer } from './HistoricalContractsDrawer';
import { executionLabels } from './contractExecution';
import './contracts.css';

const signingLabels = { unknown: "待确认", unsigned: "签署中", signed: "已签署" };
const launchLabels = { launched: "已发起", needs_review: "待核对", retry_ready: "待重新发起" };
const archiveLabels = { pending: "待归档", archived: "已归档", needs_review: "归档待核对" };
const executionIssues = {
  signature_unknown: "签署结果尚未核实",
  term_type_missing: "缺少已核验的期限类型",
  start_date_missing: "缺少合同开始日期",
  end_date_missing: "缺少固定期限的截止日期",
  term_conflict: "期限类型与起止日期存在冲突",
};

function archiveLabel(row: LocalOnboardingContractRow) {
  return row.archive_status ? archiveLabels[row.archive_status] : row.contract_status === "signed" ? "待归档" : "—";
}

type OnboardingContractViewState = {
  search: string;
  status: LocalOnboardingContractRow["contract_status"] | undefined;
  executionStatus: NonNullable<LocalOnboardingContractRow["execution"]>["state"] | undefined;
  contractType: string | undefined;
  signedDates: [string | null, string | null] | null;
  page: number;
};

const initialOnboardingContractViewState: OnboardingContractViewState = {
  search: "",
  status: undefined,
  executionStatus: undefined,
  contractType: undefined,
  signedDates: null,
  page: 1,
};

function normalizeOptionalDateTuple(raw: unknown): [string | null, string | null] | null {
  if (!Array.isArray(raw) || raw.length !== 2) return null;
  const start = typeof raw[0] === "string" && raw[0] ? raw[0] : null;
  const end = typeof raw[1] === "string" && raw[1] ? raw[1] : null;
  return start || end ? [start, end] : null;
}

function normalizeOnboardingContractViewState(
  raw: unknown,
  fallback: OnboardingContractViewState,
): OnboardingContractViewState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    status:
      typeof obj.status === "string" && Object.hasOwn(signingLabels, obj.status)
        ? (obj.status as LocalOnboardingContractRow["contract_status"])
        : undefined,
    executionStatus:
      typeof obj.executionStatus === "string" && Object.hasOwn(executionLabels, obj.executionStatus)
        ? (obj.executionStatus as NonNullable<LocalOnboardingContractRow["execution"]>["state"])
        : undefined,
    contractType: typeof obj.contractType === "string" && obj.contractType ? obj.contractType : undefined,
    signedDates: normalizeOptionalDateTuple(obj.signedDates),
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

export function OnboardingContracts({
  navigate,
  canReadHistory = false,
  canDispatchContracts = false,
  onOpenBatchDispatch,
  onOpenExternalClaim,
}: {
  navigate: (path: string) => void;
  canReadHistory?: boolean;
  canDispatchContracts?: boolean;
  onOpenBatchDispatch?: () => void;
  onOpenExternalClaim?: () => void;
}) {
  const [view, setView, resetView] = usePersistedState<OnboardingContractViewState>(
    "hr.contracts",
    initialOnboardingContractViewState,
    { normalize: normalizeOnboardingContractViewState },
  );
  const { search, status, executionStatus, contractType, signedDates, page } = view;
  const [cachedTypes, setCachedTypes] = useState<string[]>(["劳动合同", "实习生协议", "兼职劳务合同"]);
  const signedRange: [Dayjs | null, Dayjs | null] | null = signedDates
    ? [signedDates[0] ? dayjs(signedDates[0]) : null, signedDates[1] ? dayjs(signedDates[1]) : null]
    : null;
  const signedFrom = signedDates?.[0] ?? undefined;
  const signedTo = signedDates?.[1] ?? undefined;
  const load = useCallback(
    (signal: AbortSignal) =>
      hrApi.localOnboardingContractsPage(
        {
          page,
          page_size: 20,
          ...(search.trim() ? { q: search.trim() } : {}),
          ...(status ? { contract_status: status } : {}),
          ...(executionStatus ? { execution_state: executionStatus } : {}),
          ...(contractType ? { contract_type: contractType } : {}),
          ...(signedFrom ? { signed_from: signedFrom } : {}),
          ...(signedTo ? { signed_to: signedTo } : {}),
        },
        signal,
      ).then(data => {
        const nextTypes = data.filter_options?.contract_types;
        if (nextTypes?.length) {
          setCachedTypes(prev => Array.from(new Set([...prev, ...nextTypes])));
        }
        return data;
      }),
    [page, search, status, executionStatus, contractType, signedFrom, signedTo],
  );
  const state = useResource(load, {
    preserveDataOnReload: true,
    refreshOnPermissionsChanged: true,
  });
  const clampPage = useCallback((nextPage: number) => setView(prev => ({ ...prev, page: nextPage })), [setView]);
  useClampPage(state.data?.total, page, 20, clampPage);
  const [detailId, setDetailId] = useState<number>();
  const [exportSelection, setExportSelection] = useState<number[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const exporting = useMutation();
  const signingUrlMut = useMutation();
  const cancelSigningMut = useMutation();
  const [copyingUrlId, setCopyingUrlId] = useState<number | null>(null);
  const [cancelTarget, setCancelTarget] = useState<LocalOnboardingContractRow | null>(null);
  const [cancelReason, setCancelReason] = useState("");
  const [recoveryAction, setRecoveryAction] = useState<"existing" | "retry" | "relaunch">();
  const [termAction, setTermAction] = useState<"terms" | "termination">();
  const rows = state.data?.items ?? [];
  const detail = rows.find(row => row.onboarding_id === detailId);
  const canExport = rows.some(row => row.can_export_original);
  const selectedForExport = rows.filter(row =>
    row.can_export_original && exportSelection.includes(row.onboarding_id),
  ).map(row => row.onboarding_id);
  const hasFilters = Boolean(search.trim() || status || executionStatus || contractType || signedFrom || signedTo);
  async function copySigningUrl(contractId: number) {
    setCopyingUrlId(contractId);
    try {
      await signingUrlMut.run(
        () => contractDispatchApi.getSigningUrl(contractId),
        async res => {
          try {
            await navigator.clipboard.writeText(res.signing_url);
            message.success("已复制员工 H5 催签链接");
          } catch {
            message.info(`催签链接：${res.signing_url}`);
          }
        },
      );
    } finally {
      setCopyingUrlId(null);
    }
  }
  function openCancelSigning(row: LocalOnboardingContractRow) {
    cancelSigningMut.reset();
    setCancelReason("");
    setCancelTarget(row);
  }
  function closeCancelSigning() {
    if (cancelSigningMut.pending) return;
    cancelSigningMut.reset();
    setCancelReason("");
    setCancelTarget(null);
  }
  async function confirmCancelSigning() {
    if (!cancelTarget?.id || !cancelReason.trim()) return;
    await cancelSigningMut.run(
      () => contractDispatchApi.cancelSigningTask(cancelTarget.id!, cancelReason.trim()),
      res => {
        message.success(
          res.already_revoked_remotely
            ? "法大大侧已撤销/终止，已同步最新终态"
            : "已撤销法大大签署任务",
        );
        setCancelReason("");
        setCancelTarget(null);
        state.reload();
      },
    );
  }
  function downloadExport(blob: Blob) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "employment-contracts.zip";
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <EntityListPage title="人员合同管理" description="本地入职合同" showHeader={false} className="erp-sticky-list"
    filters={<FilterPanel onClear={hasFilters ? resetView : undefined}>
      <Input aria-label="搜索姓名、招聘编号或签署任务编号" placeholder="姓名 / 招聘编号 / 任务编号" allowClear value={search}
        style={{ width: 220 }}
        onChange={event => setView(prev => ({ ...prev, search: event.target.value, page: 1 }))} />
      <Select aria-label="筛选合同类型" placeholder="合同类型" allowClear value={contractType}
        style={{ width: 150 }} onChange={value => setView(prev => ({ ...prev, contractType: value, page: 1 }))}
        options={cachedTypes.map(value => ({ value, label: value }))} />
      <Select aria-label="筛选签署状态" placeholder="签署状态" allowClear value={status}
        style={{ width: 140 }} onChange={value => setView(prev => ({ ...prev, status: value, page: 1 }))}
        options={Object.entries(signingLabels).map(([value, label]) => ({ value, label }))} />
      <Select aria-label="筛选执行状态" placeholder="执行状态" allowClear value={executionStatus}
        style={{ width: 140 }} onChange={value => setView(prev => ({ ...prev, executionStatus: value, page: 1 }))}
        options={Object.entries(executionLabels).map(([value, label]) => ({ value, label }))} />
      <DateRangePicker aria-label="筛选签署日期" allowEmpty={[true, true]}
        placeholder={["签署日期起", "签署日期止"]} value={signedRange}
        onChange={dates => setView(prev => ({
          ...prev,
          signedDates: dates && (dates[0] || dates[1])
            ? [dates[0]?.format("YYYY-MM-DD") ?? null, dates[1]?.format("YYYY-MM-DD") ?? null]
            : null,
          page: 1,
        }))} />
      {canDispatchContracts && onOpenBatchDispatch && (
        <Button type="primary" onClick={onOpenBatchDispatch}>批量发送合同</Button>
      )}
      {canDispatchContracts && onOpenExternalClaim && (
        <Button onClick={onOpenExternalClaim}>关联法大大已有合同</Button>
      )}
      {canReadHistory && <Button onClick={() => setHistoryOpen(true)}>历史合同</Button>}
      {canExport && <Button loading={exporting.pending}
        disabled={!selectedForExport.length || selectedForExport.length > 30 || state.loading}
        onClick={() => void exporting.run(() => hrApi.exportOnboardingContracts(selectedForExport), downloadExport)}>
        导出所选原件
      </Button>}
      <Button aria-label="刷新入职合同" onClick={state.reload}>刷新</Button>
    </FilterPanel>}>
    {exporting.error && <Alert type="error" title={exporting.error.message} />}
    {signingUrlMut.error && <Alert type="error" title={signingUrlMut.error.message} />}
    {selectedForExport.length > 30 && <Alert type="warning" title="每次可导出最多 30 份合同。" />}
    {state.error ? <ResourceState error={state.error} reload={state.reload} /> :
      <AntTable<LocalOnboardingContractRow> sticky scroll={{ x: 1080 }} rowKey="onboarding_id" loading={state.loading} dataSource={rows}
        pagination={{
          current: page,
          pageSize: 20,
          total: state.data?.total ?? 0,
          showSizeChanger: false,
          onChange: nextPage => setView(prev => ({ ...prev, page: nextPage })),
        }}
        rowSelection={canExport ? {
          selectedRowKeys: selectedForExport,
          onChange: keys => setExportSelection(keys.map(Number)),
          getCheckboxProps: row => ({ disabled: !row.can_export_original }),
        } : undefined}
        locale={{
        emptyText: (
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description={hasFilters ? "没有符合条件的入职合同" : "暂无入职合同"}
          />
        ),
      }} columns={[
          { title: "姓名", dataIndex: "person_name", width: 120, render: value => value || "—" },
          { title: "招聘编号", dataIndex: "recruitment_number", width: 160, render: value => value || "—" },
          { title: "合同类型", dataIndex: "contract_type", width: 120, render: value => value || "—" },
          { title: "发起状态", width: 120, render: (_, row) => launchLabels[row.launch_status] },
          { title: "签署状态", width: 110, render: (_, row) => row.is_revoked ? "已撤销" : signingLabels[row.contract_status] },
          { title: "执行状态", width: 120, render: (_, row) => row.execution ? executionLabels[row.execution.state] : "—" },
          { title: "原件归档", width: 120, render: (_, row) => archiveLabel(row) },
          { title: "操作", width: canDispatchContracts ? 256 : 112, fixed: "right", render: (_, row) => (
            <div style={{ display: "inline-flex", gap: 4, whiteSpace: "nowrap" }}>
              <Button type="link" size="small" onClick={() => setDetailId(row.onboarding_id)}>查看详情</Button>
              {canDispatchContracts && row.id && row.task_id && row.contract_status !== "signed" && !row.is_revoked && (
                <Button
                  type="link"
                  size="small"
                  loading={copyingUrlId === row.id}
                  onClick={() => void copySigningUrl(row.id!)}
                >
                  复制催签链接
                </Button>
              )}
              {canDispatchContracts && row.can_cancel_signing && row.id && row.task_id && row.contract_status !== "signed" && !row.is_revoked && (
                <Button
                  type="link"
                  size="small"
                  danger
                  onClick={() => openCancelSigning(row)}
                >
                  撤销签署
                </Button>
              )}
            </div>
          ) },
        ]} />}
    {detail && <Modal open title="入职合同详情" onCancel={() => { setTermAction(undefined); setRecoveryAction(undefined); setDetailId(undefined); }}
      footer={<Space wrap>
        <Button onClick={() => navigate(`/hr/onboarding/${detail.onboarding_id}`)}>查看入职办理</Button>
        {canDispatchContracts && detail.id && detail.task_id && detail.contract_status !== "signed" && !detail.is_revoked && (
          <Button
            loading={copyingUrlId === detail.id}
            onClick={() => void copySigningUrl(detail.id!)}
          >
            复制催签链接
          </Button>
        )}
        {canDispatchContracts && detail.can_cancel_signing && detail.id && detail.task_id && detail.contract_status !== "signed" && !detail.is_revoked && (
          <Button danger onClick={() => openCancelSigning(detail)}>
            撤销签署
          </Button>
        )}
        {detail.recovery_reference && <Button disabled={state.loading} onClick={() => setRecoveryAction("existing")}>核对已有签署任务</Button>}
        {detail.recovery_reference && detail.can_verify_retry &&
          <Button disabled={state.loading} onClick={() => setRecoveryAction("retry")}>核验未创建并续办</Button>}
        {detail.can_relaunch &&
          <Button danger disabled={state.loading} onClick={() => setRecoveryAction("relaunch")}>重新发起签署</Button>}
        {detail.can_record_terms && detail.execution &&
          <Button disabled={state.loading} onClick={() => setTermAction("terms")}>核对合同期限</Button>}
        {detail.can_record_terms && detail.execution?.term_type && !detail.execution.termination_effective_on &&
          <Button disabled={state.loading} onClick={() => setTermAction("termination")}>登记提前终止</Button>}
        {detail.can_view_original && <Button type="primary"
          href={onboardingContractPdfPath(detail.onboarding_id)} target="_blank" rel="noopener noreferrer">查看合同原件</Button>}
      </Space>}>
      <Descriptions column={1} items={[
        { key: "recruitment", label: "招聘编号", children: detail.recruitment_number || "—" },
        { key: "onboarding", label: "入职清单编号", children: detail.onboarding_id },
        { key: "task", label: "签署任务编号", children: detail.task_id || "—" },
        { key: "launch", label: "发起状态", children: launchLabels[detail.launch_status] },
        { key: "signing", label: "签署状态", children: detail.is_revoked ? "已撤销" : signingLabels[detail.contract_status] },
        ...(detail.contract_number ? [{
          key: "contractNumber", label: "电子合同编号", children: detail.contract_number,
        }] : []),
        ...(detail.signed_at ? [{
          key: "signedTime", label: "签署完成时间", children: formatDateTime(detail.signed_at),
        }] : []),
        ...(detail.execution ? [
          { key: "execution", label: "执行状态", children: executionLabels[detail.execution.state] },
          ...(detail.execution.issue ? [{
            key: "issue", label: "待核对项", children: executionIssues[detail.execution.issue],
          }] : []),
          ...(detail.execution.termination_effective_on ? [{
            key: "termination", label: "终止生效日期", children: detail.execution.termination_effective_on,
          }] : []),
          ...(detail.execution.term_type ? [
            { key: "term", label: "期限类型", children: detail.execution.term_type === "fixed" ? "固定期限" : "无固定期限" },
            { key: "starts", label: "开始日期", children: detail.execution.starts_on ?? "—" },
            { key: "ends", label: "截止日期", children: detail.execution.ends_on ?? "—" },
          ] : []),
        ] : []),
        { key: "archive", label: "原件归档", children: archiveLabel(detail) },
        ...(detail.launch_status === "needs_review" ? [{
          key: "next", label: "下一步", children: "先核对签署任务是否已生成，确认前请勿重复发起。",
        }] : []),
      ]} />
      {detail.archive_status === "needs_review" && <Alert type="warning" showIcon
        title="合同已签署，原件暂不可查看" description="请核对文件获取和归档结果。已确认的签署状态会保留。" />}
    </Modal>}
    {canReadHistory && historyOpen && <HistoricalContractsDrawer close={() => setHistoryOpen(false)} />}
    {recoveryAction && detail && (recoveryAction === "relaunch" || detail.recovery_reference) &&
      <ContractRecoveryDialog key={recoveryAction} action={recoveryAction} onboardingId={detail.onboarding_id} reference={detail.recovery_reference ?? ""}
        close={() => setRecoveryAction(undefined)} saved={() => { setRecoveryAction(undefined); state.reload(); }} />}
    {termAction && detail?.can_record_terms && detail.execution &&
      <ContractTermsDialog onboardingId={detail.onboarding_id} execution={detail.execution}
        termination={termAction === "termination"}
        close={() => setTermAction(undefined)}
        saved={() => { setTermAction(undefined); state.reload(); }} />}
    <Modal
      open={Boolean(cancelTarget)}
      destroyOnHidden
      title="撤销法大大签署任务"
      okText="确认撤销签署"
      cancelText="取消"
      okButtonProps={{ danger: true, disabled: !cancelReason.trim() }}
      confirmLoading={cancelSigningMut.pending}
      onCancel={closeCancelSigning}
      onOk={() => void confirmCancelSigning()}
    >
      <Space orientation="vertical" style={{ width: "100%" }}>
        <Alert
          type="warning"
          showIcon
          title="撤销后将同步终止法大大侧签署任务且不可恢复"
          description={cancelTarget ? `签署人：${cancelTarget.person_name || "—"} ｜ 任务编号：${cancelTarget.task_id || "—"}` : undefined}
        />
        {cancelSigningMut.error && <Alert type="error" showIcon title={cancelSigningMut.error.message} />}
        <label htmlFor="contract-cancel-signing-reason">撤销原因（必填）</label>
        <Input.TextArea
          id="contract-cancel-signing-reason"
          rows={3}
          maxLength={200}
          placeholder="请填写撤销原因（如模板选错、信息有误、暂缓入职等）"
          value={cancelReason}
          onChange={e => setCancelReason(e.target.value)}
        />
      </Space>
    </Modal>
  </EntityListPage>;
}

function ContractRecoveryDialog({ action, onboardingId, reference, close, saved }: {
  action: "existing" | "retry" | "relaunch"; onboardingId: number; reference: string; close: () => void; saved: () => void;
}) {
  const [taskId, setTaskId] = useState("");
  const [reason, setReason] = useState("");
  const recovery = useMutation();
  const retry = action === "retry";
  const relaunch = action === "relaunch";
  const title = relaunch ? "重新发起签署" : retry ? "核验未创建并续办" : "核对已有签署任务";
  const okText = relaunch ? "重新发起" : retry ? "核验并安排续办" : "核验并关联";
  const disabled = relaunch ? !reason.trim() : (!retry && !taskId.trim()) || !reason.trim();
  return <Modal open title={title}
    okText={okText}
    confirmLoading={recovery.pending} okButtonProps={{ disabled }}
    onCancel={() => { if (!recovery.pending) close(); }}
    onOk={() => void recovery.run(() => {
      if (relaunch) return hrApi.relaunchOnboardingContract(onboardingId, reason.trim());
      return retry
        ? hrApi.verifyOnboardingContractRetry(onboardingId, reference, reason.trim())
        : hrApi.recoverOnboardingContractTask(onboardingId, taskId.trim(), reason.trim());
    }, saved)}>
    <Space orientation="vertical" style={{ width: "100%" }}>
      <Alert type="info" title={relaunch
        ? "仅在法大大已明确终止（拒签、撤回、过期）时重新发起；重复点击不会产生第二条签署任务。"
        : retry
          ? "仅在法大大确认原请求未创建任务后安排重新发起。"
          : "请按原发起请求编号在法大大核对已生成的签署任务。"}
        description={reference || "本次办理已终止，将使用新的签署任务号重新发起"} />
      {recovery.error && <Alert type="error" title={recovery.error.message} />}
      {!retry && !relaunch && <>
        <label htmlFor="recovery-task-id">法大大任务编号</label>
        <Input id="recovery-task-id" maxLength={128} value={taskId} onChange={event => setTaskId(event.target.value)} />
      </>}
      <label htmlFor="recovery-reason">{relaunch ? "重新发起原因" : "核对依据"}</label>
      <Input.TextArea id="recovery-reason" maxLength={200} value={reason} onChange={event => setReason(event.target.value)} />
    </Space>
  </Modal>;
}

type ContractFilters = { search: string; type: string; status: string };
type ContractListState = { filters: ContractFilters; offset: number };
const emptyFilters: ContractFilters = { search: "", type: "", status: "" };
const initialContractListState: ContractListState = { filters: emptyFilters, offset: 0 };

function renderContractEllipsis(value: unknown) {
  if (value === null || value === undefined || value === '') return null;
  const text = String(value);
  return (
    <Tooltip title={text}>
      <span className="contract-ellipsis-text">{text}</span>
    </Tooltip>
  );
}

function normalizeContractListState(raw: unknown, fallback: ContractListState): ContractListState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const rawFilters = obj.filters && typeof obj.filters === "object" ? (obj.filters as Record<string, unknown>) : undefined;
  return {
    filters: {
      search: rawFilters && typeof rawFilters.search === "string" ? rawFilters.search : fallback.filters.search,
      type: rawFilters && typeof rawFilters.type === "string" ? rawFilters.type : fallback.filters.type,
      status: rawFilters && typeof rawFilters.status === "string" ? rawFilters.status : fallback.filters.status,
    },
    offset: typeof obj.offset === "number" && Number.isInteger(obj.offset) && obj.offset >= 0 ? obj.offset : fallback.offset,
  };
}

/** Counts of the whole ledger by contract dates, unaffected by the filters below them. */
function ContractTotals({ totals }: { totals: { data?: Schema['ContractSummary']; error?: Error } }) {
  const unavailable = withheld(totals);
  return <SummaryCards items={[
    // 合同状态 is free source text, so neither card reads it.
    { label: "生效中", kind: "count", unit: "份", value: totals.data?.active_count, unavailable, hint: "按合同起止日期" },
    { label: `${totals.data?.expiring_days ?? 90} 天内到期`, kind: "count", unit: "份", status: "warning", value: totals.data?.expiring_count, unavailable, hint: totals.data ? `自 ${totals.data.as_of} 起算` : undefined },
  ]} />;
}

export default function ContractsPage({ capabilities }: { capabilities: Capabilities }) {
  const [syncOpen, setSyncOpen] = useState(false);
  // `draft` follows the inputs; `filters` drives the request. Typing in the search box applies
  // after a 300ms pause so each keystroke does not reload the list; picking a type or status
  // from its dropdown, or clearing any field, applies at once.
  const [listState, setListState, resetListState] = usePersistedState<ContractListState>(
    "finance.contracts",
    initialContractListState,
    { normalize: normalizeContractListState },
  );
  const { filters, offset } = listState;
  const [draft, setDraft] = useState<ContractFilters>(() => listState.filters);
  const filterTimer = useRef<number | undefined>(undefined);
  const [selected, setSelected] = useState<number>();
  const [revoked, setRevoked] = useState(false);
  const [permissionRevision, setPermissionRevision] = useState(0);
  const fieldAccess = capabilities.finance_fields?.contract;
  const effectiveType = canReadField(fieldAccess, "contract_type") ? filters.type : "";
  const effectiveStatus = canReadField(fieldAccess, "status") ? filters.status : "";
  const canSearch = ["name", "number"].some(key => canReadField(fieldAccess, key));
  const effectiveSearch = canSearch ? filters.search : "";
  const changeFilter = (key: keyof ContractFilters, value: string, immediate = false) => {
    const next = { ...draft, [key]: value };
    setDraft(next);
    window.clearTimeout(filterTimer.current);
    const apply = () => setListState({ filters: next, offset: 0 });
    if (immediate || value === "") apply(); else filterTimer.current = window.setTimeout(apply, 300);
  };
  const clearFilters = () => {
    window.clearTimeout(filterTimer.current);
    setDraft(emptyFilters);
    resetListState();
  };
  const canView = capabilities.contracts?.view === true;
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (!canView) return undefined;
    try {
      return await contractsApi.list({ search: effectiveSearch, type: effectiveType, status: effectiveStatus, offset, limit: 20 }, signal);
    } catch (error) {
      if (!signal.aborted && error instanceof ApiError && [401, 403].includes(error.status)) { setSelected(undefined); setRevoked(true); }
      throw error;
    }
  }, [canView, effectiveSearch, effectiveType, effectiveStatus, offset]), { refreshOnPermissionsChanged: true });
  const currentPage = Math.floor(offset / 20) + 1;
  const clampPage = useCallback((nextPage: number) => {
    setListState(prev => ({ ...prev, offset: (nextPage - 1) * 20 }));
  }, [setListState]);
  useClampPage(state.data?.count, currentPage, 20, clampPage, canView);
  // Declared after the list so the list request still goes out first; a failure stays on the cards.
  const totals = useResource(useCallback(async (signal: AbortSignal) => canView ? contractsApi.summary(signal) : undefined, [canView]), { refreshOnPermissionsChanged: true });
  const refresh = () => { state.reload(); totals.reload(); };
  useEffect(() => {
    const clear = () => { window.clearTimeout(filterTimer.current); setSyncOpen(false); setSelected(undefined); setDraft(emptyFilters); resetListState(); setPermissionRevision(value => value + 1); };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear); window.clearTimeout(filterTimer.current); };
  }, [resetListState]);
  const { deny: denyState } = state;
  const denyAll = useCallback((error: Error) => { setSyncOpen(false); setSelected(undefined); setRevoked(true); denyState(error); }, [denyState]);
  if (revoked) return <PageState state="forbidden" />;
  const caps = capabilities.contracts ?? {};
  const canManage = caps.configure || caps.delete || caps.sync || caps.retry || caps.history;
  if (!canView && !canManage) return <PageState state="forbidden" />;
  const hasFilters = Boolean(effectiveSearch || effectiveType || effectiveStatus);
  return <div className="contracts"><ScrollableListPage title="公司合同" showTitle={false}
    summary={canView ? <ContractTotals totals={totals} /> : undefined}
    filters={<div role="search" aria-label="公司合同筛选" className="commercial-toolbar">
      {canView && <>
        {canSearch && <Input aria-label="搜索合同" placeholder="搜索编号或名称" allowClear value={draft.search} onChange={e => changeFilter("search", e.target.value)} />}
        {canReadField(fieldAccess, "contract_type") && <ContractFilterSelect key={`type-${permissionRevision}`} kind="contract_type" label="合同类型" value={draft.type} onChange={value => changeFilter("type", value, true)} />}
        {canReadField(fieldAccess, "status") && <ContractFilterSelect key={`status-${permissionRevision}`} kind="status" label="合同状态" value={draft.status} onChange={value => changeFilter("status", value, true)} />}
        {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
        <Button onClick={refresh}>刷新</Button>
      </>}
      {canManage && <Button className="commercial-toolbar-action" onClick={() => setSyncOpen(true)}>同步管理</Button>}
    </div>}
    footer={canView && state.data ? <>
      <Pagination size="small" current={currentPage} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={page => setListState(prev => ({ ...prev, offset: (page - 1) * 20 }))} />
      <span className="erp-scroll-list-total">共 {state.data.count} 条</span>
    </> : undefined}>
    {!canView ? <PageState state="empty" description="当前账号可管理合同同步，无合同台账查看权限。" /> : !state.data ? <ResourceState error={state.error} reload={state.reload} /> :
      <Table<Schema['ContractRow']> className="contracts-table" tableLayout="fixed" rowKey="id" dataSource={state.data.items} loading={state.loading} scroll={{ x: 1394 }}
        pagination={false}
        columns={[
          { title: '合同编号', dataIndex: 'number', width: 160, className: 'contract-col-nowrap', ellipsis: { showTitle: false }, render: renderContractEllipsis },
          { title: '合同名称', width: 240, ellipsis: { showTitle: false }, render: (_, row) => {
            const label = row.name ?? '未提供';
            const button = (
              <Button type="link" className="contract-name" onClick={() => setSelected(row.id)}>
                <span className="contract-name-text">{label}</span>
              </Button>
            );
            return row.name ? <Tooltip title={row.name}>{button}</Tooltip> : button;
          } },
          { title: '类型', dataIndex: 'contract_type', width: 190, className: 'contract-col-nowrap', ellipsis: { showTitle: false }, render: renderContractEllipsis },
          { title: '甲方', dataIndex: 'party_a', width: 210, ellipsis: { showTitle: false }, render: renderContractEllipsis },
          { title: '乙方', dataIndex: 'party_b', width: 210, ellipsis: { showTitle: false }, render: renderContractEllipsis },
          { title: '状态', dataIndex: 'status', width: 110, className: 'contract-col-nowrap' },
          { title: '到期日期', dataIndex: 'end_date', width: 126, className: 'contract-col-nowrap' },
          { title: '合同金额（元）', dataIndex: 'amount', width: 148, align: 'right', className: 'contract-col-nowrap', render: value => formatAmount(value, '未提供') },
        ]} />}
  </ScrollableListPage>
  {canManage && <Drawer title="同步管理" open={syncOpen} onClose={() => setSyncOpen(false)} size={960} destroyOnHidden>
    {syncOpen && <ContractSyncPanel key={permissionRevision} caps={caps} onDenied={denyAll} />}
  </Drawer>}
  {selected !== undefined && <ContractDetail id={selected} onClose={() => setSelected(undefined)} onDenied={denyAll} />}
  </div>;
}
