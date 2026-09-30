import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OperationTable, PermissionManagementPage } from "./PermissionManagementPage";
import type { State } from "./api";
import { AuthorizationHistory } from "./AuthorizationHistory";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const base = { revision: 1, notice: "拟生效", catalog: [], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
beforeEach(() => {
  vi.clearAllMocks();
  get.mockResolvedValue(ok(base));
  post.mockResolvedValue(ok({ preview_token: "token", affected_count: 0, revision: 1, changes: [], notice: "拟生效" }));
});
it("saves an edited role with its preview token and only writable fields", async () => {
  get.mockResolvedValue(ok({ ...base, roles: [{ id: 3, name: "旧角色", description: "说明", is_active: true, permission_codes: [], version: 8 }] }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  expect((await screen.findByText("启用配置")).closest(".erp-value-tag")).not.toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  const dialog = await screen.findByRole("dialog", { name: "角色配置" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "变更原因" }), { target: { value: "修订" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "预览影响" }));
  expect(await within(dialog).findByText("影响预览：0 人 · 配置版本 1", {}, { timeout: 5_000 })).toBeInTheDocument();
  const saveButton = within(dialog).getByRole("button", { name: "确认保存配置" });
  expect(saveButton).toBeEnabled();
  expect(post.mock.calls[0][1].body).not.toHaveProperty("version");
  fireEvent.click(saveButton);
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/save", { body: expect.objectContaining({ id: 3, name: "旧角色", preview_token: "token", reason: "修订" }) }));
});
it("explains the net scope and preserves both inherited grants and person denies", () => {
  render(<AppProviders><OperationTable data={base as State} rows={[{
    permission_code: "annotation.view_project", effective_scope: "all_except_self",
    allows: [{ scope: "all", source: "部门 → 项目查看员", department_ids: [], person_ids: [], valid_until: null }],
    denies: [{ scope: "self", source: "人员明确禁止", department_ids: [], person_ids: [], valid_until: null }],
  }]} /></AppProviders>);
  expect(screen.getByText("全部扣除本人 / 本人负责")).toBeInTheDocument();
  expect(screen.getByText("部门 → 项目查看员")).toBeInTheDocument();
  expect(screen.getByText("人员明确禁止")).toBeInTheDocument();
});
it("requires preview and invalidates it after the draft changes", async () => {
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  fireEvent.change(screen.getByRole("textbox", { name: "角色名称" }), { target: { value: "项目查看员" } });
  fireEvent.change(screen.getByRole("textbox", { name: "变更原因" }), { target: { value: "初始配置" } });
  expect(screen.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls[0][0]).toBe("/api/v1/iam/authorization/preview");
  fireEvent.change(screen.getByRole("textbox", { name: "角色名称" }), { target: { value: "其他角色" } });
  expect(screen.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
});
it("shows the pending integration boundary and hides write controls for readers", async () => {
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "角色管理" })).toBeInTheDocument();
  expect(screen.queryByText(/所有业务模块待接入/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新建角色" })).not.toBeInTheDocument();
});
it("pages and searches historical authorizations on the server", async () => {
  get.mockResolvedValue(ok({ count: 130, items: [{ user_id: 1, username: "历史账号", is_active: true, is_superuser: false, groups: [], permissions: [] }] }));
  render(<AppProviders><AuthorizationHistory kind="legacy" /></AppProviders>);
  expect(await screen.findByText("历史账号")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "", offset: 50, limit: 50 } } })));
  fireEvent.change(screen.getByLabelText("搜索历史授权"), { target: { value: "早期账号" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "早期账号", offset: 0, limit: 50 } } })));
});
