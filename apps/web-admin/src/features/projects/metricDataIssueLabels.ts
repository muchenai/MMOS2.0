import { outputError } from "../output/presentation";

export const numericIssueLabels: Record<string, string> = {
  MISSING_COLUMN: "缺少对应列或字段映射",
  INVALID_NUMBER: "不是有效数字",
  REJECTED_NUMBER: "数字无效，该行未参与统计",
  REJECTED_PERSON_TYPE: "人员类型无效或身份冲突，保留的旧记录未参与本次统计",
  REJECTED_ROW: "该行未通过同步校验，未参与本次统计",
};

export function metricIssueLabel(reason: string): string {
  return numericIssueLabels[reason] || `数据异常（${reason}）`;
}

// A generic rejected row carries its sync row error separately; show that error's own wording.
export function metricIssueReason(issue: { reason: string; error_code?: string }): string {
  const label = metricIssueLabel(issue.reason);
  return issue.reason === "REJECTED_ROW" && issue.error_code ? `${label}：${outputError(issue.error_code)}` : label;
}
