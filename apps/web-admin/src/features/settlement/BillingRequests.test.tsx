import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { BillingRequestRecordPage, BillingRequests } from "./BillingRequests";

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

it.each([["period_start", true], ["period_end", true], ["period_start", false], ["period_end", false]] as const)("renders each billing period date independently when %s is hidden (detail %s)", async (hidden, detail) => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, field_access: { ...fullFinanceAccess("invoice"), [hidden]: { read: "hidden", editable: false, exportable: false } } }] }));
  render(detail ? <BillingRequestRecordPage id={7} navigate={vi.fn()} /> : <BillingRequests />);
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

it("uses server billing counts, filters and navigates to an immutable detail route", async () => {
  get.mockResolvedValue(ok({ count: 1, summary: { ALL: 20, PENDING: 12, COMPLETED: 8 }, items: [{ ...request, invoice_status: "PENDING", receipt_status: "UNPAID" }] }));
  const navigate = vi.fn();
  render(<BillingRequests navigate={navigate} />);
  expect(await screen.findByLabelText("待开票数量")).toHaveTextContent("12");
  fireEvent.click(screen.getByRole("tab", { name: "已处理" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/billing-requests"), expect.objectContaining({ params: { query: expect.objectContaining({ status: "COMPLETED" }) } })));
  fireEvent.click(screen.getByText("2610000001"));
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/invoices/requests/7");
  const origin = new URL(destination.searchParams.get("return_to")!, window.location.origin);
  expect(origin.pathname).toBe("/invoices");
  expect(origin.searchParams.get("billing_status")).toBe("COMPLETED");
  expect(origin.searchParams.get("billing_mode")).toBe("single");
  expect(post).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "标记已到账" })).not.toBeInTheDocument();
});

it("shows the frozen billing snapshot and records zero amount disposition", async () => {
  render(<BillingRequests />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: expect.objectContaining({ offset: 0, limit: 20 }) } }));
  fireEvent.click(screen.getByRole("button", { name: "确认无需开票" }));
  expect(screen.queryByRole("region", { name: "开票事项详情" })).not.toBeInTheDocument();
  fireEvent.click((await screen.findByRole("dialog")).querySelector(".ant-modal-footer .ant-btn-primary")!);
  expect(await screen.findByText("请填写处理原因")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "零金额无需开票" } });
  fireEvent.click(screen.getByRole("dialog").querySelector(".ant-modal-footer .ant-btn-primary")!);
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests/{request_id}/complete-zero", expect.objectContaining({ body: { reason: "零金额无需开票" } })));
});

it("shows the billing request to a read-only finance viewer without a completion action", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, can_complete_zero: false }] }));
  render(<BillingRequests projectId={12} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认无需开票" })).not.toBeInTheDocument();
});
it("uses the amended zero target rather than original handover when offering invoice entry", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...request, amount: "100.00", current_target_amount: "0.00", can_complete_zero: true }] }));
  render(<BillingRequests canManage />);
  await screen.findByText("2610000001");
  expect(screen.getByRole("button", { name: "确认无需开票" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
});

it("opens the exact billing request selected by a finance to-do", async () => {
  window.history.pushState(null, "", "/invoices?billing_request_id=7");
  render(<BillingRequests />);
  expect(await screen.findByRole("region", { name: "开票事项详情" })).toBeInTheDocument();
  expect(screen.getByText("2610000001")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/billing-requests"), expect.objectContaining({ params: { query: expect.objectContaining({ billing_request_id: 7 }) } }));
});

it("allows returning to the list if a targeted request is unavailable", async () => {
  window.history.pushState(null, "", "/invoices?billing_request_id=999");
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  render(<BillingRequests />);
  expect(await screen.findByText("未找到该开票事项，或当前账号无权查看。")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回开票事项" }));
  expect(new URLSearchParams(window.location.search).has("billing_request_id")).toBe(false);
  expect(new URLSearchParams(window.location.search).get("billing_mode")).toBe("single");
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ params: { query: { search: "", status: undefined, offset: 0, limit: 20 } } })));
});

it("updates the targeted request when browser history changes its query", async () => {
  window.history.pushState(null, "", "/invoices?billing_request_id=7");
  get.mockImplementation((_path: string, options: { params: { query: { billing_request_id?: number } } }) => Promise.resolve(ok({
    count: 1, items: [{ ...request, id: options.params.query.billing_request_id ?? 7, acceptance_no: options.params.query.billing_request_id === 8 ? "2610000002" : request.acceptance_no }],
  })));
  render(<BillingRequests />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  window.history.pushState(null, "", "/invoices?billing_request_id=8");
  fireEvent.popState(window);
  expect(await screen.findByText("2610000002")).toBeInTheDocument();
});


it("restores single billing filters and sends keyboard navigation to the exact request", async () => {
  window.history.replaceState(null, "", "/invoices?invoice_tab=requests&billing_mode=single&billing_page=2&billing_search=A7&billing_status=COMPLETED");
  const navigate = vi.fn();
  render(<BillingRequests navigate={navigate} />);
  const row = (await screen.findByText("2610000001")).closest("tr")!;
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: { search: "A7", status: "COMPLETED", offset: 20, limit: 20 } } }));
  fireEvent.keyDown(row, { key: "Enter" });
  expect(navigate).toHaveBeenCalledOnce();
  expect(new URL(navigate.mock.calls[0][0], window.location.origin).pathname).toBe("/invoices/requests/7");
});


it("loads an exact standalone billing request independently of old list filters", async () => {
  const source = "/invoices?invoice_tab=requests&billing_mode=single&billing_page=2&billing_search=A7&billing_status=COMPLETED";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}&billing_page=99&billing_search=wrong`);
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: { billing_request_id: 7, offset: 0, limit: 20 } } }));
  expect(screen.queryByRole("button", { name: "历史单条事项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "合并开票事项" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回开票事项" }));
  expect(navigate).toHaveBeenCalledWith(source);
  expect(post).not.toHaveBeenCalled();
});

it("returns a historical finance task to its inbox category", async () => {
  const source = "/todos?todo_category=INVOICE&invoice_todo_page=2";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}`);
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回开票待办" }));
  expect(navigate).toHaveBeenCalledWith(source);
});

it("retains the project return action when the standalone request cannot be read", async () => {
  const source = "/projects/12/finance?finance_tab=requests";
  window.history.replaceState(null, "", `/invoices/requests/7?return_to=${encodeURIComponent(source)}`);
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  const navigate = vi.fn();
  render(<BillingRequestRecordPage id={7} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回开票事项" }));
  expect(navigate).toHaveBeenCalledWith(source);
  expect(screen.queryByText("2610000001")).not.toBeInTheDocument();
});
