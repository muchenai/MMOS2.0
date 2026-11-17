export const cashPurposes = [
  { value: "BUSINESS", label: "业务收付", direction: "both" },
  { value: "OTHER_INCOME", label: "其他实际收入", direction: "income" },
  { value: "INTEREST_INCOME", label: "利息收入", direction: "income" },
  { value: "COMPANY_LOAN_RECEIVED", label: "公司借入资金", direction: "income" },
  { value: "OTHER_EXPENSE", label: "其他实际支出", direction: "expense" },
  { value: "BANK_FEE", label: "银行手续费", direction: "expense" },
  { value: "SALARY", label: "工资实付", direction: "expense" },
  { value: "BONUS", label: "奖金实付", direction: "expense" },
  { value: "SOCIAL_INSURANCE", label: "社保等实付", direction: "expense" },
  { value: "EMPLOYEE_LOAN", label: "员工借款发放", direction: "expense" },
] as const;
export type CashPurpose = typeof cashPurposes[number]["value"];
const specialLabels: Record<string, string> = { UNCLASSIFIED: "未分类", REFUND: "实际退款", LOAN_REPAYMENT: "借款归还", COMPANY_LOAN_REPAID: "归还公司借款" };
export const cashPurposeLabel = (value?: string | null) => cashPurposes.find(item => item.value === value)?.label ?? specialLabels[value ?? ""] ?? "—";
