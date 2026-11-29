const InvoiceTable = financeTable("invoice");
const ReceiptTable = financeTable("receipt");
const ReceivableTable = financeTable("receivable");
import { financeTable } from "../../shared/finance/FinanceTable";
import { financeAllowed, type FieldAccessMap } from "../../shared/finance/fieldAccess";
import { ProjectRead } from "../../shared/finance/projectFinancialContext";
import { useCallback, useEffect, useState, type ReactNode, type RefObject } from "react";
import { ledgerSlot, type ScrollListSlots } from "../../shared/finance/ledgerSlot";
import { SlottedScrollList } from "../../shared/finance/scrollListSlots";
import { Button, Input, Pagination, Select, Space, Tag } from "antd";
import { clickableRow, FilterPanel, SummaryCards, type SummaryCard } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Invoice, type Receipt, type ReceiptStatus, type Receivable, type ReceivableScope } from "./api";
import { ReverseButton } from "./ReverseButton";
import { ApiError, type Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ProjectSelect } from "./ProjectSelect";
import { InvoiceMatters } from "./InvoiceMatters";
import { billingRequestIdFromLocation } from "./billingLocation";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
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

type ScopeProps = { projectId?: number; capabilities?: Capabilities; onChanged?: () => void; onDenied?: (error: Error) => void; navigate?: (path: string) => void };
function useDenied(error: Error | undefined, onDenied?: (error: Error) => void) {
  useEffect(() => { if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error); }, [error, onDenied]);
}
function useFilters(fixedProjectId: number | undefined, prefix: string, projectKeyword = false) {
  const query = new URLSearchParams(window.location.search);
  const [page, changePage] = useState(() => financePage(`${prefix}_page`));
  const [search, changeSearch] = useState(() => query.get(`${prefix}_search`) || "");
  const [selectedProjectId, changeProject] = useState<number | undefined>(() => {
    if (projectKeyword) return undefined;
    const value = query.get(`${prefix}_project_id`);
    return value && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : undefined;
  });
  const projectId = fixedProjectId ?? selectedProjectId;
  const [projectSearch, setProjectSearch] = useState(() => ({ term: query.get(`${prefix}_project_search`) || "" }));
  const [projectDraft, setProjectDraft] = useState(projectSearch.term);
  useEffect(() => {
    if (projectKeyword && fixedProjectId === undefined) updateFinanceQuery({ [`${prefix}_project_id`]: undefined });
  }, [projectKeyword, fixedProjectId, prefix]);
  const submitProject = () => {
    const keyword = projectDraft.trim();
    setProjectSearch({ term: keyword }); setProjectDraft(keyword); changePage(1);
    updateFinanceQuery({ [`${prefix}_project_search`]: keyword, [`${prefix}_project_id`]: undefined, [`${prefix}_page`]: undefined });
  };
  const setPage = (value: number) => { changePage(value); updateFinanceQuery({ [`${prefix}_page`]: value === 1 ? undefined : value }); };
  const setSearch = (value: string) => { changeSearch(value); changePage(1); updateFinanceQuery({ [`${prefix}_search`]: value, [`${prefix}_page`]: undefined }); };
  const setProjectId = (value: number | undefined) => { changeProject(value); changePage(1); updateFinanceQuery({ [`${prefix}_project_id`]: value, [`${prefix}_page`]: undefined }); };
  return { page, setPage, search, projectId, projectSearch, controls: <><Input.Search aria-label="搜索台账" placeholder="搜索台账" allowClear={prefix === "invoice"} defaultValue={search} onSearch={setSearch} />{fixedProjectId === undefined && (projectKeyword ? <Space.Compact><Input aria-label="项目名称或编号" placeholder="项目名称或编号" value={projectDraft} onChange={event => setProjectDraft(event.target.value)} onPressEnter={submitProject} /><Button onClick={submitProject}>搜索</Button></Space.Compact> : <ProjectSelect value={projectId} onChange={setProjectId} />)}</> };
}
function openLedger(kind: "invoices" | "receipts", id: number, projectId: number | undefined, navigate?: (path: string) => void) {
  const query = new URLSearchParams(window.location.search);
  query.delete("return_to");
  query.set(projectId ? "finance_tab" : kind === "invoices" ? "invoice_tab" : "receipt_tab", kind);
  const source = projectId ? `/projects/${projectId}/finance?${query}` : window.location.pathname === `/${kind}` ? `/${kind}?${query}` : undefined;
  const path = withFinanceReturnTo(projectId ? `/projects/${projectId}/finance/${kind}/${id}` : `/${kind}/${id}`, source);
  if (navigate) navigate(path); else window.location.assign(path);
}
const status = (value: string) => <Tag>{value === "POSTED" ? "已登记" : value === "ISSUED" ? "已开票" : value === "REVERSED" ? "已冲销" : value}</Tag>;
export function InvoiceLedger(props: ScopeProps & { canManage: boolean; embedded?: boolean }) {
  const { navigate, embedded } = props;
  const selectedTab = () => new URLSearchParams(window.location.search).get("invoice_tab") === "invoices" ? "invoices" : "matters";
  const [activeKey, setActiveKey] = useState(selectedTab);
  // Remounting the matters list makes it read the status a card just wrote to the URL, like a bookmark.
  const [matterView, setMatterView] = useState(0);
  useEffect(() => {
    const onPopState = () => setActiveKey(selectedTab());
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  useEffect(() => {
    const legacyId = billingRequestIdFromLocation();
    if (!legacyId || embedded) return;
    const source = new URL(window.location.href);
    source.searchParams.delete("billing_request_id");
    const path = withFinanceReturnTo(`/invoices/requests/${legacyId}`, source.pathname + source.search);
    if (navigate) navigate(path); else window.location.assign(path);
  }, [navigate, embedded]);
  if (props.embedded) return <InvoiceRecords {...props} />;
  const tabChange = (key: string) => { setActiveKey(key); updateFinanceQuery({ invoice_tab: key }); };
  const access = props.capabilities?.finance_fields?.invoice;
  const showPending = () => {
    updateFinanceQuery({ invoice_tab: "matters", matter_status: "PENDING", matter_page: undefined });
    setActiveKey("matters"); setMatterView(view => view + 1);
  };
  return <LedgerFrame title="开票" activeKey={activeKey} onTabChange={tabChange} tabs={[
    { key: "matters", label: "开票申请" },
    { key: "invoices", label: "发票" },
  ]} render={slots => <>
    {ledgerSlot(slots.summary, <InvoiceTotals access={access} onPending={showPending} />)}
    {activeKey === "invoices"
      ? <InvoiceRecords {...props} filters={slots.filters} pager={slots.pager} />
      : <InvoiceMatters key={matterView} navigate={props.navigate} access={access} onDenied={props.onDenied} filters={slots.filters} pager={slots.pager} />}
  </>} />;
}
/** 待开票 opens the matching matters; the monthly invoice figures only describe the ledger. */
function InvoiceTotals({ access, onPending }: { access: FieldAccessMap | undefined; onPending: () => void }) {
  const totals = useResource(useCallback((signal: AbortSignal) => settlementApi.invoiceSummary(signal), []));
  const { pending_amount: pending, month_issued_amount: issued, month_reversed_amount: reversed, partial } = totals.data ?? {};
  const hint = partial ? PARTIAL_TOTAL : undefined;
  const unavailable = withheld(totals);
  // The matters list filters status only when status and amount are fully readable.
  const filterable = pending != null && fullRead(access, "status") && fullRead(access, "amount");
  return <SummaryCards items={[
    { label: "待开票金额", kind: "amount", unit: "元", value: pending, unavailable, hint, onClick: filterable ? onPending : undefined },
    { label: "本月已开票", kind: "amount", unit: "元", status: "positive", value: issued, unavailable, hint },
    { label: "本月已冲销", kind: "amount", unit: "元", value: reversed, unavailable, hint },
  ]} />;
}
function InvoiceRecords({ capabilities, projectId, onChanged, onDenied, navigate, sticky, filters: filterTarget, pager }: ScopeProps & { canManage: boolean; sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> }) {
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
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const changed = () => { state.reload(); onChanged?.(); };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const filterBar = projectId === undefined
    ? <div role="search" aria-label="发票筛选" className="commercial-toolbar">{filter.controls}</div>
    : <FilterPanel>{filter.controls}</FilterPanel>;
  const content = <>{ledgerSlot(filterTarget, filterBar)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><InvoiceTable<Invoice> sticky={sticky} onRow={row => clickableRow(() => openLedger("invoices", row.id, projectId, navigate))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 960 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "发票号码", dataIndex: "invoice_no" }, { title: "开票日期", dataIndex: "issued_on" }, { title: "金额（元）", dataIndex: "amount", align: "right" }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", fixed: "right", width: 180, render: (_, row) => <Space><Button type="link" onClick={() => openLedger("invoices", row.id, projectId, navigate)}>查看详情</Button>{financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed={financeAllowed(capabilities) && canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse)} id={row.id} version={row.version} onChanged={changed} onDenied={deny} />}</Space> },
    ]} />
      {ledgerSlot(pager, <><Pagination size={projectId === undefined ? "small" : "medium"} current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} />{projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}</>)}</>}
  </>;
  return <ProjectRead.Provider value={Boolean(projectId)}>{content}</ProjectRead.Provider>;
}
export function ReceiptLedger({ capabilities, canRecord, canAllocate = false, canViewReceipts, canViewReceivables, navigate }: { capabilities?: Capabilities; canRecord: boolean; canAllocate?: boolean; canViewReceipts: boolean; canViewReceivables: boolean; navigate?: (path: string) => void }) {
  const [active, setActive] = useState(() => new URLSearchParams(window.location.search).get("receipt_tab") === "receivables" ? "receivables" : "receipts");
  // Remounting the receivable list makes it read the scope a card just wrote to the URL, like a bookmark.
  const [receivableView, setReceivableView] = useState(0);
  const tabs = [...(canViewReceipts ? [{ key: "receipts", label: "回款记录" }] : []), ...(canViewReceivables ? [{ key: "receivables", label: "应收与逾期" }] : [])];
  const selected = tabs.some((tab) => tab.key === active) ? active : tabs[0]?.key;
  const showReceivables = (scope: ReceivableScope) => {
    updateFinanceQuery({ receipt_tab: "receivables", receivable_scope: scope, receivable_page: undefined });
    setActive("receivables"); setReceivableView(view => view + 1);
  };
  return <LedgerFrame title="回款" activeKey={selected} onTabChange={key => { setActive(key); updateFinanceQuery({ receipt_tab: key }); }} tabs={tabs} render={slots => <>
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
/** A withheld total says so; a failed or pending one shows the neutral placeholder. */
const withheld = (state: { data?: unknown; error?: Error }) => state.error ? "未能加载" : state.data ? "无权限" : undefined;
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
/**
 * Workspace receipt and receivable lists keep one keyword box with an icon button. It also matches
 * the business number (流水号 / 发票号) when that field is fully readable; otherwise it searches only
 * project name or code, so no search capability is lost when the duplicate box is gone.
 */
function useWorkspaceKeyword(prefix: "receipt" | "receivable", access: FieldAccessMap | undefined, business: { key: string; label: string }, label: string) {
  const query = new URLSearchParams(window.location.search);
  const byBusiness = fullRead(access, business.key);
  const [page, changePage] = useState(() => financePage(`${prefix}_page`));
  // An object so submitting the same keyword again still reloads the list.
  const [keyword, changeKeyword] = useState(() => ({ term: (query.get(`${prefix}_search`) || query.get(`${prefix}_project_search`) || "").trim() }));
  const setPage = (value: number) => { changePage(value); updateFinanceQuery({ [`${prefix}_page`]: value === 1 ? undefined : value }); };
  const firstPage = () => { changePage(1); updateFinanceQuery({ [`${prefix}_page`]: undefined }); };
  const submit = (value: string) => {
    const term = value.trim();
    changeKeyword({ term }); firstPage();
    updateFinanceQuery({ [`${prefix}_search`]: byBusiness ? term : undefined, [`${prefix}_project_search`]: byBusiness ? undefined : term });
  };
  return {
    page, setPage, firstPage, keyword, byBusiness,
    input: <Input.Search aria-label={label} placeholder={byBusiness ? `项目名称、编号或${business.label}` : "项目名称或编号"} allowClear defaultValue={keyword.term} onSearch={submit} />,
  };
}
/** Business search already covers project name and code, so only one of the two parameters is sent. */
const keywordParams = (term: string, byBusiness: boolean) => term ? byBusiness ? { search: term } : { project_search: term } : {};
function useReceiptFilters(access: FieldAccessMap | undefined) {
  const keyword = useWorkspaceKeyword("receipt", access, { key: "reference", label: "流水号" }, "搜索回款记录");
  const canFilterStatus = fullRead(access, "status");
  const [status, changeStatus] = useState<ReceiptStatus | undefined>(() => receiptStatusOptions.find(option => option.value === new URLSearchParams(window.location.search).get("receipt_status"))?.value);
  const setStatus = (value?: ReceiptStatus) => { changeStatus(value); keyword.firstPage(); updateFinanceQuery({ receipt_status: value }); };
  return {
    ...keyword, status: canFilterStatus ? status : undefined,
    controls: <>
      {keyword.input}
      {canFilterStatus && <Select<ReceiptStatus> aria-label="回款状态" allowClear placeholder="全部状态" style={{ width: 140 }} value={status} onChange={setStatus} options={receiptStatusOptions} />}
    </>,
  };
}
export function ReceiptList({ canRecord, capabilities, projectId, onDenied, navigate, sticky, filters, pager }: ScopeProps & { canRecord: boolean; canAllocate?: boolean; sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> }) {
  // Project finance keeps its single 搜索台账 box; the workspace ledger uses the merged keyword and status filters.
  const scoped = useFilters(projectId, "receipt", true);
  const workspace = useReceiptFilters(capabilities?.finance_fields?.receipt);
  const filter = projectId === undefined ? { page: workspace.page, setPage: workspace.setPage, controls: workspace.controls } : scoped;
  const state = useResource(useCallback((signal: AbortSignal) => {
    if (projectId) return settlementApi.projectReceipts(projectId, { search: scoped.search, offset: (scoped.page - 1) * 20, limit: 20 }, signal);
    return settlementApi.receipts({ ...keywordParams(workspace.keyword.term, workspace.byBusiness), status: workspace.status, offset: (workspace.page - 1) * 20, limit: 20 }, signal);
  }, [projectId, scoped.search, scoped.page, workspace.keyword, workspace.byBusiness, workspace.status, workspace.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <ProjectRead.Provider value={Boolean(projectId)}>
    {ledgerSlot(filters, <ReceiptFilters projectId={projectId} label="回款记录筛选">
      {filter.controls}
      {canRecord && financeAllowed(capabilities) && capabilities?.operations?.["annotation.create_cash_entry"] === true && state.data &&
        <Button className="commercial-toolbar-action" onClick={() => { if (navigate) navigate("/workbench/cash"); else window.location.assign("/workbench/cash"); }}>前往日记账登记收入</Button>}
    </ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceiptTable<Receipt> sticky={sticky} onRow={row => clickableRow(() => openLedger("receipts", row.id, projectId, navigate))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "流水号", dataIndex: "reference" }, { title: "来源", dataIndex: "source_kind", width: 112, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value === "INTERNAL_TRANSFER" ? "历史内部转预收" : "银行到账"}</span> }, { title: "回款日期", dataIndex: "received_on" }, { title: "本项目金额（元）", dataIndex: "amount", align: "right" }, { title: "历史未分配（元）", dataIndex: "unallocated_amount", align: "right" }, { title: "状态", dataIndex: "status", render: status },
      { title: "关联日记账", dataIndex: "cash_entry_id", render: (value: number | null) => value ? `#${value}` : "历史独立记录" },
      { title: "操作", fixed: "right", width: 120, render: (_, row) => <Button type="link" onClick={() => openLedger("receipts", row.id, projectId, navigate)}>查看详情</Button> },
    ]} />
      {ledgerSlot(pager, <><Pagination size={projectId === undefined ? "small" : "medium"} current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} />{projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}</>)}</>}
  </ProjectRead.Provider>;
}
/** Only the flag for the chosen scope is sent; overdue amounts are already unpaid ones. */
const scopeParams = (scope?: ReceivableScope) => scope === "outstanding" ? { outstanding_only: true } : scope === "overdue" ? { overdue_only: true } : {};
function useReceivableFilters(access: FieldAccessMap | undefined) {
  const keyword = useWorkspaceKeyword("receivable", access, { key: "invoice_no", label: "发票号" }, "搜索应收记录");
  const options = receivableScopes.filter(option => fullRead(access, option.field));
  const [scope, changeScope] = useState<ReceivableScope | undefined>(() => receivableScopes.find(option => option.value === new URLSearchParams(window.location.search).get("receivable_scope"))?.value);
  const setScope = (value?: ReceivableScope) => { changeScope(value); keyword.firstPage(); updateFinanceQuery({ receivable_scope: value }); };
  const allowed = options.some(option => option.value === scope) ? scope : undefined;
  return {
    ...keyword, scope: allowed,
    controls: <>
      {keyword.input}
      {options.length > 0 && <Select<ReceivableScope> aria-label="应收范围" allowClear placeholder="全部应收" style={{ width: 140 }} value={allowed} onChange={setScope} options={options.map(({ value, label }) => ({ value, label }))} />}
    </>,
  };
}
export function ReceivableList({ projectId, capabilities, onDenied, sticky, filters, pager }: ScopeProps & { sticky?: boolean; filters?: RefObject<HTMLDivElement | null>; pager?: RefObject<HTMLDivElement | null> } = {}) {
  // Project finance keeps its single 搜索台账 box; the workspace ledger uses one merged keyword box and a scope filter.
  const scoped = useFilters(projectId, "receivable", true);
  const workspace = useReceivableFilters(capabilities?.finance_fields?.receivable);
  const filter = projectId === undefined ? { page: workspace.page, setPage: workspace.setPage, controls: workspace.controls } : scoped;
  const state = useResource(useCallback((signal: AbortSignal) => projectId
    ? settlementApi.projectReceivables(projectId, { search: scoped.search, offset: (scoped.page - 1) * 20, limit: 20 }, signal)
    : settlementApi.receivables({ ...keywordParams(workspace.keyword.term, workspace.byBusiness), ...scopeParams(workspace.scope), offset: (workspace.page - 1) * 20, limit: 20 }, signal),
  [projectId, scoped.search, scoped.page, workspace.keyword, workspace.byBusiness, workspace.scope, workspace.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <ProjectRead.Provider value={Boolean(projectId)}>
    {ledgerSlot(filters, <ReceiptFilters projectId={projectId} label="应收与逾期筛选">{filter.controls}</ReceiptFilters>)}
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><ReceivableTable<Receivable> sticky={sticky} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} columns={[
    { title: "项目", dataIndex: "project_name" }, { title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "到期日", dataIndex: "due_date" }, { title: "应收（元）", dataIndex: "amount", align: "right" }, { title: "已核销（元）", dataIndex: "received_amount", align: "right" }, { title: "待收（元）", dataIndex: "outstanding_amount", align: "right" }, { title: "逾期（元）", dataIndex: "overdue_amount", align: "right", render: (value, row) => <Tag color={row.is_overdue ? "red" : "default"}>{value}</Tag> },
  ]} />{ledgerSlot(pager, <><Pagination size={projectId === undefined ? "small" : "medium"} current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} />{projectId === undefined && <span className="erp-scroll-list-total">共 {state.data.count} 条</span>}</>)}</>}</ProjectRead.Provider>;
}
