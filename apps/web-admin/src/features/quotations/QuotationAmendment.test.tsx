import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { quotationFixture } from "../../test/quotationFixture";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import QuotationPage from "./QuotationPage";
import TodoPage from "../todos/TodoPage";
import { BillingRequestRecordPage } from "../settlement/BillingRequests";
import { ReceiptList } from "../settlement/FinanceLedgers";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps = { can_request: true, can_apply: false, can_adjust_history: true, can_view_adjustments: true, can_review: false, can_withdraw: false };
const quote = { ...quotationFixture, status: "SUCCEEDED", stage: "SUCCEEDED", project_status: "OPERATING" };
const preview = { fingerprint: "fresh-facts", before: { unit_price: "2.123456" }, after: { unit_price: "3.123456" }, history: [] };
let context = { quotation: quote, capabilities: caps, pending_amendment_id: null as number | null };
const navigate = vi.fn();
beforeEach(() => {
  vi.resetAllMocks();
  context = structuredClone({ quotation: quote, capabilities: caps, pending_amendment_id: null });
  get.mockImplementation(async (path: string) => ok(path.endsWith("quotation-amendment-context") ? context : { count: 0, items: [] }));
  post.mockImplementation(async (path: string) => ok(path.endsWith("preview") ? preview : { id: 8, status: "SUBMITTED" }));
});
const mount = () => render(<AppProviders><QuotationPage path="/quotations/12/amend" navigate={navigate} /></AppProviders>);
it("explains a REQUIRED amendment without offering direct application", async () => {
  get.mockResolvedValue(ok({ ...context, capabilities: { ...caps, submission_policy: { kind: "QUOTATION_AMENDMENT", mode: "REQUIRED", policy_version_id: 8, direct: false, blocked_reason: "" } } }));
  mount();
  expect(await screen.findByText(/本次报价规则 · 已生效报价修改 · 必须审批/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存并生效" })).not.toBeInTheDocument();
});
it("limits the reason to 1000 characters and updates its count while typing and clearing", async () => {
  mount();
  const input = await screen.findByLabelText("修改原因");
  expect(screen.getByText("0 / 1000")).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "客户要求调整" } });
  expect(screen.getByText("6 / 1000")).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "因".repeat(1000) } });
  expect(screen.getByText("1000 / 1000")).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "😀".repeat(1001) } });
  expect(input).toHaveValue("😀".repeat(1000));
  expect(screen.getByText("1000 / 1000")).toBeInTheDocument();
  fireEvent.change(input, { target: { value: "" } });
  expect(screen.getByText("0 / 1000")).toBeInTheDocument();
});
async function edit() {
  fireEvent.change(await screen.findByLabelText("拟修改单价"), { target: { value: "3.123456" } });
  fireEvent.change(screen.getByLabelText("修改原因"), { target: { value: "客户确认新单价" } });
}
async function impact() {
  fireEvent.click(screen.getByRole("button", { name: "预览修改影响" }));
  await screen.findByRole("heading", { name: "修改影响预览" });
}
it("submits a PM proposal with exact decimal and preview without applying it", async () => {
  mount(); await edit(); await impact();
  fireEvent.click(screen.getByRole("button", { name: "提交修改审核" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/quotations/12/amendments/8", { replace: true }));
  expect(post).toHaveBeenLastCalledWith("/api/v1/annotation-projects/projects/{project_id}/quotation-amendments", expect.objectContaining({ body: expect.objectContaining({ direct: false, version: 7, unit_price: "3.123456", preview_fingerprint: "fresh-facts", reason: "客户确认新单价" }) }));
});
it("offers immediate apply only from backend capability", async () => {
  context.capabilities = { ...caps, can_request: false, can_apply: true };
  mount(); await edit(); await impact();
  expect(screen.queryByRole("button", { name: "提交修改审核" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith(expect.stringContaining("quotation-amendments"), expect.objectContaining({ body: expect.objectContaining({ direct: true }) })));
});
it("invalidates a preview when reason changes and discards late old preview", async () => {
  let resolve!: (value: ReturnType<typeof ok>) => void;
  post.mockImplementation(() => new Promise(r => { resolve = r; }));
  mount(); await edit();
  fireEvent.click(screen.getByRole("button", { name: "预览修改影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  fireEvent.change(screen.getByLabelText("修改原因"), { target: { value: "重新协商" } });
  await act(async () => resolve(ok(preview)));
  expect(screen.queryByRole("heading", { name: "修改影响预览" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "提交修改审核" })).toBeDisabled();
});
it.each([401, 403, 404])("clears the entire editor when a stale preview denies access with %s", async status => {
  let resolve!: (value: { error: { detail: string }; response: Response }) => void;
  post.mockImplementation(() => new Promise(r => { resolve = r; }));
  get.mockImplementation(async (path: string) => ok(path.endsWith("quotation-amendment-context") ? context : { count: 1, items: [{ batch_id: 1, title: "敏感历史批次", amount: "100.00", status: "ACCEPTED", version: 1, selectable: true, blocked_reason: "" }] }));
  mount(); await edit();
  fireEvent.click(await screen.findByLabelText("调整敏感历史批次"));
  fireEvent.click(screen.getByRole("button", { name: "预览修改影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  fireEvent.change(screen.getByLabelText("修改原因"), { target: { value: "请求期间改动草稿" } });
  fireEvent.change(screen.getByLabelText("敏感历史批次目标金额"), { target: { value: "70.00" } });
  await act(async () => resolve({ error: { detail: "权限已撤销" }, response: new Response(null, { status }) }));
  expect(await screen.findByText(/已清除页面资料/)).toBeVisible();
  expect(screen.queryByLabelText("修改原因")).not.toBeInTheDocument();
  expect(screen.queryByText(quote.project_name)).not.toBeInTheDocument();
  expect(screen.queryByText("敏感历史批次")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "修改影响预览" })).not.toBeInTheDocument();
});
it.each([401, 403, 404])("clears the entire editor when a controlled upload denies access with %s", async status => {
  mount(); await edit(); await impact();
  post.mockResolvedValueOnce({ error: { detail: "附件权限已撤销" }, response: new Response(null, { status }) });
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByText(/已清除页面资料/)).toBeVisible();
  expect(screen.queryByLabelText("修改原因")).not.toBeInTheDocument();
  expect(screen.queryByText(quote.project_name)).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "修改影响预览" })).not.toBeInTheDocument();
  expect(screen.queryByText("历史批次目标金额（可选）")).not.toBeInTheDocument();
});
it("refreshes stale base version after conflict and preserves entered terms", async () => {
  mount(); await edit(); await impact();
  context = { ...context, quotation: { ...quote, version: 9, unit_price: "2.999999" } };
  post.mockResolvedValueOnce({ error: { detail: "财务事实已变化" }, response: new Response(null, { status: 409 }) });
  fireEvent.click(screen.getByRole("button", { name: "提交修改审核" }));
  await screen.findByText(/财务事实已变化/);
  await waitFor(() => expect(get.mock.calls.filter(([p]) => p.endsWith("quotation-amendment-context"))).toHaveLength(2));
  expect(screen.getByLabelText("拟修改单价")).toHaveValue("3.123456");
  expect(screen.getByLabelText("修改原因")).toHaveValue("客户确认新单价");
  post.mockResolvedValue(ok(preview)); await impact();
  expect(post).toHaveBeenLastCalledWith(expect.stringContaining("preview"), expect.objectContaining({ body: expect.objectContaining({ version: 9 }) }));
});
it.each([401, 403, 404])("clears draft and sensitive preview on %s", async status => {
  mount(); await edit(); await impact();
  get.mockResolvedValue({ error: { detail: "权限已撤销" }, response: new Response(null, { status }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(await screen.findByText(/已清除页面资料/)).toBeVisible();
  expect(screen.queryByLabelText("修改原因")).not.toBeInTheDocument();
  expect(screen.queryByText("3.123456")).not.toBeInTheDocument();
});
it("renders amendment review separately from original signing review", async () => {
  get.mockResolvedValue(ok({ id: 4, title: "报价修改", type: "PROJECT_QUOTATION_AMENDMENT", can_review: true, status: "PENDING", round: 1, created_at: "2026-10-15T00:00:00Z", submitted_snapshot: {}, amendment: { id: 8, project_id: 12, quote_id: 21, version: 2, base_version: 7, status: "SUBMITTED", ...preview, reason: "新约定", review_reason: "", capabilities: { ...caps, can_review: true } } }));
  render(<AppProviders><TodoPage path="/todos/4" navigate={navigate} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "通过修改并生效" })).toBeVisible();
  expect(screen.queryByLabelText("确认结果")).not.toBeInTheDocument();
  expect(screen.getByRole("table", { name: "报价修改前后对比" })).toHaveTextContent("2.123456");
});
it.each([
  ["SUBMITTED", "PENDING", "待审核申请尚未改变当前有效报价。"],
  ["APPLIED", "APPROVED", "此修改已生效，原签单审核记录另行保留。"],
  ["RETURNED", "RETURNED", "此修改已退回，原签单审核记录另行保留。"],
  ["WITHDRAWN", "CANCELLED", "此修改已撤回，原签单审核记录另行保留。"],
])("describes %s amendment state when reading a %s todo", async (status, todoStatus, notice) => {
  get.mockResolvedValue(ok({ id: 4, title: "报价修改", type: "PROJECT_QUOTATION_AMENDMENT", can_review: false, status: todoStatus, round: 1, created_at: "2026-10-15T00:00:00Z", submitted_snapshot: {}, amendment: { id: 8, project_id: 12, quote_id: 21, version: 2, base_version: 7, status, ...preview, reason: "新约定", review_reason: "", capabilities: caps } }));
  render(<AppProviders><TodoPage path="/todos/4" navigate={navigate} /></AppProviders>);
  expect(await screen.findByText(notice)).toBeVisible();
  if (status !== "SUBMITTED") expect(screen.queryByText("待审核申请尚未改变当前有效报价。")).not.toBeInTheDocument();
  expect(screen.getByRole("table", { name: "报价修改前后对比" })).toHaveTextContent("3.123456");
  expect(screen.queryByRole("button", { name: "通过修改并生效" })).not.toBeInTheDocument();
});
it("preserves original billing amount alongside current target and pending difference", async () => {
  // The project detail DTO is map-free; it carries its own project-scoped fields.
  get.mockResolvedValue(ok({ id: 7, project_id: 12, acceptance_no: "AMEND-1", amount: "100.00", current_target_amount: "70.00", invoice_status: "ADJUSTMENT_PENDING", receipt_status: "ADJUSTMENT_PENDING", status: "PENDING" }));
  render(<BillingRequestRecordPage id={7} projectId={12} navigate={navigate} />);
  expect(await screen.findByText("100.00")).toBeVisible();
  expect(screen.getByText("70.00")).toBeVisible();
  expect(screen.getAllByText("差额待处理")).toHaveLength(2);
});
it("distinguishes an internal transfer from bank cash in the receipt ledger", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 5, project_id: 12, source_kind: "INTERNAL_TRANSFER", amount: "30.00", unallocated_amount: "30.00", reference: "TRANSFER-1", allocations: [], status: "POSTED" }] }));
  render(<ReceiptList projectId={12} canRecord={false} />);
  expect(await screen.findByText("历史内部转预收")).toBeVisible();
  expect(screen.queryByText("银行到账")).not.toBeInTheDocument();
});
it("reuses idempotency after an uncertain submission response", async () => {
  mount(); await edit(); await impact();
  post.mockRejectedValueOnce(new Error("网络连接中断"));
  fireEvent.click(screen.getByRole("button", { name: "提交修改审核" }));
  await screen.findByText("网络连接中断");
  const first = post.mock.calls.at(-1)![1].body;
  fireEvent.click(screen.getByRole("button", { name: "提交修改审核" }));
  await waitFor(() => expect(navigate).toHaveBeenCalled());
  expect(post.mock.calls.at(-1)![1].body.idempotency_key).toBe(first.idempotency_key);
});
it("exposes a labeled reason field and withdraws the owner proposal without approval", async () => {
  const row = { id: 8, project_id: 12, quote_id: 21, version: 1, base_version: 7, actor_id: 2, reviewer_id: null, created_at: "2026-10-15T00:00:00Z", decided_at: null, status: "SUBMITTED", ...preview, reason: "撤回前申请", review_reason: "", capabilities: { ...caps, can_withdraw: true } };
  get.mockResolvedValue(ok(row));
  render(<AppProviders><QuotationPage path="/quotations/12/amendments/8" navigate={navigate} /></AppProviders>);
  fireEvent.change(await screen.findByLabelText("处理原因"), { target: { value: "重新协商" } });
  fireEvent.click(screen.getByRole("button", { name: "撤回修改申请" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/withdraw"), expect.objectContaining({ body: { version: 1, reason: "重新协商" } })));
});
it("history target changes invalidate preview without losing selection on server pagination", async () => {
  get.mockImplementation(async (path: string, args: { params: { query?: { offset: number } } }) => ok(path.endsWith("quotation-amendment-context") ? context : path.endsWith("quotation-history-candidates") ? { count: 21, items: args.params.query?.offset === 20 ? [{ batch_id: 2, title: "第二页批次", amount: "40.00", status: "ACCEPTED", version: 1, selectable: true, blocked_reason: "" }] : [{ batch_id: 1, title: "首批", amount: "100.00", status: "ACCEPTED", version: 1, selectable: true, blocked_reason: "" }] } : { count: 0, items: [] }));
  mount(); await edit();
  fireEvent.click(await screen.findByLabelText("调整首批"));
  await impact();
  fireEvent.change(screen.getByLabelText("首批目标金额"), { target: { value: "70.00" } });
  expect(screen.queryByRole("heading", { name: "修改影响预览" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await screen.findByLabelText("调整第二页批次");
  expect(screen.getByText(/首批：100.00/)).toHaveTextContent("70");
  await impact();
  expect(post).toHaveBeenLastCalledWith(expect.stringContaining("preview"), expect.objectContaining({ body: expect.objectContaining({ history: [{ batch_id: 1, target_amount: "70" }] }) }));
});
it.each([
  ["800.000000", "800.00", "800", "900.000000", "900.00"],
  ["0.012500", "0.0125", "0.0125", "12.500000", "12.50"],
  ["12.5", "12.50", "12.5", "3.123456", "3.123456"],
])("formats amendment header, initial input, and preview comparison unit_price (%s -> %s)", async (rawUnitPrice, expectedPrice, expectedInput, rawNextPrice, expectedNextPrice) => {
  context = { ...context, quotation: { ...quote, unit_price: rawUnitPrice } };
  post.mockImplementation(async (path: string) => ok(path.endsWith("preview")
    ? { fingerprint: "fresh-facts", before: { unit_price: rawUnitPrice }, after: { unit_price: rawNextPrice }, history: [] }
    : { id: 8, status: "SUBMITTED" }));
  mount();
  expect(await screen.findByText(`TEST-012 · 单价 ${expectedPrice} CNY`)).toBeVisible();
  if (rawUnitPrice !== expectedPrice) {
    expect(screen.queryByText(`TEST-012 · 单价 ${rawUnitPrice} CNY`)).not.toBeInTheDocument();
  }
  expect(screen.getByLabelText("拟修改单价")).toHaveValue(expectedInput);
  fireEvent.change(screen.getByLabelText("修改原因"), { target: { value: "调整单价精度核对" } });
  await impact();
  const table = screen.getByRole("table", { name: "报价修改前后对比" });
  const priceRow = table.querySelectorAll('[role="row"]')[2];
  const cells = priceRow.querySelectorAll('[role="cell"]');
  expect(cells[0]).toHaveTextContent(`修改前${expectedPrice}`);
  expect(cells[1]).toHaveTextContent(`拟修改后${expectedNextPrice}`);
  expect(cells[0].textContent).toBe(`修改前${expectedPrice}`);
  expect(cells[1].textContent).toBe(`拟修改后${expectedNextPrice}`);
});
it("formats unit_price without trailing zeros on the amendment record review page", async () => {
  const row = { id: 8, project_id: 12, quote_id: 21, version: 1, base_version: 7, actor_id: 2, reviewer_id: null, created_at: "2026-10-15T00:00:00Z", decided_at: null, status: "APPLIED", before: { unit_price: "800.000000" }, after: { unit_price: "850.500000" }, history: [], reason: "单价调优", review_reason: "", capabilities: caps };
  get.mockResolvedValue(ok(row));
  render(<AppProviders><QuotationPage path="/quotations/12/amendments/8" navigate={navigate} /></AppProviders>);
  const table = await screen.findByRole("table", { name: "报价修改前后对比" });
  expect(table).toHaveTextContent("800.00");
  expect(table).toHaveTextContent("850.50");
  expect(table).not.toHaveTextContent("800.000000");
  expect(table).not.toHaveTextContent("850.500000");
});
