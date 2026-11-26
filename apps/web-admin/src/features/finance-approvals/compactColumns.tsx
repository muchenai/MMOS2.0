import { Button, Popover, Tag, type TableProps } from "antd";
import type { FinanceApprovalRecord } from "./api";
import { conclusionLabels, paymentStatusLabel, readStatusLabels, sourceDiagnostic } from "./presentation";
import { canReadField } from "../../shared/finance/fieldAccess";

export const approvalMoney = (row: FinanceApprovalRecord, field: 'requested_amount' | 'approved_amount' | 'paid_amount' | 'unpaid_amount') => {
  if (!canReadField(row.field_access, field)) return "无权限";
  const value = row[field];
  return value == null ? "—" : `${value} ${canReadField(row.field_access, 'currency') ? row.currency ?? '—' : '（币种无权限）'}`;
};

export function compactApprovalColumns(expense: boolean, open: (id: number) => void): TableProps<FinanceApprovalRecord>["columns"] {
  return [
    { title: "飞书审批单号", dataIndex: "serial_number", width: 160, render: value => value || "—" },
    { title: "关联项目", width: 210, render: (_, row) => <div>
      <div>{canReadField(row.field_access, "project_name") ? row.project_name || (expense ? "项目待核对" : "见项目付款明细") : "无权限"}</div>
      <div className="ant-typography-secondary">{canReadField(row.field_access, "project_code") ? row.project_code : "无权限"}</div>
      {!canReadField(row.field_access, "project_match") ? <div>无权限</div> : row.project_match !== "MATCHED" && row.project_match !== "NOT_APPLICABLE" && (canReadField(row.field_access, "match_reason") ? <Popover trigger="click" content={row.match_reason || "项目尚未唯一匹配，请查看申请明细核对。"}>
        <Button size="small" type="link" aria-label="查看项目匹配原因" onClick={event => event.stopPropagation()}>项目待核对</Button>
      </Popover> : <div>匹配原因：无权限</div>)}
    </div> },
    { title: expense ? "报销事由" : "付款事由", dataIndex: "reason", ellipsis: true, width: 220, render: value => value || "—" },
    { title: "审批状态", width: 100, dataIndex: "conclusion", render: value => conclusionLabels[value] || "待核对" },
    { title: "审批金额", width: 190, align: "right", render: (_, row) => <div>
      <div>申请：<span>{approvalMoney(row, "requested_amount")}</span></div>
      <div>通过：<span>{approvalMoney(row, "approved_amount")}</span></div>
    </div> },
    { title: expense ? "结算情况" : "付款情况", width: 190, align: "right", render: (_, row) => ["payment_status", "paid_amount", "unpaid_amount"].every(key => canReadField(row.field_access, key)) && row.payment_status == null && row.paid_amount == null && row.unpaid_amount == null
      ? expense ? "尚无可核对付款结果" : "付款结果未接入"
      : <div><div>{canReadField(row.field_access, "payment_status") ? paymentStatusLabel(row.payment_status, false, expense) : "无权限"}</div><div>已付：{approvalMoney(row, "paid_amount")}</div><div className="ant-typography-secondary">{expense ? "待结算：" : "未付："}{approvalMoney(row, "unpaid_amount")}</div></div> },
    ...(expense ? [{ title: "发票核验", width: 100, render: (_: unknown, row: FinanceApprovalRecord) => !canReadField(row.field_access, "invoice_confirmed") ? "无权限" : row.invoice_confirmed ? "已确认" : !canReadField(row.field_access, "invoice_number") ? "无权限" : row.invoice_number ? "待确认" : "待核实" }] : []),
    { title: "同步状态", width: 120, render: (_, row) => <div>
      <Tag color={row.read_status === "READ" ? "green" : row.read_status === "FAILED" ? "orange" : "default"}>{readStatusLabels[row.read_status] || "待读取"}</Tag>
      {row.failure_reason && <Popover trigger="click" content={sourceDiagnostic(row.failure_reason)}>
        <Button size="small" type="link" aria-label="查看同步失败原因" onClick={event => event.stopPropagation()}>查看原因</Button>
      </Popover>}
    </div> },
    { title: "操作", width: 100, fixed: "right", render: (_, row) => <Button type="link" onClick={() => open(row.id)}>查看详情</Button> },
  ];
}
