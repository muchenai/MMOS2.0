import { applicationFixture } from "../../test/fixtures";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import TodoPage from "./TodoPage";
import type { Schema } from "../projects/api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const task: Schema["TodoDetail"] = { id: 5, application_id: 9, type: "PROJECT_INITIATION", customer_name: "客户", initiator_name: "PM", initiator_department_name: "部门", title: "新立项", status: "PENDING", round: 1, initiator_id: 2, created_at: "2026-09-28T09:00:00Z", handled_at: null, can_review: true, submitted_snapshot: { project_name: "提交时名称", task_type: "标注" }, application: { ...applicationFixture, can_approve: true, can_return: true, id: 9, version: 3, snapshot: { project_name: "后来名称" }, review_history: [] } };
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue(ok(task)); post.mockResolvedValue(ok({})); });

it("reviews the immutable submission with a required return reason and refreshes the header count", async () => {
  const refreshed = vi.fn();
  window.addEventListener("erp:todos-changed", refreshed);
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("提交时名称")).toBeInTheDocument();
  expect(screen.queryByText("后来名称")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "退回申请" }));
  expect(await screen.findByText("请填写退回原因")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("textbox", { name: "处理原因" }), { target: { value: "  资料完整  " } });
  fireEvent.click(screen.getByRole("button", { name: "通过并立项" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/review", expect.objectContaining({ params: { path: { task_id: 5 } }, body: { version: 3, decision: "APPROVE", reason: "资料完整" } })));
  await waitFor(() => expect(refreshed).toHaveBeenCalled());
  window.removeEventListener("erp:todos-changed", refreshed);
});

it("keeps history readable without review controls for ineligible users", async () => {
  get.mockResolvedValue(ok({ ...task, can_review: false, application: { ...task.application, can_approve: false, can_return: false, review_history: [{ round: 1, decision: "RETURNED", reason: "补充信息", reviewer_id: 4, decided_at: "2026-09-28T10:00:00Z" }] } }));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("补充信息")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
});
it("keeps a handled old round read-only when the current resubmission is reviewable", async () => {
  const historical: Schema["TodoDetail"] = { ...task, status: "RETURNED", can_review: false, handled_at: "2026-09-28T10:00:00Z", application: { ...task.application, status: "SUBMITTED", version: 5, todo_id: 6, can_approve: true, can_return: true, review_history: [{ round: 1, decision: "RETURNED", reason: "第一次退回", reviewer_id: 4, decided_at: "2026-09-28T10:00:00Z" }] } };
  get.mockResolvedValue(ok(historical));
  render(<TodoPage path="/todos/5" navigate={vi.fn()} />);
  expect(await screen.findByText("提交时名称")).toBeInTheDocument();
  expect(screen.getByText("第一次退回")).toBeInTheDocument();
  expect(screen.queryByLabelText("处理原因")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回申请" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("paginates each todo tab and opens its own detail route", async () => {
  get.mockResolvedValue(ok({ count: 25, items: [task] }));
  const navigate = vi.fn();
  render(<TodoPage path="/todos" navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "处理" }));
  expect(navigate).toHaveBeenCalledWith("/todos/5");
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/todos", expect.objectContaining({ params: { query: { tab: "PENDING", offset: 20, limit: 20 } } })));
  fireEvent.click(screen.getByRole("tab", { name: "我发起的" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/approvals/todos", expect.objectContaining({ params: { query: { tab: "INITIATED", offset: 0, limit: 20 } } })));
});
