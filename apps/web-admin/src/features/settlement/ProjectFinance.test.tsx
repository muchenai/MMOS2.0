import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectFinance } from "./ProjectFinance";
import { FinanceEditor } from "./FinanceEditor";
import { legacyCapabilities, projectFixture } from "../../test/fixtures";
import { ProjectDetail } from "../projects/ProjectDetail";
import type { Capabilities, Project } from "../projects/api";
import { AppProviders } from "../../app/AppProviders";
const permissions = { ...projectFixture, can_view_settlement_summary: true, can_view_settlement_invoice: true, can_view_settlement_receipt: true, can_view_settlement_receivable: true };
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => {
  window.history.replaceState({}, "", "/projects/7/finance");
  vi.clearAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("settlement-summary") ? { can_view_finance: true, invoice_status: "UNINVOICED", receipt_status: "UNPAID", batches: [], invoiced_amount: "345.67" } : { count: 0, items: [] })));
  post.mockResolvedValue(ok({}));
});
function mountFinanceDetail(project_type: Project["project_type"], permissions_mode: Capabilities["permissions_mode"], canViewQuotation = true, canViewSigning = false) {
  const project: Project = {
    ...permissions, project_type, project_id: 7, project_name: "有权查看的财务项目", status: "OPERATING",
    parent: project_type === "SUBPROJECT" ? { project_code: "PARENT-1", project_name: "主项目" } : null,
    requirement_id: project_type === "SUBPROJECT" ? null : 1,
    quotation_summary: canViewQuotation ? { quote_id: 21, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false, pricing_method: "计件", unit_price: "1.25" } : null,
    signing_summary: canViewSigning ? {
      required: false, version: 1, can_manage: false, can_view_quotation: false, state: "NOT_REQUIRED", quote_id: 21, quote_round: 1, latest_quote_status: "SUCCEEDED", has_newer_quote: false,
      aidp_project_id: "", aidp_subproject_id: "", signing_confirmation_result: "", signing_confirmed_at: null,
      signing_file_id: null, signing_file_name: "", signing_file_content_type: "",
    } : null,
  };
  const capabilities: Capabilities = { ...legacyCapabilities, permissions_mode, operations: {
    "annotation.view_project": true, "annotation.view_quotation": canViewQuotation,
    "annotation.view_settlement_summary": true, "annotation.view_settlement_invoice": true,
    "annotation.view_settlement_receipt": true, "annotation.view_settlement_receivable": true,
  } };
  get.mockImplementation((path: string) => Promise.resolve(
    path.endsWith("/projects/{project_id}") ? ok(project)
      : path.endsWith("settlement-summary") ? ok({ invoice_status: "UNINVOICED", receipt_status: "UNPAID", batches: [], invoiced_amount: "345.67" })
        : ok({ count: 0, items: [] }),
  ));
  render(<AppProviders><ProjectDetail id={7} section="finance" manageAll={false} navigate={vi.fn()} capabilities={capabilities} /></AppProviders>);
}
it.each(["LEGACY", "GRANULAR"] as const)("opens authorized child financial adjustments without signing access in %s mode", async mode => {
  mountFinanceDetail("SUBPROJECT", mode);
  await screen.findByText("345.67");
  fireEvent.click(screen.getByRole("tab", { name: "报价财务差额" }));
  expect(await screen.findByRole("region", { name: "报价财务差额" })).toBeVisible();
  expect(get).toHaveBeenCalledWith(expect.stringContaining("quotation-adjustments"), expect.objectContaining({ params: { path: { project_id: 7 }, query: { offset: 0, limit: 20 } } }));
  for (const [label, column] of [["开票台账", "发票号码"], ["收款台账", "流水号"]]) {
    fireEvent.click(screen.getByRole("tab", { name: label }));
    await screen.findByRole("columnheader", { name: column });
    expect(screen.getByRole("heading", { name: "有权查看的财务项目" })).toBeVisible();
  }
  fireEvent.click(screen.getByRole("tab", { name: "分批进度" }));
  expect(await screen.findByText("345.67")).toBeVisible();
  expect(screen.getByRole("heading", { name: "有权查看的财务项目" })).toBeVisible();
});
it.each(["LEGACY", "GRANULAR"] as const)("keeps signing-only child finance from probing quotation data in %s mode", async mode => {
  mountFinanceDetail("SUBPROJECT", mode, false, true);
  await screen.findByText("345.67");
  expect(screen.queryByRole("tab", { name: "报价财务差额" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "开票台账" }));
  await screen.findByRole("columnheader", { name: "发票号码" });
  expect(get.mock.calls.some(([path]) => path.includes("quotation"))).toBe(false);
});
it.each(["LEGACY", "GRANULAR"] as const)("keeps the ordinary quotation-adjustment finance entry available in %s mode", async mode => {
  mountFinanceDetail("ORDINARY", mode);
  await screen.findByText("345.67");
  fireEvent.click(screen.getByRole("tab", { name: "报价财务差额" }));
  expect(await screen.findByRole("region", { name: "报价财务差额" })).toBeVisible();
  expect(get).toHaveBeenCalledWith(expect.stringContaining("quotation-adjustments"), expect.objectContaining({ params: { path: { project_id: 7 }, query: { offset: 0, limit: 20 } } }));
  expect(screen.getByRole("heading", { name: "有权查看的财务项目" })).toBeVisible();
});
it("loads summary only initially and fixes every ledger query to the current project", async () => {
  render(<ProjectFinance projectId={7} permissions={permissions} />);
  await screen.findByText("345.67");
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(expect.stringContaining("settlement-summary"), expect.objectContaining({ params: { path: { project_id: 7 } } }));
  for (const [label, endpoint] of [["开票台账", "invoices"], ["应收明细", "receivables"], ["收款台账", "receipts"]]) {
    fireEvent.click(screen.getByRole("tab", { name: label }));
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining(`/settlement/${endpoint}`), expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ offset: 0, limit: 20 }) } })));
  }
  expect(get.mock.calls.some(([path]) => path.endsWith("/projects"))).toBe(false);
});
it("does not create independent project receipts outside the unified cash commands", () => {
  render(<FinanceEditor kind="receipt" projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "登记收款" })).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});
it("clears summary and propagates a denied ledger request", async () => {
  const denied = vi.fn();
  render(<ProjectFinance projectId={7} permissions={permissions} onDenied={denied} />);
  await screen.findByText("345.67");
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("tab", { name: "开票台账" }));
  await waitFor(() => expect(denied).toHaveBeenCalled());
  expect(screen.queryByText("345.67")).not.toBeInTheDocument();
});

it("retires free invoice allocation even when an old caller supplies a project", () => {
  render(<FinanceEditor kind="invoice" projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "登记发票" })).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
});

it("keeps the selected ledger while loading another project", async () => {
  const { rerender } = render(<ProjectFinance projectId={7} permissions={permissions} />);
  await screen.findByText("345.67");
  fireEvent.click(screen.getByRole("tab", { name: "收款台账" }));
  await screen.findByRole("columnheader", { name: "流水号" });
  rerender(<ProjectFinance projectId={8} permissions={permissions} />);
  await screen.findByRole("columnheader", { name: "流水号" });
  expect(screen.getByRole("tab", { name: "收款台账" })).toHaveAttribute("aria-selected", "true");
});
it("preserves finance-only ledger access without offering a quotation-protected adjustment probe", async () => {
  render(<ProjectFinance projectId={7} permissions={{ ...permissions, can_view_settlement_summary: false, can_view_settlement_receivable: false, can_view_settlement_receipt: false }} />);
  await screen.findByRole("columnheader", { name: "发票号码" });
  expect(screen.queryByRole("tab", { name: "报价财务差额" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.includes("quotation"))).toBe(false);
});
it("keeps a summary-only difference notice informative without an unauthorized action", async () => {
  get.mockResolvedValue(ok({ invoice_status: "ADJUSTMENT_PENDING", receipt_status: "ADJUSTMENT_PENDING", quotation_adjustment_pending: true, batches: [] }));
  render(<ProjectFinance projectId={7} permissions={{ ...permissions, can_view_settlement_invoice: false, can_view_settlement_receipt: false, can_view_settlement_receivable: false }} />);
  expect(await screen.findByText("报价调整有未处理财务差额，请核对并处理相关票款。")).toBeVisible();
  expect(screen.queryByRole("button", { name: "查看财务差额" })).not.toBeInTheDocument();
});

it("loads complete project invoice matters through the scoped endpoint without finance workspace access", async () => {
  render(<AppProviders><ProjectFinance projectId={7} permissions={permissions} capabilities={{ ...legacyCapabilities, finance_access: false }} initialTab="requests" /></AppProviders>);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/invoice-matters", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ offset: 0, limit: 20 }) } })));
  expect(screen.getByRole("tab", { name: "开票事项" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("heading", { name: "开票事项" })).toBeVisible();
});
