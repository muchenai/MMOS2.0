import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OperationTable, PermissionManagementPage } from "./PermissionManagementPage";
import type { State } from "./api";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { PermissionEditor } from "./PermissionEditor";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const base = { revision: 1, notice: "拟生效", catalog: [], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
const catalog = [
  { code: "annotation.view_project", name: "查看本人项目", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" },
  { code: "annotation.change_project", name: "编辑本人项目", module: "annotation", supported_scopes: ["self", "all"], integration_status: "integrated" },
  { code: "hr.manage_people", name: "维护人员", module: "hr", supported_scopes: ["all"], integration_status: "pending" },
];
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
  get.mockResolvedValue(ok({ count: 130, items: [{ user_id: 1, username: "feishu_technical", display_name: "历史账号", is_active: true, is_superuser: false, groups: [], permissions: [] }] }));
  render(<AppProviders><AuthorizationHistory kind="legacy" /></AppProviders>);
  expect(await screen.findByText("历史账号")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "", offset: 50, limit: 50 } } })));
  fireEvent.change(screen.getByLabelText("搜索历史授权"), { target: { value: "早期账号" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "早期账号", offset: 0, limit: 50 } } })));
});

it("groups role permissions and limits bulk selection to searched results without dropping other selections", async () => {
  get.mockResolvedValue(ok({ ...base, catalog }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  const dialog = screen.getByRole("dialog", { name: "角色配置" });
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "维护人员" }));
  fireEvent.change(within(dialog).getByRole("searchbox", { name: "搜索权限" }), { target: { value: "查看本人项目" } });
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "选择项目管理筛选结果" }));
  fireEvent.change(within(dialog).getByRole("searchbox", { name: "搜索权限" }), { target: { value: "" } });
  expect(within(dialog).getByRole("checkbox", { name: "维护人员" })).toBeChecked();
  expect(within(dialog).getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  expect(within(dialog).getByRole("checkbox", { name: "编辑本人项目" })).not.toBeChecked();
  fireEvent.change(within(dialog).getByRole("textbox", { name: "角色名称" }), { target: { value: "分组角色" } });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "变更原因" }), { target: { value: "按职责授权" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.permission_codes).toEqual(["hr.manage_people", "annotation.view_project"]);
  fireEvent.click(within(dialog).getByRole("checkbox", { name: "选择项目管理全部权限" }));
  expect(within(dialog).getByRole("button", { name: "确认保存配置" })).toBeDisabled();
}, 30000);

it("shows actual integration states and permission descriptions in a read-only catalog", async () => {
  get.mockResolvedValue(ok({ ...base, catalog }));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "权限目录" }));
  expect(screen.getByText("人员与任职")).toBeInTheDocument();
  expect(screen.getAllByText("已接入")).toHaveLength(2);
  expect(screen.getByText("拟生效配置")).toBeInTheDocument();
  expect(screen.getByText(/不包含改派 PM 或作废项目/)).toBeInTheDocument();
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
});

it("bulk-selects role bindings without expanding existing scopes or adding permissions outside the role", async () => {
  get.mockResolvedValue(ok([]));
  render(<AppProviders><PermissionEditor initial={{ kind: "binding", name: "", description: "", effect: "allow", include_descendants: false, is_active: true, reason: "分配职责", role_id: 1, target_type: "person", person_id: 7, scopes: [
    { permission_code: "annotation.change_project", scope: "all", department_ids: [], person_ids: [] },
  ] }} data={{ ...base, catalog, roles: [{ id: 1, name: "项目角色", description: "", version: 1, is_active: true, permission_codes: ["annotation.view_project", "annotation.change_project"] }] } as State} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("checkbox", { name: "维护人员" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择项目管理全部权限" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.scopes).toEqual([
    { permission_code: "annotation.change_project", scope: "all", department_ids: [], person_ids: [] },
    { permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] },
  ]);
}, 30000);

it("keeps person exceptions single-operation across categories", async () => {
  get.mockResolvedValue(ok([]));
  render(<AppProviders><PermissionEditor initial={{ kind: "exception", name: "", description: "", target_type: "person", include_descendants: false, is_active: true, reason: "临时职责", person_id: 7, effect: "allow", scopes: [] }} data={{ ...base, catalog } as State} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "查看本人项目" }));
  fireEvent.click(screen.getByRole("radio", { name: "维护人员" }));
  expect(screen.getByRole("radio", { name: "查看本人项目" })).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.scopes).toEqual([
    { permission_code: "hr.manage_people", scope: "all", department_ids: [], person_ids: [] },
  ]);
}, 30000);
