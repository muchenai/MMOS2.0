import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities, projectFixture } from "../../test/fixtures";
import BusinessPages from "../projects/BusinessPages";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => {
  get.mockReset();
  window.history.replaceState(null, "", "/?return_to=%2Finvoices");
});
it("uses the project-owned read flags for the embedded ledger despite global finance denial", async () => {
  get.mockImplementation(async (path: string) => ({ response: new Response(), data: path.endsWith("/projects/{project_id}") ? { ...projectFixture, project_id: 7, can_view_settlement_invoice: true } : { count: 1, items: [{ id: 9, amount: "80.00", allocations: [] }] } }));
  window.history.replaceState(null, "", "/projects/7/finance?finance_tab=invoices");
  render(<AppProviders><BusinessPages path="/projects/7/finance" userId={1} navigate={vi.fn()} capabilities={{ ...legacyCapabilities, finance_access: false, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.view_settlement_invoice": false } }} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/settlement/invoices", expect.objectContaining({ params: expect.objectContaining({ path: { project_id: 7 } }) })), { timeout: 5000 });
  expect(await screen.findByText("80.00")).toBeVisible();
});
it.each([
  ["invoices", "settlement/invoices/{invoice_id}"],
  ["receipts", "settlement/receipts/{receipt_id}"],
  ["requests", "billing-requests/{request_id}"],
  ["groups", "finance-groups/{group_id}"],
  ["applications", "billing-applications/{application_id}"],
])("keeps %s project detail available without the global financial flags", async (kind, suffix) => {
  get.mockResolvedValue({ response: new Response(), data: { id: 9, project_id: 7, version: 1, amount: "80.00", total_amount: "80.00", current_target_amount: "80.00", customer_name: "合成客户", project_name: "合成项目", invoice_no: "SYNTHETIC-INV", reference: "SYNTHETIC-RECEIPT", status: "PENDING", allocations: [], members: [], history: [], application_history: [], can_reverse: false, can_record_receipt: false, can_complete_zero: false, can_retry: false } });
  const navigate = vi.fn();
  render(<AppProviders><BusinessPages path={`/projects/7/finance/${kind}/9`} userId={1} navigate={navigate} capabilities={{ ...legacyCapabilities, finance_access: false, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true, "annotation.view_settlement_invoice": false, "annotation.view_settlement_receipt": false } }} /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith(`/api/v1/annotation-projects/projects/{project_id}/${suffix}`, expect.objectContaining({ params: { path: expect.objectContaining({ project_id: 7 }) } })), { timeout: 5000 });
  expect((await screen.findAllByText(/80.00/)).length).toBeGreaterThan(0);
  expect(screen.queryByRole("button", { name: "登记回款" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "冲销" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回项目财务" }));
  expect(navigate.mock.calls[0][0]).toMatch(/^\/projects\/7\/finance/);
});
it.each([
  ["invoices", undefined, "/projects/7/finance?finance_tab=invoices"],
  ["receipts", undefined, "/projects/7/finance?finance_tab=receipts"],
  ["invoices", "/projects/7/finance?finance_tab=invoices&invoice_page=2", "/projects/7/finance?finance_tab=invoices&invoice_page=2"],
  ["receipts", "/projects/8/finance?finance_tab=receipts", "/projects/7/finance?finance_tab=receipts"],
])("returns a project %s ledger detail to its tab (source %s)", async (kind, source, expected) => {
  get.mockResolvedValue({ response: new Response(), data: { id: 9, project_id: 7, version: 1, amount: "80.00", total_amount: "80.00", invoice_no: "SYNTHETIC-INV", reference: "SYNTHETIC-RECEIPT", allocations: [], history: [], can_reverse: false, can_record_receipt: false } });
  window.history.replaceState(null, "", `/projects/7/finance/${kind}/9${source ? `?return_to=${encodeURIComponent(source)}` : ""}`);
  const navigate = vi.fn();
  render(<AppProviders><BusinessPages path={`/projects/7/finance/${kind}/9`} userId={1} navigate={navigate} capabilities={{ ...legacyCapabilities, finance_access: false, permissions_mode: "GRANULAR", operations: { "annotation.view_project": true } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "返回项目财务" }, { timeout: 5000 }));
  expect(navigate).toHaveBeenCalledWith(expected);
});
