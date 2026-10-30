import type { Schema } from "../projects/api";

export type CashAllocationValues = { target?: { value: string; label: string }; amount: string };

export function cashAllocationInputs(rows: CashAllocationValues[]): Schema["CashAllocationInput"][] {
  return rows.map(row => {
    const match = /^(RECEIVABLE|FINANCE_APPROVAL):([1-9]\d*)$/.exec(row.target?.value ?? "");
    if (!match || !Number.isSafeInteger(Number(match[2]))) throw new Error("请从候选业务中选择关联对象");
    return { [match[1] === "RECEIVABLE" ? "receivable_id" : "finance_approval_id"]: Number(match[2]), category: "", object_key: "", amount: row.amount };
  });
}
