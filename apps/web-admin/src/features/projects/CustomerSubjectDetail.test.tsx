import { withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities } from "../../test/fixtures";
import { CustomerDetail } from "./CustomerDetail";

const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch } }));

it("edits only unified customer fields and exposes company maintenance separately", async () => {
  const customer = withFinanceFields({ customer_id: 7, customer_code: "KH7", customer_name: "统一客户", customer_full_name: "历史全称", taxpayer_id: "HISTORICAL-TAX", project_prefix: "C0007", status: "ACTIVE", requires_quotation_signing: true, version: 1, created_at: "2026-11-03T02:30:00Z" }, "customer");
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("customer-companies") ? { count: 0, items: [] } : customer, response: new Response() }));
  patch.mockResolvedValue({ data: customer, response: new Response() });
  render(<AppProviders><CustomerDetail id={7} navigate={vi.fn()} capabilities={{ ...legacyCapabilities, manage_customers: true }} /></AppProviders>);
  await screen.findByRole("heading", { name: "统一客户" });
  expect(screen.queryByText("HISTORICAL-TAX")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "编辑客户信息" }));
  expect(screen.queryByLabelText("状态")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("客户全称")).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "新名称" } });
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/annotation-projects/customers/{customer_id}", expect.objectContaining({ body: { customer_name: "新名称", version: 1 } })));
  // Saving reloads the customer; wait for the tabs to return instead of racing the refresh.
  fireEvent.click(await screen.findByRole("tab", { name: "公司主体" }));
  expect(await screen.findByRole("columnheader", { name: "公司全称" })).toBeVisible();
});
