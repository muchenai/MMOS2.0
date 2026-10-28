import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AcceptanceGroupDetail } from "./AcceptanceGroupDetail";
import { FinanceGroups } from "./FinanceGroups";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const group = { id: 7, customer_id: 1, customer_name: "同客户", total_amount: "150.35", current_target_amount: null, approved_at: "2026-10-08T00:00:00Z", handoff_status: "FAILED", error_code: "HANDOFF_FAILED", attempts: 1, can_retry: true, can_create_invoice: false, can_complete_zero: false, finance_status: null, members: [{ batch_id: 1, project_id: 1, project_code: "P1", project_name: "项目1", acceptance_no: "2610000001", amount: "100.25", period_start: "2026-10-01", period_end: "2026-10-07", is_final: false }], history: [] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(group)); post.mockResolvedValue(ok(group)); });

it("shows approval facts and retries the same group without financial editing controls", async () => {
  render(<AppProviders><AcceptanceGroupDetail groupId={7} /></AppProviders>);
  await screen.findByText("150.35");
  expect(screen.queryByText("当前开票合计（CNY）")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "补推财务交接" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/acceptance-groups/{group_id}/retry", expect.objectContaining({ params: { path: { group_id: 7 } }, body: { idempotency_key: expect.any(String) } })));
});

it("explains an inactive customer's failed handoff and keeps retry available", async () => {
  get.mockResolvedValue(ok({ ...group, error_code: "CUSTOMER_INACTIVE" }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} /></AppProviders>);
  expect(await screen.findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "补推财务交接" })).toBeInTheDocument();
});

it("shows one finance item for a group and opens its group-scoped detail", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/finance-groups") ? { count: 1, items: [{ ...group, handoff_status: "READY", current_target_amount: "150.35" }] } : { ...group, handoff_status: "READY", can_retry: false })));
  render(<AppProviders><FinanceGroups /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看合并开票事项" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance-groups/{group_id}", expect.objectContaining({ params: { path: { group_id: 7 } } })));
});

it("keeps a changed target with an existing invoice in the established adjustment flow", async () => {
  get.mockResolvedValue(ok({ ...group, handoff_status: "READY", can_retry: false, finance_status: "ADJUSTMENT_PENDING", current_target_amount: "200.00" }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} finance /></AppProviders>);
  expect(await screen.findByText("已有生效发票与当前开票目标不一致，请按原有差额更正或冲销流程处理。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认全组无需开票" })).not.toBeInTheDocument();
});
