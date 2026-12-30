import { fullFinanceAccess } from "../../test/financeFixtures";
import { render, screen, within } from "@testing-library/react";
import { expect, it } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CashAllocationTable } from "./CashAllocationTable";

const invoice = {
  field_access: fullFinanceAccess("cash"),
  id: "allocation-1", category: "INVOICE", object_key: "receivable/2", amount: "4000.00", receivable_id: 2,
  business: { field_access: fullFinanceAccess("cash"), kind: "INVOICE" as const, label: "DEMO-INV-1030-10000", detail_path: "/invoices/2", project_name: "【演示】来源项目A", project_code: "DEMO-A", acceptance_no: "DM1030C01A", approval_type: "" },
};

it("shows the invoice, project and acceptance as readable facts with a safe new-page link", () => {
  render(<AppProviders><CashAllocationTable rows={[invoice]} /></AppProviders>);
  expect(screen.getByText("发票应收")).toBeInTheDocument();
  expect(screen.getByText("【演示】来源项目A （DEMO-A）")).toBeInTheDocument();
  expect(screen.getByText("验收 DM1030C01A")).toBeInTheDocument();
  expect(screen.getByText("4,000.00")).toBeInTheDocument();
  const link = screen.getByRole("link", { name: "DEMO-INV-1030-10000（新页打开）" });
  expect(link).toHaveAttribute("href", "/invoices/2");
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("rel", "noopener noreferrer");
  expect(screen.queryByText("INVOICE")).not.toBeInTheDocument();
  expect(screen.queryByText("receivable/2")).not.toBeInTheDocument();
});

it.each([
  ["EXPENSE_CLAIM", "费用报销"],
  ["CORPORATE_PAYMENT", "对公付款"],
  ["LOAN_REQUEST", "借款申请"],
])("names %s in Chinese and links to its approval details", (approvalType, label) => {
  render(<AppProviders><CashAllocationTable rows={[{
    field_access: fullFinanceAccess("cash"), id: "approval-allocation", category: approvalType, object_key: "finance-approval/3", amount: "100.00", finance_approval_id: 3,
    business: { field_access: fullFinanceAccess("cash"), kind: "FINANCE_APPROVAL", label: "DEMO-APPROVAL-3", detail_path: "/finance/approvals/records/3", approval_type: approvalType, project_name: "", project_code: "", acceptance_no: "" },
  }]} /></AppProviders>);
  expect(screen.getByText(label)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "DEMO-APPROVAL-3（新页打开）" })).toHaveAttribute("href", "/finance/approvals/records/3");
  expect(screen.queryByText(approvalType)).not.toBeInTheDocument();
  expect(screen.queryByText("finance-approval/3")).not.toBeInTheDocument();
});

it("does not guess or expose unavailable source details from typed internal IDs", () => {
  render(<AppProviders><CashAllocationTable rows={[{ ...invoice, business: null }]} /></AppProviders>);
  expect(screen.getByText("关联业务暂不可查看")).toBeInTheDocument();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
  expect(screen.queryByText("DEMO-INV-1030-10000")).not.toBeInTheDocument();
  expect(screen.queryByText("receivable/2")).not.toBeInTheDocument();
  expect(screen.getByText("4,000.00")).toBeInTheDocument();
});

it("keeps human historical notes without inventing a current business association", () => {
  render(<AppProviders><CashAllocationTable label="历史业务分配" rows={[
    { field_access: fullFinanceAccess("cash"), id: "human", category: "旧项目费用", object_key: "原人工台账备注", amount: "12.00" },
    { field_access: fullFinanceAccess("cash"), id: "technical", category: "LEGACY", object_key: "receivable/99", amount: "13.00" },
  ]} /></AppProviders>);
  const history = screen.getByRole("region", { name: "历史业务分配" });
  expect(within(history).getByText("旧项目费用")).toBeInTheDocument();
  expect(within(history).getByText("原人工台账备注")).toBeInTheDocument();
  expect(within(history).getByText("历史关联资料待核对")).toBeInTheDocument();
  expect(within(history).queryByText("receivable/99")).not.toBeInTheDocument();
  expect(within(history).queryByRole("link")).not.toBeInTheDocument();
});

it.each([
  "https://example.invalid/invoices/2", "//example.invalid/invoices/2", "javascript:alert(1)",
  "/invoices/2?redirect=https://example.invalid", "/finance/approvals/records/2", "/invoices/0",
])("does not turn an unexpected invoice destination into a link: %s", path => {
  render(<AppProviders><CashAllocationTable rows={[{ ...invoice, business: { ...invoice.business, detail_path: path } }]} /></AppProviders>);
  expect(screen.getByText("DEMO-INV-1030-10000")).toBeInTheDocument();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});
