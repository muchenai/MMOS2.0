import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { finishModalClose } from "../../test/finishModalClose";
import { ProjectLifecycle } from "./ProjectLifecycle";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const summary = { project_version: 9, lifecycle_actions: ["PAUSE", "RESUME", "CONFIRM_OPERATING"] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(summary)); post.mockResolvedValue(ok(summary)); });
function mount(actions: Parameters<typeof ProjectLifecycle>[0]["actions"] = ["PAUSE", "RESUME"], flowRevision = 7) { const changed = vi.fn(); const denied = vi.fn(); render(<AppProviders><ProjectLifecycle projectId={12} projectVersion={9} flowRevision={flowRevision} actions={actions} onChanged={changed} onDenied={denied} /></AppProviders>); return { changed, denied }; }
it("does not expose retired V1 lifecycle actions", async () => {
  mount(["PAUSE"]);
  expect(await screen.findByRole("button", { name: "项目暂停" })).toBeInTheDocument();
  for (const label of ["登记报价确认", "开始执行", "发起最终验收", "退回执行", "进入结算", "确认结项", "补充执行计划", "阶段交付", "最终交付"]) {
    expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
  }
  expect(post).not.toHaveBeenCalled();
});
it("requires a nonblank pause reason before sending a command", async () => {
  const { changed } = mount(["PAUSE"]);
  fireEvent.click(await screen.findByRole("button", { name: "项目暂停" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("暂停原因"), { target: { value: "   " } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await screen.findByText("请填写暂停原因");
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("暂停原因"), { target: { value: "等待客户确认" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ action: "PAUSE", version: 9, reason: "等待客户确认", idempotency_key: expect.any(String) });
});
it("resumes directly with the current version and idempotency key", async () => {
  const { changed } = mount(["RESUME"]);
  fireEvent.click(await screen.findByRole("button", { name: "项目恢复" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ action: "RESUME", version: 9, idempotency_key: expect.any(String) });
});
it("closes an open pause confirmation after the server action is revoked", async () => {
  const props = { projectId: 7, projectVersion: 1, onChanged: vi.fn(), onDenied: vi.fn() };
  const view = render(<AppProviders><ProjectLifecycle {...props} actions={["PAUSE"]} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "项目暂停" }));
  fireEvent.change(screen.getByLabelText("暂停原因"), { target: { value: "暂停交付" } });
  const dialog = screen.getByRole("dialog");
  view.rerender(<AppProviders><ProjectLifecycle {...props} actions={[]} /></AppProviders>);
  await finishModalClose(dialog);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
it("submits CONFIRM_OPERATING directly with an idempotency key", async () => {
  const { changed } = mount(["CONFIRM_OPERATING"]);
  fireEvent.click(await screen.findByRole("button", { name: "确认仍进行中" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ action: "CONFIRM_OPERATING", version: 9, idempotency_key: expect.any(String) });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
it("uses unified pause reason and idempotency key for historical revision1 projects", async () => {
  const { changed } = mount(["PAUSE"], 1);
  fireEvent.click(await screen.findByRole("button", { name: "项目暂停" }));
  fireEvent.change(screen.getByLabelText("暂停原因"), { target: { value: "历史项目暂停" } });
  fireEvent.click(screen.getByRole("button", { name: "确 定" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toMatchObject({ action: "PAUSE", version: 9, reason: "历史项目暂停", idempotency_key: expect.any(String) });
});
