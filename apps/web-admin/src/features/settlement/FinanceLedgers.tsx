import { useCallback, useEffect, useState } from "react";
import { Button, Input, Pagination, Space, Table, Tag, Tabs } from "antd";
import { clickableRow, EntityListPage } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Invoice, type Receipt, type Receivable } from "./api";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";
import { ApiError, type Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ProjectSelect } from "./ProjectSelect";
import { BillingRequests } from "./BillingRequests";
import { billingRequestIdFromLocation } from "./billingLocation";
import { financePage, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
type ScopeProps = { projectId?: number; capabilities?: Capabilities; onChanged?: () => void; onDenied?: (error: Error) => void; navigate?: (path: string) => void };
function useDenied(error: Error | undefined, onDenied?: (error: Error) => void) {
  useEffect(() => { if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error); }, [error, onDenied]);
}
function useFilters(fixedProjectId: number | undefined, prefix: string) {
  const query = new URLSearchParams(window.location.search);
  const [page, changePage] = useState(() => financePage(`${prefix}_page`));
  const [search, changeSearch] = useState(() => query.get(`${prefix}_search`) || "");
  const [selectedProjectId, changeProject] = useState<number | undefined>(() => {
    const value = query.get(`${prefix}_project_id`);
    return value && /^[1-9]\d*$/.test(value) && Number.isSafeInteger(Number(value)) ? Number(value) : undefined;
  });
  const projectId = fixedProjectId ?? selectedProjectId;
  const setPage = (value: number) => { changePage(value); updateFinanceQuery({ [`${prefix}_page`]: value === 1 ? undefined : value }); };
  const setSearch = (value: string) => { changeSearch(value); changePage(1); updateFinanceQuery({ [`${prefix}_search`]: value, [`${prefix}_page`]: undefined }); };
  const setProjectId = (value: number | undefined) => { changeProject(value); changePage(1); updateFinanceQuery({ [`${prefix}_project_id`]: value, [`${prefix}_page`]: undefined }); };
  return { page, setPage, search, projectId, controls: <Space wrap style={{ marginBottom: 16 }}><Input.Search aria-label="搜索台账" placeholder="搜索台账" defaultValue={search} onSearch={setSearch} />{fixedProjectId === undefined && <ProjectSelect value={projectId} onChange={setProjectId} />}</Space> };
}
function openLedger(kind: "invoices" | "receipts", id: number, projectId: number | undefined, navigate?: (path: string) => void) {
  const query = new URLSearchParams(window.location.search);
  query.delete("return_to");
  query.set(projectId ? "finance_tab" : kind === "invoices" ? "invoice_tab" : "receipt_tab", kind);
  const source = projectId ? `/projects/${projectId}/finance?${query}` : window.location.pathname === `/${kind}` ? `/${kind}?${query}` : undefined;
  const path = withFinanceReturnTo(`/${kind}/${id}`, source);
  if (navigate) navigate(path); else window.location.assign(path);
}
const status = (value: string) => <Tag>{value === "POSTED" ? "已登记" : value === "ISSUED" ? "已开票" : value === "REVERSED" ? "已冲销" : value}</Tag>;
export function InvoiceLedger(props: ScopeProps & { canManage: boolean; embedded?: boolean }) {
  const [activeKey, setActiveKey] = useState(() => new URLSearchParams(window.location.search).get("invoice_tab") === "requests" ? "requests" : new URLSearchParams(window.location.search).get("invoice_tab") === "invoices" ? "invoices" : billingRequestIdFromLocation() ? "requests" : props.capabilities?.permissions_mode === "GRANULAR" ? "invoices" : "requests");
  useEffect(() => {
    const onPopState = () => { if (billingRequestIdFromLocation()) setActiveKey("requests"); };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  if (props.embedded) return <InvoiceRecords {...props} />;
  return <Tabs activeKey={activeKey} onChange={key => { setActiveKey(key); updateFinanceQuery({ invoice_tab: key }); }} destroyOnHidden items={[
    { key: "requests", label: "开票事项", children: <BillingRequests canManage={props.canManage} navigate={props.navigate} /> },
    { key: "invoices", label: "真实发票", children: <EntityListPage title="真实发票" description="分批开票、分配与冲销均保留真实单据。"><InvoiceRecords {...props} /></EntityListPage> },
  ]} />;
}
function InvoiceRecords({ canManage, capabilities, projectId, onChanged, onDenied, navigate }: ScopeProps & { canManage: boolean }) {
  const filter = useFilters(projectId, "invoice");
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    try {
      return await settlementApi.invoices({ search: filter.search, project_id: filter.projectId, offset: (filter.page - 1) * 20, limit: 20 }, signal);
    } catch (error) {
      // Mark the owner denied before result()'s delayed permission notification.
      // An effect after rendering the error can lose this race and reload it.
      if (!signal.aborted && error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error);
      throw error;
    }
  }, [filter.search, filter.projectId, filter.page, onDenied]));
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const changed = () => { state.reload(); onChanged?.(); };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const content = <>{filter.controls}<Space><Button onClick={state.reload}>刷新</Button>{canManage && state.data && <FinanceEditor allowed={canManage} projectId={projectId} kind="invoice" onChanged={changed} onDenied={deny} />}</Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Invoice> onRow={row => clickableRow(() => openLedger("invoices", row.id, projectId, navigate))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 960 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "发票号码", dataIndex: "invoice_no" }, { title: "开票日期", dataIndex: "issued_on" }, { title: "金额（CNY）", dataIndex: "amount" }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", fixed: "right", width: 180, render: (_, row) => <Space><Button type="link" onClick={() => openLedger("invoices", row.id, projectId, navigate)}>查看详情</Button>{canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse)} id={row.id} version={row.version} onChanged={changed} onDenied={deny} />}</Space> },
    ]} />
      <Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}
  </>;
  return content;
}
export function ReceiptLedger({ capabilities, canRecord, canAllocate = false, canViewReceipts, canViewReceivables, navigate }: { capabilities?: Capabilities; canRecord: boolean; canAllocate?: boolean; canViewReceipts: boolean; canViewReceivables: boolean; navigate?: (path: string) => void }) {
  const [active, setActive] = useState(() => new URLSearchParams(window.location.search).get("receipt_tab") === "receivables" ? "receivables" : "receipts");
  const tabs = [...(canViewReceipts ? [{ key: "receipts", label: "收款与预收款", children: <ReceiptList navigate={navigate} capabilities={capabilities} canRecord={canRecord} canAllocate={canAllocate} /> }] : []), ...(canViewReceivables ? [{ key: "receivables", label: "应收与逾期", children: <ReceivableList capabilities={capabilities} /> }] : [])];
  const selected = tabs.some((tab) => tab.key === active) ? active : tabs[0]?.key;
  return <EntityListPage title="收款台账" description="金额币种 CNY。收款与应收核销分别记录，预收款可在后续分配。"><Tabs activeKey={selected} onChange={key => { setActive(key); updateFinanceQuery({ receipt_tab: key }); }} destroyOnHidden items={tabs.map((tab) => ({ ...tab, children: tab.key === selected ? tab.children : null }))} /></EntityListPage>;
}
export function ReceiptList({ canRecord, canAllocate = false, capabilities, projectId, onChanged, onDenied, navigate }: ScopeProps & { canRecord: boolean; canAllocate?: boolean }) {
  const filter = useFilters(projectId, "receipt");
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.receipts({ search: filter.search, project_id: filter.projectId, offset: (filter.page - 1) * 20, limit: 20 }, signal), [filter.search, filter.projectId, filter.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const changed = () => { state.reload(); onChanged?.(); };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  return <>{filter.controls}<Space><Button onClick={state.reload}>刷新</Button>{canRecord && state.data && <FinanceEditor allowed={canRecord} canAllocate={canAllocate} projectId={projectId} kind="receipt" onChanged={changed} onDenied={deny} />}</Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Receipt> onRow={row => clickableRow(() => openLedger("receipts", row.id, projectId, navigate))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "流水号", dataIndex: "reference" }, { title: "来源", dataIndex: "source_kind", width: 112, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value === "INTERNAL_TRANSFER" ? "内部转预收" : "银行到账"}</span> }, { title: "收款日期", dataIndex: "received_on" }, { title: "原始金额（CNY）", dataIndex: "amount" }, { title: "可用未分配（CNY）", dataIndex: "unallocated_amount" }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", fixed: "right", width: 230, render: (_, row) => <Space><Button type="link" onClick={() => openLedger("receipts", row.id, projectId, navigate)}>查看详情</Button>{canUseObjectAction(capabilities, "annotation.allocate_settlement_receipt", row.can_allocate) && <FinanceEditor allowed={canUseObjectAction(capabilities, "annotation.allocate_settlement_receipt", row.can_allocate)} projectId={projectId} kind="receipt" receipt={row} onChanged={changed} onDenied={deny} />}{canUseObjectAction(capabilities, "annotation.reverse_settlement_receipt", row.can_reverse) && <ReverseButton kind="receipt" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_receipt", row.can_reverse)} id={row.id} version={row.version} onChanged={changed} onDenied={deny} />}</Space> },
    ]} />
      <Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}
  </>;
}
export function ReceivableList({ projectId, capabilities, onDenied }: ScopeProps = {}) {
  const filter = useFilters(projectId, "receivable");
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.receivables({ search: filter.search, project_id: filter.projectId, offset: (filter.page - 1) * 20, limit: 20 }, signal), [filter.search, filter.projectId, filter.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <>{filter.controls}<Button onClick={state.reload}>刷新</Button>{!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Receivable> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} columns={[
    { title: "项目", dataIndex: "project_name" }, { title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "到期日", dataIndex: "due_date" }, { title: "应收（CNY）", dataIndex: "amount" }, { title: "已核销（CNY）", dataIndex: "received_amount" }, { title: "待收（CNY）", dataIndex: "outstanding_amount" }, { title: "逾期（CNY）", dataIndex: "overdue_amount", render: (value, row) => <Tag color={row.is_overdue ? "red" : "default"}>{value}</Tag> },
  ]} /><Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}</>;
}
