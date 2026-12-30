import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import type { Schema } from "../projects/api";
import QuotationPage from "./QuotationPage";
import { QuotationReadOnly } from "./QuotationDrawer";
import { quotationFixture } from "../../test/quotationFixture";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps = { ...quotationFixture.capabilities, can_create: true, can_review: false };
const context: Schema["QuotationContext"] = {
  flow_revision: 7, requires_signing_confirmation: false, project_id: 12, commercial_workflow_version: 2,
  eligible: true, blocked_reason: "", source: quotationFixture.source, latest_quote: null, history: [],
  pricing_methods: ["包时", "包天", "包月", "计件"], capabilities: { ...caps, can_submit_directly: true },
};
const saved: Schema["QuotationOut"] = { ...quotationFixture, status: "SUCCEEDED", stage: "SUCCEEDED", quoted_efficiency: "15.500000", quoted_efficiency_visible: true };
const errorText = "请输入大于 0 的数字，或留空。无需填写单位。";

beforeEach(() => {
  sessionStorage.clear();
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => path.endsWith("quotation-context") ? ok(context) : ok({ status: "WAITING_QUOTE" }));
  post.mockResolvedValue(ok(saved));
  patch.mockResolvedValue(ok(saved));
});
const mount = () => render(<AppProviders><QuotationPage path="/quotations/12" navigate={vi.fn()} /></AppProviders>);
const choose = (method: string) => {
  fireEvent.mouseDown(screen.getByLabelText("计价方式"));
  const dropdowns = document.querySelectorAll(".ant-select-dropdown");
  const option = Array.from(dropdowns[dropdowns.length - 1].querySelectorAll(".ant-select-item-option-content")).find(item => item.textContent === method)!;
  fireEvent.click(option);
};
const price = () => fireEvent.change(screen.getByRole("spinbutton", { name: "单价" }), { target: { value: "1.5" } });
const submit = () => fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));

it("REQ-0039 F01: a 计件 quote offers the optional 报价人效 with its fixed unit and sends it", async () => {
  mount();
  const efficiency = await screen.findByLabelText("报价人效");
  expect(efficiency).toHaveAttribute("placeholder", "选填，请填写每人每小时的标准产量。");
  expect(screen.getByText("件/人/小时")).toBeInTheDocument();
  price();
  fireEvent.change(efficiency, { target: { value: "15.5" } });
  submit();
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body).toMatchObject({ pricing_method: "计件", quoted_efficiency: "15.5", submit: true });
});

it("REQ-0039 F01: an empty 报价人效 is allowed and is sent as null", async () => {
  mount();
  await screen.findByLabelText("报价人效");
  price();
  submit();
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body).toMatchObject({ quoted_efficiency: null });
});

it.each(["0", "-1", "十五", "15件", "1.1234567"])("REQ-0039 F01: rejects %s without saving", async (value) => {
  mount();
  const efficiency = await screen.findByLabelText("报价人效");
  price();
  fireEvent.change(efficiency, { target: { value } });
  submit();
  expect(await screen.findByText(errorText)).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("REQ-0039 F01: other pricing methods hide 报价人效 and clear a typed value", async () => {
  mount();
  fireEvent.change(await screen.findByLabelText("报价人效"), { target: { value: "15" } });
  choose("包天");
  await waitFor(() => expect(screen.queryByLabelText("报价人效")).not.toBeInTheDocument());
  // Check the same form before a successful submission reloads the quotation context.
  choose("计件");
  expect(await screen.findByLabelText("报价人效")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("报价人效"), { target: { value: "15" } });
  choose("包天");
  await waitFor(() => expect(screen.queryByLabelText("报价人效")).not.toBeInTheDocument());
  price();
  submit();
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body).toMatchObject({ pricing_method: "包天", quoted_efficiency: null });
});

it.each(["DRAFT", "RETURNED"] as const)("REQ-0039 F01: switching away and back does not restore the %s efficiency", async (status) => {
  const capabilities = { ...caps, can_create: false, can_edit: status === "DRAFT", can_requote: status === "RETURNED" };
  const previous = { ...saved, status, stage: status, capabilities };
  get.mockImplementation(async (path: string) => path.endsWith("quotation-context")
    ? ok({ ...context, latest_quote: previous, capabilities }) : ok({ status: "WAITING_QUOTE" }));
  mount();
  if (status === "RETURNED") {
    await screen.findByText("当前报价");
    submit();
  }
  const input = await screen.findByLabelText("报价人效");
  expect(input).toHaveValue("15.5");
  if (status === "DRAFT") fireEvent.change(input, { target: { value: "" } });
  choose("包天");
  await waitFor(() => expect(screen.queryByLabelText("报价人效")).not.toBeInTheDocument());
  choose("计件");
  expect(await screen.findByLabelText("报价人效")).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  const mutation = status === "DRAFT" ? patch : post;
  await waitFor(() => expect(mutation).toHaveBeenCalled());
  expect(mutation.mock.calls[0][1].body).toMatchObject({ pricing_method: "计件", quoted_efficiency: null });
});

it("REQ-0039 F02: quote details show the submitted value, 未填写, or nothing for non-piecework rounds", () => {
  const { unmount } = render(<AppProviders><QuotationReadOnly quote={saved} /></AppProviders>);
  expect(screen.getByText("报价人效")).toBeInTheDocument();
  expect(screen.getByText("15.5 件/人/小时")).toBeInTheDocument();
  unmount();
  const blank = render(<AppProviders><QuotationReadOnly quote={{ ...saved, quoted_efficiency: null }} /></AppProviders>);
  expect(screen.getByText("未填写")).toBeInTheDocument();
  blank.unmount();
  render(<AppProviders><QuotationReadOnly quote={{ ...saved, pricing_method: "包天", quoted_efficiency: null, quoted_efficiency_visible: false }} /></AppProviders>);
  expect(screen.queryByText("报价人效")).not.toBeInTheDocument();
});

it("REQ-0039 F02: a round later amended away from 计件 keeps its submitted value with a note", () => {
  render(<AppProviders><QuotationReadOnly quote={{ ...saved, pricing_method: "包天", quoted_efficiency: "15.000000" }} /></AppProviders>);
  expect(screen.getByText("15 件/人/小时（提交时为计件报价）")).toBeInTheDocument();
});
