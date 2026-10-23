import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import TodoPage from "./TodoPage";
import { applicationFixture } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const task = { id: 8, application_id: 9, type: "PROJECT_INITIATION", title: "子项目审核", status: "PENDING", round: 1, initiator_name: "合成 PM", created_at: "2026-10-01T00:00:00Z", can_review: true, submitted_snapshot: { project_name: "冻结子项目", main_project_name: "冻结主项目", customer_name: "冻结客户", pa: "冻结PA", pm_name: "发起PM", quotation: { pricing_method: "计件", unit_price: "0.123456" } }, application: { ...applicationFixture, project_type: "SUBPROJECT", id: 9, can_approve: true, can_return: true, snapshot: { project_name: "后续修改名称" }, quotation: { pricing_method: "包天", unit_price: "999" }, version: 3 } };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue(ok(task)); post.mockResolvedValue(ok({})); });

it("shows handled composite frozen policy and quote without reading the mutable application", async () => {
  get.mockResolvedValue(ok({ ...task, status: "RETURNED", can_review: false, application: null, routing_mode: "QUOTATION_POLICY", quotation_policy_kind: "SUBPROJECT_INITIAL", quotation_policy_mode: "REQUIRED", assignment_version: 4, submitted_snapshot: { ...task.submitted_snapshot, project_type: "SUBPROJECT", quotation_composite: true }, review_history: [] }));
  render(<TodoPage path="/todos/8" navigate={vi.fn()} />);
  expect(await screen.findByText(/本轮审批规则 · 子项目立项及初始报价 · 必须审批/)).toBeInTheDocument();
  expect(screen.getByText("0.123456")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  expect(get.mock.calls.every(([path]) => !path.includes("annotation-projects"))).toBe(true);
});

it("reviews the child's frozen quote through Todo with one stable UUID on retry and a mandatory return reason", async () => {
  post.mockRejectedValueOnce(new Error("网络中断"));
  render(<TodoPage path="/todos/8" navigate={vi.fn()} />);
  expect(await screen.findByText("冻结子项目")).toBeInTheDocument();
  expect(screen.getByText("0.123456")).toBeInTheDocument();
  expect(screen.getByText("冻结PA")).toBeInTheDocument();
  expect(screen.queryByText("后续修改名称")).not.toBeInTheDocument();
  expect(screen.queryByText("999")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "退回申请" }));
  expect(await screen.findByText("请填写退回原因")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("处理原因"), { target: { value: "修订报价" } });
  fireEvent.click(screen.getByRole("button", { name: "退回申请" }));
  await screen.findByText("网络中断");
  await waitFor(() => expect(screen.getByRole("button", { name: /退回申请/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /退回申请/ }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  const first = post.mock.calls[0][1].body;
  expect(first).toMatchObject({ version: 3, decision: "RETURN", reason: "修订报价", idempotency_key: expect.stringMatching(/^[0-9a-f]{32}$/) });
  expect(post.mock.calls[1][1].body).toEqual(first);
  expect(first).not.toHaveProperty("period_start");
});

it("keeps a denied child's Todo cleared when its old review response arrives", async () => {
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<TodoPage path="/todos/8" navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "通过并立项" }));
  get.mockResolvedValueOnce({ response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByText("冻结子项目")).not.toBeInTheDocument());
  await act(async () => finish(ok({})));
  expect(screen.queryByText("冻结子项目")).not.toBeInTheDocument();
});

it("shows revision7 PM child approval independently from final quotation", async () => {
  get.mockResolvedValue(ok({ ...task, submitted_snapshot: { ...task.submitted_snapshot, flow_revision: 7, quotation: null }, application: { ...task.application, flow_revision: 7, quotation: null } }));
  render(<TodoPage path="/todos/8" navigate={vi.fn()} />);
  expect(await screen.findByText("子项目立项审核 · 第 1 次提交")).toBeInTheDocument();
  expect(screen.queryByText("单价（CNY）")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "通过并立项" })).toBeEnabled();
});
