import { PageState } from "@mmos/ui";
import { Alert, Button } from "antd";
import type { Capabilities } from "../projects/api";
import { canGroupFinanceApprovals, canViewFinanceApprovals } from "./access";
import { FinanceApprovalList } from "./FinanceApprovalList";
import { FinanceApprovalRecordPage } from "./FinanceApprovalRecordPage";
import { financeApprovalBase, financeApprovalSection } from "./presentation";

export default function FinanceApprovalsPage({ path, capabilities, navigate }: { path: string; capabilities: Capabilities; navigate: (path: string) => void }) {
  if (!canViewFinanceApprovals(capabilities)) return <PageState state="forbidden" />;
  const section = financeApprovalSection(path);
  const grouped = canGroupFinanceApprovals(capabilities);
  if (section) {
    if (!grouped && path !== financeApprovalBase) return <Alert type="info" showIcon title="当前权限不支持按审批类型分类查看。" action={<Button onClick={() => navigate(financeApprovalBase)}>查看财务审批</Button>} />;
    return <FinanceApprovalList key={grouped ? section.type : 'all'} section={grouped ? section : undefined} access={capabilities.finance_fields?.finance_approval} navigate={navigate} />;
  }
  const record = /^\/finance\/approvals\/(?:project-payment\/|expense-claim\/|corporate-payment\/|loan-request\/)?records\/([1-9]\d*)$/.exec(path);
  if (!record || !Number.isSafeInteger(Number(record[1]))) return <PageState state="forbidden" />;
  if (!grouped && path !== `${financeApprovalBase}/records/${record[1]}`) return <Alert type="info" showIcon title="当前权限不支持按审批类型分类查看。" action={<Button onClick={() => navigate(`${financeApprovalBase}/records/${record[1]}`)}>查看审批详情</Button>} />;
  return <FinanceApprovalRecordPage key={record[1]} path={path} recordId={Number(record[1])} capabilities={capabilities} navigate={navigate} />;
}
