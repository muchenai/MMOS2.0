export const financeApprovalSections = [
  { type: "PROJECT_PAYMENT", slug: "project-payment", label: "项目付款" },
  { type: "EXPENSE_CLAIM", slug: "expense-claim", label: "费用报销" },
  { type: "CORPORATE_PAYMENT", slug: "corporate-payment", label: "对公付款" },
  { type: "LOAN_REQUEST", slug: "loan-request", label: "借款" },
] as const;
export type FinanceApprovalType = typeof financeApprovalSections[number]["type"];
export const financeApprovalBase = "/finance/approvals";
export const financeApprovalSectionPath = (type: string | null | undefined) => {
  const section = financeApprovalSections.find(section => section.type === type);
  return section ? `${financeApprovalBase}/${section.slug}` : financeApprovalBase;
};
export const financeApprovalSection = (path: string) => path === financeApprovalBase ? financeApprovalSections[0] : financeApprovalSections.find(section => path === `${financeApprovalBase}/${section.slug}`);
export const financeApprovalNavigationSection = (path: string) => financeApprovalSection(path) ?? financeApprovalSections.find(section => new RegExp(`^${financeApprovalBase}/${section.slug}/records/[1-9]\\d*$`).test(path));
export const readStatusLabels: Record<string, string> = { PENDING: "待读取", READ: "已读取", FAILED: "读取失败" };
export const hasProjectFields = (type: string | null | undefined) => type === "PROJECT_PAYMENT" || type === "EXPENSE_CLAIM";
export const paymentStatusLabel = (status: string | null | undefined, loan = false, expense = false) => {
  const labels: Record<string, string> = expense ? { UNPAID: "未结清", PARTIAL: "部分结清", PAID: "已结清", OVERPAID: "超额结算", UNKNOWN: "待核对" } : loan
    ? { UNPAID: "未放款", PARTIAL: "部分放款", PAID: "已放款", OVERPAID: "超额放款", UNKNOWN: "待核对" }
    : { UNPAID: "未付款", PARTIAL: "部分付款", PAID: "已付款", OVERPAID: "超额付款", UNKNOWN: "待核对" };
  return status ? labels[status] || "待核对" : "—";
};
export const conclusionLabels: Record<string, string> = { PENDING: "审批中", APPROVED: "审批通过", REJECTED: "审批拒绝", CANCELED: "已撤回", DELETED: "已删除", REVERTED: "审批已撤销" };
export const projectMatchLabels: Record<string, string> = { MATCHED: "已匹配", UNMATCHED: "未匹配", NOT_APPLICABLE: "不适用" };
export function sourceDiagnostic(reason: string | null | undefined) {
  const labels: Record<string, string> = {
    finance_approval_not_configured: "飞书审批读取尚未配置，请联系管理员。",
    finance_approval_rejected: "飞书审批接口拒绝访问，请核对财务应用的授权和可访问范围。",
    finance_approval_unavailable: "暂时无法读取飞书审批，请稍后重试。",
    finance_approval_source_invalid: "飞书审批单内容不完整或格式不符合要求，已保留此前成功读取的内容。",
    finance_approval_fields_unconfirmed: "飞书审批单字段对应关系尚未确认，请联系管理员。",
    finance_approval_source_unconfigured: "飞书审批读取尚未配置，请联系管理员。",
    finance_approval_observation_not_configured: "飞书审批推送尚未配置，请联系管理员。",
    finance_approval_queue_unavailable: "读取任务暂时无法提交，已保留此前读取的内容，请稍后重试。",
    finance_approval_read_unavailable: "读取任务暂不可用，请稍后重试。",
    finance_approval_read_exhausted: "自动重试已用尽，请核对原因后重新读取。",
    finance_approval_source_changed: "飞书审批读取配置已变更，请核对后重新读取。",
    finance_approval_event_conflict: "飞书审批推送的内容与已保存的审批单不一致，请核对。",
    finance_approval_amount_missing: "审批通过金额缺失，未将本次读取标为成功。",
    finance_approval_fields_invalid: "飞书审批单字段内容与已确认的对应关系不符。",
    finance_approval_currency_unconfirmed: "飞书审批单币种尚未确认。",
    finance_approval_attachment_unconfirmed: "飞书审批单附件格式尚未确认。",
    part_time_attachment_changed: "发佣附件已变更，请财务核对",
  };
  return labels[reason ?? ""] || reason || "未提供";
}

/** Cost errors are internal codes; finance sees what happened and whether the system keeps retrying. */
export function costErrorLabel(code: string | null | undefined) {
  const labels: Record<string, string> = {
    part_time_cost_unavailable: "成本归集暂未完成，系统会自动重试。",
    part_time_cost_exhausted: "成本归集多次失败，需人工核对。",
  };
  return labels[code ?? ""] ?? sourceDiagnostic(code);
}

export function costStatusLabel(status: string | null | undefined) {
  const labels: Record<string, string> = { PENDING: "待归集", SUCCEEDED: "已归集", FAILED: "归集失败" };
  return status ? labels[status] ?? status : "未知";
}
