import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectExternalPeopleTools } from "./ProjectExternalPeopleTools";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { get.mockReset(); post.mockReset(); get.mockResolvedValue(ok({ can_reconcile: true })); });

it("previews before explicit apply and sends the signed token unchanged", async () => {
  const onApplied = vi.fn();
  post.mockResolvedValueOnce(ok({ created: 2, linked: 3, skipped: 4, applied: false, preview_token: "signed:project:1" })).mockResolvedValueOnce(ok({ created: 2, linked: 3, skipped: 4, applied: true, preview_token: null }));
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectExternalPeopleTools projectId={1} onDenied={vi.fn()} onApplied={onApplied} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "历史外部人员补齐" }));
  const modal = within(screen.getByRole("dialog"));
  expect(modal.queryByRole("button", { name: "确认应用补齐" })).not.toBeInTheDocument();
  fireEvent.click(modal.getByRole("button", { name: "预览补齐" }));
  await waitFor(() => expect(modal.getByText("新建 2 人，关联 3 条，跳过 4 条")).toBeVisible());
  expect(post).toHaveBeenCalledTimes(1);
  fireEvent.click(modal.getByRole("button", { name: "确认应用补齐" }));
  await waitFor(() => expect(onApplied).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenNthCalledWith(2, "/api/v1/annotation-projects/projects/{project_id}/external-people/reconcile", { params: { path: { project_id: 1 } }, body: { apply: true, preview_token: "signed:project:1" } });
});

it("does not offer reconcile without current server sync permission", async () => {
  get.mockResolvedValue(ok({ can_reconcile: false }));
  render(<ProjectExternalPeopleTools projectId={1} onDenied={vi.fn()} onApplied={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "查看项目外部人员" })).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "历史外部人员补齐" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([403, 404])("hides reconcile button on %d capability denial without denying the parent detail page", async status => {
  const onDenied = vi.fn();
  get.mockResolvedValue({ error: { detail: "无权访问" }, response: new Response(null, { status }) });
  render(<ProjectExternalPeopleTools projectId={1} onDenied={onDenied} onApplied={vi.fn()} />);
  await waitFor(() => expect(get).toHaveBeenCalledTimes(1));
  expect(screen.queryByRole("button", { name: "历史外部人员补齐" })).not.toBeInTheDocument();
  expect(screen.queryByText(/当前无权访问或记录不存在/)).not.toBeInTheDocument();
  expect(onDenied).not.toHaveBeenCalled();
});

it("notifies parent on 401 session expiry during capability probe", async () => {
  const onDenied = vi.fn();
  get.mockResolvedValue({ error: { detail: "登录已失效" }, response: new Response(null, { status: 401 }) });
  render(<ProjectExternalPeopleTools projectId={1} onDenied={onDenied} onApplied={vi.fn()} />);
  await waitFor(() => expect(onDenied).toHaveBeenCalledTimes(1));
});

it("closes the reconcile modal without clearing the parent detail page when sync permission is revoked with 403", async () => {
  const onDenied = vi.fn();
  post.mockResolvedValueOnce({ error: { detail: "无权同步" }, response: new Response(null, { status: 403 }) });
  render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectExternalPeopleTools projectId={1} onDenied={onDenied} onApplied={vi.fn()} /></ConfigProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "历史外部人员补齐" }));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "预览补齐" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "历史外部人员补齐" })).not.toBeInTheDocument();
  expect(onDenied).not.toHaveBeenCalled();
});
