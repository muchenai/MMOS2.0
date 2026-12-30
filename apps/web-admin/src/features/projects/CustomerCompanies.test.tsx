import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fullFinanceAccess } from "../../test/financeFixtures";
import { legacyCapabilities } from "../../test/fixtures";
import { CustomerCompanies } from "./CustomerCompanies";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const access = fullFinanceAccess("customer");
const companyAccess = { ...access, short_name: access.customer_name, full_name: access.customer_full_name, company_code: access.customer_code };
const company = { company_id: 12, company_code: "ZT000012", customer_id: 7, customer_name: "字节", customer_code: "KH7", short_name: "主体甲", full_name: "主体甲有限公司", taxpayer_id: "TAX-RAW", invoice_project_name: "", tax_classification_code: "", payment_terms_days: null, status: "ACTIVE", version: 3, created_at: "2026-11-10T02:00:00Z", updated_at: "2026-11-10T02:00:00Z", field_access: companyAccess, warnings: [] };
const capabilities = { ...legacyCapabilities, manage_customers: true, finance_fields: { customer: access } };
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue({ data: { count: 1, items: [company] }, response: new Response() }); });

it("creates a company under the customer, trims taxpayer_id with maxLength=32 and sends a reusable request key", async () => {
  post.mockRejectedValueOnce(new Error("连接中断"));
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增公司主体" }));
  fireEvent.change(screen.getByLabelText("主体简称"), { target: { value: "新公司" } });
  fireEvent.change(screen.getByLabelText("公司全称"), { target: { value: "新公司有限公司" } });
  const taxInput = screen.getByLabelText("纳税人识别号");
  expect(taxInput).toHaveAttribute("maxlength", "32");
  fireEvent.change(taxInput, { target: { value: " raw-Tax " } });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  await screen.findByText("连接中断");
  const first = post.mock.calls[0][1].body;
  expect(first).toMatchObject({ customer_id: 7, short_name: "新公司", full_name: "新公司有限公司", taxpayer_id: "raw-Tax" });
  expect(first.idempotency_key).toBeTruthy();
  post.mockResolvedValue({ data: company, response: new Response() });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.idempotency_key).toBe(first.idempotency_key);
});

it("keeps the disable action separate when no company profile field can be edited", async () => {
  const row = { ...company, field_access: { status: access.status } };
  get.mockResolvedValue({ data: { count: 1, items: [row] }, response: new Response() });
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "停用" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "编辑" })).not.toBeInTheDocument();
});

it("exits company editing without sending PATCH when no field changed", async () => {
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  await screen.findByRole("dialog", { name: "编辑公司主体" });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "编辑公司主体" })).not.toBeInTheDocument());
  expect(patch).not.toHaveBeenCalled();
});

it("basic company view uses the narrow selector and never displays billing facts or edit controls", async () => {
  render(<AppProviders><CustomerCompanies customerId={7} /></AppProviders>);
  expect(await screen.findByText("主体甲有限公司")).toBeVisible();
  expect(get.mock.calls[0][0]).toBe("/api/v1/annotation-projects/customer-company-options");
  expect(screen.queryByText("TAX-RAW")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新增公司主体" })).not.toBeInTheDocument();
});

it("restricts the visit ledger in company detail to the selected company", async () => {
  get.mockResolvedValueOnce({ data: { count: 1, items: [company] }, response: new Response() });
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><CustomerCompanies customerId={7} capabilities={{
    ...capabilities, operations: { "annotation.view_customer_visits": true, "annotation.manage_customer_visits": true },
  }} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "详情" }));
  fireEvent.click(await screen.findByRole("tab", { name: "客户拜访" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "新增拜访" })).toBeVisible());
  expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/customer-visits",
    expect.objectContaining({ params: { query: { customer_id: 7, company_id: 12, offset: 0, limit: 20 } } }));
  expect(screen.queryByText("按公司主体筛选")).not.toBeInTheDocument();
});

it("replaces selected detail data when financial field access is revoked", async () => {
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "详情" }));
  await screen.findByText("TAX-RAW");
  get.mockResolvedValue({ data: { count: 1, items: [{ ...company, taxpayer_id: null, field_access: { ...companyAccess, taxpayer_id: { read: "hidden", editable: false, exportable: false } } }] }, response: new Response() });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.queryByText("TAX-RAW")).not.toBeInTheDocument());
});

it("edits company billing fields including zero terms without sending untouched identity fields", async () => {
  patch.mockResolvedValue({ data: { ...company, payment_terms_days: 0 }, response: new Response() });
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "编辑" }));
  fireEvent.change(screen.getByLabelText("项目名称（开票）"), { target: { value: "数据服务" } });
  fireEvent.change(screen.getByLabelText("账期（天）"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/annotation-projects/customer-companies/{company_id}", expect.objectContaining({ params: { path: { company_id: 12 } }, body: { invoice_project_name: "数据服务", payment_terms_days: 0, version: 3 } })));
});

it("allows non-finance editors to view masked data without creating a company or retrying sync", async () => {
  const customerAccess = { ...access, taxpayer_id: { read: "masked" as const, editable: false, exportable: false } };
  const operations = { "annotation.view_customers": true, "annotation.edit_customer": true, "annotation.create_customer": true };
  get.mockResolvedValue({ data: { count: 1, items: [{ ...company, taxpayer_id: "***-RAW", field_access: { ...companyAccess, taxpayer_id: customerAccess.taxpayer_id }, sync_status: "FAILED", can_retry_sync: true }] }, response: new Response() });
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={{ ...EMPTY_CAPABILITIES, operations, finance_fields: { customer: customerAccess } }} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "编辑" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "新增公司主体" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "详情" }));
  const dialog = await screen.findByRole("dialog", { name: "公司主体详情" });
  expect(within(dialog).getByText("主体资料已保存，财务同步未完成")).toBeInTheDocument();
  expect(within(dialog).getByText("***-RAW")).toBeInTheDocument();
  expect(within(dialog).queryByText("重试主体财务同步")).not.toBeInTheDocument();
});

it("retries only the selected company's failed financial synchronization", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ ...company, sync_status: "FAILED", sync_error: "资料同步未完成", can_retry_sync: true }] }, response: new Response() });
  post.mockImplementation(async () => {
    get.mockResolvedValue({ data: { count: 1, items: [company] }, response: new Response() });
    return { data: company, response: new Response() };
  });
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "详情" }));
  fireEvent.click(await screen.findByRole("button", { name: "重试主体财务同步" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/customer-companies/{company_id}/sync/retry", { params: { path: { company_id: 12 } } }));
  await waitFor(() => expect(screen.queryByText("资料同步未完成")).not.toBeInTheDocument());
});

it("rejects invalid taxpayer IDs and payment terms over 3650 while accepting overseas tax IDs", async () => {
  post.mockResolvedValue({ data: company, response: new Response() });
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增公司主体" }));
  fireEvent.change(screen.getByLabelText("主体简称"), { target: { value: "海外主体" } });
  fireEvent.change(screen.getByLabelText("公司全称"), { target: { value: "Overseas Ltd" } });
  fireEvent.change(screen.getByLabelText("纳税人识别号"), { target: { value: "INVALID-TAX!@#中文" } });
  fireEvent.change(screen.getByLabelText("账期（天）"), { target: { value: "3651" } });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  expect(await screen.findByText("纳税人识别号仅支持 6–32 位字母、数字或连字符")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();

  fireEvent.change(screen.getByLabelText("纳税人识别号"), { target: { value: "US-91-1234567" } });
  fireEvent.change(screen.getByLabelText("账期（天）"), { target: { value: "3650" } });
  fireEvent.click(screen.getByRole("button", { name: "保存主体" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ taxpayer_id: "US-91-1234567", payment_terms_days: 3650 });
});

it("shows placeholders on all company modal inputs and places modal actions at bottom-right", async () => {
  render(<AppProviders><CustomerCompanies customerId={7} capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增公司主体" }));
  const dialog = screen.getByRole("dialog", { name: "新增公司主体" });
  for (const label of ["主体简称", "公司全称", "纳税人识别号", "项目名称（开票）", "产品和服务编码", "账期（天）"]) {
    expect(within(dialog).getByLabelText(label).getAttribute("placeholder")).toBeTruthy();
  }
  const footer = dialog.querySelector(".customer-modal-actions");
  expect(footer).not.toBeNull();
  const buttons = Array.from(footer!.querySelectorAll("button")).map(btn => btn.textContent?.replace(/\s+/g, ""));
  expect(buttons).toEqual(["取消", "保存主体"]);
});
