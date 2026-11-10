import { financeItems } from "../../shared/finance/financeItems";
import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
import { projectFinancialResponse } from "../../shared/finance/fieldAccess";
const Table = financeTable("invoice");
import { financeTable } from "../../shared/finance/FinanceTable";
import { FilePreviewLink } from "../../shared/files/FilePreviewLink";
import { Descriptions, Space, Tabs, Typography } from "antd";
import type { Invoice } from "./api";
import { safeLink } from "../projects/fieldDefinitions";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { InvoiceReceiptEditor } from "./InvoiceReceiptEditor";

const descriptionFields = {
  no: "invoice_no", serial: "invoice_serial_number", type: "invoice_type", inclusive: "is_tax_inclusive",
  date: "issued_on", month: "issued_on", amount: "amount", quantity: "quantity", price: "unit_price",
  rate: "tax_rate", net: "net_amount", tax: "tax_amount", confirmed: "confirmed_at", file: "invoice_file",
  legacyEvidence: "evidence_url", reason: "reason", reversal: "reversal_evidence_url", received: "received_amount",
  outstanding: "outstanding_amount", status: "receipt_status", finance: "confirmed_by_name",
};
type Line = Invoice["allocations"][number];
const text = (value?: string | null, placeholder = "待补充") => value?.trim() || placeholder;
const receiptLabels: Record<string, string> = { UNPAID: "待回款", PARTIAL: "部分回款", PAID: "已回款" };

export function InvoiceDetail({ invoice: sourceInvoice, projectRead = false, initialTab = "project", canRecordReceipt = false, onReceiptChanged, onDenied }: { invoice: Invoice; projectRead?: boolean; initialTab?: "project" | "invoice" | "receipts"; canRecordReceipt?: boolean; onReceiptChanged?: () => void; onDenied?: (error: Error) => void }) {
  const invoice = projectRead ? sourceInvoice : projectFinancialResponse("invoice", sourceInvoice);
  const project = <Table<Line> aria-label="发票关联项目与验收" rowKey="id" size="small" dataSource={invoice.allocations} pagination={false} scroll={{ x: 1500 }} columns={[
    { title: "项目编号", dataIndex: "project_code", render: value => text(value) },
    { title: "项目", dataIndex: "project_name", render: value => text(value) },
    { title: "主项目", dataIndex: "parent_project_name", render: value => text(value, "—") },
    { title: "系统验收编号", dataIndex: "acceptance_no", render: value => text(value) },
    { title: "验收类型", render: (_, line) => line.is_final == null ? "待补充" : line.is_final ? "最终验收" : "阶段验收" },
    { title: "验收周期", render: (_, line) => `${line.period_start || "—"} 至 ${line.period_end || "—"}` },
    { title: "项目周期", render: (_, line) => `${line.project_started_on || "—"} 至 ${line.project_ended_on || "—"}` },
    { title: "数据量", dataIndex: "quantity_description", render: value => text(value) },
    { title: "本验收开票金额（CNY）", dataIndex: "amount" },
    { title: "审核时间", dataIndex: "approved_at", render: formatDateTime },
    { title: "交付依据", render: (_, line) => <Space orientation="vertical">{line.evidence_file_id ? <FilePreviewLink fileId={line.evidence_file_id} label="查看截图" /> : "待补充"}{line.acceptance_file_id && <FilePreviewLink fileId={line.acceptance_file_id} label="验收文件" />}{line.acceptance_url && (safeLink(line.acceptance_url) ? <a href={line.acceptance_url} target="_blank" rel="noreferrer">验收链接</a> : <Typography.Text>{line.acceptance_url}</Typography.Text>)}</Space> },
  ]} />;
  const invoiceFacts = <>
    <Descriptions bordered column={{ xs: 1, sm: 2, lg: 3 }} items={financeItems(invoice.field_access, descriptionFields, [
      { key: "id", label: "记录编号", children: invoice.id }, { key: "group", label: "验收组", children: invoice.group_id ?? "—" },
      { key: "no", label: "发票号码", children: invoice.invoice_no }, { key: "serial", label: "发票流水号", children: text(invoice.invoice_serial_number) },
      { key: "type", label: "发票类型", children: text(invoice.invoice_type) }, { key: "inclusive", label: "是否含税", children: invoice.is_tax_inclusive == null ? "待补充" : invoice.is_tax_inclusive ? "含税" : "不含税" },
      { key: "date", label: "开票日期", children: invoice.issued_on }, { key: "month", label: "开票月份", children: invoice.issued_on?.slice(0, 7) || "—" },
      { key: "amount", label: "整票金额（CNY）", children: invoice.amount }, { key: "quantity", label: "整票数量", children: invoice.quantity ?? "待补充" },
      { key: "price", label: "单价", children: invoice.unit_price == null ? "待补充" : `${invoice.unit_price}${invoice.unit_price_source === "CALCULATED" ? "（系统推算）" : invoice.unit_price_source === "MANUAL" ? "（手工填写）" : ""}` },
      { key: "rate", label: "开票税点", children: invoice.tax_rate == null ? "待补充" : `${invoice.tax_rate}%` },
      { key: "net", label: "不含税金额", children: invoice.net_amount ?? "—" }, { key: "tax", label: "税额", children: invoice.tax_amount ?? "—" },
      { key: "confirmed", label: "确认时间", children: formatDateTime(invoice.confirmed_at) },
      { key: "file", label: "发票文件", children: invoice.invoice_file_id ? <FilePreviewLink fileId={invoice.invoice_file_id} label={invoice.invoice_file_name || "查看发票文件"} /> : "未提供" },
      { key: "legacyEvidence", label: "历史凭证链接", children: invoice.evidence_url ? safeLink(invoice.evidence_url) ? <a href={invoice.evidence_url} target="_blank" rel="noreferrer">查看历史凭证</a> : invoice.evidence_url : "—" },
      { key: "reason", label: "冲销原因", children: invoice.reason || "—" }, { key: "reversal", label: "冲销凭证", children: invoice.reversal_evidence_url || "—" },
    ], projectRead)} />
    <Typography.Paragraph type="secondary">数量、单价和税额为整票口径。以下金额为各验收分项，合计对应同一张发票。</Typography.Paragraph>
    <Table<Line> aria-label="发票分项资料" rowKey="id" size="small" dataSource={invoice.allocations} pagination={false} scroll={{ x: 1100 }} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "来源批次", dataIndex: "batch_title" }, { title: "分项金额（CNY）", dataIndex: "amount" },
      { title: "购买方名称", dataIndex: "customer_full_name", render: value => text(value) }, { title: "购买方税号", dataIndex: "taxpayer_id", render: value => text(value) },
      { title: "开票项目名称", dataIndex: "invoice_project_name", render: value => text(value) }, { title: "税收编码", dataIndex: "tax_classification_code", render: value => text(value) },
      { title: "OCR备注", dataIndex: "ocr_remark", render: value => text(value, "待识别") },
    ]} />
  </>;
  const receipts = invoice.can_view_receipts ? <>
    {onReceiptChanged && <Space style={{ marginBottom: 16 }}><InvoiceReceiptEditor invoice={invoice} allowed={canRecordReceipt && invoice.can_record_receipt === true} onChanged={onReceiptChanged} onDenied={onDenied} /></Space>}
    <Descriptions bordered items={financeItems(invoice.field_access, descriptionFields, [
      { key: "received", label: "整票已收（CNY）", children: invoice.received_amount ?? "—" },
      { key: "outstanding", label: "整票未收（CNY）", children: invoice.outstanding_amount ?? "—" },
      { key: "status", label: "回款状态", children: receiptLabels[invoice.receipt_status ?? ""] || "—" },
    ], projectRead)} />
    <Table<Line> aria-label="各验收回款情况" rowKey="id" size="small" dataSource={invoice.allocations} pagination={false} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "系统验收编号", dataIndex: "acceptance_no", render: value => text(value) },
      { title: "本验收金额（CNY）", dataIndex: "amount" }, { title: "已收（CNY）", dataIndex: "received_amount", render: value => value ?? "—" },
      { title: "未收（CNY）", dataIndex: "outstanding_amount", render: value => value ?? "—" }, { title: "预计回款日", dataIndex: "due_date", render: value => value || "—" },
    ]} />
  </> : <Typography.Paragraph type="secondary">当前账号无权查看回款明细。</Typography.Paragraph>;
  const owners = <>
    <Descriptions items={financeItems(invoice.field_access, descriptionFields, [{ key: "finance", label: "责任财务（确认人）", children: text(invoice.confirmed_by_name) }], projectRead)} />
    <Table<Line> aria-label="项目责任人" rowKey="id" size="small" dataSource={invoice.allocations} pagination={false} columns={[
      { title: "项目", dataIndex: "project_name" }, { title: "PM", dataIndex: "pm_name", render: value => text(value) },
      { title: "前PM", dataIndex: "previous_pm_name", render: value => text(value) }, { title: "带教PM", dataIndex: "mentor_pm_name", render: value => text(value) },
    ]} />
  </>;
  const content = <Tabs defaultActiveKey={initialTab} items={[
    { key: "project", label: "项目与验收", children: project }, { key: "invoice", label: "开票信息", children: invoiceFacts },
    { key: "receipts", label: "回款信息", children: receipts }, { key: "owners", label: "责任人", children: owners },
  ]} />;
  return projectRead ? <ProjectFinancialRead>{content}</ProjectFinancialRead> : content;
}
