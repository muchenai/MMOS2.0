import { PageState } from "@mmos/ui";
import type { Capabilities } from "../projects/api";
import { canViewFinanceApprovals } from "./access";
import { FinanceApprovalList } from "./FinanceApprovalList";
import { FinanceApprovalRecordPage } from "./FinanceApprovalRecordPage";
import { financeApprovalSection } from "./presentation";

export default function FinanceApprovalsPage({ path, capabilities, navigate }: { path: string; capabilities: Capabilities; navigate: (path: string) => void }) {
  if (!canViewFinanceApprovals(capabilities)) return <PageState state="forbidden" />;
  const section = financeApprovalSection(path);
  if (section) return <FinanceApprovalList key={section.type} section={section} navigate={navigate} />;
  const record = /^\/finance\/approvals\/records\/([1-9]\d*)$/.exec(path);
  if (!record || !Number.isSafeInteger(Number(record[1]))) return <PageState state="forbidden" />;
  return <FinanceApprovalRecordPage key={record[1]} recordId={Number(record[1])} capabilities={capabilities} navigate={navigate} />;
}
