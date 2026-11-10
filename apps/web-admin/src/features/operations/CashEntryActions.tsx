import { useEffect, useState } from "react";
import { Button, Space } from "antd";
import type { CashEntry } from "./cashApi";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { CashRefundDialog } from "./CashRefundDialog";
import { CashHistoryReviewDialog } from "./CashHistoryReviewDialog";
import { CashCorrectionDialog } from "./CashCorrectionDialog";

export type CashActionProps = { entry: CashEntry; onChanged: () => void; onDenied: (error: Error) => void };
export function CashEntryActions({ entry, onChanged, onDenied }: CashActionProps) {
  const [selection, setSelection] = useState<{ action: "REFUND" | "LOAN_REPAYMENT" | "CORRECT" | "REVIEW"; snapshot: CashEntry }>();
  const action = selection?.action;
  const setAction = (value?: "REFUND" | "LOAN_REPAYMENT" | "CORRECT" | "REVIEW") => setSelection(value ? { action: value, snapshot: entry } : undefined);
  useEffect(() => {
    const close = () => setSelection(undefined);
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, close);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, close);
  }, []);
  const close = () => setAction(undefined);
  const saved = () => { close(); onChanged(); };
  const props = { entry: selection?.snapshot ?? entry, onSaved: saved, onClose: close, onDenied };
  return <>
    <Space wrap style={{ marginBottom: 16 }}>
      {entry.can_refund && <Button onClick={() => setAction("REFUND")}>登记实际退款</Button>}
      {entry.can_repay && <Button onClick={() => setAction("LOAN_REPAYMENT")}>登记借款归还</Button>}
      {entry.can_correct && <Button onClick={() => setAction("CORRECT")}>更正流水</Button>}
      {entry.can_review_history && <Button onClick={() => setAction("REVIEW")}>核对历史流水</Button>}
    </Space>
    {action === "REFUND" && entry.can_refund && <CashRefundDialog {...props} kind="REFUND" />}
    {action === "LOAN_REPAYMENT" && entry.can_repay && <CashRefundDialog {...props} kind="LOAN_REPAYMENT" />}
    {action === "CORRECT" && entry.can_correct && <CashCorrectionDialog {...props} />}
    {action === "REVIEW" && entry.can_review_history && <CashHistoryReviewDialog {...props} />}
  </>;
}
export type CashActionDialogProps = { entry: CashEntry; onSaved: () => void; onClose: () => void; onDenied: (error: Error) => void };
