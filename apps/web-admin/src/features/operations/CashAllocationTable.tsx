const Table = financeTable("cash");
import { financeTable } from "../../shared/finance/FinanceTable";
import { ExportOutlined } from "@ant-design/icons";
import type { ReactNode } from "react";
import { Tag, Typography } from "antd";
import type { CashEntry } from "./cashApi";
import { formatCashDisplay } from "./cashDisplay";
import "./cash.css";

type Allocation = CashEntry["allocations"][number];
type Business = NonNullable<Allocation["business"]>;

const types = new Map([
  ["INVOICE", "发票应收"],
  ["EXPENSE_CLAIM", "费用报销"],
  ["CORPORATE_PAYMENT", "对公付款"],
  ["LOAN_REQUEST", "借款申请"],
  ["PROJECT_PAYMENT", "项目付款"],
]);

function allocationType(row: Allocation): string {
  if (row.business?.kind === "INVOICE" || row.receivable_id) return "发票应收";
  if (row.business?.kind === "FINANCE_APPROVAL" || row.finance_approval_id) {
    return types.get(row.business?.approval_type ?? row.category ?? "") ?? "财务审批";
  }
  return types.get(row.category ?? "") ?? (/\p{Script=Han}/u.test(row.category ?? "") ? row.category! : "历史关联");
}

function detailPath(business: Business): string | undefined {
  const pattern = business.kind === "INVOICE"
    ? /^\/invoices\/[1-9]\d*$/
    : /^\/finance\/approvals\/records\/[1-9]\d*$/;
  return business.detail_path && pattern.test(business.detail_path) ? business.detail_path : undefined;
}

function historicalLabel(value: string | null | undefined): string {
  if (value && /\p{Script=Han}/u.test(value) && !/^(?:receivable|finance-approval|invoice|project|payroll|approval)(?:[/:#-]|$)|:\/\//i.test(value)) return value;
  return "历史关联资料待核对";
}

function BusinessDocument({ row }: { row: Allocation }) {
  const business = row.business;
  if (!business?.label?.trim()) {
    return <Typography.Text type="secondary">{row.receivable_id || row.finance_approval_id ? "关联业务暂不可查看" : historicalLabel(row.object_key)}</Typography.Text>;
  }
  const path = detailPath(business);
  const project = [business.project_name, business.project_code ? `（${business.project_code}）` : ""].filter(Boolean).join(" ");
  return <div className="cash-business-document">
    {path ? <a href={path} target="_blank" rel="noopener noreferrer" title="在新页查看关联单据" aria-label={`${business.label}（新页打开）`}>{business.label}<ExportOutlined aria-hidden /></a> : <Typography.Text>{business.label}</Typography.Text>}
    {project && <Typography.Text type="secondary">{project}</Typography.Text>}
    {business.acceptance_no && <Typography.Text type="secondary">验收 {business.acceptance_no}</Typography.Text>}
  </div>;
}

export function CashAllocationTable({ rows, label = "业务分配", reversed = false, actions }: { rows: Allocation[]; label?: string; reversed?: boolean; actions?: (row: Allocation) => ReactNode }) {
  return <section aria-label={label}>
    <Table<Allocation> rowKey="id" size="small" pagination={false} dataSource={rows} scroll={{ x: 680 }} columns={[
      { title: "业务类型", width: reversed ? 180 : 130, render: (_, row) => <>{allocationType(row)} {reversed && <Tag>已冲销</Tag>}</> },
      { title: "关联单据", render: (_, row) => <BusinessDocument row={row} /> },
      { title: "分配金额（元）", dataIndex: "amount", align: "right", width: 150, render: formatCashDisplay },
      ...(actions ? [{ title: "操作", render: (_: unknown, row: Allocation) => actions(row) }] : []),
    ]} />
  </section>;
}
