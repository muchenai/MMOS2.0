import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Descriptions, Form, Input, Modal, Pagination, Space, Table, Tag } from "antd";
import { CommercialDetail, CommercialWorkbench } from "@mmos/ui";
import { FileTextOutlined } from "@ant-design/icons";
import type { Schema } from "../projects/api";
import { useMutation, useResource } from "../projects/useResource";
import { ResourceState } from "../projects/ResourceState";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { settlementApi } from "./api";
import { FinanceGroups } from "./FinanceGroups";
import { FinanceEditor } from "./FinanceEditor";
import { billingRequestIdFromLocation } from "./billingLocation";

type Row = Schema["BillingRequestOut"];

const invoiceLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", PENDING: "待开票", PARTIAL: "部分开票", COMPLETED: "已开票", NO_INVOICE_REQUIRED: "无需开票" };
const receiptLabels: Record<string, string> = { ADJUSTMENT_PENDING: "差额待处理", NOT_APPLICABLE: "暂无应收", UNPAID: "未到账", PARTIAL: "部分到账", PAID: "已到账" };

export function BillingRequests({ projectId, onDenied, onChanged, canManage = false }: { projectId?: number; onDenied?: (error: Error) => void; onChanged?: () => void; canManage?: boolean }) {
  const [groups, setGroups] = useState(false);
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<"PENDING" | "COMPLETED">();
  const [targetId, setTargetId] = useState(() => projectId ? undefined : billingRequestIdFromLocation());
  const [detailId, setDetailId] = useState<number | undefined>(targetId);
  useEffect(() => {
    if (projectId) return;
    const onPopState = () => {
      const id = billingRequestIdFromLocation();
      setTargetId(id);
      setDetailId(id);
      setPage(1);
      setSearch("");
      setStatus(undefined);
      setGroups(false);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, [projectId]);
  const [selected, setSelected] = useState<Row | null>(null);
  const [form] = Form.useForm<{ reason: string }>();
  const state = useResource(useCallback((signal: AbortSignal) => settlementApi.billingRequests({ ...(projectId ? { project_id: projectId } : {}), ...(targetId ? { billing_request_id: targetId } : {}), ...(search ? { search } : {}), ...(status ? { status } : {}), offset: (page - 1) * 20, limit: 20 }, signal), [page, projectId, targetId, search, status]));
  const mutation = useMutation((error) => { state.deny(error); onDenied?.(error); });
  const changed = () => { state.reload(); onChanged?.(); };
  const complete = (values: { reason: string }) => {
    if (!selected) return;
    void mutation.run(() => settlementApi.completeZero(selected.id, values.reason.trim()), () => { setSelected(null); form.resetFields(); changed(); });
  };
  const detail = state.data?.items.find(row => row.id === detailId);
  const deny = (error: Error) => { state.deny(error); onDenied?.(error); };
  const rowActions = (row: Row) => <Space wrap>{row.can_complete_zero && <Button onClick={() => setSelected(row)}>确认无需开票</Button>}{canManage && row.status === "PENDING" && /[1-9]/.test(row.current_target_amount ?? row.amount) && <FinanceEditor projectId={row.project_id} kind="invoice" onChanged={changed} onDenied={deny} />}</Space>;
  const table = !state.data ? <ResourceState error={state.error} reload={state.reload} /> : <><Table<Row> onRow={(row) => clickableRow(() => setDetailId(row.id))} rowKey="id" dataSource={state.data.items} pagination={false} scroll={{ x: 1450 }} columns={[
      { title: "项目编号", dataIndex: "project_code" },
      { title: "验收编号", dataIndex: "acceptance_no" },
      { title: "项目", render: (_, row) => <button className="commercial-project-link" onClick={() => setDetailId(row.id)}><FileTextOutlined className="commercial-project-icon" /><span><strong>{row.project_name}</strong><small>{row.customer_name}</small></span></button> }, { title: "开票对接方", dataIndex: "customer_name" }, { title: "PM", dataIndex: "pm_name" },
      { title: "类型", render: (_, row) => row.is_final ? "最终验收" : "阶段验收" },
      { title: "周期", render: (_, row) => `${row.period_start || "—"} 至 ${row.period_end || "—"}` },
      { title: "原交接金额（CNY）", dataIndex: "amount" },
      { title: "当前开票目标（CNY）", render: (_, row) => row.current_target_amount ?? row.amount },
      { title: "审核时间", dataIndex: "approved_at", render: formatDateTime },
      { title: "截图", render: (_, row) => row.evidence_file_id ? <a href={`/api/v1/integrations/files/${row.evidence_file_id}/download`} target="_blank" rel="noreferrer">查看</a> : "—" },
      { title: "开票状态", render: (_, row) => <Tag>{invoiceLabels[row.invoice_status] || "待开票"}</Tag> },
      { title: "到账状态", render: (_, row) => receiptLabels[row.receipt_status] || "—" },
      { title: "操作", fixed: "right", width: 220, render: (_, row) => <Space wrap><Button type="link" onClick={() => setDetailId(row.id)}>查看详情</Button>{rowActions(row)}</Space> },
    ]} />
    <Pagination current={page} pageSize={20} total={state.data.count} showSizeChanger={false} onChange={setPage} /></>;
  const backToList = () => {
    setDetailId(undefined);
    if (targetId) {
      setTargetId(undefined);
      const url = new URL(window.location.href);
      url.searchParams.delete("billing_request_id");
      window.history.replaceState(null, "", url);
    }
  };
  const missingTarget = targetId && state.data && !detail;
  const content = missingTarget ? <CommercialDetail title="开票事项详情" onBack={backToList}><Alert showIcon type="warning" title="未找到该开票事项，或当前账号无权查看。" /></CommercialDetail> : detail ? <CommercialDetail title="开票事项详情" onBack={backToList}><Space orientation="vertical" size="large" style={{ width: "100%" }}><Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={[
    { key: "project", label: "项目名称", children: detail.project_name }, { key: "code", label: "项目编号", children: detail.project_code }, { key: "customer", label: "开票对接方", children: detail.customer_name },
    { key: "pm", label: "项目经理", children: detail.pm_name }, { key: "no", label: "验收编号", children: detail.acceptance_no }, { key: "amount", label: "原交接金额（CNY）", children: detail.amount }, { key: "target", label: "当前开票目标（CNY）", children: detail.current_target_amount ?? detail.amount },
    { key: "type", label: "验收类型", children: detail.is_final ? "最终验收" : "阶段验收" }, { key: "period", label: "验收周期", children: `${detail.period_start} 至 ${detail.period_end}` }, { key: "time", label: "审核通过时间", children: formatDateTime(detail.approved_at) },
    { key: "invoice", label: "开票状态", children: invoiceLabels[detail.invoice_status] || "—" }, { key: "receipt", label: "到账状态", children: receiptLabels[detail.receipt_status] || "—" }, { key: "file", label: "交付依据截图", children: detail.evidence_file_id ? <a href={`/api/v1/integrations/files/${detail.evidence_file_id}/download`} target="_blank" rel="noreferrer">查看截图</a> : "—" },
    { key: "created", label: "事项生成时间", children: formatDateTime(detail.created_at) }, { key: "completed", label: "处理完成时间", children: formatDateTime(detail.completed_at) },
  ]} /><Alert type="info" showIcon title="验收快照不可修改。新版项目最终验收通过后立即结束，财务交接、开票、回款和冲销独立处理。历史流程保留原开票结束规则；零金额事项由财务确认无需开票。" />{rowActions(detail)}</Space></CommercialDetail> : projectId ? table : <CommercialWorkbench title="开票管理" description="验收生效后生成开票事项；登记真实发票，按实际核销显示到账状态。"
    stats={[{ label: "待开票", value: state.data?.summary ? state.data.summary.PENDING ?? 0 : undefined }, { label: "已处理", value: state.data?.summary ? state.data.summary.COMPLETED ?? 0 : undefined }]}
    tabs={{ activeKey: status || "ALL", onChange: key => { setStatus(key === "ALL" ? undefined : key as "PENDING" | "COMPLETED"); setPage(1); }, items: [{ key: "ALL", label: "全部" }, { key: "PENDING", label: "待开票" }, { key: "COMPLETED", label: "已处理" }] }}
    toolbar={<><Input.Search aria-label="搜索开票事项" placeholder="搜索项目、验收编号、客户、PM" allowClear onSearch={value => { setSearch(value.trim()); setPage(1); }} /></>}>{table}</CommercialWorkbench>;
  return <><Space style={{ marginBottom: 16 }}><Button type={groups ? "default" : "primary"} onClick={() => setGroups(false)}>历史单条事项</Button><Button type={groups ? "primary" : "default"} onClick={() => setGroups(true)}>合并开票事项</Button></Space>{groups ? <FinanceGroups projectId={projectId} onDenied={deny} onChanged={changed} /> : content}<Modal title={selected ? `确认 ${selected.acceptance_no} 无需开票` : "确认无需开票"} open={selected != null && !!state.data} destroyOnHidden confirmLoading={mutation.pending} onCancel={() => !mutation.pending && setSelected(null)} onOk={() => form.submit()}>
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message} />}
      <Form form={form} layout="vertical" onFinish={complete}><Form.Item name="reason" label="处理原因" rules={[{ required: true, whitespace: true, message: "请填写处理原因" }]}><Input.TextArea showCount maxLength={1000} rows={3} /></Form.Item></Form>
    </Modal>
  </>;
}
import { clickableRow } from "@mmos/ui";
