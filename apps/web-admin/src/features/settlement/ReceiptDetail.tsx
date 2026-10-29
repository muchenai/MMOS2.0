import { Descriptions, Table, Tag, Typography } from "antd";
import type { Capabilities } from "../projects/api";
import { canUseObjectAction } from "../projects/permissions";
import { ReverseButton } from "./FinanceEditor";
import type { Receipt } from "./api";
const status = (value: string) => <Tag>{value === "POSTED" ? "已登记" : value === "REVERSED" ? "已冲销" : value}</Tag>;
export function ReceiptDetail({ receipt, capabilities, onChanged, onDenied }: { receipt: Receipt; capabilities?: Capabilities; onChanged: () => void; onDenied: (error: Error) => void }) {
  return <><Descriptions bordered column={{ xs: 1, md: 2 }} items={[
        { key: "project", label: "项目", children: receipt.project_name },
        { key: "reference", label: "流水号", children: receipt.reference },
        { key: "source", label: "来源", children: receipt.source_kind === "INTERNAL_TRANSFER" ? "内部转预收" : "银行到账" },
        { key: "date", label: "收款日期", children: receipt.received_on },
        { key: "amount", label: "原始金额", children: `${receipt.amount} ${receipt.currency}` },
        { key: "unallocated", label: "可用未分配", children: `${receipt.unallocated_amount} ${receipt.currency}` },
        { key: "status", label: "状态", children: status(receipt.status) },
        { key: "evidence", label: "凭证", children: receipt.evidence_url || "—" },
        { key: "reason", label: "冲销原因", children: receipt.reason || "—" },
        { key: "reversal", label: "冲销凭证", children: receipt.reversal_evidence_url || "—" },
      ]} /><Typography.Title level={5}>应收核销明细</Typography.Title><Table rowKey="id" pagination={false} size="small" dataSource={receipt.allocations} locale={{ emptyText: "暂无核销记录" }} columns={[{ title: "发票", dataIndex: "invoice_no" }, { title: "批次", dataIndex: "batch_title" }, { title: "核销金额（CNY）", dataIndex: "amount" }, { title: "状态", dataIndex: "status", render: status }, { title: "冲销原因", dataIndex: "reason" }, { title: "操作", render: (_, line) => canUseObjectAction(capabilities, "annotation.reverse_settlement_allocation", line.can_reverse) && <ReverseButton kind="allocation" allowed={canUseObjectAction(capabilities, "annotation.reverse_settlement_allocation", line.can_reverse)} id={line.id} version={line.version} onChanged={onChanged} onDenied={onDenied} /> }]} /></>;
}
