import { Descriptions, Typography } from "antd";
import { financeItems } from "../../shared/finance/financeItems";
import type { FinanceApprovalDetail } from "./api";
import { SourceApplication } from "./SourceApplication";
import { formatDateTime } from "../../shared/presentation/dateTime";
import { conclusionLabels, costStatusLabel, financeApprovalSections, hasProjectFields, paymentStatusLabel, projectMatchLabels, readStatusLabels } from "./presentation";

export function ApprovalDetailSections({ row, technical = false }: { row: FinanceApprovalDetail; technical?: boolean }) {
  const loan = row.approval_type === "LOAN_REQUEST";
  const items = financeItems(row.field_access, { reason_summary: "reason", type: "approval_type", instance: "serial_number", requested: "requested_amount", conclusion: "conclusion", amount: "approved_amount", project: "project_name", code: "project_code", match: "project_match", reason: "match_reason", invoice: "invoice_number", invoiceConfirmed: "invoice_confirmed", repaid: "paid_amount", offset: "paid_amount", outstanding: "paid_amount", paid: "paid_amount", unpaid: "unpaid_amount", payment: "payment_status", difference: "payment_difference", cost: "cost_status" }, [
        { key: "reason_summary", label: "申请事由", children: row.reason || (typeof row.application.reason === "string" ? row.application.reason : "—") },
        { key: "id", label: "记录编号", children: row.id }, { key: "type", label: "审批类型", children: financeApprovalSections.find(section => section.type === row.approval_type)?.label || row.approval_type },
        { key: "instance", label: "飞书审批单号", children: row.serial_number || (typeof row.application.serial_number === "string" ? row.application.serial_number : "—") },
        { key: "requested", label: loan ? "申请借款金额" : "申请金额", children: (row.requested_amount ?? row.application.requested_amount) == null ? "—" : `${row.requested_amount ?? row.application.requested_amount} ${row.currency}` },
        { key: "conclusion", label: "审批结论", children: conclusionLabels[row.conclusion ?? ""] || row.conclusion || "未提供" }, { key: "amount", label: "审批通过金额", children: row.approved_amount == null ? "未提供" : `${row.approved_amount} ${row.currency}` },
        { key: "project", label: "项目名称", children: row.project_name || "未匹配" }, { key: "code", label: "项目编号", children: row.project_code || "未提供" },
        { key: "match", label: "项目匹配结果", children: projectMatchLabels[row.project_match ?? ""] || row.project_match || "待核对" }, { key: "reason", label: "匹配说明", children: row.match_reason || "—" },
        { key: "read", label: "读取状态", children: readStatusLabels[row.read_status] || "待读取" }, { key: "attempt", label: "最近读取时间", children: formatDateTime(row.last_attempt_at) },
        { key: "success", label: "最后成功读取时间", children: formatDateTime(row.last_success_at) }, { key: "updated", label: "记录更新时间", children: formatDateTime(row.updated_at) },
        { key: "invoice", label: "报销发票号码", children: row.invoice_number || "未提供" }, { key: "invoiceConfirmed", label: "发票确认", children: row.invoice_confirmed ? "已确认" : "未确认" },
        { key: "paid", label: loan ? "已放款金额" : "已付金额", children: row.paid_amount == null ? "尚无可核对付款结果" : `${row.paid_amount} ${row.currency}` },
        ...(loan ? [
          { key: "repaid", label: "已还款金额", children: row.repaid_amount == null ? "—" : `${row.repaid_amount} ${row.currency}` },
          { key: "offset", label: "抵扣金额", children: row.offset_amount == null ? "—" : `${row.offset_amount} ${row.currency}` },
          { key: "outstanding", label: "未结清金额", children: row.outstanding_amount == null ? "—" : `${row.outstanding_amount} ${row.currency}` },
        ] : []),
        { key: "unpaid", label: loan ? "待放款金额" : row.approval_type === "EXPENSE_CLAIM" ? "待结算金额" : "未付金额", children: row.unpaid_amount == null ? "尚无可核对付款结果" : `${row.unpaid_amount} ${row.currency}` },
        { key: "payment", label: loan ? "放款状态" : row.approval_type === "EXPENSE_CLAIM" ? "结算状态" : "付款状态", children: paymentStatusLabel(row.payment_status, loan, row.approval_type === "EXPENSE_CLAIM") },
        { key: "difference", label: loan ? "放款差额（实放－审批）" : "付款差额（实付－审批）", children: row.payment_difference == null ? "尚无可核对付款结果" : `${row.payment_difference} ${row.currency}` },
        { key: "cost", label: "成本归集", children: costStatusLabel(row.cost_status) },
      ])?.filter(item => (hasProjectFields(row.approval_type) || !["project", "code", "match", "reason", "cost"].includes(String(item.key))) && (row.approval_type === "EXPENSE_CLAIM" || !["invoice", "invoiceConfirmed"].includes(String(item.key)))) ?? [];
  const technicalKeys = ["id", "read", "attempt", "success", "updated"];
  if (technical) return <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={items.filter(item => technicalKeys.includes(String(item.key)))} />;
  const groups = [
    { title: "审批概况", keys: ["type", "instance", "reason_summary", "requested", "conclusion", "amount"] },
    { title: "项目关联", keys: ["project", "code", "match", "reason", "cost"] },
    { title: loan ? "放款情况" : "付款情况", keys: ["paid", "repaid", "offset", "outstanding", "unpaid", "payment", "difference"] },
    { title: "发票核验", keys: ["invoice", "invoiceConfirmed"] },
  ];
  return <>{groups.map(group => {
    const paymentDetails = group.title === "项目关联" && row.approval_type === "PROJECT_PAYMENT" && Array.isArray(row.application.payment_details) && row.application.payment_details.length > 0;
    const fields = items.filter(item => group.keys.includes(String(item.key)) && !(paymentDetails && ["project", "code"].includes(String(item.key))));
    return fields.length ? <section key={group.title} aria-label={group.title}>
      <Typography.Title level={4}>{group.title}</Typography.Title>
      {paymentDetails && <SourceApplication application={{ payment_details: row.application.payment_details }} />}
      <Descriptions bordered size="small" column={{ xs: 1, md: 2 }} items={fields} />
    </section> : null;
  })}</>;
}
