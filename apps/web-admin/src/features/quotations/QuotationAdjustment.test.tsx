import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { QuotationAdjustmentPanel } from "./QuotationAdjustmentPanel";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { fullFinanceAccess, withFinanceFields } from "../../test/financeFixtures";
import { amendmentApi } from "./amendmentApi";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const adjustment = { id: 4, project_id: 12, batch_id: 6, amendment_id: 8, version: 2, status: "OPEN", target_amount: "70.00", invoiced_amount: "100.00", received_amount: "100.00", invoice_difference: "-30.00", receipt_difference: "-30.00", can_resolve: true, resolutions: [] };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ok(path.endsWith("resolution-context") ? { field_access: fullFinanceAccess("receipt"), available_methods: ["RECONCILE", "REFUND", "TRANSFER_ADVANCE"], adjustment: { ...adjustment, field_access: fullFinanceAccess("receipt") }, max_outgoing_amount: "30.00", receipts: [{ field_access: fullFinanceAccess("receipt"), id: 9, reference: "BANK-9", amount: "100.00", available_amount: "30.00" }], receipt_count: 1, transfer_projects: [], transfer_project_count: 0 } : { count: 1, items: [adjustment] }));
  post.mockResolvedValue(ok(adjustment));
});
it.each(["missing-option", "hidden-reference", "readonly-selection", "missing-context"])("projects %s financial receipt metadata before returning context", async mode => {
  const access = fullFinanceAccess("receipt");
  const optionAccess = mode === "missing-option" ? undefined : { ...access, ...(mode === "hidden-reference" ? { reference: { read: "hidden", editable: false, exportable: false } } : {}) };
  get.mockResolvedValue(ok({ field_access: mode === "missing-context" ? undefined : { ...access, ...(mode === "readonly-selection" ? { resolution_receipt: { read: "full", editable: false, exportable: false } } : {}) }, available_methods: ["RECONCILE", "REFUND"], adjustment: { ...adjustment, field_access: access }, max_outgoing_amount: "30.00", receipts: [{ field_access: optionAccess, id: 9, reference: "RAW-BANK-SECRET", amount: "9876.54", available_amount: "8765.43" }], receipt_count: 1, transfer_projects: [], transfer_project_count: 0 }));
  const context = await amendmentApi.resolutionContext(4, "", 0, new AbortController().signal);
  expect(context.receipts).toEqual([]);
  expect(JSON.stringify(context)).not.toContain("RAW-BANK-SECRET");
  expect(JSON.stringify(context)).not.toContain("9876.54");
  if (mode === "readonly-selection" || mode === "missing-context") expect(context.available_methods).not.toContain("REFUND");
  if (mode === "missing-context") expect(context.max_outgoing_amount).toBeNull();
});
it("does not display or select raw receipt options without their own map", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("resolution-context") ? { field_access: fullFinanceAccess("receipt"), available_methods: ["RECONCILE", "REFUND"], adjustment: { ...adjustment, field_access: fullFinanceAccess("receipt") }, max_outgoing_amount: "30.00", receipts: [{ id: 9, reference: "RAW-BANK-SECRET", amount: "9876.54", available_amount: "8765.43" }], receipt_count: 1, transfer_projects: [], transfer_project_count: 0 } : { count: 1, items: [adjustment] }));
  render(<AppProviders><QuotationAdjustmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  fireEvent.mouseDown(await screen.findByLabelText("处理方式"));
  fireEvent.click(screen.getByText("实际退款", { selector: ".ant-select-item-option-content" }));
  fireEvent.mouseDown(await screen.findByLabelText("原收款流水"));
  expect(screen.queryByText(/RAW-BANK-SECRET/)).not.toBeInTheDocument();
  expect(screen.queryByText(/8765\.43/)).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("requires evidence and uses exact typed refund payload without changing originals", async () => {
  const base = get.getMockImplementation()!;
  // Refunds record the paying bank account and actual refund date (defaults to today).
  get.mockImplementation(async (path: string, ...rest: unknown[]) => path.endsWith("/bank-account-options")
    ? ok(withFinanceFields({ count: 1, items: [{ id: 3, bank_name: "测试银行", name: "基本户", account_number: "6222", status: "ACTIVE" }] }, "bank"))
    : base(path, ...rest));
  render(<AppProviders><QuotationAdjustmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  fireEvent.mouseDown(await screen.findByLabelText("处理方式"));
  fireEvent.click(screen.getByText("实际退款", { selector: ".ant-select-item-option-content" }));
  fireEvent.mouseDown(await screen.findByLabelText("原收款流水"));
  fireEvent.click(screen.getByText("BANK-9 · 可用 30.00 CNY", { selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByLabelText("处理金额（CNY）"), { target: { value: "30.00" } });
  fireEvent.mouseDown(await screen.findByLabelText("银行账户"));
  fireEvent.click(await screen.findByText("测试银行 · 基本户 · 6222", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  await waitFor(() => expect(screen.getByText("请填写凭证链接")).toBeVisible());
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/refund" } });
  fireEvent.change(screen.getByLabelText("处理凭证编号"), { target: { value: "REFUND-30" } });
  fireEvent.change(screen.getByLabelText("处理说明"), { target: { value: "银行已退款" } });
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/resolve"), expect.objectContaining({ body: expect.objectContaining({ method: "REFUND", amount: "30.00", receipt_id: 9, target_project_id: null, version: 2, reference: "REFUND-30", bank_account_id: 3, business_date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) }) })));
});
it("does not offer processing for a read-only difference", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...adjustment, can_resolve: false }] }));
  render(<QuotationAdjustmentPanel projectId={12} />);
  expect(await screen.findByText("70.00")).toBeVisible();
  expect(screen.queryByRole("button", { name: "登记差额处理" })).not.toBeInTheDocument();
});
it("labels target-project search accurately and resets paged receipt context when searching", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("resolution-context") ? { field_access: fullFinanceAccess("receipt"), available_methods: ["RECONCILE", "REFUND", "TRANSFER_ADVANCE"], adjustment: { ...adjustment, field_access: fullFinanceAccess("receipt") }, max_outgoing_amount: "30.00", receipts: [{ field_access: fullFinanceAccess("receipt"), id: 9, reference: "BANK-9", amount: "100.00", available_amount: "30.00" }], receipt_count: 21, transfer_projects: [], transfer_project_count: 0 } : { count: 1, items: [adjustment] }));
  render(<AppProviders><QuotationAdjustmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  fireEvent.mouseDown(await screen.findByLabelText("处理方式"));
  fireEvent.click(screen.getByText("实际退款", { selector: ".ant-select-item-option-content" }));
  const search = await screen.findByLabelText("搜索同客户目标项目");
  expect(search).toHaveAttribute("placeholder", "搜索同客户目标项目名称或编号");
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining("resolution-context"), expect.objectContaining({ params: { path: { adjustment_id: 4 }, query: { search: "", offset: 20, limit: 20 } } })));
  // A new receipt context remounts the form and resets the processing method.
  fireEvent.mouseDown(await screen.findByLabelText("处理方式"));
  fireEvent.click(screen.getByText("实际退款", { selector: ".ant-select-item-option-content" }));
  const currentSearch = await screen.findByLabelText("搜索同客户目标项目");
  fireEvent.change(currentSearch, { target: { value: "目标项目" } });
  fireEvent.keyDown(currentSearch, { key: "Enter", code: "Enter", keyCode: 13 });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.stringContaining("resolution-context"), expect.objectContaining({ params: { path: { adjustment_id: 4 }, query: { search: "目标项目", offset: 0, limit: 20 } } })));
});
it("does not submit a late validated resolution after permission loss unmounts the editor", async () => {
  render(<AppProviders><QuotationAdjustmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  await screen.findByLabelText("处理方式");
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/evidence" } });
  fireEvent.change(screen.getByLabelText("处理凭证编号"), { target: { value: "LATE-1" } });
  fireEvent.change(screen.getByLabelText("处理说明"), { target: { value: "核实一致" } });
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  await act(async () => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  expect(post).not.toHaveBeenCalled();
});
