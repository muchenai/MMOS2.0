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
  return render(<AppProviders><BusinessPages path={path} navigate={vi.fn()} userId={1} capabilities={{ ...EMPTY_CAPABILITIES, finance_fields: { customer: fullFinanceAccess("customer") }, operations: Object.fromEntries(operations.map(code => [`annotation.${code}`, true])) }} /></AppProviders>);
}

it("renders a read-only customer detail without edit, status or retry controls", async () => {
  get.mockResolvedValue(ok({ ...customer, sync_status: "FAILED", sync_error: "待重试" }));
  page("/finance/customers/7", ["view_customers"]);
  expect(await screen.findByRole("heading", { name: customer.customer_name })).toBeVisible();
  expect(screen.getByRole("button", { name: "返回客户管理" })).toBeVisible();
  for (const name of ["编辑客户信息", "停用客户", "重试财务同步"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
});

it.each(["create_customer", "view_project"])("refuses a detail link with only %s even when customer fields are readable", operation => {
  page("/finance/customers/7", [operation]);
  expect(screen.getByText("对象不存在或当前账号无权访问")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it("creates with create-only access without requesting the customer directory", async () => {
  post.mockResolvedValue(ok(customer));
  page("/finance/customers", ["create_customer"]);
  fireEvent.click(await screen.findByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "新客户" } });
  fireEvent.change(screen.getByLabelText("项目编号前缀"), { target: { value: "MC" } });
  expect(screen.queryByRole("combobox", { name: "状态" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/customers", expect.objectContaining({ body: expect.objectContaining({ customer_name: "新客户" }) })));
  expect(post.mock.calls[0][1].body).not.toHaveProperty("status");
  expect(get).not.toHaveBeenCalled();
});

it.each([
  ["/customers", "view_project"],
  ["/finance/customers", "view_customer_contacts"],
])("keeps the summary and new customer action on %s with %s", async (path, readPermission) => {
  const summary = { customer_id: customer.customer_id, customer_code: customer.customer_code, customer_name: customer.customer_name };
  get.mockResolvedValue(ok({ count: 1, items: [summary] }));
  post.mockResolvedValue(ok(customer));
  page(path, ["create_customer", readPermission]);
  expect(await screen.findByText(summary.customer_name)).toBeVisible();
  expect(screen.queryByText(/未授权查看客户列表/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "新建客户" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "新增客户" } });
  fireEvent.change(screen.getByLabelText("项目编号前缀"), { target: { value: "MC" } });
  get.mockResolvedValue(ok({ count: 1, items: [{ ...summary, customer_name: "新增客户" }] }));
  fireEvent.click(screen.getByRole("button", { name: "保存客户" }));
  expect(await screen.findByText("新增客户")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "详情" }));
  expect(await screen.findByRole("tab", { name: "客户联系人" })).toBeInTheDocument();
  expect(screen.queryByText(customer.taxpayer_id)).not.toBeInTheDocument();
  expect(post).toHaveBeenCalledOnce();
  expect(get.mock.calls.map(([url]) => url)).toEqual([
    "/api/v1/annotation-projects/customers/summary-fields",
    "/api/v1/annotation-projects/customers/summary-fields",
  ]);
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

it("legacy status permission does not expose unified customer disable controls", async () => {
  page("/finance/customers/7", ["view_customers", "set_customer_status"]);
  await screen.findByRole("heading", { name: customer.customer_name });
  expect(screen.queryByRole("button", { name: "停用客户" })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it("keeps deletion available without an empty editor when only company fields are editable", async () => {
  const field_access = {
    customer_name: { read: "full", editable: false, exportable: false },
    taxpayer_id: { read: "full", editable: true, exportable: false },
  };
  get.mockResolvedValue(ok({ count: 1, items: [{ ...customer, field_access }], field_access }));
  page("/finance/customers", ["view_customers", "edit_customer", "delete_customer"]);
  await screen.findByText(customer.customer_name);
  expect(screen.queryByRole("button", { name: "管理客户" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "删除客户" })).toBeVisible();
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
