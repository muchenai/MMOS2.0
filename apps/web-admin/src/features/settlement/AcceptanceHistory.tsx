import { Table } from "antd";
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
  return snapshot.tax_basis === "INCLUSIVE" ? `原单含税，税额 ${String(snapshot.tax_amount)} 元` : "待确认";
}

export function AcceptanceHistory({ revisions }: { revisions: Acceptance["revisions"] }) {
  return <Table aria-label="验收修订记录" rowKey="id" size="small" pagination={false}
    scroll={{ x: 600 }} dataSource={revisions} columns={[
      { title: "动作", dataIndex: "action", render: (value: string) => actionLabels[value] ?? "其他操作" },
      { title: "说明", dataIndex: "reason", render: (reason: string, event) => event.action === "TAX_CORRECT" || event.action === "TAX_CONFIRM" ? <>{formatTax(event.before)} → {formatTax(event.after)}{reason && <div>{reason}</div>}</> : reason },
      { title: "操作人", dataIndex: "recorded_by_name", render: (value?: string | null) => {
        const name = value?.trim();
        return name && name !== "姓名未维护" ? name : "未知";
      } },
      { title: "时间", dataIndex: "recorded_at", render: formatDateTime },
    ]} />;
}
