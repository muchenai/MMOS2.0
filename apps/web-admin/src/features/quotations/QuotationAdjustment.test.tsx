import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { QuotationAdjustmentPanel } from "./QuotationAdjustmentPanel";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const adjustment = { id: 4, project_id: 12, batch_id: 6, amendment_id: 8, version: 2, status: "OPEN", target_amount: "70.00", invoiced_amount: "100.00", received_amount: "100.00", invoice_difference: "-30.00", receipt_difference: "-30.00", can_resolve: true, resolutions: [] };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ok(path.endsWith("resolution-context") ? { adjustment, max_outgoing_amount: "30.00", receipts: [{ id: 9, reference: "BANK-9", amount: "100.00", available_amount: "30.00" }], receipt_count: 1, transfer_projects: [], transfer_project_count: 0 } : { count: 1, items: [adjustment] }));
  post.mockResolvedValue(ok(adjustment));
});
it("requires evidence and uses exact typed refund payload without changing originals", async () => {
  render(<AppProviders><QuotationAdjustmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记差额处理" }));
  fireEvent.mouseDown(await screen.findByLabelText("处理方式"));
  fireEvent.click(screen.getByText("实际退款", { selector: ".ant-select-item-option-content" }));
  fireEvent.mouseDown(await screen.findByLabelText("原收款流水"));
  fireEvent.click(screen.getByText("BANK-9 · 可用 30.00 CNY", { selector: ".ant-select-item-option-content" }));
  fireEvent.change(screen.getByLabelText("处理金额（CNY）"), { target: { value: "30.00" } });
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  await waitFor(() => expect(screen.getByText("请填写凭证链接")).toBeVisible());
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/refund" } });
  fireEvent.change(screen.getByLabelText("处理凭证编号"), { target: { value: "REFUND-30" } });
  fireEvent.change(screen.getByLabelText("处理说明"), { target: { value: "银行已退款" } });
  fireEvent.click(screen.getByRole("button", { name: "保存处理凭证" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/resolve"), expect.objectContaining({ body: expect.objectContaining({ method: "REFUND", amount: "30.00", receipt_id: 9, target_project_id: null, version: 2, reference: "REFUND-30" }) })));
});
it("does not offer processing for a read-only difference", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...adjustment, can_resolve: false }] }));
  render(<QuotationAdjustmentPanel projectId={12} />);
  expect(await screen.findByText("70.00")).toBeVisible();
  expect(screen.queryByRole("button", { name: "登记差额处理" })).not.toBeInTheDocument();
});
it("labels target-project search accurately and resets paged receipt context when searching", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("resolution-context") ? { adjustment, max_outgoing_amount: "30.00", receipts: [{ id: 9, reference: "BANK-9", amount: "100.00", available_amount: "30.00" }], receipt_count: 21, transfer_projects: [], transfer_project_count: 0 } : { count: 1, items: [adjustment] }));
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
