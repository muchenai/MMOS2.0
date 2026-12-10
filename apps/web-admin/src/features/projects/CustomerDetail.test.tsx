import { withFinanceFields } from "../../test/financeFixtures";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { legacyCapabilities } from "../../test/fixtures";
import BusinessPages from "./BusinessPages";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, patch, post } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch, POST: post } }));
const customer = withFinanceFields({ customer_id: 7, customer_code: "KH000007", customer_name: "客户简称", customer_full_name: "客户有限公司", taxpayer_id: "TAX001", invoice_project_name: "", tax_classification_code: "", payment_terms_days: null, project_prefix: "C0007", status: "ACTIVE", requires_quotation_signing: true, version: 1, created_at: "2026-11-03T02:30:00Z" }, "customer");
beforeEach(() => { clearAllPersistedPageStates(); window.history.replaceState(null, "", "/"); vi.resetAllMocks(); get.mockResolvedValue({ data: withFinanceFields(customer, "customer"), response: new Response() }); });
function open(allowed = true, navigate = vi.fn()) {
  render(<AppProviders><BusinessPages path="/finance/customers/7" navigate={navigate} userId={1} capabilities={{ ...legacyCapabilities, manage_customers: allowed }} /></AppProviders>);
  return navigate;
}
it("does not display legacy billing fields as unified customer data", async () => {
  open();
  await screen.findByRole("heading", { name: "客户简称" });
  expect(screen.queryByText("纳税人识别号")).not.toBeInTheDocument();
  expect(screen.queryByText("项目名称（开票）")).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "公司主体" })).toBeVisible();
});

it("edits unified customer name without changing generated identifiers", async () => {
  const navigate = open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "客户新称" } });
  patch.mockResolvedValue({ data: { ...customer, customer_name: "客户新称", version: 2 }, response: new Response() });
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/annotation-projects/customers/{customer_id}", expect.objectContaining({ body: { customer_name: "客户新称", version: 1 } })));
  fireEvent.click(screen.getByRole("button", { name: "返回客户管理" }));
  expect(navigate).toHaveBeenCalledWith("/finance/customers");
});

it("does not offer legacy customer billing edits", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  for (const label of ["客户全称", "纳税人识别号", "项目名称（开票）", "产品和服务编码", "账期（天）", "状态"]) expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
});

it("keeps unsaved input on failure and discards it on cancel", async () => {
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  fireEvent.change(screen.getByLabelText("客户名称"), { target: { value: "未保存全称" } });
  patch.mockRejectedValueOnce(new Error("保存失败"));
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  expect(await screen.findByText("保存失败")).toBeVisible();
  expect(screen.getByLabelText("客户名称")).toHaveValue("未保存全称");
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
  fireEvent.click(screen.getByRole("button", { name: "返回客户管理" }));
  expect(navigate).toHaveBeenCalledWith(new URL(source, window.location.origin).pathname + new URL(source, window.location.origin).search);
});


it("does not offer parent-level finance resynchronization after subject split", async () => {
  get.mockResolvedValue({ data: { ...customer, sync_status: "FAILED", sync_error: "待重试" }, response: new Response() });
  open();
  await screen.findByRole("heading", { name: "客户简称" });
  expect(screen.queryByRole("button", { name: "重试财务同步" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("does not offer reactivation for an inactive customer", async () => {
  get.mockResolvedValue({ data: { ...customer, status: "INACTIVE" }, response: new Response() });
  open();
  fireEvent.click(await screen.findByRole("button", { name: "编辑客户信息" }));
  expect(screen.queryByRole("combobox", { name: "状态" })).not.toBeInTheDocument();
  expect(screen.queryByRole("option", { name: "启用" })).not.toBeInTheDocument();
});

it("persists active sub-tab per customer id across unmount and isolates other customers", async () => {
  get.mockImplementation(async (path: string, options?: { params?: { path?: { customer_id?: number } } }) => {
    if (path.includes("/companies") || path.includes("/contacts") || path.includes("/projects")) {
      return { data: { items: [], count: 0 }, response: new Response() };
    }
    const customerId = options?.params?.path?.customer_id ?? 7;
    return { data: withFinanceFields({ ...customer, customer_id: customerId, customer_name: `客户${customerId}` }, "customer"), response: new Response() };
  });
  const renderPath = (path: string) => (
    <AppProviders>
      <PilotNavigationProvider path={path} userId={1}>
        <BusinessPages path={path} navigate={vi.fn()} userId={1} capabilities={{ ...legacyCapabilities, manage_customers: true }} />
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderPath("/finance/customers/7"));
  await screen.findByRole("heading", { name: "客户7" });
  fireEvent.click(screen.getByRole("tab", { name: "客户联系人" }));
  expect(screen.getByRole("tab", { name: "客户联系人" })).toHaveAttribute("aria-selected", "true");
  view.rerender(renderPath("/finance/customers/8"));
  await screen.findByRole("heading", { name: "客户8" });
  expect(screen.getByRole("tab", { name: "客户信息" })).toHaveAttribute("aria-selected", "true");
  view.rerender(renderPath("/finance/customers/7"));
  await screen.findByRole("heading", { name: "客户7" });
  expect(screen.getByRole("tab", { name: "客户联系人" })).toHaveAttribute("aria-selected", "true");
});

it("switches back to customer details tab when clicking edit from another tab and skips empty PATCH on no-op save", async () => {
  get.mockImplementation(async (path: string) => {
    if (path.includes("customer-companies")) return { data: { items: [], count: 0 }, response: new Response() };
    return { data: withFinanceFields(customer, "customer"), response: new Response() };
  });
  open();
  await screen.findByRole("heading", { name: "客户简称" });
  fireEvent.click(screen.getByRole("tab", { name: "公司主体" }));
  expect(screen.getByRole("tab", { name: "公司主体" })).toHaveAttribute("aria-selected", "true");
  fireEvent.click(screen.getByRole("button", { name: "编辑客户信息" }));
  expect(screen.getByRole("tab", { name: "客户信息" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("button", { name: "保存客户信息" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "保存客户信息" }));
  await waitFor(() => expect(screen.queryByRole("button", { name: "保存客户信息" })).not.toBeInTheDocument());
  expect(patch).not.toHaveBeenCalled();
});
