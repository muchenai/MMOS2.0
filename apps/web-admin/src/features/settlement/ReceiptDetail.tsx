import { financeItems } from "../../shared/finance/financeItems";
import { financeTable } from "../../shared/finance/FinanceTable";
import { useProjectFinancialRead } from "../../shared/finance/projectFinancialContext";
import { canUseObjectAction } from "../projects/permissions";
import { ReverseButton } from "./ReverseButton";
import { allocationReversalFacts } from "./reversalFacts";
import { financeAllowed, projectFinancialResponse } from "../../shared/finance/fieldAccess";
const Table = financeTable("receipt");
import { Descriptions, Tag, Typography } from "antd";
import type { Capabilities } from "../projects/api";
import type { Receipt } from "./api";
const status = (value: string | null | undefined) => <Tag>{value === "POSTED" ? "已登记" : value === "REVERSED" ? "已冲销" : value}</Tag>;
export function ReceiptDetail({ receipt: sourceReceipt, capabilities, onChanged, onDenied }: { receipt: Receipt; capabilities?: Capabilities; onChanged: () => void; onDenied: (error: Error) => void }) {
  const projectRead = useProjectFinancialRead();
  const receipt = projectRead ? sourceReceipt : projectFinancialResponse("receipt", sourceReceipt);
  const canRelease = !projectRead && (!!receipt.cash_entry_id || receipt.source_kind === "INTERNAL_TRANSFER") && financeAllowed(capabilities)
    && canUseObjectAction(capabilities, "annotation.allocate_cash_entry", true)
    && canUseObjectAction(capabilities, "annotation.reverse_settlement_allocation", true);
  return <><Descriptions bordered column={{ xs: 1, md: 2 }} items={financeItems(receipt.field_access, { project: "project_name", reference: "reference", source: "source_kind", date: "received_on", amount: "amount", cashAmount: "cash_amount", unallocated: "unallocated_amount", status: "status", evidence: "evidence_url", reason: "reason", reversal: "reversal_evidence_url" }, [
        { key: "project", label: "项目", children: receipt.project_name },
        { key: "reference", label: "流水号", children: receipt.reference },
        { key: "source", label: "来源", children: receipt.source_kind === "INTERNAL_TRANSFER" ? "内部转预收" : "银行到账" },
        { key: "date", label: "回款日期", children: receipt.received_on },
        { key: "amount", label: "本项目金额", children: `${receipt.amount} ${receipt.currency}` },
        { key: "cash", label: "关联日记账", children: receipt.cash_entry_id ? `#${receipt.cash_entry_id}` : receipt.source_kind === "INTERNAL_TRANSFER" ? "—" : "历史独立记录，尚未建立资金对应关系" },
        ...(receipt.cash_entry_id ? [{ key: "cashAmount", label: "同笔日记账实际收入", children: receipt.cash_amount == null ? "—" : `${receipt.cash_amount} ${receipt.currency}` }] : []),
        { key: "unallocated", label: "历史未分配", children: `${receipt.unallocated_amount} ${receipt.currency}` },
        { key: "status", label: "状态", children: status(receipt.status) },
        { key: "evidence", label: "凭证", children: receipt.evidence_url || "—" },
        { key: "reason", label: "冲销原因", children: receipt.reason || "—" },
        { key: "reversal", label: "冲销凭证", children: receipt.reversal_evidence_url || "—" },
      ], projectRead)} /><Typography.Title level={5}>应收核销明细</Typography.Title><Table rowKey="id" pagination={false} size="small" dataSource={receipt.allocations} locale={{ emptyText: "暂无核销记录" }} columns={[{ title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "核销金额（元）", dataIndex: "amount" }, { title: "状态", dataIndex: "status", render: status }, { title: "历史冲销原因", dataIndex: "reason" },
        ...(canRelease && receipt.allocations.some(line => line.can_reverse) ? [{
          title: "操作",
          render: (_: unknown, line: Receipt["allocations"][number]) => <ReverseButton kind="allocation" internalTransfer={receipt.source_kind === "INTERNAL_TRANSFER"} allowed={line.can_reverse} id={line.id} version={line.version} facts={allocationReversalFacts(line, receipt)} onChanged={onChanged} onDenied={onDenied} />,
        }] : []),
      ]} /></>;
}
