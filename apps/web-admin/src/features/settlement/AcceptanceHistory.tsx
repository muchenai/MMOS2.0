import { Descriptions, Table } from "antd";
import { formatDateTime } from "../../shared/presentation/dateTime";
import type { Acceptance } from "./api";

const actionLabels: Record<string, string> = {
  CREATE: "新建批次", UPDATE: "修改批次", SUBMIT: "提交验收",
  TAX_CONFIRM: "确认验收税额", TAX_CORRECT: "补录或更正税额",
  APPROVE: "审核通过", REJECT: "审核退回", RETURN: "审核退回",
  CONFIRM: "客户确认通过", CUSTOMER_REJECT: "客户退回",
  VOID: "作废批次", WITHDRAW: "撤回验收", HANDOFF: "财务交接完成",
  RETRY_BILLING: "重试财务交接", QUOTATION_AMEND: "报价变更",
};

function formatTax(snapshot: Record<string, unknown>) {
  if (snapshot.tax_basis === "EXCLUSIVE") {
    const tax = snapshot.tax_amount;
    return tax != null && String(tax).trim() !== ""
      ? `原单不含税，税额 ${String(tax)} 元`
      : "原单不含税";
  }
  return snapshot.tax_basis === "INCLUSIVE" ? `原单含税，税额 ${String(snapshot.tax_amount ?? "—")} 元` : "待确认";
}

function formatPeriod({ period_start: start, period_end: end }: Record<string, unknown>) {
  return !start && !end ? "—" : `${start || "—"} 至 ${end || "—"}`;
}

export function AcceptanceSubmittedValues({ values }: { values: Acceptance["submitted_values"] }) {
  if (!values) return null;
  return <section aria-label="提交时">
    <Descriptions title="提交时" bordered size="small" column={{ xs: 1, sm: 2 }} items={[
      { key: "period", label: "验收周期", children: formatPeriod(values) },
      { key: "quantity", label: "数据量", children: values.quantity_description || "—" },
      { key: "amount", label: "申报金额（元）", children: values.amount ?? "—" },
      { key: "tax", label: "原单税额", children: formatTax(values) },
    ]} />
  </section>;
}

export function AcceptanceHistory({ revisions }: { revisions: Acceptance["revisions"] }) {
  return <Table aria-label="验收修订记录" rowKey="id" size="small" pagination={false}
    scroll={{ x: 600 }} dataSource={revisions} columns={[
      { title: "动作", dataIndex: "action", render: (value: string) => actionLabels[value] ?? "其他操作" },
      { title: "说明", dataIndex: "reason", render: (reason: string, event) => {
        if (event.action === "TAX_CORRECT" || event.action === "TAX_CONFIRM")
          return <>{formatTax(event.before)} → {formatTax(event.after)}{reason && <div>{reason}</div>}</>;
        if (event.action === "APPROVE" && formatPeriod(event.before) !== formatPeriod(event.after))
          return <>{formatPeriod(event.before)} → {formatPeriod(event.after)}{reason && <div>{reason}</div>}</>;
        return reason;
      } },
      { title: "操作人", dataIndex: "recorded_by_name", render: (value?: string | null) => {
        const name = value?.trim();
        return name && name !== "姓名未维护" ? name : "未知";
      } },
      { title: "时间", dataIndex: "recorded_at", render: formatDateTime },
    ]} />;
}
