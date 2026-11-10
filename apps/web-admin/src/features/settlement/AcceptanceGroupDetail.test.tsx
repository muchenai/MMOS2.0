import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AcceptanceGroupDetail } from "./AcceptanceGroupDetail";
import { FinanceGroups } from "./FinanceGroups";
import { ProjectFinancialRead } from "../../shared/finance/ProjectFinancialRead";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data: withFinanceFields(data, "invoice"), response: new Response() });
const group = { id: 7, customer_id: 1, customer_name: "同客户", total_amount: "150.35", current_target_amount: null, approved_at: "2026-10-08T00:00:00Z", handoff_status: "FAILED", error_code: "HANDOFF_FAILED", attempts: 1, can_retry: true, can_create_invoice: false, can_complete_zero: false, finance_status: null, members: [{ batch_id: 1, project_id: 1, project_code: "P1", project_name: "项目1", acceptance_no: "2610000001", amount: "100.25", period_start: "2026-10-01", period_end: "2026-10-07", is_final: false }], history: [] };
beforeEach(() => { window.history.replaceState(null, "", "/"); vi.clearAllMocks(); get.mockResolvedValue(ok(group)); post.mockResolvedValue(ok(group)); });
it("retains company identity and inactive warning on the read-only historical group", async () => {
  get.mockResolvedValue(ok({ ...group, company_snapshot: { short_name: "历史主体", full_name: "历史公司有限公司" }, company_current_status: "INACTIVE", can_create_invoice: true, can_complete_zero: true, can_retry: true }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} finance /></AppProviders>);
  expect(await screen.findByText("历史主体 · 历史公司有限公司")).toBeInTheDocument();
  expect(screen.getByText("公司主体已停用，不能新开票；已有单据继续按原流程处理。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记整组发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "补推财务交接" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认全组无需开票" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it.each(["full", "hidden", "missing"] as const)("uses the handoff event's own %s decision, independently of invoice status", async read => {
  get.mockResolvedValue({ data: { ...group, field_access: fullFinanceAccess("invoice"), history: [{ id: 91, status: read === "hidden" ? null : "READY", error_code: "", attempted_at: "2026-11-01T00:00:00Z", field_access: read === "missing" ? {} : { handoff_status: { read, editable: false, exportable: false } } }] }, response: new Response() });
  render(<AcceptanceGroupDetail groupId={7} finance />);
  const table = await screen.findByRole("table", { name: "财务交接记录" });
  expect(within(table).getByText(read === "full" ? "已交财务" : "无权限")).toBeVisible();
});
it("retains ordinary acceptance handoff history without financial metadata", async () => {
  get.mockResolvedValue({ data: { ...group, history: [{ id: 91, status: "READY", error_code: "", attempted_at: "2026-11-01T00:00:00Z" }] }, response: new Response() });
  render(<AcceptanceGroupDetail groupId={7} />);
  expect(within(await screen.findByRole("table", { name: "财务交接记录" })).getByText("已交财务")).toBeVisible();
});
it.each([true, false])("distinguishes hidden financial detail status from a genuine pending value (%s)", async hidden => {
  get.mockResolvedValue(ok({ ...group, finance_status: "PENDING", field_access: { ...fullFinanceAccess("invoice"), finance_status: { read: hidden ? "hidden" : "full", editable: false, exportable: false } } }));
  render(<AcceptanceGroupDetail groupId={7} finance />);
  await screen.findByText("开票事项");
  if (hidden) {
    expect(screen.queryByText("待处理")).not.toBeInTheDocument();
    expect(screen.getByText("无权限")).toBeVisible();
  } else expect(screen.getByText("待处理")).toBeVisible();
});
it("retains the fixed project detail status from its independent DTO without a finance map", async () => {
  get.mockResolvedValue({ data: { ...group, finance_status: "PENDING" }, response: new Response() });
  render(<ProjectFinancialRead><AcceptanceGroupDetail groupId={7} projectId={12} finance /></ProjectFinancialRead>);
  expect(await screen.findByText("待处理")).toBeVisible();
  expect(screen.getByText("P1 · 项目1")).toBeVisible();
});
it.each(["PENDING", "COMPLETED"])("does not turn hidden group status %s into a pending state", async status => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...group, finance_status: status, field_access: { ...fullFinanceAccess("invoice"), finance_status: { read: "hidden", editable: false, exportable: false } } }] }));
  render(<FinanceGroups navigate={vi.fn()} />);
  await screen.findByText("同客户");
  expect(screen.queryByText("待处理")).not.toBeInTheDocument();
  expect(screen.queryByText("已处理")).not.toBeInTheDocument();
  expect(screen.getByText("无权限")).toBeVisible();
});

it("keeps historical zero groups read-only", async () => {
  get.mockResolvedValue(ok({ ...group, can_complete_zero: true, total_amount: "0.00", current_target_amount: "0.00" }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} finance /></AppProviders>);
  await screen.findByText("合并组");
  expect(screen.queryByRole("button", { name: "确认全组无需开票" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("shows approval facts without historical retry or financial editing controls", async () => {
  get.mockResolvedValue({ data: group, response: new Response() });
  render(<AppProviders><AcceptanceGroupDetail groupId={7} /></AppProviders>);
  await screen.findByText("150.35");
  expect(screen.getByText("P1 · 项目1")).toBeVisible();
  expect(screen.getByText("100.25")).toBeVisible();
  expect(screen.getByText("2026-10-01 至 2026-10-07")).toBeVisible();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/acceptance-groups/{group_id}", expect.objectContaining({ params: { path: { group_id: 7 } } }));
  expect(screen.queryByText("当前开票合计（CNY）")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "补推财务交接" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("keeps the financial member table closed when the financial DTO has no field map", async () => {
  get.mockResolvedValue({ data: group, response: new Response() });
  render(<AcceptanceGroupDetail groupId={7} finance />);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance-groups/{group_id}", expect.objectContaining({ params: { path: { group_id: 7 } } })));
  await screen.findAllByText("无权限");
  expect(screen.queryByText("P1 · 项目1")).not.toBeInTheDocument();
  expect(screen.queryByText("100.25")).not.toBeInTheDocument();
});

it("explains an inactive customer's failed handoff without reopening historical retry", async () => {
  get.mockResolvedValue(ok({ ...group, error_code: "CUSTOMER_INACTIVE" }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} /></AppProviders>);
  expect(await screen.findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "补推财务交接" })).not.toBeInTheDocument();
});

it("shows one finance item and navigates its row to a group-scoped detail route", async () => {
  window.history.replaceState(null, "", "/invoices?invoice_tab=requests&billing_mode=groups&group_page=2&group_search=同客户");
  get.mockResolvedValue(ok({ count: 41, items: [{ ...group, handoff_status: "READY", current_target_amount: "150.35" }] }));
  const navigate = vi.fn();
  render(<AppProviders><FinanceGroups navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByText("同客户"));
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/finance-groups", expect.objectContaining({ params: { query: expect.objectContaining({ search: "同客户", offset: 20 }) } }));
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/finance-groups/7");
  const source = new URL(destination.searchParams.get("return_to")!, window.location.origin);
  expect(source.searchParams.get("billing_mode")).toBe("groups");
  expect(source.searchParams.get("group_page")).toBe("2");
  expect(source.searchParams.get("group_search")).toBe("同客户");
  fireEvent.click(screen.getByRole("button", { name: "查看合并开票事项" }));
  expect(navigate).toHaveBeenCalledTimes(2);
});

it("keeps a changed target with an existing invoice in the established adjustment flow", async () => {
  get.mockResolvedValue(ok({ ...group, handoff_status: "READY", can_retry: false, finance_status: "ADJUSTMENT_PENDING", current_target_amount: "200.00" }));
  render(<AppProviders><AcceptanceGroupDetail groupId={7} finance /></AppProviders>);
  expect(await screen.findByText("已有生效发票与当前开票目标不一致，请按原有差额更正或冲销流程处理。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认全组无需开票" })).not.toBeInTheDocument();
});


it("preserves the originating project's finance tab in the merged group link", async () => {
  window.history.replaceState(null, "", "/projects/12?finance_tab=billing&group_search=项目");
  get.mockResolvedValue(ok({ count: 1, items: [{ ...group, handoff_status: "READY" }] }));
  const navigate = vi.fn();
  render(<AppProviders><FinanceGroups projectId={12} navigate={navigate} /></AppProviders>);
  fireEvent.keyDown((await screen.findByText("同客户")).closest("tr")!, { key: "Enter" });
  const destination = new URL(navigate.mock.calls[0][0], window.location.origin);
  expect(destination.pathname).toBe("/projects/12/finance/groups/7");
  const source = new URL(destination.searchParams.get("return_to")!, window.location.origin);
  expect(source.pathname).toBe("/projects/12/finance");
  expect(source.searchParams.get("finance_tab")).toBe("requests");
  expect(source.searchParams.get("billing_mode")).toBe("groups");
});
