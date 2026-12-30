import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { useState } from "react";
import type { Schema } from "../projects/api";
import QuotationPage from "./QuotationPage";
import { QuotationReadOnly } from "./QuotationDrawer";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { quotationFixture } from "../../test/quotationFixture";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps = { can_confirm_signing: false, can_submit_directly: false, can_adjust_history: false, can_apply_amendment: false, can_request_amendment: false, can_create: true, can_edit: false, can_submit: false, can_review: false, can_requote: false };
const source: Schema["QuotationSource"] = { project_type: "ORDINARY", project_id: 12, project_code: "AC202609300012", project_name: "报价项目", customer_id: 2, customer_name: "真实客户", requirement_id: 3, requirement_code: "REQ-3", requirement_name: "需求", requirement_pricing_method: "计件", initiation_id: 4, initiation_status: "APPROVED", pm_id: 8, pm_name: "项目PM", trial_id: 5, trial_result: "SUCCESS", trial_status: "SUCCEEDED", trial_result_revision_id: 6, trial_result_revision: 1 };
const row: Schema["QuotationListItem"] = { flow_revision: 1, project_type: "ORDINARY", project_id: 12, project_code: source.project_code, project_name: source.project_name, customer_name: source.customer_name, pm_name: source.pm_name, project_status: "WAITING_QUOTE", quote_id: null, pricing_method: null, unit_price: null, submitted_round_count: 0, stage: "WAITING_QUOTE", updated_at: "2026-09-30T00:00:00Z", capabilities: caps };
const quote: Schema["QuotationOut"] = { ...quotationFixture, source_type: "ORDINARY", source_application_id: null, ...row, quote_id: 21, pricing_method: "计件", unit_price: "1.123456", stage: "SUBMITTED", status: "SUBMITTED", round: 1, previous_quote_id: null, version: 2, currency: "CNY", project_plan: "保留计划", theoretical_output: "按阶段估算", profit_file_id: null, profit_url: "https://example.com/profit", created_by_id: 8, submitted_by_id: 8, submitted_at: "2026-09-30T00:00:00Z", created_at: "2026-09-30T00:00:00Z", source, events: [], history: [], capabilities: { ...caps, can_create: false } };
const context: Schema["QuotationContext"] = { flow_revision: 1, requires_signing_confirmation: false, project_id: 12, commercial_workflow_version: 2, eligible: true, blocked_reason: "", source, latest_quote: null, history: [], pricing_methods: ["包时", "包天", "包月", "计件"], capabilities: caps };
let current: Schema["QuotationContext"];
beforeEach(() => {
  sessionStorage.clear();
  vi.resetAllMocks(); current = structuredClone(context);
  get.mockImplementation(async (path: string) => path.endsWith("quotation-context") ? ok(current) : path.endsWith("projects/{project_id}") ? ok({ status: "WAITING_QUOTE" }) : path.endsWith("quotations/{quote_id}") ? ok(quote) : ok({ count: 25, summary: { WAITING_QUOTE: 3, DRAFT: 2, RETURNED: 1, SUBMITTED: 4, SUCCEEDED: 5 }, items: [row] }));
  post.mockImplementation(async () => { current = { ...current, latest_quote: quote, capabilities: quote.capabilities }; return ok(quote); });
  patch.mockResolvedValue(ok(quote));
});
const mount = (path = "/quotations") => render(<AppProviders><QuotationPage path={path} navigate={vi.fn()} /></AppProviders>);
it("starts a fresh supplementary quote after termination and submits the closure reference", async () => {
  current = {
    ...context, flow_revision: 7,
    source: { ...source, manual_closure_id: 45, trial_result: "", trial_result_revision_id: null },
    latest_quote: { ...quote, status: "TERMINATED", stage: "TERMINATED", project_status: "CLOSED" },
    capabilities: { ...caps, can_create: false, can_requote: true, can_submit_directly: true },
  };
  mount("/quotations/12");
  expect(await screen.findByRole("heading", { name: "补充报价" })).toBeVisible();
  expect(screen.getByLabelText("项目计划")).toHaveValue("");
  expect(screen.getByLabelText("理论利润测算表")).toHaveValue("");
  expect(screen.queryByText(/进入待启动/)).not.toBeInTheDocument();
  await fillPrice("5.25");
  fireEvent.click(screen.getByRole("button", { name: "提交补充报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/quotations", expect.objectContaining({
    body: expect.objectContaining({ project_id: 12, manual_closure_id: 45, unit_price: "5.25", submit: true }),
  })));
  expect(patch).not.toHaveBeenCalled();
});
it("allows quotation submission when project signing remains pending", async () => {
  current = { ...current, flow_revision: 7, requires_signing_confirmation: true, capabilities: { ...caps, can_submit_directly: true } };
  mount("/quotations/12");
  await screen.findByLabelText("单价");
  await fillPrice();
  fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body).toMatchObject({ submit: true, unit_price: "1.123456" });
  expect(post.mock.calls[0][1].body).not.toHaveProperty("signing_file_id");
  expect(screen.queryByLabelText("确认时间（北京时间）")).not.toBeInTheDocument();
});
it("does not offer obsolete quote signing writes even with the old capability", async () => {
  const signedLater = { ...quote, flow_revision: 7, status: "SUCCEEDED", stage: "SUCCEEDED" as const, requires_signing_confirmation: true, capabilities: { ...caps, can_create: false, can_confirm_signing: true } };
  current = { ...current, flow_revision: 7, latest_quote: signedLater, capabilities: signedLater.capabilities };
  mount("/quotations/12");
  await screen.findByText("保留计划");
  expect(screen.queryByRole("button", { name: "保存签单确认" })).not.toBeInTheDocument();
});
it("explains mandatory review using the server policy while independent bypass is unavailable", async () => {
  current = { ...context, capabilities: { ...caps, submission_policy: { kind: "ORDINARY_QUOTATION", mode: "REQUIRED", policy_version_id: 7, direct: false, blocked_reason: "" } } };
  mount("/quotations/12");
  expect(await screen.findByText(/本次报价规则 · 主项目首次报价 · 必须审批/)).toBeInTheDocument();
  expect(screen.queryByText(/提交后报价自动通过/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "提交项目报价" })).toBeEnabled();
});
it("shows the effective child quote and permitted revision entry without first-round quote actions", async () => {
  const childQuote: Schema["QuotationOut"] = {
    ...quote, project_type: "SUBPROJECT", source_type: "SUBPROJECT", source_application_id: 44,
    status: "SUCCEEDED", stage: "SUCCEEDED", project_status: "OPERATING", unit_price: "3.500000",
    source: { ...source, project_type: "SUBPROJECT", requirement_id: null, requirement_code: null,
      requirement_name: "", requirement_pricing_method: "", trial_id: null, trial_result: "", trial_status: "",
      trial_result_revision_id: null, trial_result_revision: null },
    capabilities: { ...caps, can_create: false, can_request_amendment: true },
  };
  current = { ...current, eligible: false, latest_quote: childQuote, capabilities: childQuote.capabilities, source: childQuote.source };
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("当前生效单价（CNY）")).toBeVisible();
  expect(screen.getByText("3.50", { exact: true })).toBeVisible();
  expect(screen.queryByText("3.500000")).not.toBeInTheDocument();
  expect(screen.queryByText(/报价标识/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "修改报价" }));
  expect(navigate).toHaveBeenCalledWith("/quotations/12/amend");
  expect(screen.queryByRole("button", { name: "提交项目报价" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过报价" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("opens the exact read-only quotation round linked from the project signing record", async () => {
  mount("/quotations/12/history/21");
  expect(await screen.findByText("保留计划")).toBeVisible();
  expect(screen.queryByRole("button", { name: "通过报价" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交项目报价" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/quotations/{quote_id}", expect.objectContaining({ params: { path: { quote_id: 21 } } }));
});
it("rejects a historical quotation link whose project does not match", async () => {
  mount("/quotations/99/history/21");
  expect(await screen.findByText(/当前无权访问或记录不存在/)).toBeVisible();
  expect(screen.queryByText("保留计划")).not.toBeInTheDocument();
});
it("opens the quotation form from the price cell without submitting", async () => {
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations" navigate={navigate} /></AppProviders>);
  const record = await screen.findByRole("row", { name: /AC202609300012/ });
  fireEvent.click(within(record).getByText("项目PM"));
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/quotations/12");
  expect(post).not.toHaveBeenCalled();
  expect(patch).not.toHaveBeenCalled();
});

it("scrolls overflowing quotation rows on drag and opens the row on a subsequent click", async () => {
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations" navigate={navigate} /></AppProviders>);
  const cell = await screen.findByRole("cell", { name: "项目PM" });
  const body = cell.closest<HTMLElement>(".ant-table-body, .ant-table-content")!;
  Object.defineProperties(body, { scrollWidth: { value: 1400 }, clientWidth: { value: 900 } });
  // jsdom supplies pointer events but does not implement pointer capture.
  const dragArea = body.closest(".ant-table-wrapper")!.parentElement!;
  Object.assign(dragArea, { setPointerCapture: vi.fn(), hasPointerCapture: () => true, releasePointerCapture: vi.fn() });
  const pointer = { pointerType: "mouse", pointerId: 1, button: 0, clientY: 80 };
  fireEvent.pointerDown(cell, { ...pointer, clientX: 400 });
  fireEvent.pointerMove(cell, { ...pointer, clientX: 270 });
  fireEvent.pointerUp(cell, { ...pointer, clientX: 270 });
  fireEvent.click(cell, { detail: 1 });
  expect(body.scrollLeft).toBe(130);
  expect(navigate).not.toHaveBeenCalled();

  fireEvent.pointerDown(cell, { ...pointer, clientX: 300 });
  fireEvent.pointerUp(cell, { ...pointer, clientX: 300 });
  fireEvent.click(cell, { detail: 1 });
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/quotations/12");
});

it.each(["WAITING_QUOTE", "DRAFT", "RETURNED"] as const)("opens %s rows directly in the quotation form", async stage => {
  get.mockResolvedValue(ok({ count: 1, summary: {}, items: [{ ...row, stage }] }));
  const navigate = vi.fn();
  const view = render(<AppProviders><QuotationPage path="/quotations" navigate={navigate} /></AppProviders>);
  fireEvent.click(await within(view.container).findByRole("button", { name: "报价项目" }));
  expect(navigate).toHaveBeenLastCalledWith("/quotations/12");
});

it("opens successful quotation rows and their action in quotation detail", async () => {
  get.mockResolvedValue(ok({ count: 1, summary: {}, items: [{ ...row, stage: "SUCCEEDED", quote_id: 9, project_status: "OPERATING" }] }));
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations" navigate={navigate} /></AppProviders>);
  const record = await screen.findByRole("row", { name: /AC202609300012/ });
  fireEvent.click(within(record).getByRole("button", { name: "报价项目" }));
  fireEvent.click(within(record).getByRole("button", { name: "查看详情" }));
  expect(navigate.mock.calls).toEqual([["/quotations/12"], ["/quotations/12"]]);
  expect(post).not.toHaveBeenCalled();
});

it("keeps existing quotation details accessible to read-only returned quote viewers", async () => {
  get.mockResolvedValue(ok({ count: 1, summary: {}, items: [{ ...row, stage: "RETURNED", quote_id: 9, capabilities: { ...caps, can_create: false } }] }));
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations" navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledWith("/quotations/12");
});

it("keeps quotation summary and history alongside the editable draft", async () => {
  post.mockImplementation(async () => {
    const draft = { ...quote, status: "DRAFT", capabilities: { ...caps, can_create: false, can_edit: true } };
    current = { ...context, latest_quote: draft, capabilities: draft.capabilities } as Schema["QuotationContext"];
    return ok(draft);
  });
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={navigate} /></AppProviders>);
  expect(await screen.findByLabelText("单价")).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "处理记录" })).toBeInTheDocument();
  expect(screen.queryByText("项目关联字段")).not.toBeInTheDocument();
  expect(screen.getByText("提交后生成")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}", expect.anything());
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(screen.getByLabelText("单价")).toHaveValue("1.123456"));
  expect(navigate).not.toHaveBeenCalled();
});

it("validates and submits from the standalone quotation form", async () => {
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "提交项目报价" }));
  expect(await screen.findByText("请填写单价")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  await fillPrice();
  fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));
  await screen.findByText("当前报价");
  expect(navigate).not.toHaveBeenCalled();
  expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/quotations", expect.objectContaining({ body: expect.objectContaining({ project_id: 12, submit: true, unit_price: "1.123456" }) }));
});

it.each([{ draft: false, revision: 1 }, { draft: true, revision: 1 }, { draft: false, revision: 7 }, { draft: true, revision: 7 }])("submits quotation without writing signing data (draft=$draft, revision=$revision)", async ({ draft, revision }) => {
  current = { ...context, flow_revision: revision, requires_signing_confirmation: true, capabilities: { ...caps, can_submit_directly: true },
    latest_quote: draft ? { ...quote, status: "DRAFT", version: 3, signing_file_id: 73, aidp_project_id: "historical" } : null };
  patch.mockResolvedValue(ok({ ...quote, status: "DRAFT", version: 4 }));
  post.mockImplementation(async () => {
    const succeeded = { ...quote, status: "SUCCEEDED", stage: "SUCCEEDED" as const };
    current = { ...current, latest_quote: succeeded, capabilities: succeeded.capabilities };
    return ok(succeeded);
  });
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={navigate} /></AppProviders>);
  await screen.findByLabelText("单价");
  await fillPrice();
  fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));
  await screen.findByText("当前报价");
  expect(screen.getByRole("tab", { name: "处理记录" })).toBeVisible();
  expect(navigate).not.toHaveBeenCalled();
  for (const [, options] of [...post.mock.calls, ...patch.mock.calls]) {
    for (const field of ["aidp_project_id", "aidp_subproject_id", "signing_confirmation_result", "signing_confirmed_at", "signing_file_id"])
      expect(options.body).not.toHaveProperty(field);
  }
});

it("redirects a legacy editing link to the full canonical detail", async () => {
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12/edit" navigate={navigate} /></AppProviders>);
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/quotations/12", { replace: true }));
});

it("clears the editing form after permission revocation", async () => {
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={vi.fn()} /></AppProviders>);
  await screen.findByLabelText("单价");
  get.mockResolvedValue({ error: { detail: "权限已撤销" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
  expect(screen.queryByLabelText("单价")).not.toBeInTheDocument();
});
const open = async () => { mount("/quotations/12"); return screen.findByRole("region", { name: "项目报价" }); };
const dialogButton = (name: string) => within(screen.getByRole("region", { name: "项目报价" })).getByRole("button", { name });
const fillPrice = async (price = "1.123456") => {
  fireEvent.mouseDown(screen.getByLabelText("计价方式"));
  const dropdown = document.querySelector(".ant-select-dropdown")!;
  const choices = Array.from(dropdown.querySelectorAll(".ant-select-item-option-content"));
  expect(choices.map(choice => choice.textContent)).toEqual(["包时", "包天", "包月", "计件"]);
  fireEvent.click(choices[3]);
  fireEvent.change(screen.getByRole("spinbutton", { name: "单价" }), { target: { value: price } });
};

it("focuses the current quote and separates records and related identifiers", async () => {
  current = { ...context, latest_quote: quote, capabilities: quote.capabilities };
  await open();
  expect(await screen.findByRole("tab", { name: "报价内容", selected: true })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "报价项目" })).toBeInTheDocument();
  expect(screen.getByText("保留计划")).toBeVisible();
  expect(screen.queryByText("试标标识")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "关联信息" }));
  expect(await screen.findByText("试标标识")).toBeVisible();
  fireEvent.click(screen.getByRole("tab", { name: "处理记录" }));
  expect(await screen.findByRole("columnheader", { name: "操作人" })).toBeVisible();
});

it("refreshes object quotation capabilities when write authorization is revoked", async () => {
  await open();
  await screen.findByRole("button", { name: "提交项目报价" });
  current = { ...current, capabilities: { ...caps, can_create: false } };
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByRole("button", { name: "提交项目报价" })).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("does not restore quotation write controls from an initial response superseded by permission change", async () => {
  let resolveOld!: (value: ReturnType<typeof ok>) => void;
  const oldResponse = new Promise<ReturnType<typeof ok>>((resolve) => { resolveOld = resolve; });
  const baseGet = get.getMockImplementation()!;
  let first = true;
  get.mockImplementation((path: string, ...args: unknown[]) => {
    if (path.endsWith("quotation-context") && first) { first = false; return oldResponse; }
    return baseGet(path, ...args);
  });
  await open();
  current = { ...current, capabilities: { ...caps, can_create: false } };
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await screen.findByText("提交后生成");
  await act(async () => resolveOld(ok(context)));
  expect(screen.queryByRole("button", { name: "提交项目报价" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("单价")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("opens a dedicated quotation detail screen and returns to the list", async () => {
  const navigate = vi.fn();
  render(<AppProviders><QuotationPage path="/quotations/12" navigate={navigate} /></AppProviders>);
  await screen.findByText("提交后生成");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "待报价" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回列表" }));
  expect(navigate).toHaveBeenCalledWith("/quotations");
});

it("keeps the selected list stage when returning from a project-name link", async () => {
  function Flow() { const [path, navigate] = useState("/quotations"); return <QuotationPage path={path} navigate={navigate} />; }
  render(<AppProviders><Flow /></AppProviders>);
  await screen.findByText("报价项目");
  fireEvent.click(screen.getByRole("tab", { name: "待报价" }));
  fireEvent.click(await screen.findByRole("button", { name: "报价项目" }));
  await screen.findByLabelText("单价");
  fireEvent.click(screen.getByRole("button", { name: "返回列表" }));
  expect(screen.getByRole("tab", { name: "待报价" })).toHaveAttribute("aria-selected", "true");
});

it("loads aggregate tabs and backend pagination", async () => {
  mount(); await screen.findByText("报价项目");
  expect(screen.queryByRole("columnheader", { name: "客户" })).not.toBeInTheDocument();
  expect(within(screen.getByRole("cell", { name: /报价项目/ })).getByText(row.customer_name)).toBeVisible();
  expect(screen.queryByRole("heading", { name: "报价管理" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("待报价数量")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "待报价" }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toEqual({ search: "", stage: "ACTIONABLE", offset: 0, limit: 20 }));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query.offset).toBe(20));
  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  await waitFor(() => expect(get.mock.lastCall?.[1].params.query).toMatchObject({ stage: "SUBMITTED", offset: 0 }));
});

it("opens unquoted projects directly with real IDs and submits decimal text", async () => {
  current = { ...context, source: { ...source, requirement_pricing_method: "" } };
  const dialog = await open(); await screen.findByText("提交后生成");
  fireEvent.click(screen.getByRole("tab", { name: "关联信息" }));
  for (const id of ["12", "REQ-3", "5", "4"]) expect(within(dialog).getByText(id, { exact: true })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "报价内容" }));
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText("请选择计价方式"); expect(post).not.toHaveBeenCalled();
  await fillPrice();
  fireEvent.change(screen.getByLabelText("理论产值"), { target: { value: "按阶段描述" } });
  fireEvent.click(dialogButton("提交项目报价"));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/quotations", expect.objectContaining({ body: expect.objectContaining({ project_id: 12, submit: true, pricing_method: "计件", unit_price: "1.123456", theoretical_output: "按阶段描述" }) })));
  await screen.findByText("当前报价");
});

it.each(["包时", "包天", "包月", "计件"])("prefills first quotation from supported requirement pricing %s", async (pricing) => {
  current = { ...context, source: { ...source, requirement_pricing_method: pricing } };
  await open(); await screen.findByLabelText("计价方式");
  fireEvent.click(dialogButton("保存草稿"));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/quotations"), expect.objectContaining({ body: expect.objectContaining({ submit: false, pricing_method: pricing }) })));
});

it("does not infer a nonstandard requirement pricing value", async () => {
  current = { ...context, source: { ...source, requirement_pricing_method: "历史吨价" } };
  await open(); await screen.findByLabelText("计价方式");
  fireEvent.click(dialogButton("保存草稿"));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/quotations"), expect.objectContaining({ body: expect.objectContaining({ pricing_method: null }) })));
});

it.each([
  { status: "DRAFT", pricing: "包月" }, { status: "DRAFT", pricing: null },
  { status: "RETURNED", pricing: "包月" }, { status: "RETURNED", pricing: null },
] as const)("preserves $status own pricing $pricing without requirement fallback", async ({ status, pricing }) => {
  const previous = { ...quote, status, stage: status, pricing_method: pricing, capabilities: { ...caps, can_create: false, can_edit: status === "DRAFT", can_requote: status === "RETURNED" } };
  current = { ...context, latest_quote: previous, capabilities: previous.capabilities };
  await open();
  if (status === "RETURNED") { await screen.findByText("当前报价"); fireEvent.click(dialogButton("提交项目报价")); }
  await screen.findByLabelText("计价方式");
  fireEvent.click(dialogButton("保存草稿"));
  const mutation = status === "DRAFT" ? patch : post;
  await waitFor(() => expect(mutation).toHaveBeenCalledWith(expect.stringContaining("/quotations"), expect.objectContaining({ body: expect.objectContaining({ pricing_method: pricing }) })));
});

it("provides an authenticated download for a retained quotation attachment", () => {
  render(<AppProviders><QuotationReadOnly quote={{ ...quote, profit_url: "", profit_file_id: 31 }} /></AppProviders>);
  expect(screen.getByRole("button", { name: "已关联附件 #31" })).toBeVisible();
});

it.each(["0", "-1", "1.1234567"])("rejects nonpositive or overprecision price %s", async (price) => {
  await open(); await screen.findByLabelText("单价"); await fillPrice(price);
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText("单价须为正数，最多六位小数、十二位整数"); expect(post).not.toHaveBeenCalled();
});

it("preserves failed input and retries identical submissions with the same key", async () => {
  post.mockRejectedValueOnce(new Error("网络连接中断"));
  await open(); await screen.findByLabelText("单价"); await fillPrice();
  fireEvent.change(screen.getByLabelText("项目计划"), { target: { value: "我的计划" } });
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText("网络连接中断"); expect(screen.getByLabelText("项目计划")).toHaveValue("我的计划");
  fireEvent.click(dialogButton("提交项目报价"));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2)); expect(post.mock.calls[0][1].body).toEqual(post.mock.calls[1][1].body);
});

it("copies returned quotes into new drafts without patching history", async () => {
  current = { ...context, latest_quote: { ...quote, stage: "RETURNED", status: "RETURNED", capabilities: { ...caps, can_create: false, can_requote: true } }, capabilities: { ...caps, can_create: false, can_requote: true }, history: [{ id: 21, round: 1, status: "RETURNED", version: 3, unit_price: "1.123456", pricing_method: "计件", submitted_at: quote.submitted_at, submitted_by_id: 8, previous_quote_id: null }] };
  await open(); await screen.findByText("当前报价"); fireEvent.click(dialogButton("提交项目报价"));
  expect(await screen.findByLabelText("项目计划")).toHaveValue("保留计划");
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/quotations"), expect.objectContaining({ body: expect.objectContaining({ project_id: 12, submit: false, project_plan: "保留计划" }) })));
  expect(patch).not.toHaveBeenCalled();
});

it("hides review buttons when backend denies self-review", async () => {
  current = { ...context, latest_quote: quote, capabilities: quote.capabilities };
  await open(); await screen.findByText("当前报价"); expect(screen.queryByRole("button", { name: "通过报价" })).not.toBeInTheDocument();
});

it("reviews only with permission and requires a return reason", async () => {
  current = { ...context, latest_quote: { ...quote, capabilities: { ...quote.capabilities, can_review: true } }, capabilities: { ...quote.capabilities, can_review: true } };
  await open(); fireEvent.click(await screen.findByRole("button", { name: "退回报价" }));
  await screen.findByText("请填写退回原因"); expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "  补充计划  " } });
  fireEvent.click(screen.getByRole("button", { name: "退回报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 2, decision: "RETURN", reason: "补充计划" } })));
});

it("approves a quotation requiring project signing without collecting or changing signing evidence", async () => {
  const pending = { ...quote, requires_signing_confirmation: true, capabilities: { ...quote.capabilities, can_review: true } };
  current = { ...context, latest_quote: pending, capabilities: pending.capabilities };
  await open();
  fireEvent.click(await screen.findByRole("button", { name: "通过报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/review"), expect.objectContaining({ body: { version: 2, decision: "APPROVE", reason: "" } })));
  expect(screen.queryByLabelText("确认时间（北京时间）")).not.toBeInTheDocument();
});

it("shows immutable signing review details with one attachment preview entry", () => {
  render(<AppProviders><QuotationReadOnly quote={{ ...quote, status: "SUCCEEDED", requires_signing_confirmation: true,
    signing_required_at_review: true, aidp_project_id: "A-1", signing_confirmation_result: "CONFIRMED",
    signing_confirmed_at: "2026-10-14T02:30:00Z", signing_file_id: 73, signing_file_name: "签单.pdf", signing_file_content_type: "application/pdf" }} /></AppProviders>);
  expect(screen.getByText("A-1")).toBeInTheDocument();
  expect(screen.getByText("已确认")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "预览凭证" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "签单.pdf" })).toBeVisible();
});

it("clears loaded form on 403", async () => {
  post.mockResolvedValueOnce({ error: { detail: "失去权限" }, response: new Response(null, { status: 403 }) });
  await open(); await screen.findByLabelText("单价"); await fillPrice();
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText(/已清除页面资料/); expect(screen.queryByLabelText("单价")).not.toBeInTheDocument(); expect(screen.queryByText("REQ-3")).not.toBeInTheDocument();
});

it("retries failed loading and renders empty state", async () => {
  get.mockRejectedValueOnce(new Error("列表加载失败")); get.mockResolvedValue(ok({ count: 0, summary: {}, items: [] }));
  mount(); await screen.findByText("列表加载失败"); fireEvent.click(screen.getByRole("button", { name: /^重\s*试$/ })); expect(await screen.findByText("暂无报价项目")).toBeInTheDocument();
});

it("saves an incomplete draft", async () => {
  await open(); await screen.findByLabelText("单价");
  fireEvent.click(dialogButton("保存草稿"));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/quotations"), expect.objectContaining({ body: expect.objectContaining({ submit: false, unit_price: null }) })));
});

it.each(["DRAFT", "RETURNED"] as const)("replaces a retained attachment with a profit link for %s", async (status) => {
  const attached = { ...quote, status, stage: status, profit_url: "", profit_file_id: 31, capabilities: { ...caps, can_create: false, can_edit: status === "DRAFT", can_requote: status === "RETURNED" } };
  current = { ...context, latest_quote: attached, capabilities: attached.capabilities };
  await open();
  if (status === "RETURNED") { await screen.findByText("当前报价"); fireEvent.click(dialogButton("提交项目报价")); }
  fireEvent.change(await screen.findByLabelText("理论利润测算表"), { target: { value: "https://example.com/replacement" } });
  fireEvent.click(dialogButton("保存草稿"));
  const mutation = status === "DRAFT" ? patch : post;
  await waitFor(() => expect(mutation).toHaveBeenCalled());
  expect(mutation.mock.calls[0][1].body).toMatchObject({ profit_url: "https://example.com/replacement", profit_file_id: null });
});

it("attaches a newly uploaded controlled profit file to a quotation draft", async () => {
  post.mockImplementation(async (path: string) => path === "/api/v1/integrations/files" ? ok({ file_id: 44, original_name: "profit.xlsx", purpose: "PROFIT", size: 20, content_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" }) : ok(quote));
  await open();
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["sheet"], "profit.xlsx")] } });
  expect(await screen.findByRole("button", { name: "profit.xlsx" })).toBeVisible();
  fireEvent.click(dialogButton("保存草稿"));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/quotations", expect.objectContaining({ body: expect.objectContaining({ profit_file_id: 44, profit_url: "" }) })));
});

it("retries a lost draft-submit response directly with the same version and key", async () => {
  const draft = { ...quote, status: "DRAFT", stage: "DRAFT" as const, version: 4, capabilities: { ...caps, can_create: false, can_edit: true, can_submit: true } };
  current = { ...context, latest_quote: draft, capabilities: draft.capabilities };
  patch.mockResolvedValue(ok({ ...draft, version: 5 }));
  post.mockRejectedValueOnce(new Error("提交响应丢失"));
  await open(); await screen.findByLabelText("单价");
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText("提交响应丢失");
  fireEvent.click(dialogButton("提交项目报价"));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(patch).toHaveBeenCalledTimes(1);
  expect(post.mock.calls[0][1].body).toEqual(post.mock.calls[1][1].body);
  expect(post.mock.calls[1][1].body.version).toBe(5);
});

it("allows correcting a draft after a definitive submission validation failure", async () => {
  const draft = { ...quote, status: "DRAFT", version: 4, capabilities: { ...caps, can_create: false, can_edit: true, can_submit: true } };
  current = { ...context, latest_quote: draft, capabilities: draft.capabilities };
  patch.mockResolvedValue(ok({ ...draft, version: 5 }));
  post.mockResolvedValueOnce({ error: { detail: "提交校验失败" }, response: new Response(null, { status: 422 }) }).mockResolvedValue(ok(quote));
  mount("/quotations/12");
  fireEvent.click(await screen.findByRole("button", { name: "提交项目报价" }));
  await screen.findByText("提交校验失败");
  await fillPrice("3.5");
  fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
});

it("does not expose legacy manual start after successful quotation on an established project", async () => {
  current = { ...context, latest_quote: { ...quote, status: "SUCCEEDED", stage: "SUCCEEDED", project_status: "ESTABLISHED" }, capabilities: quote.capabilities };
  await open();
  await screen.findByText("报价成功");
  expect(screen.queryByRole("button", { name: "开始执行" })).not.toBeInTheDocument();
});

it("keeps conflict input and displays refresh guidance", async () => {
  post.mockResolvedValueOnce({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  await open(); await screen.findByLabelText("单价"); await fillPrice();
  fireEvent.change(screen.getByLabelText("项目计划"), { target: { value: "冲突时保留" } });
  fireEvent.click(dialogButton("提交项目报价"));
  await screen.findByText(/版本冲突/); expect(screen.getByLabelText("项目计划")).toHaveValue("冲突时保留");
});

it("restores quotation stage, search and pagination after explicit detail return", async () => {
  const baseGet = get.getMockImplementation()!;
  get.mockImplementation((path: string, ...args: unknown[]) => path.endsWith("/quotations")
    ? Promise.resolve(ok({ count: 45, summary: {}, items: [{ ...row, stage: "SUCCEEDED" }] }))
    : baseGet(path, ...args));
  function Routes() {
    const [path, setPath] = useState("/quotations");
    return <PilotNavigationProvider path={path}><QuotationPage path={path} navigate={setPath} /></PilotNavigationProvider>;
  }
  render(<AppProviders><Routes /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "报价结果" }));
  fireEvent.change(screen.getByLabelText("搜索报价项目"), { target: { value: "customer" } });
  fireEvent.keyDown(screen.getByLabelText("搜索报价项目"), { key: "Enter", code: "Enter", keyCode: 13 });
    fireEvent.click(await screen.findByTitle("3"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { search: "customer", stage: "SUCCEEDED", limit: 20, offset: 40 } } })));
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(screen.queryByLabelText("搜索报价项目")).not.toBeInTheDocument();
  await screen.findByText("提交后生成");
  fireEvent.click(screen.getByRole("button", { name: "返回列表" }));
  expect(screen.getByLabelText("搜索报价项目")).toHaveValue("customer");
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { search: "customer", stage: "SUCCEEDED", limit: 20, offset: 40 } } })));
});

it("returns explicitly to the project section that opened the full quotation", async () => {
  function Flow() {
    const [path, navigate] = useState("/projects/12/stages");
    return <PilotNavigationProvider path={path}>{path.startsWith("/quotations/")
      ? <QuotationPage path={path} navigate={navigate} />
      : <><output>{path}</output><button onClick={() => navigate("/quotations/12")}>Open quotation</button></>}</PilotNavigationProvider>;
  }
  render(<AppProviders><Flow /></AppProviders>);
  fireEvent.click(screen.getByText("Open quotation"));
  await screen.findByText("提交后生成");
  expect(screen.getByRole("tab", { name: "历史报价（0）" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "返回项目详情" }));
  expect(screen.getByRole("status")).toHaveTextContent("/projects/12/stages");
});

it("renders the dedicated quotation list columns and empty state", async () => {
  get.mockResolvedValue(ok({ count: 0, summary: {}, items: [] }));
  mount("/quotations");
  await screen.findByText("暂无报价项目");
  expect(screen.getAllByRole("columnheader").map((header) => header.textContent)).toEqual([
    "项目编号", "项目名称", "PM", "计价方式", "单价（CNY）", "报价次数", "项目状态", "报价状态", "更新时间", "操作",
  ]);
});

it("formats trailing zero unit prices cleanly on the quotation list while preserving precision", async () => {
  get.mockResolvedValue(ok({
    count: 3,
    summary: {},
    items: [
      { ...row, project_id: 12, unit_price: "234.000000" },
      { ...row, project_id: 13, project_code: "P-13", unit_price: "0.123456" },
      { ...row, project_id: 14, project_code: "P-14", is_deferred: true, unit_price: null },
    ],
  }));
  mount("/quotations");
  expect(await screen.findByText("234.00")).toBeInTheDocument();
  expect(screen.getByText("0.123456")).toBeInTheDocument();
  expect(screen.queryByText("234.000000")).not.toBeInTheDocument();
  expect(screen.getByText("先启动待补报价").closest(".erp-value-tag")).not.toBeNull();
});

it("persists QuotationDetailPage activeTab across remount and clears QuotationList filters", async () => {
  current = { ...context, latest_quote: quote, capabilities: quote.capabilities };
  const detail = render(
    <AppProviders>
      <PilotNavigationProvider path="/quotations/12" userId={7}>
        <QuotationPage path="/quotations/12" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "关联信息" }));
  expect(screen.getByRole("tab", { name: "关联信息" })).toHaveAttribute("aria-selected", "true");
  detail.unmount();

  const remounted = render(
    <AppProviders>
      <PilotNavigationProvider path="/quotations/12" userId={7}>
        <QuotationPage path="/quotations/12" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "关联信息" })).toHaveAttribute("aria-selected", "true");
  remounted.unmount();

  // Clear conditions on QuotationList resets stage, search, and page.
  render(
    <AppProviders>
      <PilotNavigationProvider path="/quotations" userId={7}>
        <QuotationPage path="/quotations" navigate={vi.fn()} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "待审核" }));
  fireEvent.change(screen.getByLabelText("搜索报价项目"), { target: { value: "AC" } });
  fireEvent.keyDown(screen.getByLabelText("搜索报价项目"), { key: "Enter", code: "Enter", keyCode: 13 });
  fireEvent.click(await screen.findByRole("button", { name: "清除条件" }));
  expect(screen.getByLabelText("搜索报价项目")).toHaveValue("");
  expect(screen.getByRole("tab", { name: "全部" })).toHaveAttribute("aria-selected", "true");
});
