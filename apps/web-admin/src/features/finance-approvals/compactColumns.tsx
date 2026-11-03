import { Button, Popover, Tag, type TableProps } from "antd";
import type { FinanceApprovalRecord } from "./api";
import { conclusionLabels, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from "./presentation";

const money = (value: string | null | undefined, currency: string) => value == null ? "—" : `${value} ${currency}`;

export function compactApprovalColumns(expense: boolean, open: (id: number) => void): TableProps<FinanceApprovalRecord>["columns"] {
  return [
    { title: "飞书审批单号", width: 160, render: (_, row) => row.serial_number || "—" },
    { title: "关联项目", width: 210, render: (_, row) => <div>
      <div>{row.project_name || (expense ? "项目待核对" : "见项目付款明细")}</div>
      {row.project_code && <div className="ant-typography-secondary">{row.project_code}</div>}
      {row.project_match !== "MATCHED" && row.project_match !== "NOT_APPLICABLE" && <Popover trigger="click" content={row.match_reason || "项目尚未唯一匹配，请查看申请明细核对。"}>
        <Button size="small" type="link" aria-label="查看项目匹配原因" onClick={event => event.stopPropagation()}>项目待核对</Button>
      </Popover>}
    </div> },
    { title: expense ? "报销事由" : "付款事由", dataIndex: "reason", ellipsis: true, width: 220, render: value => value || "—" },
    { title: "审批状态", width: 100, dataIndex: "conclusion", render: value => conclusionLabels[value] || "待核对" },
    { title: "审批金额", width: 190, render: (_, row) => <div>
      <div>申请：<span>{money(row.requested_amount, row.currency)}</span></div>
      <div>通过：<span>{money(row.approved_amount, row.currency)}</span></div>
    </div> },
    { title: "付款情况", width: 190, render: (_, row) => row.payment_status == null && row.paid_amount == null && row.unpaid_amount == null
      ? expense ? "尚无可核对付款结果" : "付款结果未接入"
      : <div><div>{paymentStatusLabel(row.payment_status)}</div><div>已付：{money(row.paid_amount, row.currency)}</div><div className="ant-typography-secondary">未付：{money(row.unpaid_amount, row.currency)}</div></div> },
    ...(expense ? [{ title: "发票核验", width: 100, render: (_: unknown, row: FinanceApprovalRecord) => row.invoice_confirmed ? "已确认" : row.invoice_number ? "待确认" : "待核实" }] : []),
    { title: "同步状态", width: 120, render: (_, row) => <div>
      <Tag color={row.read_status === "READ" ? "green" : row.read_status === "FAILED" ? "orange" : "default"}>{readStatusLabels[row.read_status] || "待读取"}</Tag>
      {row.failure_reason && <Popover trigger="click" content={sourceDiagnostic(row.failure_reason)}>
        <Button size="small" type="link" aria-label="查看同步失败原因" onClick={event => event.stopPropagation()}>查看原因</Button>
      </Popover>}
    </div> },
    { title: "操作", width: 100, fixed: "right", render: (_, row) => <Button type="link" onClick={() => open(row.id)}>查看详情</Button> },
  ];
}
