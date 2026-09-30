import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { OperationTable, PermissionManagementPage } from "./PermissionManagementPage";
import type { State } from "./api";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Schema } from "../projects/api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const base: State = { revision: 1, notice: "拟生效", catalog: [], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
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
  render(<AppProviders><OperationTable data={base} rows={[{
    permission_code: "annotation.view_project", effective_scope: "all_except_self",
    allows: [{ scope: "all", source: "部门 → 项目查看员", department_ids: [], person_ids: [], valid_until: null }],
    denies: [{ scope: "self", source: "人员明确禁止", department_ids: [], person_ids: [], valid_until: null }],
  }]} /></AppProviders>);
  expect(screen.getByText("全部扣除本人 / 本人负责")).toBeInTheDocument();
  expect(screen.getByText("部门 → 项目查看员")).toBeInTheDocument();
  expect(screen.getByText("人员明确禁止")).toBeInTheDocument();
});

it("preserves disabled historical items while editing a mixed live role", async () => {
  get.mockResolvedValue(ok({ ...base,
    roles: [{ id: 3, name: "混合角色", description: "说明", is_active: true, permission_codes: ["annotation.manage_all_projects", "annotation.view_project"], version: 1 }],
    catalog: [
      { code: "annotation.manage_all_projects", name: "旧全量管理", module: "annotation", object: "project", action: "manage", integration_status: "historical", deprecated: true, supported_scopes: ["all"] },
      { code: "annotation.view_project", name: "查看项目", module: "annotation", object: "project", action: "view", integration_status: "integrated", deprecated: false, supported_scopes: ["self", "all"] },
    ],
  }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  expect(screen.getByRole("checkbox", { name: "旧全量管理" })).toBeChecked();
  expect(screen.getByRole("checkbox", { name: "旧全量管理" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "维护后的角色" } });
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "合法维护" } });
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "确认保存配置" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  for (const [, options] of post.mock.calls) expect(options.body).toMatchObject({ name: "维护后的角色", permission_codes: ["annotation.manage_all_projects", "annotation.view_project"] });
});
it("does not copy historical permissions into a new role", async () => {
  get.mockResolvedValue(ok({ ...base, roles: [{ id: 3, name: "含旧项角色", description: "", is_active: true, permission_codes: ["annotation.manage_all_projects"], version: 1 }], catalog: [{ code: "annotation.manage_all_projects", name: "旧全量管理", module: "annotation", object: "project", action: "manage", integration_status: "historical", deprecated: true, supported_scopes: ["all"] }] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /^复\s*制$/ }));
  expect(screen.getByRole("checkbox", { name: "旧全量管理" })).toBeDisabled();
  expect(screen.getByRole("checkbox", { name: "旧全量管理" })).not.toBeChecked();
});

const record: Schema["AuthorizationRecord"] = {
  kind: "exception", id: 1, reason: "初始配置", is_legacy_source: false, person_id: 1,
  name: "", description: "", is_active: true, permission_codes: [], role_id: null,
  target_type: "person", department_id: null, position_id: null, include_descendants: false,
  effect: "allow", valid_from: null, valid_until: null,
  scopes: [{ permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] }],
};
it("keeps migration source rows read-only while live records remain editable", async () => {
  get.mockResolvedValue(ok({ ...base, exceptions: [{ ...record, is_legacy_source: true }, { ...record, id: 2 }], people: [{ id: 1, name: "员工", status: "ACTIVE", employee_no: "E1", department_id: null, parent_id: null }] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  expect(screen.getByText("只读迁移来源")).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "管理授权" })).toHaveLength(1);
  expect(screen.getByText(/当前环境：GRANULAR/)).toBeInTheDocument();
});
it("does not send output flags in preview or save for a live authorization record", async () => {
  const people = [{ id: 1, name: "员工", status: "ACTIVE", employee_no: "E1", department_id: null, parent_id: null }];
  get.mockImplementation(async (path: string) => ok(path.endsWith("/people-options") ? people : { ...base, exceptions: [record], catalog: [{ code: "annotation.view_project", name: "查看项目", module: "annotation", object: "project", action: "view", integration_status: "integrated", deprecated: false, supported_scopes: ["self", "all"] }], people }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  fireEvent.click(screen.getByRole("button", { name: "管理授权" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls[0][1].body).not.toHaveProperty("is_legacy_source");
  fireEvent.click(screen.getByRole("button", { name: "确认保存配置" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).not.toHaveProperty("is_legacy_source");
  expect(post.mock.calls[1][1].body).toMatchObject({ kind: "exception", id: 1, person_id: 1, preview_token: "token", scopes: [{ permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] }] });
});
it("cancels permission editors and signals capabilities on preview denial", async () => {
  const refreshed = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    post.mockResolvedValue({ error: { detail: "权限撤回" }, response: new Response(null, { status: 403 }) });
    render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
    fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
    fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "查看员" } });
    fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "新增" } });
    fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(refreshed).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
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
it("pages and searches current compatible authorizations on the server", async () => {
  get.mockResolvedValue(ok({ count: 130, items: [{ user_id: 1, username: "历史账号", is_active: true, is_superuser: false, groups: [], permissions: [] }] }));
  render(<AppProviders><AuthorizationHistory kind="legacy" /></AppProviders>);
  expect(await screen.findByText("历史账号")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "", offset: 50, limit: 50 } } })));
  fireEvent.change(screen.getByLabelText("搜索当前兼容授权"), { target: { value: "早期账号" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "早期账号", offset: 0, limit: 50 } } })));
});
