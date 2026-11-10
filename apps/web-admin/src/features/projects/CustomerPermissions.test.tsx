import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import BusinessPages from "./BusinessPages";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get, post, patch, remove } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), remove: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch, DELETE: remove } }));
const customer = { customer_id: 7, customer_code: "KH000007", customer_name: "权限测试客户", customer_full_name: "测试客户有限公司", taxpayer_id: "TAX001", invoice_project_name: "", tax_classification_code: "", payment_terms_days: null, project_prefix: "C0007", status: "ACTIVE", requires_quotation_signing: false, version: 1, created_at: "2026-11-03T02:30:00Z" };
const ok = (data: unknown) => ({ data: withFinanceFields(data, "customer"), response: new Response() });
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/customers") ? { items: [customer], count: 1 } : customer)));
});
function page(path: string, operations: string[]) {
  return render(<AppProviders><BusinessPages path={path} navigate={vi.fn()} userId={1} capabilities={{ ...EMPTY_CAPABILITIES, finance_access: true, finance_fields: { customer: fullFinanceAccess("customer") }, operations: Object.fromEntries(operations.map(code => [`annotation.${code}`, true])) }} /></AppProviders>);
}

it("renders a read-only customer detail without edit, status or retry controls", async () => {
  get.mockResolvedValue(ok({ ...customer, sync_status: "FAILED", sync_error: "待重试" }));
  page("/finance/customers/7", ["view_customers"]);
  expect(await screen.findByRole("heading", { name: customer.customer_name })).toBeVisible();
  for (const name of ["编辑客户信息", "停用客户", "重试财务同步"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
});

it("creates with create-only access without requesting the customer directory", async () => {
  post.mockResolvedValue(ok(customer));
  page("/finance/customers", ["create_customer"]);
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "新客户" } });
  fireEvent.change(screen.getByLabelText("客户全名"), { target: { value: "新客户有限公司" } });
  fireEvent.change(screen.getByLabelText("纳税人识别号"), { target: { value: "TAX002" } });
  expect(screen.queryByRole("combobox", { name: "状态" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/customers", expect.objectContaining({ body: expect.objectContaining({ customer_name: "新客户" }) })));
  expect(post.mock.calls[0][1].body).not.toHaveProperty("status");
  expect(get).not.toHaveBeenCalled();
});

it("edits customer details without sending the independently unauthorized status", async () => {
  patch.mockResolvedValue(ok(customer));
  page("/finance/customers/7", ["view_customers", "edit_customer"]);
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  expect(screen.queryByRole("combobox", { name: "状态" })).not.toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "新名称" } });
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(patch).toHaveBeenCalledOnce());
  expect(patch.mock.calls[0][1].body).not.toHaveProperty("status");
});

it("status-only access sends only status and version", async () => {
  patch.mockResolvedValue(ok({ ...customer, status: "INACTIVE" }));
  page("/finance/customers/7", ["view_customers", "set_customer_status"]);
  fireEvent.click(await screen.findByRole("button", { name: "停用客户" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认停用" }));
  await waitFor(() => expect(patch).toHaveBeenCalledOnce());
  expect(patch.mock.calls[0][1].body).toEqual({ status: "INACTIVE", version: 1 });
});

it("delete-only access offers deletion without exposing an editor", async () => {
  remove.mockResolvedValue(ok({ customer_id: 7, deleted: true }));
  page("/finance/customers", ["view_customers", "delete_customer"]);
  fireEvent.click(await screen.findByRole("button", { name: "删除客户" }));
  expect(screen.queryByRole("button", { name: "管理客户" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存客户" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  await waitFor(() => expect(remove).toHaveBeenCalledOnce());
});
