import { afterEach, expect, it } from "vitest";
import { financePage, financeReturnTo, updateFinanceQuery, withFinanceReturnTo } from "./financeNavigation";
import { activeNavigationKey } from "../../app/router";

afterEach(() => window.history.replaceState(null, "", "/"));
it("returns a finance task to the expressly allowed inbox with its filters", () => {
  const source = "/todos?todo_category=INVOICE&invoice_todo_page=2&invoice_todo_search=P7";
  const detail = withFinanceReturnTo("/finance-groups/7", source);
  window.history.replaceState(null, "", detail);
  expect(financeReturnTo("/invoices", ["/invoices", "/todos"])).toBe(source);
  expect(financeReturnTo("/invoices")).toBe("/invoices");
});
it("retains the source list query in a copyable detail URL", () => {
  window.history.replaceState(null, "", "/invoices?invoice_tab=invoices&invoice_page=3&invoice_search=INV");
  const detail = new URL(withFinanceReturnTo("/invoices/91"), window.location.origin);
  expect(detail.pathname).toBe("/invoices/91");
  expect(detail.searchParams.get("return_to")).toBe("/invoices?invoice_tab=invoices&invoice_page=3&invoice_search=INV");
  window.history.replaceState(null, "", detail.pathname + detail.search);
  expect(financeReturnTo("/invoices?invoice_tab=invoices")).toBe("/invoices?invoice_tab=invoices&invoice_page=3&invoice_search=INV");
});
it.each(["https://example.com/receipts", "//example.com/receipts", "/permissions", "/receipts/5", "/receipts/../permissions", "/invoices\\evil", "/finance/customers"])("rejects an unrelated or external back target %s", target => {
  window.history.replaceState(null, "", `/receipts/5?return_to=${encodeURIComponent(target)}`);
  expect(financeReturnTo("/receipts?receipt_tab=receipts")).toBe("/receipts?receipt_tab=receipts");
});
it("does not invent browser history for a direct URL", () => {
  window.history.replaceState(null, "", "/invoices/91");
  expect(financeReturnTo("/invoices?invoice_tab=invoices")).toBe("/invoices?invoice_tab=invoices");
  expect(withFinanceReturnTo("/invoices/92")).toBe("/invoices/92");
});
it("returns project-scoped records to the explicitly allowed project finance view", () => {
  window.history.replaceState(null, "", "/invoices/5?return_to=" + encodeURIComponent("/projects/7/finance?finance_tab=invoices&invoice_page=2"));
  expect(financeReturnTo("/invoices", ["/projects/7/finance"])).toBe("/projects/7/finance?finance_tab=invoices&invoice_page=2");
});
it.each(["0", "-1", "NaN", "1.5", "100000", "3e2"])("normalizes invalid pagination %s", page => {
  window.history.replaceState(null, "", `/receipts?receipt_page=${page}`);
  expect(financePage("receipt_page")).toBe(1);
});
it("updates only owned filters while preserving tab and unrelated query state", () => {
  window.history.replaceState(null, "", "/receipts?receipt_tab=receipts&receipt_search=old&approval_page=2");
  updateFinanceQuery({ receipt_search: "new", receipt_page: 3 });
  const params = new URLSearchParams(window.location.search);
  expect(params.get("receipt_tab")).toBe("receipts");
  expect(params.get("receipt_search")).toBe("new");
  expect(params.get("receipt_page")).toBe("3");
  expect(params.get("approval_page")).toBe("2");
});
it("returns a PMO billing detail to the arrangement tab it was opened from", () => {
  window.history.replaceState(null, "", "/billing-applications?billing_tab=candidates");
  const detail = withFinanceReturnTo("/billing-applications/9");
  expect(new URL(detail, window.location.origin).searchParams.get("return_to")).toBe("/billing-applications?billing_tab=candidates");
  window.history.replaceState(null, "", detail);
  expect(financeReturnTo("/billing-applications?billing_tab=applications", ["/billing-applications"])).toBe("/billing-applications?billing_tab=candidates");
});
it.each([["/billing-applications/9", "/billing-applications"],["/finance/billing-applications/9", "/invoices"], ["/invoices/1", "/invoices"], ["/invoices/requests/1", "/invoices"], ["/finance-groups/2", "/invoices"], ["/receipts/3", "/receipts"]])("keeps %s in its parent navigation section", (path, expected) => {
  expect(activeNavigationKey(path)).toBe(expected);
});
