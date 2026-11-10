const Table = financeTable("invoice");
import { financeTable } from "../../shared/finance/FinanceTable";
import { canReadField } from "../../shared/finance/fieldAccess";
import { financeItems } from "../../shared/finance/financeItems";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Pagination, Space, Tag } from "antd";
import { CommercialWorkbench, ObjectDetailPage, clickableRow } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import type { Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { financePage, financeReturnTo, updateFinanceQuery, withFinanceReturnTo } from "../../shared/navigation/financeNavigation";
import { settlementApi } from "./api";
import { FinanceGroups } from "./FinanceGroups";
import { FinanceEditor } from "./FinanceEditor";
import { billingRequestIdFromLocation } from "./billingLocation";
import { InvoiceWorkFacts } from "./InvoiceWorkFacts";

type Row = Schema["BillingRequestOut"];
type Props = { projectId?: number; onDenied?: (error: Error) => void; onChanged?: () => void; canManage?: boolean; navigate?: (path: string) => void; detailRequestId?: number };
const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", PENDING: "待开票", PARTIAL: "部分开票", COMPLETED: "已开票", NO_INVOICE_REQUIRED: "无需开票" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无应收", UNPAID: "未到账", PARTIAL: "部分到账", PAID: "已到账" };
function billingStatus(): "PENDING" | "COMPLETED" | undefined {
  const value = new URLSearchParams(window.location.search).get("billing_status");
  return value === "PENDING" || value === "COMPLETED" ? value : undefined;
}

export function BillingRequestRecordPage({ id, projectId, canManage = false, navigate }: { id: number; projectId?: number; canManage?: boolean; navigate: (path: string) => void }) {
  return <BillingRequests projectId={projectId} key={id} detailRequestId={id} canManage={canManage} navigate={navigate} />;
}

export function BillingRequests({ projectId, onDenied, onChanged, canManage = false, navigate, detailRequestId }: Props) {
  const [groups, setGroups] = useState(() => new URLSearchParams(window.location.search).get("billing_mode") === "groups");
  const [page, setPage] = useState(() => financePage("billing_page"));
  const [search, setSearch] = useState(() => new URLSearchParams(window.location.search).get("billing_search") ?? "");
  const [status, setStatus] = useState<"PENDING" | "COMPLETED" | undefined>(billingStatus);
  const [legacyTargetId, setLegacyTargetId] = useState(() => projectId || detailRequestId != null ? undefined : billingRequestIdFromLocation());
  const targetId = detailRequestId ?? legacyTargetId;
  const detailMode = targetId != null;
  const [selected, setSelected] = useState<Row | null>(null);
  const [form] = Form.useForm<{ reason: string }>();
  useEffect(() => {
    if (projectId || detailRequestId != null) return;
    const onPopState = () => {
      setLegacyTargetId(billingRequestIdFromLocation());
      setPage(financePage("billing_page"));
      setSearch(new URLSearchParams(window.location.search).get("billing_search") ?? "");
      setStatus(billingStatus());
      setGroups(new URLSearchParams(window.location.search).get("billing_mode") === "groups");
      setSelected(null);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [projectId, detailRequestId]);
  const state = useResource(useCallback(async (signal: AbortSignal) => {
    if (projectId && targetId != null) return { summary: undefined, count: 1, items: [await settlementApi.projectBillingRequestDetail(projectId, targetId, signal)] };
    if (projectId) return settlementApi.projectBillingRequests(projectId, { search, status, offset: (page - 1) * 20, limit: 20 }, signal);
    return settlementApi.billingRequests({ ...(targetId != null ? { billing_request_id: targetId } : { search, status }), offset: targetId != null ? 0 : (page - 1) * 20, limit: 20 }, signal);
  }, [page, projectId, targetId, search, status]), { refreshOnPermissionsChanged: true });
  const mutation = useMutation((error) => { state.deny(error); onDenied?.(error); });
  const changed = () => { state.reload(); onChanged?.(); };
  const complete = (values: { reason: string }) => {
    if (!selected) return;
    void mutation.run(() => settlementApi.completeZero(selected.id, values.reason.trim()), () => { setSelected(null); form.resetFields(); changed(); });
  };
  const detail = state.data?.items.find(row => row.id === targetId);
  const periodText = (row: Row) => {
    const start = projectId || canReadField(row.field_access, "period_start") ? row.period_start ?? "—" : "无权限";
    const end = projectId || canReadField(row.field_access, "period_end") ? row.period_end ?? "—" : "无权限";
    return `${start} 至 ${end}`;
  };
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const rowActions = (row: Row) => <Space wrap>{!projectId && row.can_complete_zero && <Button onClick={() => setSelected(row)}>确认无需开票</Button>}{!projectId && canManage && row.status === "PENDING" && /[1-9]/.test(row.current_target_amount ?? row.amount ?? "") && <FinanceEditor projectId={row.project_id ?? undefined} kind="invoice" onChanged={changed} onDenied={deny} />}</Space>;
  const visit = (path: string) => navigate ? navigate(path) : window.location.assign(path);
  const openDetail = (id: number) => {
    const source = new URL(projectId ? `/projects/${projectId}/finance` : "/invoices", window.location.origin);
    source.search = window.location.search;
    if (projectId) source.searchParams.set("finance_tab", "requests");
    source.searchParams.delete("billing_request_id");
    source.searchParams.delete("return_to");
    source.searchParams.set("invoice_tab", "requests");
    source.searchParams.set("billing_mode", "single");
    visit(withFinanceReturnTo(projectId ? `/projects/${projectId}/finance/requests/${id}` : `/invoices/requests/${id}`, source.pathname + source.search));
  };
  const table = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Row> onRow={(row) => clickableRow(() => openDetail(row.id))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1450 }} columns={[
      { title: "项目编号", dataIndex: "project_code" },
      { title: "验收编号", dataIndex: "acceptance_no" },
      { title: "项目", render: (_, row) => <button className="commercial-project-link" onClick={() => openDetail(row.id)}><FileTextOutlined className="commercial-project-icon" /><span><strong>{row.project_name}</strong><small>{row.customer_name}</small></span></button> }, { title: "开票对接方", dataIndex: "customer_name" }, { title: "PM", dataIndex: "pm_name" },
      { title: "类型", render: (_, row) => row.is_final == null ? "无权限" : row.is_final ? "最终验收" : "阶段验收" },
      { title: "周期", render: (_, row) => periodText(row) },
      { title: "原交接金额（CNY）", dataIndex: "amount" },
      { title: "当前开票目标（CNY）", render: (_, row) => row.current_target_amount ?? row.amount },
      { title: "审核时间", dataIndex: "approved_at", render: formatDateTime },
      { title: "截图", render: (_, row) => row.evidence_file_id ? <FilePreviewLink fileId={row.evidence_file_id} label="查看" /> : "—" },
      { title: "开票状态", render: (_, row) => projectId || canReadField(row.field_access, "status") ? <Tag>{invoiceLabels[row.invoice_status ?? ""] || "待开票"}</Tag> : "无权限" },
      { title: "到账状态", render: (_, row) => projectId || canReadField(row.field_access, "receipt_status") ? receiptLabels[row.receipt_status ?? ""] || "—" : "无权限" },
      { title: "操作", fixed: "right", width: 220, render: (_, row) => <Space wrap><Button type="link" onClick={() => openDetail(row.id)}>查看详情</Button>{rowActions(row)}</Space> },
    ]} />
    <Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={value => { setPage(value); updateFinanceQuery({ billing_page: value === 1 ? undefined : value }); }} /></>;
  const backToList = () => {
    if (projectId) { visit(`/projects/${projectId}/finance?finance_tab=requests`); return; }
    const source = new URLSearchParams(window.location.search).get("return_to")?.split(/[?#]/, 1)[0];
    const allowed = ["/invoices", "/todos", ...(source && /^\/projects\/[1-9]\d*\/finance$/.test(source) ? [source] : [])];
    const destination = financeReturnTo("/invoices?invoice_tab=requests&billing_mode=single", allowed);
    if (detailRequestId != null || new URL(destination, window.location.origin).pathname !== window.location.pathname) { visit(destination); return; }
    // The legacy query uses the same pathname; clear local selection as well as the URL.
    window.history.replaceState(window.history.state, "", destination);
    setLegacyTargetId(undefined);
    setPage(financePage("billing_page"));
    setSearch(new URLSearchParams(window.location.search).get("billing_search") ?? "");
    setStatus(billingStatus());
    setGroups(new URLSearchParams(window.location.search).get("billing_mode") === "groups");
  };
  const fromTodos = new URLSearchParams(window.location.search).get("return_to")?.split(/[?#]/, 1)[0] === "/todos";
  const details = <section aria-label="开票事项详情"><ObjectDetailPage title="开票事项详情" back={{ label: projectId ? "返回项目财务" : fromTodos ? "返回开票待办" : "返回开票事项", onClick: backToList }}>
    {!state.data ? <ResourceState error={state.error} reload={state.reload} /> : !detail ? <Alert showIcon type="warning" title="未找到该开票事项，或当前账号无权查看。" /> : <Space orientation="vertical" size="large" style={{ width: "100%" }}><Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(detail.field_access, { project: "project_name", code: "project_code", customer: "customer_name", pm: "pm_name", no: "acceptance_no", amount: "amount", target: "amount", type: "is_final", time: "approved_at", invoice: "status", receipt: "receipt_status", file: "evidence_file" }, [
    { key: "project", label: "项目名称", children: detail.project_name }, { key: "code", label: "项目编号", children: detail.project_code }, { key: "customer", label: "开票对接方", children: detail.customer_name },
    { key: "pm", label: "项目经理", children: detail.pm_name }, { key: "no", label: "验收编号", children: detail.acceptance_no }, { key: "amount", label: "原交接金额（CNY）", children: detail.amount }, { key: "target", label: "当前开票目标（CNY）", children: detail.current_target_amount ?? detail.amount },
    { key: "type", label: "验收类型", children: detail.is_final ? "最终验收" : "阶段验收" }, { key: "period", label: "验收周期", children: periodText(detail) }, { key: "time", label: "审核通过时间", children: formatDateTime(detail.approved_at) },
    { key: "invoice", label: "开票状态", children: invoiceLabels[detail.invoice_status ?? ""] || "—" }, { key: "receipt", label: "到账状态", children: receiptLabels[detail.receipt_status ?? ""] || "—" }, { key: "file", label: "交付依据截图", children: detail.evidence_file_id ? <FilePreviewLink fileId={detail.evidence_file_id} label="查看截图" /> : "—" },
    { key: "created", label: "事项生成时间", children: formatDateTime(detail.created_at) }, { key: "completed", label: "处理完成时间", children: formatDateTime(detail.completed_at) },
  ], !!projectId)} />{detail.invoice_facts && <InvoiceWorkFacts member={detail.invoice_facts} />}<Alert type="info" showIcon title="验收快照不可修改。新版项目最终验收通过后立即结束，财务交接、开票、回款和冲销独立处理。历史流程保留原开票结束规则；零金额事项由财务确认无需开票。" />{rowActions(detail)}</Space>}
  </ObjectDetailPage></section>;
  const list = projectId ? table : <CommercialWorkbench title="开票管理" description="验收生效后生成开票事项；登记真实发票，按实际核销显示到账状态。"
    stats={[{ label: "待开票", value: state.data?.summary ? state.data.summary.PENDING ?? 0 : undefined }, { label: "已处理", value: state.data?.summary ? state.data.summary.COMPLETED ?? 0 : undefined }]}
    tabs={{ activeKey: status || "ALL", onChange: key => { const next = key === "ALL" ? undefined : key as "PENDING" | "COMPLETED"; setStatus(next); setPage(1); updateFinanceQuery({ billing_status: next, billing_page: undefined }); }, items: [{ key: "ALL", label: "全部" }, { key: "PENDING", label: "待开票" }, { key: "COMPLETED", label: "已处理" }] }}
    toolbar={<Input.Search aria-label="搜索开票事项" placeholder="搜索项目、验收编号、客户、PM" defaultValue={search} allowClear onSearch={value => { const next = value.trim(); setSearch(next); setPage(1); updateFinanceQuery({ billing_search: next, billing_page: undefined }); }} />}>{table}</CommercialWorkbench>;
  const changeMode = (next: boolean) => { setGroups(next); updateFinanceQuery({ invoice_tab: "requests", billing_mode: next ? "groups" : "single" }); };
  return <>{detailMode ? details : <><Space style={{ marginBottom: 16 }}><Button type={groups ? "default" : "primary"} onClick={() => changeMode(false)}>历史单条事项</Button><Button type={groups ? "primary" : "default"} onClick={() => changeMode(true)}>合并开票事项</Button></Space>{groups ? <FinanceGroups projectId={projectId} navigate={navigate} onDenied={deny} onChanged={changed} /> : list}</>}
    <Modal title={selected ? `确认 ${selected.acceptance_no} 无需开票` : "确认无需开票"} open={selected != null && !!state.data} destroyOnHidden confirmLoading={mutation.pending} onCancel={() => !mutation.pending && setSelected(null)} onOk={() => form.submit()}>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={complete}><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true, message: "请填写处理原因" }]}><Input.TextArea showCount maxLength={1000} rows={3} /></Form.Item></Form>
    </Modal>
  </>;
}
