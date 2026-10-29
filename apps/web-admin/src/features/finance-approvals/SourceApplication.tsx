import { Fragment, type ReactNode } from "react";
import { Descriptions, Table, Typography } from "antd";
import { conclusionLabels } from "./presentation";

type PaymentDetail = { source_line_no: number; project_name: string; project_code: string; reason: string; amount: string };

type SourceControl = { id: string; name?: string; type?: string; value: unknown };
const applicationLabels: Record<string, string> = { fields: "申请表单", reason: "申请事由", requested_amount: "申请金额", source_status: "来源审批状态", reverted: "源审批是否撤销", serial_number: "飞书审批单号", payment_date: "来源付款日期", payment_details: "项目付款明细" };

function sourceValue(value: unknown, depth = 0): ReactNode {
  if (value == null || value === "") return "未提供";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (typeof value === "boolean") return value ? "是" : "否";
  if (depth >= 4) return <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{JSON.stringify(value, null, 2)}</pre>;
  if (Array.isArray(value)) return value.length ? value.map((item, index) => <div key={index} style={{ marginBottom: 8 }}>{sourceValue(item, depth + 1)}</div>) : "未提供";
  if (typeof value === "object") return <Descriptions bordered column={1} size="small" items={Object.entries(value).map(([key, item]) => ({ key, label: key, children: sourceValue(item, depth + 1) }))} />;
  return "未提供";
}
function isControl(value: unknown): value is SourceControl {
  return value !== null && typeof value === "object" && "id" in value && typeof value.id === "string" && "value" in value;
}
function isPaymentDetail(value: unknown): value is PaymentDetail {
  return value !== null && typeof value === "object"
    && "source_line_no" in value && typeof value.source_line_no === "number"
    && "project_name" in value && typeof value.project_name === "string"
    && "project_code" in value && typeof value.project_code === "string"
    && "reason" in value && typeof value.reason === "string"
    && "amount" in value && typeof value.amount === "string";
}
function applicationValue(key: string, value: unknown): ReactNode {
  if (key === "payment_details" && Array.isArray(value) && value.every(isPaymentDetail)) return <Table<PaymentDetail> rowKey="source_line_no" size="small" dataSource={value} pagination={false} scroll={{ x: 700 }} columns={[
    { title: "来源行号", dataIndex: "source_line_no" },
    { title: "项目名称", dataIndex: "project_name" },
    { title: "项目编号", dataIndex: "project_code" },
    { title: "付款事由", dataIndex: "reason" },
    { title: "来源金额（CNY）", dataIndex: "amount" },
  ]} />;
  if (key === "fields" && Array.isArray(value) && value.every(isControl)) return <Table<SourceControl> rowKey="id" size="small" dataSource={value} pagination={false} locale={{ emptyText: "来源尚未提供表单字段" }} columns={[
    { title: "申请字段", render: (_, control) => control.name || control.id },
    { title: "来源内容", render: (_, control) => sourceValue(control.value) },
  ]} />;
  if (key === "source_status" && typeof value === "string") return conclusionLabels[value] || value;
  return sourceValue(value);
}

export function SourceApplication({ application }: { application: Record<string, unknown> }) {
  const entries = Object.entries(application);
  return entries.length ? <div style={{ overflowWrap: "anywhere" }}>{entries.map(([key, value]) => <Fragment key={key}><Typography.Title level={5}>{applicationLabels[key] || key}</Typography.Title>{applicationValue(key, value)}</Fragment>)}</div> : <Typography.Paragraph type="secondary">来源尚未提供申请内容。</Typography.Paragraph>;
}
