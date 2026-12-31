const InvoiceTable = financeTable("invoice");
const ReceiptTable = financeTable("receipt");
const ReceivableTable = financeTable("receivable");
import { financeTable } from "../../shared/finance/FinanceTable";
import { financeAllowed, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { ProjectRead } from "../../shared/finance/projectFinancialContext";
import { withheld } from "../../shared/finance/totals";
import { useCallback, useEffect, useMemo, useState, type ReactNode, type RefObject } from "react";
import { ledgerSlot, type ScrollListSlots } from "../../shared/finance/ledgerSlot";
import { SlottedScrollList } from "../../shared/finance/scrollListSlots";
import { Button, Input, Pagination, Select, Space, Tag } from "antd";
import { clickableRow, FilterPanel, SummaryCards, type SummaryCard } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Invoice, type InvoiceSummary, type Receipt, type ReceiptStatus, type Receivable, type ReceivableScope } from "./api";
import { ReverseButton } from "./ReverseButton";
import { invoiceReversalFacts } from "./reversalFacts";
import { ApiError, type Capabilities } from "../projects/api";
import { canUseObjectAction, hasBusinessAccess } from "../projects/permissions";
import { ProjectSelect } from "./ProjectSelect";
import { InvoiceMatters } from "./InvoiceMatters";
import { billingRequestIdFromLocation } from "./billingLocation";
import { ControlledSearchInput } from "../../shared/navigation/ControlledSearchInput";
import { financePageFromParams, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { useClampPage, useUrlSyncedPersistedState } from "../../shared/navigation/usePersistedState";
import { formatAmount } from "../../shared/presentation/formatAmount";
import "./financeLedgers.css";

function LedgerFrame({ title, tabs, activeKey, onTabChange, render }: {
  title: string;
  tabs: { key: string; label: string }[];
  activeKey?: string;
  onTabChange: (key: string) => void;
  render: (slots: ScrollListSlots) => ReactNode;
}) {
  return <SlottedScrollList title={title} activeKey={activeKey} onTabChange={onTabChange} tabs={tabs} render={render} />;
}

type ScopeProps = { projectId?: number; returnBasePath?: string; capabilities?: Capabilities; onChanged?: () => void; onDenied?: (error: Error) => void; navigate?: (path: string) => void };
function useDenied(error: Error | undefined, onDenied?: (error: Error) => void) {
  useEffect(() => { if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error); }, [error, onDenied]);
}

type ScopedFilterState = {
  search: string;
  projectSearch: string;
  projectId: number | undefined;
  page: number;
};

const defaultScopedFilterState: ScopedFilterState = {
  search: "",
  projectSearch: "",
  projectId: undefined,
  page: 1,
};

function normalizeScopedFilterState(raw: unknown, fallback: ScopedFilterState): ScopedFilterState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  const projectId =
    typeof obj.projectId === "number" && Number.isSafeInteger(obj.projectId) && obj.projectId > 0
      ? obj.projectId
      : undefined;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    projectSearch: typeof obj.projectSearch === "string" ? obj.projectSearch : fallback.projectSearch,
    projectId,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

function useFilters(fixedProjectId: number | undefined, prefix: string, projectKeyword = false) {
  const ownedParams = useMemo(
    () =>
      fixedProjectId === undefined
        ? [`${prefix}_search`, `${prefix}_project_search`, `${prefix}_project_id`, `${prefix}_page`]
        : [`${prefix}_search`, `${prefix}_page`],
    [fixedProjectId, prefix],
  );
  const slotKey =
    fixedProjectId === undefined
      ? prefix === "invoice"
        ? "finance.invoices.records"
        : `finance.${prefix}s.records`
      : `detail.projectFinance.${prefix}.${fixedProjectId}`;
  const [filterState, setFilterState, resetFilterState] = useUrlSyncedPersistedState<ScopedFilterState>({
    slotKey,
    defaultValue: defaultScopedFilterState,
    ownedParams,
    readFromUrl: params => {
      const rawProject = params.get(`${prefix}_project_id`);
      const parsedProject =
        fixedProjectId === undefined && !projectKeyword && rawProject && /^[1-9]\d*$/.test(rawProject) && Number.isSafeInteger(Number(rawProject))
          ? Number(rawProject)
          : undefined;
      return {
        search: (params.get(`${prefix}_search`) ?? "").trim(),
        projectSearch: fixedProjectId === undefined ? (params.get(`${prefix}_project_search`) ?? "").trim() : "",
        projectId: parsedProject,
        page: financePageFromParams(params, `${prefix}_page`),
      };
    },
    writeToUrl: (value, params) => {
      if (value.search) params.set(`${prefix}_search`, value.search);
      if (fixedProjectId === undefined) {
        if (projectKeyword) {
          if (value.projectSearch) params.set(`${prefix}_project_search`, value.projectSearch);
        } else if (value.projectId !== undefined) {
          params.set(`${prefix}_project_id`, String(value.projectId));
        }
      }
      if (value.page > 1) params.set(`${prefix}_page`, String(value.page));
    },
    normalize: normalizeScopedFilterState,
  });
  const projectId = fixedProjectId ?? filterState.projectId;
  const [projectDraftState, setProjectDraftState] = useState({ committed: filterState.projectSearch, text: filterState.projectSearch });
  const projectDraft = projectDraftState.committed === filterState.projectSearch ? projectDraftState.text : filterState.projectSearch;
  const [projectSubmitSeq, setProjectSubmitSeq] = useState(0);
  const projectSearch = useMemo(() => ({ term: filterState.projectSearch, seq: projectSubmitSeq }), [filterState.projectSearch, projectSubmitSeq]);
  const submitProject = () => {
    const keyword = projectDraft.trim();
    setProjectDraftState({ committed: keyword, text: keyword });
    setFilterState(prev => ({ ...prev, projectSearch: keyword, projectId: undefined, page: 1 }));
    setProjectSubmitSeq(seq => seq + 1);
  };
  const setPage = useCallback((value: number) => setFilterState(prev => ({ ...prev, page: value })), [setFilterState]);
  const setSearch = useCallback((value: string) => setFilterState(prev => ({ ...prev, search: value, page: 1 })), [setFilterState]);
  const setProjectId = useCallback((value: number | undefined) => setFilterState(prev => ({ ...prev, projectId: value, page: 1 })), [setFilterState]);
  const hasFilters = Boolean(filterState.search) || (fixedProjectId === undefined && (projectKeyword ? Boolean(filterState.projectSearch) : filterState.projectId !== undefined));
  const clearFilters = () => {
    setProjectDraftState({ committed: "", text: "" });
    resetFilterState();
  };
  return {
    page: filterState.page,
    setPage,
    search: filterState.search,
    projectId,
    projectSearch,
    controls: <>
      <ControlledSearchInput aria-label="搜索台账" placeholder="搜索台账" allowClear value={filterState.search} onSearch={setSearch} />
      {fixedProjectId === undefined && (projectKeyword
        ? <Space.Compact><Input aria-label="项目名称或编号" placeholder="项目名称或编号" allowClear value={projectDraft} onChange={event => setProjectDraftState({ committed: filterState.projectSearch, text: event.target.value })} onPressEnter={submitProject} /><Button onClick={submitProject}>搜索</Button></Space.Compact>
        : <ProjectSelect value={projectId} onChange={setProjectId} />)}
      {hasFilters && <Button onClick={clearFilters}>清除条件</Button>}
    </>,
  };
}
function openLedger(kind: "invoices" | "receipts", id: number, projectId: number | undefined, navigate?: (path: string) => void, returnBasePath?: string) {
  const query = new URLSearchParams(window.location.search);
  query.delete("return_to");
  const isProjectOverview = projectId !== undefined && (returnBasePath === `/projects/${projectId}` || window.location.pathname === `/projects/${projectId}`);
  let source: string | undefined;
  if (isProjectOverview) {
    const qs = query.toString();
    source = `/projects/${projectId}${qs ? `?${qs}` : ""}`;
  } else if (projectId) {
    query.set("finance_tab", kind);
    source = `/projects/${projectId}/finance?${query}`;
  } else if (window.location.pathname === `/${kind}`) {
    query.set(kind === "invoices" ? "invoice_tab" : "receipt_tab", kind);
    source = `/${kind}?${query}`;
  }
  const path = withFinanceReturnTo(projectId ? `/projects/${projectId}/finance/${kind}/${id}` : `/${kind}/${id}`, source);
  if (navigate) navigate(path); else window.location.assign(path);
}
const status = (value: string) => <Tag>{value === "POSTED" ? "已登记" : value === "ISSUED" ? "已开票" : value === "REVERSED" ? "已冲销" : value}</Tag>;
const INVOICE_TAB_PARAMS = ["invoice_tab"] as const;
const RECEIPT_TAB_PARAMS = ["receipt_tab"] as const;
const RECEIPT_LIST_PARAMS = ["receipt_search", "receipt_project_search", "receipt_status", "receipt_page"] as const;
const RECEIVABLE_LIST_PARAMS = ["receivable_search", "receivable_project_search", "receivable_scope", "receivable_page"] as const;

export function InvoiceLedger(props: ScopeProps & { canManage: boolean; embedded?: boolean }) {
  if (props.embedded) return <InvoiceRecords key={props.projectId ?? "embedded"} {...props} />;
  return <WorkspaceInvoiceLedger {...props} />;
}

function WorkspaceInvoiceLedger(props: ScopeProps & { canManage: boolean }) {
  const { navigate } = props;
  // 开票申请仍以查看项目为前提；没有时只保留发票页签，发票台账照常可用。
  const canViewMatters = props.capabilities ? hasBusinessAccess(props.capabilities, "annotation.view_project") : true;
  const totals = useResource(settlementApi.invoiceSummary);
  const onChanged = () => { totals.reload(); props.onChanged?.(); };
  const [requestedKey, setActiveKey] = useUrlSyncedPersistedState<"matters" | "invoices">({
    slotKey: "finance.invoices.tab",
    defaultValue: "matters",
    ownedParams: INVOICE_TAB_PARAMS,
    readFromUrl: params => (params.get("invoice_tab") === "invoices" ? "invoices" : "matters"),
    writeToUrl: (value, params) => {
      if (value === "invoices") {
        params.set("invoice_tab", "invoices");
      } else if (params.has("matter_status") || params.has("matter_search") || params.has("matter_page")) {
        params.set("invoice_tab", "matters");
      }
    },
    normalize: (raw, fallback) => (raw === "invoices" || raw === "matters" ? raw : fallback),
  });
  const activeKey = canViewMatters ? requestedKey : "invoices";
  // Remounting the matters list makes it read the status a card just wrote to the URL, like a bookmark.
  const [matterView, setMatterView] = useState(0);
  useEffect(() => {
    const legacyId = billingRequestIdFromLocation();
    if (!legacyId) return;
    const source = new URL(window.location.href);
    source.searchParams.delete("billing_request_id");
    const path = withFinanceReturnTo(`/invoices/requests/${legacyId}`, source.pathname + source.search);
    if (navigate) navigate(path); else window.location.assign(path);
  }, [navigate]);
  const tabChange = (key: string) => setActiveKey(key === "invoices" ? "invoices" : "matters");
  const access = props.capabilities?.finance_fields?.invoice;
  const showPending = () => {
    updateFinanceQuery({ invoice_tab: "matters", matter_status: "PENDING", matter_page: undefined });
    setActiveKey("matters"); setMatterView(view => view + 1);
  };
  return <LedgerFrame title="开票" activeKey={activeKey} onTabChange={tabChange} tabs={[
    ...(canViewMatters ? [{ key: "matters", label: "开票申请" }] : []),
    { key: "invoices", label: "发票" },
  ]} render={slots => <>
    {ledgerSlot(slots.summary, <InvoiceTotals totals={totals} access={access} onPending={canViewMatters ? showPending : undefined} />)}
    {activeKey === "invoices"
      ? <InvoiceRecords {...props} onChanged={onChanged} filters={slots.filters} pager={slots.pager} />
      : <InvoiceMatters key={matterView} navigate={props.navigate} access={access} onDenied={props.onDenied} filters={slots.filters} pager={slots.pager} />}
  </>} />;
}
/** 待开票 opens the matching matters; the monthly invoice figures only describe the ledger. */
function InvoiceTotals({ totals, access, onPending }: { totals: { data?: InvoiceSummary; error?: Error }; access: FieldAccessMap | undefined; onPending?: () => void }) {
  const { pending_amount: pending, month_issued_amount: issued, month_reversed_amount: reversed, partial } = totals.data ?? {};
  const hint = partial ? PARTIAL_TOTAL : undefined;
  const unavailable = withheld(totals);
  // The matters list filters status only when status and amount are fully readable.
  const filterable = onPending !== undefined && pending != null && fullRead(access, "status") && fullRead(access, "amount");
  return <SummaryCards items={[
    { label: "待开票金额", kind: "amount", unit: "元", value: pending, unavailable, hint, onClick: filterable ? onPending : undefined },
    { label: "本月已开票", kind: "amount", unit: "元", status: "positive", value: issued, unavailable, hint },
    { label: "本月已冲销", kind: "amount", unit: "元", value: reversed, unavailable, hint },
  ]} />;
}
function InvoiceRecords({ capabilities, projectId, returnBasePath, onChanged, onDenied, navigate, sticky, filters: filterTarget, pager }: ScopeProps & { canManage: boolean; sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> }) {
  const filter = useFilters(projectId, "invoice", true);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try {
      return await (projectId ? settlementApi.projectInvoices(projectId, { search: filter.search, offset: (filter.page - 1) * 20, limit: 20 }, signal) : settlementApi.invoices({ search: filter.search, project_search: filter.projectSearch.term, offset: (filter.page - 1) * 20, limit: 20 }, signal));
    } catch (error) {
      // Mark the owner denied before result()'s delayed permission notification.
      // An effect after rendering the error can lose this race and reload it.
      if (!signal.aborted && error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error);
      throw error;
    }
  }, [filter.search, filter.projectSearch, filter.page, onDenied, projectId]));
  useClampPage(state.data?.count, filter.page, 20, filter.setPage);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const changed = () => { state.reload(); onChanged?.(); };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const filterBar = projectId === undefined
    ? <div role="search" aria-label="发票筛选" className="commercial-toolbar">{filter.controls}</div>
    : <FilterPanel>{filter.controls}</FilterPanel>;
  const content = <>{ledgerSlot(filterTarget, filterBar)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><InvoiceTable<Invoice> sticky={sticky} onRow={row => clickableRow(() => openLedger("invoices", row.id, projectId, navigate, returnBasePath))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 960 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "发票号码", dataIndex: "invoice_no" }, { title: "开票日期", dataIndex: "issued_on" }, { title: "金额（元）", dataIndex: "amount", align: "right", render: (value: unknown) => formatAmount(value) }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", fixed: "right", width: 180, render: (_, row) => <Space><Button type="link" onClick={() => openLedger("invoices", row.id, projectId, navigate, returnBasePath)}>查看详情</Button>{!projectId && financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed={financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse)} id={row.id} version={row.version} facts={invoiceReversalFacts(row)} onChanged={changed} onDenied={deny} />}</Space> },
    ]} />
      {ledgerSlot(pager, <><Pagination size={projectId === undefined ? "small" : "medium"} current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} />{projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}</>)}</>}
  </>;
  return <ProjectRead.Provider value={Boolean(projectId)}>{content}</ProjectRead.Provider>;
}
export function ReceiptLedger({ capabilities, canRecord, canAllocate = false, canViewReceipts, canViewReceivables, navigate }: { capabilities?: Capabilities; canRecord: boolean; canAllocate?: boolean; canViewReceipts: boolean; canViewReceivables: boolean; navigate?: (path: string) => void }) {
  const [active, setActive] = useUrlSyncedPersistedState<"receipts" | "receivables">({
    slotKey: "finance.receipts.tab",
    defaultValue: "receipts",
    ownedParams: RECEIPT_TAB_PARAMS,
    readFromUrl: params => (params.get("receipt_tab") === "receivables" ? "receivables" : "receipts"),
    writeToUrl: (value, params) => {
      if (value === "receivables") {
        params.set("receipt_tab", "receivables");
      } else if (
        params.has("receipt_status") ||
        params.has("receipt_search") ||
        params.has("receipt_project_search") ||
        params.has("receipt_page")
      ) {
        params.set("receipt_tab", "receipts");
      }
    },
    normalize: (raw, fallback) => (raw === "receipts" || raw === "receivables" ? raw : fallback),
  });
  // Remounting the receivable list makes it read the scope a card just wrote to the URL, like a bookmark.
  const [receivableView, setReceivableView] = useState(0);
  const tabs = [...(canViewReceipts ? [{ key: "receipts", label: "回款记录" }] : []), ...(canViewReceivables ? [{ key: "receivables", label: "应收与逾期" }] : [])];
  const selected = tabs.some((tab) => tab.key === active) ? active : tabs[0]?.key;
  const showReceivables = (scope: ReceivableScope) => {
    updateFinanceQuery({ receipt_tab: "receivables", receivable_scope: scope, receivable_page: undefined });
    setActive("receivables"); setReceivableView(view => view + 1);
  };
  return <LedgerFrame title="回款" activeKey={selected} onTabChange={key => setActive(key === "receivables" ? "receivables" : "receipts")} tabs={tabs} render={slots => <>
    {ledgerSlot(slots.summary, <ReceiptTotals receipts={canViewReceipts} receivables={canViewReceivables} access={capabilities?.finance_fields?.receivable} onReceivables={showReceivables} />)}
    {selected === "receivables"
      ? <ReceivableList key={receivableView} capabilities={capabilities} filters={slots.filters} pager={slots.pager} />
      : selected === "receipts" && <ReceiptList navigate={navigate} capabilities={capabilities} canRecord={canRecord} canAllocate={canAllocate} filters={slots.filters} pager={slots.pager} />}
  </>} />;
}
/** Server-side filters require full reads; a masked field cannot be searched or filtered. */
const fullRead = (access: FieldAccessMap | undefined, key: string) => access?.[key]?.read === "full";
const receivableScopes: { value: ReceivableScope; label: string; field: string }[] = [
  { value: "outstanding", label: "待收", field: "outstanding_amount" },
  { value: "overdue", label: "已逾期", field: "overdue_amount" },
];
const PARTIAL_TOTAL = "仅含可查看金额的项目";
const none = () => Promise.resolve(undefined);
function ReceiptTotals({ receipts, receivables, access, onReceivables }: { receipts: boolean; receivables: boolean; access: FieldAccessMap | undefined; onReceivables: (scope: ReceivableScope) => void }) {
  const received = useResource(useCallback((signal: AbortSignal) => receipts ? settlementApi.receiptSummary(signal) : none(), [receipts]));
  const due = useResource(useCallback((signal: AbortSignal) => receivables ? settlementApi.receivableSummary(signal) : none(), [receivables]));
  // A card only opens a filter the list can apply; otherwise it would land on a rejected request.
  const open = (scope: ReceivableScope, value: string | null | undefined) =>
    value != null && receivableScopes.some(option => option.value === scope && fullRead(access, option.field)) ? () => onReceivables(scope) : undefined;
  const items: SummaryCard[] = [];
  if (receipts) items.push({ label: "本月回款", kind: "amount", unit: "元", status: "positive", value: received.data?.month_received_amount, unavailable: withheld(received), hint: received.data?.partial ? PARTIAL_TOTAL : undefined });
  if (receivables) {
    const { outstanding_amount: outstanding, overdue_amount: overdue, partial } = due.data ?? {};
    const hint = partial ? PARTIAL_TOTAL : undefined;
    items.push(
      { label: "应收待收", kind: "amount", unit: "元", value: outstanding, unavailable: withheld(due), hint, onClick: open("outstanding", outstanding) },
      // Orange only flags money actually overdue; zero stays neutral.
      { label: "逾期金额", kind: "amount", unit: "元", status: overdue && /[1-9]/.test(overdue) ? "warning" : undefined, value: overdue, unavailable: withheld(due), hint, onClick: open("overdue", overdue) },
    );
  }
  return <SummaryCards items={items} />;
}
function ReceiptFilters({ projectId, label, children }: { projectId?: number; label: string; children: ReactNode }) {
  if (projectId !== undefined) return <Space wrap className="receipt-ledger-filters">{children}</Space>;
  return <div role="search" aria-label={label} className="commercial-toolbar">{children}</div>;
}
const receiptStatusOptions: { value: ReceiptStatus; label: string }[] = [{ value: "POSTED", label: "已登记" }, { value: "REVERSED", label: "已冲销" }];
/** Business search already covers project name and code, so only one of the two parameters is sent. */
const keywordParams = (term: string, byBusiness: boolean) => term ? byBusiness ? { search: term } : { project_search: term } : {};

type WorkspaceReceiptState = {
  search: string;
  searchKey?: "search" | "project_search";
  status: ReceiptStatus | undefined;
  page: number;
};

const defaultWorkspaceReceiptState: WorkspaceReceiptState = {
  search: "",
  searchKey: undefined,
  status: undefined,
  page: 1,
};

function normalizeWorkspaceReceiptState(raw: unknown, fallback: WorkspaceReceiptState): WorkspaceReceiptState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    searchKey: obj.searchKey === "search" || obj.searchKey === "project_search" ? obj.searchKey : undefined,
    status: receiptStatusOptions.find(option => option.value === obj.status)?.value,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

type ReceiptListProps = ScopeProps & { canRecord: boolean; canAllocate?: boolean; sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> };

export function ReceiptList(props: ReceiptListProps) {
  if (props.projectId !== undefined) return <ProjectReceiptList key={props.projectId} {...props} projectId={props.projectId} />;
  return <WorkspaceReceiptList {...props} />;
}

function ProjectReceiptList({ canRecord, capabilities, projectId, returnBasePath, onDenied, navigate, sticky, filters, pager }: ReceiptListProps & { projectId: number }) {
  const scoped = useFilters(projectId, "receipt", true);
  const state = useResource(useCallback((signal: AbortSignal) =>
    settlementApi.projectReceipts(projectId, { search: scoped.search, offset: (scoped.page - 1) * 20, limit: 20 }, signal),
  [projectId, scoped.search, scoped.page]));
  useClampPage(state.data?.count, scoped.page, 20, scoped.setPage);
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <ProjectRead.Provider value>
    {ledgerSlot(filters, <ReceiptFilters projectId={projectId} label="回款记录筛选">
      {scoped.controls}
      {canRecord && financeAllowed(capabilities) && capabilities?.operations?.["annotation.create_cash_entry"] === true && state.data &&
        <Button className="commercial-toolbar-action" onClick={() => { if (navigate) navigate("/workbench/cash"); else window.location.assign("/workbench/cash"); }}>前往日记账登记收入</Button>}
    </ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceiptTable<Receipt> sticky={sticky} onRow={row => clickableRow(() => openLedger("receipts", row.id, projectId, navigate, returnBasePath))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "流水号", dataIndex: "reference" }, { title: "来源", dataIndex: "source_kind", width: 112, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value === "INTERNAL_TRANSFER" ? "历史内部转预收" : "银行到账"}</span> }, { title: "回款日期", dataIndex: "received_on" }, { title: "本项目金额（元）", dataIndex: "amount", align: "right", render: (value: unknown) => formatAmount(value) }, { title: "历史未分配（元）", dataIndex: "unallocated_amount", align: "right", render: (value: unknown) => formatAmount(value) }, { title: "状态", dataIndex: "status", render: status },
      { title: "关联日记账", dataIndex: "cash_entry_id", render: (value: number | null) => value ? `#${value}` : "历史独立记录" },
      { title: "操作", fixed: "right", width: 120, render: (_, row) => <Button type="link" onClick={() => openLedger("receipts", row.id, projectId, navigate, returnBasePath)}>查看详情</Button> },
    ]} />
      {ledgerSlot(pager, <Pagination size="medium" current={scoped.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={scoped.setPage} />)}</>}
  </ProjectRead.Provider>;
}

function WorkspaceReceiptList({ canRecord, capabilities, onDenied, navigate, sticky, filters, pager }: ReceiptListProps) {
  const access = capabilities?.finance_fields?.receipt;
  const byBusiness = fullRead(access, "reference");
  const canFilterStatus = fullRead(access, "status");
  const [queryState, setQueryState, resetQueryState] = useUrlSyncedPersistedState<WorkspaceReceiptState>({
    slotKey: "finance.receipts.list",
    defaultValue: defaultWorkspaceReceiptState,
    ownedParams: RECEIPT_LIST_PARAMS,
    readFromUrl: params => ({
      search: (params.get("receipt_search") || params.get("receipt_project_search") || "").trim(),
      searchKey: params.has("receipt_search") ? "search" : params.has("receipt_project_search") ? "project_search" : undefined,
      status: receiptStatusOptions.find(option => option.value === params.get("receipt_status"))?.value,
      page: financePageFromParams(params, "receipt_page"),
    }),
    writeToUrl: (value, params) => {
      if (value.search) {
        const key = value.searchKey ?? (byBusiness ? "search" : "project_search");
        params.set(key === "search" ? "receipt_search" : "receipt_project_search", value.search);
      }
      if (value.status) params.set("receipt_status", value.status);
      if (value.page > 1) params.set("receipt_page", String(value.page));
    },
    normalize: normalizeWorkspaceReceiptState,
  });
  const effectiveStatus = canFilterStatus ? queryState.status : undefined;
  const state = useResource(useCallback((signal: AbortSignal) =>
    settlementApi.receipts({ ...keywordParams(queryState.search, byBusiness), status: effectiveStatus, offset: (queryState.page - 1) * 20, limit: 20 }, signal),
  [queryState.search, byBusiness, effectiveStatus, queryState.page]));
  const setPage = useCallback((value: number) => setQueryState(prev => ({ ...prev, page: value })), [setQueryState]);
  useClampPage(state.data?.count, queryState.page, 20, setPage);
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const handleSearch = (value: string) => {
    const nextKey = byBusiness ? "search" : "project_search";
    if (value === queryState.search && queryState.page === 1) {
      setQueryState(prev => ({ ...prev, search: value, searchKey: value ? nextKey : undefined, page: 1 }));
      state.reload();
      return;
    }
    setQueryState(prev => ({ ...prev, search: value, searchKey: value ? nextKey : undefined, page: 1 }));
  };
  const hasFilters = Boolean(queryState.search) || (canFilterStatus && Boolean(queryState.status));
  return <ProjectRead.Provider value={false}>
    {ledgerSlot(filters, <ReceiptFilters label="回款记录筛选">
      <ControlledSearchInput aria-label="搜索回款记录" placeholder={byBusiness ? "项目名称、编号或流水号" : "项目名称或编号"} value={queryState.search} onSearch={handleSearch} />
      {canFilterStatus && <Select<ReceiptStatus> aria-label="回款状态" allowClear placeholder="全部状态" style={{ width: 140 }} value={queryState.status} onChange={value => setQueryState(prev => ({ ...prev, status: value, page: 1 }))} options={receiptStatusOptions} />}
      {hasFilters && <Button onClick={resetQueryState}>清除条件</Button>}
      {canRecord && financeAllowed(capabilities) && capabilities?.operations?.["annotation.create_cash_entry"] === true && state.data &&
        <Button className="commercial-toolbar-action" onClick={() => { if (navigate) navigate("/workbench/cash"); else window.location.assign("/workbench/cash"); }}>前往日记账登记收入</Button>}
    </ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceiptTable<Receipt> sticky={sticky} onRow={row => clickableRow(() => openLedger("receipts", row.id, undefined, navigate))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "流水号", dataIndex: "reference" }, { title: "来源", dataIndex: "source_kind", width: 112, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value === "INTERNAL_TRANSFER" ? "历史内部转预收" : "银行到账"}</span> }, { title: "回款日期", dataIndex: "received_on" }, { title: "本项目金额（元）", dataIndex: "amount", align: "right", render: (value: unknown) => formatAmount(value) }, { title: "历史未分配（元）", dataIndex: "unallocated_amount", align: "right", render: (value: unknown) => formatAmount(value) }, { title: "状态", dataIndex: "status", render: status },
      { title: "关联日记账", dataIndex: "cash_entry_id", render: (value: number | null) => value ? `#${value}` : "历史独立记录" },
      { title: "操作", fixed: "right", width: 120, render: (_, row) => <Button type="link" onClick={() => openLedger("receipts", row.id, undefined, navigate)}>查看详情</Button> },
    ]} />
      {ledgerSlot(pager, <><Pagination size="small" current={queryState.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={setPage} /><span className="erp-scroll-list-total">共 {state.data.count} 条</span></>)}</>}
  </ProjectRead.Provider>;
}
/** Only the flag for the chosen scope is sent; overdue amounts are already unpaid ones. */
const scopeParams = (scope?: ReceivableScope) => scope === "outstanding" ? { outstanding_only: true } : scope === "overdue" ? { overdue_only: true } : {};

type WorkspaceReceivableState = {
  search: string;
  searchKey?: "search" | "project_search";
  scope: ReceivableScope | undefined;
  page: number;
};

const defaultWorkspaceReceivableState: WorkspaceReceivableState = {
  search: "",
  searchKey: undefined,
  scope: undefined,
  page: 1,
};

function normalizeWorkspaceReceivableState(raw: unknown, fallback: WorkspaceReceivableState): WorkspaceReceivableState {
  if (!raw || typeof raw !== "object") return fallback;
  const obj = raw as Record<string, unknown>;
  return {
    search: typeof obj.search === "string" ? obj.search : fallback.search,
    searchKey: obj.searchKey === "search" || obj.searchKey === "project_search" ? obj.searchKey : undefined,
    scope: receivableScopes.find(option => option.value === obj.scope)?.value,
    page: typeof obj.page === "number" && Number.isInteger(obj.page) && obj.page >= 1 ? obj.page : fallback.page,
  };
}

type ReceivableListProps = ScopeProps & { sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> };

export function ReceivableList(props: ReceivableListProps = {}) {
  if (props.projectId !== undefined) return <ProjectReceivableList key={props.projectId} {...props} projectId={props.projectId} />;
  return <WorkspaceReceivableList {...props} />;
}

function ProjectReceivableList({ projectId, capabilities, onDenied, sticky, filters, pager }: ReceivableListProps & { projectId: number }) {
  const scoped = useFilters(projectId, "receivable", true);
  const state = useResource(useCallback((signal: AbortSignal) =>
    settlementApi.projectReceivables(projectId, { search: scoped.search, offset: (scoped.page - 1) * 20, limit: 20 }, signal),
  [projectId, scoped.search, scoped.page]));
  useClampPage(state.data?.count, scoped.page, 20, scoped.setPage);
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <ProjectRead.Provider value>
    {ledgerSlot(filters, <ReceiptFilters projectId={projectId} label="应收与逾期筛选">{scoped.controls}</ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceivableTable<Receivable> sticky={sticky} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} columns={[
    { title: "项目", dataIndex: "project_name" }, { title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "到期日", dataIndex: "due_date" }, { title: "应收（元）", dataIndex: "amount", align: "right" }, { title: "已核销（元）", dataIndex: "received_amount", align: "right" }, { title: "待收（元）", dataIndex: "outstanding_amount", align: "right" }, { title: "逾期（元）", dataIndex: "overdue_amount", align: "right", render: (value, row) => <Tag color={row.is_overdue ? "red" : "default"}>{value}</Tag> },
  ]} />{ledgerSlot(pager, <Pagination size="medium" current={scoped.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={scoped.setPage} />)}</>}</ProjectRead.Provider>;
}

function WorkspaceReceivableList({ capabilities, onDenied, sticky, filters, pager }: ReceivableListProps) {
  const access = capabilities?.finance_fields?.receivable;
  const byBusiness = fullRead(access, "invoice_no");
  const options = receivableScopes.filter(option => fullRead(access, option.field));
  const [queryState, setQueryState, resetQueryState] = useUrlSyncedPersistedState<WorkspaceReceivableState>({
    slotKey: "finance.receipts.receivables",
    defaultValue: defaultWorkspaceReceivableState,
    ownedParams: RECEIVABLE_LIST_PARAMS,
    readFromUrl: params => ({
      search: (params.get("receivable_search") || params.get("receivable_project_search") || "").trim(),
      searchKey: params.has("receivable_search") ? "search" : params.has("receivable_project_search") ? "project_search" : undefined,
      scope: receivableScopes.find(option => option.value === params.get("receivable_scope"))?.value,
      page: financePageFromParams(params, "receivable_page"),
    }),
    writeToUrl: (value, params) => {
      if (value.search) {
        const key = value.searchKey ?? (byBusiness ? "search" : "project_search");
        params.set(key === "search" ? "receivable_search" : "receivable_project_search", value.search);
      }
      if (value.scope) params.set("receivable_scope", value.scope);
      if (value.page > 1) params.set("receivable_page", String(value.page));
    },
    normalize: normalizeWorkspaceReceivableState,
  });
  const allowedScope = options.some(option => option.value === queryState.scope) ? queryState.scope : undefined;
  const state = useResource(useCallback((signal: AbortSignal) =>
    settlementApi.receivables({ ...keywordParams(queryState.search, byBusiness), ...scopeParams(allowedScope), offset: (queryState.page - 1) * 20, limit: 20 }, signal),
  [queryState.search, byBusiness, allowedScope, queryState.page]));
  const setPage = useCallback((value: number) => setQueryState(prev => ({ ...prev, page: value })), [setQueryState]);
  useClampPage(state.data?.count, queryState.page, 20, setPage);
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const handleSearch = (value: string) => {
    const nextKey = byBusiness ? "search" : "project_search";
    if (value === queryState.search && queryState.page === 1) {
      setQueryState(prev => ({ ...prev, search: value, searchKey: value ? nextKey : undefined, page: 1 }));
      state.reload();
      return;
    }
    setQueryState(prev => ({ ...prev, search: value, searchKey: value ? nextKey : undefined, page: 1 }));
  };
  const hasFilters = Boolean(queryState.search) || (options.length > 0 && Boolean(allowedScope));
  return <ProjectRead.Provider value={false}>
    {ledgerSlot(filters, <ReceiptFilters label="应收与逾期筛选">
      <ControlledSearchInput aria-label="搜索应收记录" placeholder={byBusiness ? "项目名称、编号或发票号" : "项目名称或编号"} value={queryState.search} onSearch={handleSearch} />
      {options.length > 0 && <Select<ReceivableScope> aria-label="应收范围" allowClear placeholder="全部应收" style={{ width: 140 }} value={allowedScope} onChange={value => setQueryState(prev => ({ ...prev, scope: value, page: 1 }))} options={options.map(({ value, label }) => ({ value, label }))} />}
      {hasFilters && <Button onClick={resetQueryState}>清除条件</Button>}
    </ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceivableTable<Receivable> sticky={sticky} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} columns={[
    { title: "项目", dataIndex: "project_name" }, { title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "到期日", dataIndex: "due_date" }, { title: "应收（元）", dataIndex: "amount", align: "right" }, { title: "已核销（元）", dataIndex: "received_amount", align: "right" }, { title: "待收（元）", dataIndex: "outstanding_amount", align: "right" }, { title: "逾期（元）", dataIndex: "overdue_amount", align: "right", render: (value, row) => <Tag color={row.is_overdue ? "red" : "default"}>{value}</Tag> },
  ]} />{ledgerSlot(pager, <><Pagination size="small" current={queryState.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={setPage} /><span className="erp-scroll-list-total">共 {state.data.count} 条</span></>)}</>}</ProjectRead.Provider>;
}
