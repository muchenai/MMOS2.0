import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { BillingRequestRecordPage } from "./BillingRequests";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "invoice"), response: new Response() });
const request = { id: 7, project_id: 12, project_code: "P12", project_name: "项目", customer_name: "客户", pm_name: "PM", batch_id: 8, acceptance_no: "2610000001", amount: "0.00", is_final: false, period_start: "2026-10-01", period_end: "2026-10-07", approved_at: "2026-10-08T00:00:00Z", evidence_file_id: 31, status: "PENDING", created_at: "2026-10-08T00:00:00Z", completed_at: null, can_complete_zero: true };
beforeEach(() => { window.history.replaceState(null, "", "/"); vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 1, items: [request] })); post.mockResolvedValue(ok({})); });
it.each([true, false])("does not invent a pending invoice or acceptance type for hidden fields (%s)", async final => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, is_final: final, invoice_status: "COMPLETED", field_access: { ...fullFinanceAccess("invoice"), status: { read: "hidden", editable: false, exportable: false }, is_final: { read: "hidden", editable: false, exportable: false } } }] }));
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  await screen.findByText("2610000001");
  expect(screen.queryByText("阶段验收")).not.toBeInTheDocument();
  expect(screen.queryByText("最终验收")).not.toBeInTheDocument();
  expect(screen.queryByText("已开票")).not.toBeInTheDocument();
  expect(screen.getAllByText("无权限").length).toBeGreaterThanOrEqual(2);
});

it.each(["period_start", "period_end"] as const)("renders each billing period date independently when %s is hidden", async hidden => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, field_access: { ...fullFinanceAccess("invoice"), [hidden]: { read: "hidden", editable: false, exportable: false } } }] }));
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  await screen.findByText("2610000001");
  expect(screen.getByText(hidden === "period_start" ? "无权限 至 2026-10-07" : "2026-10-01 至 无权限")).toBeVisible();
  expect(screen.queryByText(/null/)).not.toBeInTheDocument();
});

it("denies financial billing period dates when field metadata is absent", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [request] }, response: new Response() });
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  expect(await screen.findByText("无权限 至 无权限")).toBeVisible();
  expect(screen.queryByText(/2026-10-01|2026-10-07/)).not.toBeInTheDocument();
});

it("preserves both real billing period dates for full financial access", async () => {
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  expect(await screen.findByText("2026-10-01 至 2026-10-07")).toBeVisible();
});

it("preserves both billing period dates on the independent map-free project response", async () => {
  get.mockResolvedValue({ data: request, response: new Response() });
  render(<BillingRequestRecordPage id={7} projectId={12} navigate={vi.fn()} />);
  expect(await screen.findByText("2026-10-01 至 2026-10-07")).toBeVisible();
});

it("shows the frozen billing snapshot without allowing historical zero completion", async () => {
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认无需开票" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("retains the amended zero target without reopening historical writes", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, amount: "100.00", current_target_amount: "0.00", can_complete_zero: true }] }));
  render(<BillingRequestRecordPage id={7} navigate={vi.fn()} />);
  await screen.findByText("2610000001");
  expect(screen.queryByRole("button", { name: "确认无需开票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
});

it("allows returning to billing applications if the targeted request is unavailable", async () => {
  window.history.replaceState(null, "", "/invoices/requests/999");
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={999} navigate={navigate} />);
  expect(await screen.findByText("未找到该开票申请，或当前账号无权查看。")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回开票申请" }));
  expect(navigate).toHaveBeenCalledWith("/invoices?invoice_tab=matters");
});

it("loads an exact standalone billing request independently of old list filters", async () => {
  const source = "/invoices?invoice_tab=requests&billing_mode=single&billing_page=2&billing_search=A7&billing_status=COMPLETED";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}&billing_page=99&billing_search=wrong`);
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: { billing_request_id: 7, offset: 0, limit: 20 } } }));
  expect(screen.queryByRole("button", { name: "历史单条事项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "合并开票申请" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回开票申请" }));
  expect(navigate).toHaveBeenCalledWith(source);
  expect(post).not.toHaveBeenCalled();
});

it("returns a request opened without a source to the existing billing applications tab", async () => {
  window.history.replaceState(null, "", "/invoices/requests/7");
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回开票申请" }));
  expect(navigate).toHaveBeenCalledWith("/invoices?invoice_tab=matters");
});

it("returns a historical finance task to its inbox category", async () => {
  const source = "/todos?todo_category=INVOICE&invoice_todo_page=2";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}`);
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回待开票" }));
  expect(navigate).toHaveBeenCalledWith(source);
});

it("retains the project return action when the standalone request cannot be read", async () => {
  const source = "/projects/12/finance?finance_tab=requests";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}`);
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回开票申请" }));
  expect(navigate).toHaveBeenCalledWith(source);
  expect(screen.queryByText("2610000001")).not.toBeInTheDocument();
});

it("preserves project-scoped matter filters in return_to and rejects foreign projects", async () => {
  get.mockResolvedValue({ data: request, response: new Response() });
  const source = "/projects/12/finance?finance_tab=requests&matter_search=A7&matter_status=PENDING&matter_page=2";
  window.history.replaceState(null, "", `/projects/12/finance/requests/7?return_to=${encodeURIComponent(source)}`);
  const navigate = vi.fn();
  const view = render(<BillingRequestRecordPage id={7} projectId={12} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回项目财务" }));
  expect(navigate).toHaveBeenCalledWith(source);
  view.unmount();

  navigate.mockReset();
  const foreign = "/projects/99/finance?finance_tab=requests&matter_search=other";
  window.history.replaceState(null, "", `/projects/12/finance/requests/7?return_to=${encodeURIComponent(foreign)}`);
  render(<BillingRequestRecordPage id={7} projectId={12} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回项目财务" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12/finance?finance_tab=requests");
});
