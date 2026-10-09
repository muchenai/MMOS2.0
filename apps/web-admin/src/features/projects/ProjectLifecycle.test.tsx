import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectLifecycle } from "./ProjectLifecycle";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const summary = { project_version: 9, lifecycle_actions: ["ESTABLISH", "FINAL_REVIEW", "CLOSE"] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(summary)); post.mockResolvedValue(ok(summary)); });
function mount(actions: Parameters<typeof ProjectLifecycle>[0]["actions"] = ["ESTABLISH", "FINAL_REVIEW", "CLOSE"]) { const changed = vi.fn(); const denied = vi.fn(); render(<AppProviders><ProjectLifecycle projectId={12} projectVersion={9} actions={actions} onChanged={changed} onDenied={denied} /></AppProviders>); return { changed, denied }; }
it("does not expose legacy establish or client quotation confirmation", async () => {
  mount(); await screen.findByText("发起最终验收");
  expect(screen.queryByRole("button", { name: "登记报价确认" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("客户报价确认资料")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("requires explicit complete-scope confirmation for final review", async () => {
  const { changed } = mount(); fireEvent.click(await screen.findByText("发起最终验收"));
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "全部批次交付" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await screen.findByText("请确认全部交付范围已提交"); expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("checkbox", { name: "全部交付范围已提交，进入最终验收" }));
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toEqual({ action: "FINAL_REVIEW", version: 9, reason: "全部批次交付", scope_complete: true });
});
it("requires archive evidence before closing", async () => {
  mount(); fireEvent.click(await screen.findByText("确认结项"));
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "全部结清" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await screen.findByText("请填写资料链接"); expect(post).not.toHaveBeenCalled();
});
it("filters backend actions to the active stage without granting missing actions", async () => {
  render(<AppProviders><ProjectLifecycle projectId={12} projectVersion={9} actions={["CLOSE"]} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "确认结项" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记报价确认" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "开始执行" })).not.toBeInTheDocument();
});
it("requires a reason before pausing and submits the current project version", async () => {
  get.mockResolvedValue(ok({ project_version: 9, lifecycle_actions: ["PAUSE"] }));
  mount(["PAUSE"]); fireEvent.click(await screen.findByRole("button", { name: "暂停执行" }));
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  expect(await screen.findByText("请填写操作说明")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "等待客户资料" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await waitFor(() => expect(post.mock.calls[0][1].body).toMatchObject({ action: "PAUSE", version: 9, reason: "等待客户资料" }));
});
it("offers resume and pre-execution plan editing only when the server allows them", async () => {
  get.mockResolvedValue(ok({ project_version: 9, lifecycle_actions: ["RESUME", "UPDATE_PLAN"] }));
  mount(["UPDATE_PLAN"]); fireEvent.click(await screen.findByRole("button", { name: "补充执行计划" }));
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  expect(await screen.findByText("请填写执行计划")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText("执行计划"), { target: { value: "下周开始分批交付" } });
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "计划补充" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await waitFor(() => expect(post.mock.calls[0][1].body).toMatchObject({ action: "UPDATE_PLAN", project_plan: "下周开始分批交付", version: 9 }));
});

it("starts execution without loading settlement summary", async () => {
  render(<AppProviders><ProjectLifecycle projectId={7} projectVersion={1} actions={["START"]} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "开始执行" }));
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "开始交付" } });
  post.mockResolvedValue(ok({ project_id: 7, project_status: "OPERATING", project_version: 2, lifecycle_actions: [] }));
  fireEvent.click(screen.getByRole("button", { name: /^确\s*定$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/delivery-action", expect.objectContaining({ body: expect.objectContaining({ action: "START", version: 1 }) })));
  expect(get).not.toHaveBeenCalled();
});

it("closes an open confirmation after the server action is revoked", async () => {
  get.mockResolvedValue(ok({ project_version: 1, lifecycle_actions: ["START"] }));
  const props = { projectId: 7, projectVersion: 1, onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<AppProviders><ProjectLifecycle {...props} actions={["START"]} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "开始执行" }));
  fireEvent.change(screen.getByLabelText("操作说明"), { target: { value: "开始交付" } });
  view.rerender(<AppProviders><ProjectLifecycle {...props} actions={[]} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
