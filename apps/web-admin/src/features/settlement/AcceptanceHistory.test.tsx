import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";
import { AcceptanceHistory } from "./AcceptanceHistory";
import { AppProviders } from "../../app/AppProviders";

it("retains repeated submissions with their actual operators and review reasons", () => {
  render(<AcceptanceHistory revisions={[
    { id: 1, action: "SUBMIT", reason: "", recorded_by_id: 8, recorded_by_name: "张三", recorded_at: "2026-10-26T08:00:00Z", before: {}, after: {} },
    { id: 2, action: "REJECT", reason: "请补充验收资料", recorded_by_id: 9, recorded_by_name: "李四", recorded_at: "2026-10-26T09:00:00Z", before: {}, after: {} },
    { id: 3, action: "SUBMIT", reason: "已补充", recorded_by_id: 8, recorded_by_name: "张三", recorded_at: "2026-10-26T10:00:00Z", before: {}, after: {} },
  ]} />);
  expect(screen.getAllByText("提交验收")).toHaveLength(2);
  expect(screen.getAllByText("张三")).toHaveLength(2);
  expect(screen.getByText("李四")).toBeVisible();
  expect(screen.getByText("请补充验收资料")).toBeVisible();
  expect(screen.queryByText("审核通过")).not.toBeInTheDocument();
});

it("does not invent a system operator when a historical name is missing", () => {
  render(<AcceptanceHistory revisions={[{ id: 1, action: "SUBMIT", reason: "", recorded_by_id: 8, recorded_by_name: "", recorded_at: "2026-10-26T08:00:00Z", before: {}, after: {} }]} />);
  expect(screen.getByText("未知")).toBeVisible();
  expect(screen.queryByText("系统")).not.toBeInTheDocument();
});

it("preserves the recorded handoff operator without inventing a system identity", () => {
  render(<AcceptanceHistory revisions={[{ id: 1, action: "HANDOFF", reason: "", recorded_by_id: 8, recorded_by_name: "王五", recorded_at: "2026-10-26T08:00:00Z", before: {}, after: {} }]} />);
  expect(screen.queryByText("系统")).not.toBeInTheDocument();
  expect(screen.getByText("王五")).toBeVisible();
  expect(screen.getByText("财务交接完成")).toBeVisible();
});

it("shows an empty state without fabricating workflow steps", () => {
  render(<AppProviders><AcceptanceHistory revisions={[]} /></AppProviders>);
  expect(screen.getByText("暂无数据", { selector: ".ant-empty-description" })).toBeVisible();
});

it("keeps the adjusted period and approval reason together in the history", () => {
  render(<AcceptanceHistory revisions={[{
    id: 1, action: "APPROVE", reason: "按凭证调整", recorded_by_id: 8, recorded_by_name: "审核员",
    recorded_at: "2026-10-26T08:00:00Z",
    before: { period_start: "2026-10-01", period_end: "2026-10-05" },
    after: { period_start: "2026-10-02", period_end: "2026-10-05" },
  }]} />);
  expect(screen.getByText("2026-10-01 至 2026-10-05 → 2026-10-02 至 2026-10-05")).toBeVisible();
  expect(screen.getByText("按凭证调整")).toBeVisible();
});

it("formats tax confirm and correction snapshots including optional exclusive tax amount", () => {
  render(<AppProviders><AcceptanceHistory revisions={[
    {
      id: 1,
      action: "TAX_CONFIRM",
      reason: "",
      recorded_by_id: 8,
      recorded_by_name: "审核员",
      recorded_at: "2026-10-26T08:00:00Z",
      before: { tax_basis: null, tax_amount: null },
      after: { tax_basis: "EXCLUSIVE", tax_amount: "6000.00" },
    },
    {
      id: 2,
      action: "TAX_CORRECT",
      reason: "核对原单调整",
      recorded_by_id: 9,
      recorded_by_name: "复核员",
      recorded_at: "2026-10-26T09:00:00Z",
      before: { tax_basis: "EXCLUSIVE", tax_amount: null },
      after: { tax_basis: "INCLUSIVE", tax_amount: "6000.00" },
    },
  ]} /></AppProviders>);
  expect(screen.getByText("待确认 → 原单不含税，税额 6000.00 元")).toBeVisible();
  expect(screen.getByText("原单不含税 → 原单含税，税额 6000.00 元")).toBeVisible();
  expect(screen.getByText("核对原单调整")).toBeVisible();
});
