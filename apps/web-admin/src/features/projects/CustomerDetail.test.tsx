import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities } from "../../test/fixtures";
import BusinessPages from "./BusinessPages";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, patch, post } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch, POST: post } }));
const customer = withFinanceFields({ customer_id: 7, customer_code: "KH000007", customer_name: "客户简称", customer_full_name: "客户有限公司", taxpayer_id: "TAX001", invoice_project_name: "", tax_classification_code: "", payment_terms_days: null, project_prefix: "C0007", status: "ACTIVE", requires_quotation_signing: true, version: 1, created_at: "2026-11-03T02:30:00Z" }, "customer");
beforeEach(() => { window.history.replaceState(null, "", "/"); vi.resetAllMocks(); get.mockResolvedValue({ data: withFinanceFields(customer, "customer"), response: new Response() }); });
function open(allowed = true, navigate = vi.fn()) {
  render(<AppProviders><BusinessPages path="/finance/customers/7" navigate={navigate} userId={1} capabilities={{ ...legacyCapabilities, manage_customers: allowed }} /></AppProviders>);
  return navigate;
}
it("shows permission markers for hidden optional invoice source fields instead of missing-data placeholders", async () => {
  get.mockResolvedValue({ data: { ...customer, field_access: { ...fullFinanceAccess("customer"), invoice_project_name: { read: "hidden", editable: false, exportable: false }, tax_classification_code: { read: "hidden", editable: false, exportable: false } } }, response: new Response() });
  open();
  await screen.findByRole("heading", { name: "客户简称" });
  expect(screen.queryByText("待补充")).not.toBeInTheDocument();
  expect(screen.getAllByText("无权限")).toHaveLength(2);
});

it("edits customer details and persists explicit zero days without changing identifiers", async () => {
  const navigate = open();
  expect(await screen.findByRole("heading", { name: "客户简称" })).toBeVisible();
  expect(screen.getByText("未设置")).toBeVisible();
  expect(screen.getByText("2026-11-03 10:30")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "编辑客户信息" }));
  fireEvent.change(screen.getByLabelText("客户全称"), { target: { value: "客户全称有限公司" } });
  fireEvent.change(screen.getByLabelText("纳税人识别号"), { target: { value: "TAX123" } });
  fireEvent.change(screen.getByRole("spinbutton", { name: "账期（天）" }), { target: { value: "0" } });
  patch.mockImplementation(async (_path, { body }) => {
    const saved = { ...customer, ...body };
    get.mockResolvedValue({ data: withFinanceFields(saved, "customer"), response: new Response() });
    return { data: withFinanceFields(saved, "customer"), response: new Response() };
  });
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/annotation-projects/customers/{customer_id}", expect.objectContaining({ params: { path: { customer_id: 7 } }, body: {
    customer_full_name: "客户全称有限公司", taxpayer_id: "TAX123", payment_terms_days: 0, version: 1,
  } })));
  expect(await screen.findByText("0 天")).toBeVisible();
  expect(screen.getByText("客户全称有限公司")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "返回客户台账" }));
  expect(navigate).toHaveBeenCalledWith("/finance/customers");
});

it("shows pending markers for missing billing details and saves them when filled", async () => {
  open();
  expect(await screen.findByText("项目名称（开票）")).toBeVisible();
  expect(screen.queryByText("对接人")).not.toBeInTheDocument();
  // Two billing fields are legitimately optional; an absent value reads as pending.
  expect(screen.getAllByText("待补充").length).toBeGreaterThanOrEqual(2);
  fireEvent.click(screen.getByRole("button", { name: "编辑客户信息" }));
  fireEvent.change(screen.getByLabelText("项目名称（开票）"), { target: { value: "数字化平台建设" } });
  fireEvent.change(screen.getByLabelText("产品和服务编码"), { target: { value: "3040101" } });
  patch.mockImplementation(async (_path, { body }) => {
    const saved = { ...customer, ...body, version: 2 };
    get.mockResolvedValue({ data: withFinanceFields(saved, "customer"), response: new Response() });
    return { data: withFinanceFields(saved, "customer"), response: new Response() };
  });
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/annotation-projects/customers/{customer_id}", expect.objectContaining({ body: expect.objectContaining({
    invoice_project_name: "数字化平台建设", tax_classification_code: "3040101",
  }) })));
  // A stale version must travel with the save so a concurrent edit is rejected.
  expect(patch.mock.calls[0][1].body.version).toBe(1);
});

it("keeps unsaved input on failure and discards it on cancel", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  fireEvent.change(screen.getByLabelText("客户全称"), { target: { value: "未保存全称" } });
  patch.mockRejectedValueOnce(new Error("保存失败"));
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  expect(await screen.findByText("保存失败")).toBeVisible();
  expect(screen.getByLabelText("客户全称")).toHaveValue("未保存全称");
  fireEvent.click(screen.getByRole("button", { name: "取消编辑" }));
  expect(screen.queryByDisplayValue("未保存全称")).not.toBeInTheDocument();
});

it("clears editing data when customer access is revoked", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  get.mockResolvedValue({ error: { detail: "denied" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  expect(screen.queryByRole("button", { name: "保存客户信息" })).not.toBeInTheDocument();
  expect(screen.queryByText("客户简称")).not.toBeInTheDocument();
});

it("does not fetch customer details without permission", async () => {
  open(false);
  expect(await screen.findByText("对象不存在或当前账号无权访问")).toBeVisible();
  expect(get).not.toHaveBeenCalled();
});


it("returns to the originating customer search and page even when the detail read fails", async () => {
  const source = "/finance/customers?customer_search=星辰&customer_page=2";
  window.history.replaceState(null, "", `/finance/customers/7?return_to=${encodeURIComponent(source)}`);
  get.mockResolvedValue({ error: { detail: "denied" }, response: new Response(null, { status: 403 }) });
  const navigate = open();
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "返回客户台账" }));
  expect(navigate).toHaveBeenCalledWith(new URL(source, window.location.origin).pathname + new URL(source, window.location.origin).search);
});


it("shows partial finance sync failure and retries without resaving customer details", async () => {
  get.mockResolvedValue({ data: { ...customer, sync_status: "FAILED", sync_error: "同步暂不可用" }, response: new Response() });
  post.mockImplementation(async () => {
    get.mockResolvedValue({ data: { ...customer, sync_status: "COMPLETE", sync_error: "" }, response: new Response() });
    return { data: withFinanceFields(customer, "customer"), response: new Response() };
  });
  open();
  expect(await screen.findByText("客户资料已保存，部分财务资料同步失败")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "重试财务同步" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/customers/{customer_id}/sync/retry", { params: { path: { customer_id: 7 } } }));
  await waitFor(() => expect(screen.queryByText("同步暂不可用")).not.toBeInTheDocument());
  expect(patch).not.toHaveBeenCalled();
});

it("does not offer reactivation for an inactive customer", async () => {
  get.mockResolvedValue({ data: { ...customer, status: "INACTIVE" }, response: new Response() });
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "状态" }));
  expect(screen.queryByRole("option", { name: "启用" })).not.toBeInTheDocument();
});
