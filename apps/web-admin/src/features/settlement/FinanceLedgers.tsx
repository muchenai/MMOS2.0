import { useCallback, useEffect, useState } from "react";
import { Button, Descriptions, Input, Pagination, Space, Table, Tag, Tabs } from "antd";
import { EntityListPage } from "@mmos/ui";
import { useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { settlementApi, type Invoice, type Receipt, type Receivable } from "./api";
import { FinanceEditor, ReverseButton } from "./FinanceEditor";
import { ApiError, type Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ProjectSelect } from "./ProjectSelect";
import { BillingRequests } from "./BillingRequests";
import { billingRequestIdFromLocation } from "./billingLocation";
type ScopeProps = { projectId?: number; capabilities?: Capabilities; onChanged?: () => void; onDenied?: (error: Error) => void };
function useDenied(error: Error | undefined, onDenied?: (error: Error) => void) {
  useEffect(() => { if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onDenied?.(error); }, [error, onDenied]);
}
function useFilters(fixedProjectId?: number) {
  const [page, setPage] = useState(1); const [search, setSearch] = useState(""); const [selectedProjectId, setProjectId] = useState<number>(); const projectId = fixedProjectId ?? selectedProjectId;
  return { page, setPage, search, projectId, controls: <Space wrap style={{ marginBottom: 16 }}><Input.Search placeholder="搜索台账" onSearch={(v) => { setSearch(v); setPage(1); }} />{fixedProjectId === undefined && <ProjectSelect value={projectId} onChange={(v) => { setProjectId(v); setPage(1); }} />}</Space> };
}
const status = (value: string) => <Tag>{value === "POSTED" ? "已登记" : value === "ISSUED" ? "已开票" : value === "REVERSED" ? "已冲销" : value}</Tag>;
export function InvoiceLedger(props: ScopeProps & { canManage: boolean; embedded?: boolean }) {
  const [activeKey, setActiveKey] = useState(() => billingRequestIdFromLocation() ? "requests" : props.capabilities?.permissions_mode === "GRANULAR" ? "invoices" : "requests");
  useEffect(() => {
    const onPopState = () => { if (billingRequestIdFromLocation()) setActiveKey("requests"); };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  if (props.embedded) return <InvoiceRecords {...props} />;
  return <Tabs activeKey={activeKey} onChange={setActiveKey} destroyOnHidden items={[
    { key: "requests", label: "开票事项", children: <BillingRequests canManage={props.canManage} /> },
    { key: "invoices", label: "真实发票", children: <EntityListPage title="真实发票" description="分批开票、分配与冲销均保留真实单据。"><InvoiceRecords {...props} /></EntityListPage> },
  ]} />;
}
function InvoiceRecords({ canManage, capabilities, projectId, onChanged, onDenied }: ScopeProps & { canManage: boolean }) {
  const filter = useFilters(projectId);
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
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Invoice> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 960 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "发票号码", dataIndex: "invoice_no" }, { title: "开票日期", dataIndex: "issued_on" }, { title: "金额（CNY）", dataIndex: "amount" }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", render: (_, row) => canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse) && <ReverseButton kind="invoice" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_invoice", row.can_reverse)} id={row.id} version={row.version} onChanged={changed} onDenied={deny} /> },
    ]} expandable={{ expandedRowRender: (row) => <><Descriptions items={[
      { key: "file", label: "发票文件", children: row.invoice_file_id ? <a href={`/api/v1/integrations/files/${row.invoice_file_id}/download`} target="_blank" rel="noreferrer">{row.invoice_file_name || "查看发票文件"}</a> : "未提供" },
      { key: "serial", label: "发票流水号", children: row.invoice_serial_number || "待补充" },
      { key: "type", label: "发票类型", children: row.invoice_type || "待补充" },
      { key: "inclusive", label: "是否含税", children: row.is_tax_inclusive == null ? "待补充" : row.is_tax_inclusive ? "含税" : "不含税" },
      { key: "quantity", label: "数量", children: row.quantity ?? "待补充" },
      { key: "price", label: "单价", children: row.unit_price == null ? "待补充" : `${row.unit_price}${row.unit_price_source === "CALCULATED" ? "（系统推算）" : row.unit_price_source === "MANUAL" ? "（手工填写）" : ""}` },
      { key: "rate", label: "开票税点", children: row.tax_rate == null ? "待补充" : `${row.tax_rate}%` },
      { key: "net", label: "不含税金额", children: row.net_amount ?? "—" }, { key: "tax", label: "税额", children: row.tax_amount ?? "—" },
      { key: "evidence", label: "凭证链接", children: row.evidence_url || "—" }, { key: "reason", label: "冲销原因", children: row.reason || "—" }, { key: "reversal", label: "冲销凭证", children: row.reversal_evidence_url || "—" },
    ]} /><Table rowKey="id" pagination={false} size="small" scroll={{ x: 1100 }} dataSource={row.allocations} columns={[{ title: "项目", dataIndex: "project_name" }, { title: "来源批次", dataIndex: "batch_title" }, { title: "金额（CNY）", dataIndex: "amount" }, { title: "购买方名称", dataIndex: "customer_full_name", render: value => value || "待补充" }, { title: "购买方税号", dataIndex: "taxpayer_id", render: value => value || "待补充" }, { title: "开票项目名称", dataIndex: "invoice_project_name", render: value => value || "待补充" }, { title: "税收编码", dataIndex: "tax_classification_code", render: value => value || "待补充" }, { title: "预计回款日", dataIndex: "due_date", render: value => value || "—" }, { title: "应收记录", dataIndex: "receivable_id" }]} /></> }} />
      <Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}
  </>;
  return content;
}
export function ReceiptLedger({ capabilities, canRecord, canAllocate = false, canViewReceipts, canViewReceivables }: { capabilities?: Capabilities; canRecord: boolean; canAllocate?: boolean; canViewReceipts: boolean; canViewReceivables: boolean }) {
  const [active, setActive] = useState("receipts");
  const tabs = [...(canViewReceipts ? [{ key: "receipts", label: "收款与预收款", children: <ReceiptList capabilities={capabilities} canRecord={canRecord} canAllocate={canAllocate} /> }] : []), ...(canViewReceivables ? [{ key: "receivables", label: "应收与逾期", children: <ReceivableList capabilities={capabilities} /> }] : [])];
  const selected = tabs.some((tab) => tab.key === active) ? active : tabs[0]?.key;
  return <EntityListPage title="收款台账" description="金额币种 CNY。收款与应收核销分别记录，预收款可在后续分配。"><Tabs activeKey={selected} onChange={setActive} destroyOnHidden items={tabs.map((tab) => ({ ...tab, children: tab.key === selected ? tab.children : null }))} /></EntityListPage>;
}
export function ReceiptList({ canRecord, canAllocate = false, capabilities, projectId, onChanged, onDenied }: ScopeProps & { canRecord: boolean; canAllocate?: boolean }) {
  const filter = useFilters(projectId);
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.receipts({ search: filter.search, project_id: filter.projectId, offset: (filter.page - 1) * 20, limit: 20 }, signal), [filter.search, filter.projectId, filter.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  const changed = () => { state.reload(); onChanged?.(); };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  return <>{filter.controls}<Space><Button onClick={state.reload}>刷新</Button>{canRecord && state.data && <FinanceEditor allowed={canRecord} canAllocate={canAllocate} projectId={projectId} kind="receipt" onChanged={changed} onDenied={deny} />}</Space>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Receipt> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1050 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "流水号", dataIndex: "reference" }, { title: "来源", dataIndex: "source_kind", width: 112, render: (value: string) => <span style={{ whiteSpace: "nowrap" }}>{value === "INTERNAL_TRANSFER" ? "内部转预收" : "银行到账"}</span> }, { title: "收款日期", dataIndex: "received_on" }, { title: "原始金额（CNY）", dataIndex: "amount" }, { title: "可用未分配（CNY）", dataIndex: "unallocated_amount" }, { title: "状态", dataIndex: "status", render: status },
      { title: "操作", render: (_, row) => <Space>{canUseObjectAction(capabilities, "annotation.allocate_settlement_receipt", row.can_allocate) && <FinanceEditor allowed={canUseObjectAction(capabilities, "annotation.allocate_settlement_receipt", row.can_allocate)} projectId={projectId} kind="receipt" receipt={row} onChanged={changed} onDenied={deny} />}{canUseObjectAction(capabilities, "annotation.reverse_settlement_receipt", row.can_reverse) && <ReverseButton kind="receipt" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_receipt", row.can_reverse)} id={row.id} version={row.version} onChanged={changed} onDenied={deny} />}</Space> },
    ]} expandable={{ expandedRowRender: (row) => <><Descriptions items={[{ key: "evidence", label: "凭证", children: row.evidence_url }, { key: "reason", label: "冲销原因", children: row.reason || "—" }, { key: "reversal", label: "冲销凭证", children: row.reversal_evidence_url || "—" }]} /><Table rowKey="id" pagination={false} size="small" dataSource={row.allocations} columns={[{ title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "核销金额（CNY）", dataIndex: "amount" }, { title: "状态", dataIndex: "status", render: status }, { title: "冲销原因", dataIndex: "reason" }, { title: "操作", render: (_, line) => canUseObjectAction(capabilities, "annotation.reverse_settlement_allocation", line.can_reverse) && <ReverseButton kind="allocation" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_allocation", line.can_reverse)} id={line.id} version={line.version} onChanged={changed} onDenied={deny} /> }]} /></> }} />
      <Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}
  </>;
}
export function ReceivableList({ projectId, capabilities, onDenied }: ScopeProps = {}) {
  const filter = useFilters(projectId);
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.receivables({ search: filter.search, project_id: filter.projectId, offset: (filter.page - 1) * 20, limit: 20 }, signal), [filter.search, filter.projectId, filter.page]));
  useDenied(state.error, onDenied);
  const [authority, setAuthority] = useState(capabilities);
  if (authority !== capabilities && !state.error) { setAuthority(capabilities); state.reload(); }
  return <>{filter.controls}<Button onClick={state.reload}>刷新</Button>{!state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Receivable> rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1100 }} columns={[
    { title: "项目", dataIndex: "project_name" }, { title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "到期日", dataIndex: "due_date" }, { title: "应收（CNY）", dataIndex: "amount" }, { title: "已核销（CNY）", dataIndex: "received_amount" }, { title: "待收（CNY）", dataIndex: "outstanding_amount" }, { title: "逾期（CNY）", dataIndex: "overdue_amount", render: (value, row) => <Tag color={row.is_overdue ? "red" : "default"}>{value}</Tag> },
  ]} /><Pagination current={filter.page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={filter.setPage} /></>}</>;
}
