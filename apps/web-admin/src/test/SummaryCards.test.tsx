import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ScrollableListPage, SummaryCards, formatSummaryAmount } from "@mmos/ui";
import { AppProviders } from "../app/AppProviders";
import { ledgerSlot } from "../shared/finance/ledgerSlot";
import { SlottedScrollList } from "../shared/finance/scrollListSlots";

it("keeps count cards announced as quantities", () => {
  render(<SummaryCards items={[{ label: "待审批", value: 40 }, { label: "已通过", value: undefined }]} />);
  expect(screen.getByLabelText("待审批数量")).toHaveTextContent("40");
  expect(screen.getByLabelText("已通过数量")).toHaveTextContent("—");
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("shows exact grouped amounts with a unit, meaning and hint", () => {
  render(<SummaryCards items={[
    { label: "应收待收", value: "12345678901234.5", kind: "amount", unit: "元", hint: "其中逾期 1,200.00 元", hintStatus: "warning" },
    { label: "本月支出", value: "-0.10", kind: "amount", unit: "元", status: "negative" },
  ]} />);
  const receivable = screen.getByLabelText("应收待收");
  expect(receivable).toHaveTextContent("12,345,678,901,234.50元");
  expect(screen.getByText("其中逾期 1,200.00 元")).toHaveClass("commercial-stat-hint-warning");
  const expense = screen.getByLabelText("本月支出");
  expect(expense).toHaveTextContent("-0.10元");
  expect(expense.closest(".commercial-stat")).toHaveClass("commercial-stat-amount", "commercial-stat-negative");
});

it("explains a withheld value without showing a unit", () => {
  render(<SummaryCards items={[{ label: "待开票金额", value: null, kind: "amount", unit: "元", unavailable: "无权限" }]} />);
  expect(screen.getByLabelText("待开票金额").textContent).toBe("无权限");
});

it("makes a card with a click handler a keyboard-reachable button", () => {
  const open = vi.fn();
  render(<SummaryCards items={[{ label: "逾期金额", value: "88", kind: "amount", unit: "元", status: "warning", onClick: open }]} />);
  const button = screen.getByRole("button", { name: "逾期金额 88.00元" });
  expect(button).toHaveAttribute("type", "button");
  fireEvent.click(button);
  expect(open).toHaveBeenCalledOnce();
});

it("keeps cards that share a label distinct", () => {
  render(<SummaryCards items={[{ key: "a", label: "金额", value: 1 }, { key: "b", label: "金额", value: 2 }]} />);
  expect(screen.getAllByLabelText("金额数量").map(item => item.textContent)).toEqual(["1", "2"]);
});

it("formats only plain decimals and leaves other text untouched", () => {
  expect(formatSummaryAmount("1000")).toBe("1,000.00");
  expect(formatSummaryAmount("1234.567")).toBe("1,234.567");
  expect(formatSummaryAmount(0)).toBe("0.00");
  expect(formatSummaryAmount("待确认")).toBe("待确认");
});

it("places list totals between the tabs and the filters inside the list frame", () => {
  const view = render(<AppProviders><ScrollableListPage title="开票" tabs={[{ key: "matters", label: "开票申请" }]} activeKey="matters"
    summary={<SummaryCards items={[{ label: "待开票金额", value: "5", kind: "amount", unit: "元" }]} />} filters={<input aria-label="搜索台账" />}>
    <table />
  </ScrollableListPage></AppProviders>);
  const chrome = view.container.querySelector(".erp-scroll-list-chrome")!;
  const summary = within(chrome as HTMLElement).getByLabelText("待开票金额").closest(".erp-scroll-list-summary")!;
  expect(summary.compareDocumentPosition(screen.getByRole("tab", { name: "开票申请" })) & Node.DOCUMENT_POSITION_PRECEDING).toBeTruthy();
  expect(summary.compareDocumentPosition(screen.getByLabelText("搜索台账")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  view.rerender(<AppProviders><ScrollableListPage title="开票" tabs={[{ key: "matters", label: "开票申请" }]} activeKey="matters"><table /></ScrollableListPage></AppProviders>);
  expect(view.container.querySelector(".erp-scroll-list-summary")).not.toBeInTheDocument();
});

it("lets a child list portal its totals into the frame slot, or render them in place without a frame", () => {
  const cards = <SummaryCards items={[{ label: "本月回款", value: "10", kind: "amount", unit: "元" }]} />;
  const view = render(<AppProviders><SlottedScrollList title="回款" tabs={[{ key: "receipts", label: "回款记录" }]} activeKey="receipts"
    render={slots => <>{ledgerSlot(slots.summary, cards)}<table /></>} /></AppProviders>);
  const slot = screen.getByLabelText("本月回款").closest(".erp-scroll-list-summary")!;
  expect(view.container.querySelector(".erp-scroll-list-chrome")).toContainElement(slot as HTMLElement);
  view.rerender(<AppProviders><section aria-label="项目财务">{ledgerSlot(undefined, cards)}</section></AppProviders>);
  expect(within(screen.getByRole("region", { name: "项目财务" })).getByLabelText("本月回款")).toBeInTheDocument();
});
