import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { BillingRequests } from "./BillingRequests";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const request = { id: 7, project_id: 12, project_code: "P12", project_name: "项目", customer_name: "客户", pm_name: "PM", batch_id: 8, acceptance_no: "2610000001", amount: "0.00", is_final: false, period_start: "2026-10-01", period_end: "2026-10-07", approved_at: "2026-10-08T00:00:00Z", evidence_file_id: 31, status: "PENDING", created_at: "2026-10-08T00:00:00Z", completed_at: null, can_complete_zero: true };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 1, items: [request] })); post.mockResolvedValue(ok({})); });

it("uses server billing counts, filters and opens an immutable detail screen", async () => {
  get.mockResolvedValue(ok({ count: 1, summary: { ALL: 20, PENDING: 12, COMPLETED: 8 }, items: [{ ...request, invoice_status: "PENDING", receipt_status: "UNPAID" }] }));
  render(<BillingRequests />);
  expect(await screen.findByLabelText("待开票数量")).toHaveTextContent("12");
  fireEvent.click(screen.getByRole("tab", { name: "已处理" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("/billing-requests"), expect.objectContaining({ params: { query: expect.objectContaining({ status: "COMPLETED" }) } })));
  fireEvent.click(screen.getByText("2610000001"));
  expect(screen.getByRole("region", { name: "开票事项详情" })).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  expect(screen.queryByRole("button", { name: "标记已到账" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回列表" }));
  expect(screen.getByRole("tab", { name: "已处理" })).toHaveAttribute("aria-selected", "true");
});

it("shows the frozen billing snapshot and records zero amount disposition", async () => {
  render(<BillingRequests projectId={12} />);
  expect(await screen.findByText("2610000001")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/billing-requests", expect.objectContaining({ params: { query: { project_id: 12, offset: 0, limit: 20 } } }));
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
  render(<BillingRequests projectId={12} canManage />);
  await screen.findByText("2610000001");
  expect(screen.getByRole("button", { name: "确认无需开票" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
});
