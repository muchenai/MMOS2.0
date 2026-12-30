import { DateInput, reasonTextAreaProps } from "@mmos/ui";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { safeLink } from "../projects/fieldDefinitions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Space, Descriptions, Table } from "antd";
import { ApiError } from "../projects/api";
import { useMutation } from "../projects/useResource";
import { refreshTodos } from "../todos/api";
import type { Acceptance } from "./api";
import { AcceptanceTaxFields } from "./AcceptanceTax";
import { initialTaxFields, syncTaxFormOnChange, taxValues, type TaxFields } from "./validation";

type ReviewProps = {
  batch: Acceptance;
  canReview?: boolean;
  approveOnly?: boolean;
  submittedSnapshot?: Record<string, unknown>;
  submitReview?: (body: TaxFields & { version: number; approve: boolean; reason: string; period_start?: string | null; period_end?: string | null }) => Promise<unknown>;
  onChanged: () => void;
  onDenied: (error: Error) => void;
};

export function AcceptanceReview({ batch, approveOnly = false, canReview = approveOnly ? batch.can_approve : batch.can_review, submittedSnapshot, submitReview, onChanged, onDenied }: ReviewProps) {
  const [open, setOpen] = useState(false);
  const [form] = Form.useForm<TaxFields & { reason: string; period_start: string; period_end: string }>();
  const mutation = useMutation(onDenied);
  const conflict = mutation.error instanceof ApiError && mutation.error.status === 409;
  const canReturn = !approveOnly && batch.can_return;
  const refresh = () => { setOpen(false); refreshTodos(); onChanged(); };
  const review = async (approve: boolean) => {
    if (mutation.pending || conflict || !submitReview || !canReview || !(approve ? batch.can_approve : canReturn)) return;
    const reason = (form.getFieldValue("reason") || "").trim();
    if (!approve && !reason) { form.setFields([{ name: "reason", errors: ["请填写退回原因"] }]); return; }
    const start = form.getFieldValue("period_start") || batch.period_start || "";
    const end = form.getFieldValue("period_end") || batch.period_end || "";
    if (start && end && end < start) { form.setFields([{ name: "period_end", errors: ["结束日期不能早于开始日期"] }]); return; }
    const period = start !== (batch.period_start || "") || end !== (batch.period_end || "") ? { period_start: start || null, period_end: end || null } : {};
    if (approve) { try { await form.validateFields(); } catch { return; } }
    const body = { version: batch.version, approve, reason, ...period, ...(approve ? taxValues(form.getFieldsValue()) : {}) };
    void mutation.run(() => submitReview(body), refresh);
  };
  if (!canReview || !submitReview) return null;
  const initialReviewValues = { ...initialTaxFields(batch), period_start: batch.period_start || "", period_end: batch.period_end || "" };
  return <><Button type="link" size={approveOnly ? "small" : "middle"} onClick={() => { mutation.reset(); form.resetFields(); form.setFieldsValue(initialReviewValues); setOpen(true); }}>
      {approveOnly ? "通过" : "审核验收"}
    </Button>
    <Modal width="min(1080px, calc(100vw - 32px))" title={approveOnly ? "通过验收" : "审核验收"} open={open} footer={null} destroyOnHidden onCancel={() => !mutation.pending && setOpen(false)}>
      <AcceptanceReviewContext batch={batch} snapshot={submittedSnapshot} />
      {batch.can_approve && batch.is_final && batch.project_status !== "CLOSED" &&
        <Alert type="warning" showIcon title={`通过后将结束项目「${batch.project_name}」，财务事项继续处理。`} />}
      {mutation.error && <Alert showIcon type="error" title={mutation.error.message}
        action={conflict && <Button onClick={refresh}>刷新数据</Button>} />}
      <Form form={form} layout="vertical" initialValues={initialReviewValues} disabled={mutation.pending || conflict}
        onValuesChange={(changed, all) => syncTaxFormOnChange(form, changed, all, batch.amount)}>
        <div className="review-period">
          <Form.Item name="period_start" label="审核调整开始日期"><DateInput allowClear={false} /></Form.Item>
          <Form.Item name="period_end" label="审核调整结束日期"><DateInput allowClear={false} /></Form.Item>
        </div>
        <AcceptanceTaxFields required amount={batch.amount} />
        <Form.Item name="reason" label="审核意见"><Input.TextArea {...reasonTextAreaProps} autoSize={{ minRows: 3, maxRows: 8 }} /></Form.Item>
      </Form>
      <Space>
        {batch.can_approve && <Button type="primary" loading={mutation.pending} disabled={mutation.pending || conflict} onClick={() => review(true)}>通过验收</Button>}
        {canReturn && <Button danger loading={mutation.pending} disabled={mutation.pending || conflict} onClick={() => review(false)}>退回验收</Button>}
        <Button disabled={mutation.pending} onClick={() => setOpen(false)}>取消</Button>
      </Space>
    </Modal></>;
}

function formatSubmittedTax(basis: unknown, taxAmount: unknown) {
  if (basis === "EXCLUSIVE") {
    return taxAmount != null && String(taxAmount).trim() !== ""
      ? `原单不含税，税额 ${String(taxAmount)} 元`
      : "原单不含税";
  }
  if (basis === "INCLUSIVE") {
    return `原单含税，税额 ${String(taxAmount ?? "—")} 元`;
  }
  return "待确认";
}

export function AcceptanceReviewContext({ batch, snapshot = {} }: { batch: Acceptance; snapshot?: Record<string, unknown> }) {
  const value = (key: string) => snapshot[key] ?? batch[key as keyof Acceptance] ?? batch.source?.[key];
  const text = (key: string) => String(value(key) ?? "—");
  const evidence = Number(value("evidence_file_id") || 0);
  const attachment = Number(value("acceptance_file_id") || 0);
  const url = String(value("acceptance_url") || "");
  return <><Descriptions size="small" column={{ xs: 1, sm: 2 }} items={[
    { key: "project", label: "项目", children: `${text("project_code")} · ${text("project_name")}` },
    { key: "customer", label: "客户", children: text("customer_name") },
    { key: "pm", label: "PM", children: text("pm_name") },
    { key: "title", label: "批次名称", children: text("title") },
    { key: "sequence", label: "批次", children: `第 ${batch.sequence} 批` },
    { key: "type", label: "验收类型", children: value("is_final") ? "最终验收" : "阶段验收" },
    { key: "number", label: "验收编号", children: text("acceptance_no") },
    { key: "amount", label: "金额（元）", children: text("amount") },
    { key: "tax", label: "提交时原单税额", children: formatSubmittedTax(value("tax_basis"), value("tax_amount")) },
    { key: "period", label: "验收周期", children: `${text("period_start")} 至 ${text("period_end")}` },
    { key: "quantity", label: "数据量", children: text("quantity_description") || "—" },
    { key: "scope", label: "交付范围", children: text("delivery_scope") },
    { key: "remarks", label: "备注", children: text("remarks") },
    { key: "evidence", label: "验收截图", children: evidence ? <FilePreviewLink fileId={evidence} label="查看截图" /> : "—" },
    { key: "attachment", label: "验收文件", children: attachment ? <FilePreviewLink fileId={attachment} label="查看文件" /> : safeLink(url) ? <a href={url} target="_blank" rel="noreferrer">打开链接</a> : "—" },
  ]} />
  {batch.revisions?.length ? <Table rowKey="id" size="small" pagination={false} scroll={{ x: 480 }} dataSource={batch.revisions} columns={[{ title: "时间", dataIndex: "recorded_at", render: formatDateTime }, { title: "动作", dataIndex: "action" }, { title: "原因", dataIndex: "reason" }]} /> : <p>暂无处理记录</p>}</>;
}
