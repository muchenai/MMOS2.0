import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { OperationTable, PermissionManagementPage } from "./PermissionManagementPage";
import type { State } from "./api";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { PermissionEditor } from "./PermissionEditor";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import type { Schema } from "../projects/api";
import { canLeavePage } from "../../shared/navigationGuard";
import { catalogPermission, menuPagesFixture } from "../../test/permissionCatalogFixtures";
import { MenuPagesContext } from "./permissionLocator";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const base: State = { revision: 1, notice: "拟生效", catalog: [], menu_pages: menuPagesFixture, roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };

it("shows assignment conditions instead of mislabelling them as department scopes or denial", () => {
  render(<AppProviders><OperationTable data={base} rows={[{
    permission_code: "annotation.view_application", effective_scope: "restricted",
    allows: [{ scope: "assigned", source: "审批角色", department_ids: [], person_ids: [], valid_until: null }], denies: [],
  }]} /></AppProviders>);
  expect(screen.getByText("按审批分配与归属条件判定")).toBeVisible();
  expect(screen.queryByText("无（拒绝）")).not.toBeInTheDocument();
  expect(screen.queryByText("限定部门 / 人员范围")).not.toBeInTheDocument();
});
const catalog: State["catalog"] = [
  catalogPermission({ code: "annotation.view_project", name: "查看本人项目", object: "project", action: "view", scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], kind: "entry", kind_label: "页面入口", page_key: "projects" }),
  catalogPermission({ code: "annotation.change_project", name: "编辑本人项目", object: "project", action: "legacy_change", scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], page_key: "projects", description: "维护项目进展、管理文档和备注；基础资料维护还受全量管理资格限制，不包含改派 PM。" }),
  catalogPermission({ code: "hr.manage_people", name: "维护人员", object: "person", action: "manage", scope_description: "按业务归属限定范围", integration_status: "pending", page_key: "people" }),
];
const openRoles = async () => fireEvent.click(await screen.findByRole("tab", { name: "角色管理" }));
beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  // Tabs and locator filters are deep-linked; start every test from the plain page URL.
  window.history.replaceState(null, "", "/permissions");
  get.mockResolvedValue(ok(base));
  post.mockResolvedValue(ok({ preview_token: "token", affected_count: 0, revision: 1, changes: [], notice: "拟生效" }));
});
it("selects multiple people for one preview and save", async () => {
  const people = [{ id: 1, name: "批量甲", status: "ACTIVE" }, { id: 2, name: "批量乙", status: "ACTIVE" }];
  get.mockResolvedValue(ok(people));
  render(<AppProviders><PermissionEditor initial={{ kind: "binding", name: "", description: "", effect: "allow", include_descendants: false, is_active: true, reason: "批量", target_type: "person", role_id: 1, scopes: [] }} data={{ ...base, people }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const input = screen.getByRole("combobox", { name: "授权人员" });
  fireEvent.mouseDown(input);
  fireEvent.click(await screen.findByText("批量甲", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(await screen.findByText("批量乙", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({ body: expect.objectContaining({ person_ids: [1, 2] }) })));
});

it("defaults synced role permission scopes to all with self fallback and preserves manual overrides", async () => {
  const selfOnly = catalogPermission({ code: "annotation.delegate_project_member_quote", name: "可授权项目成员 · 报价", object: "project_member_delegation", action: "delegate_project_member_quote", supported_scopes: ["self"], page_key: "projects" });
  const roleCatalog = [...catalog, selfOnly];
  const role = { id: 3, name: "原角色", description: "", is_active: true, permission_codes: [catalog[0].code], version: 1 };
  render(<AppProviders><PermissionEditor initial={{ kind: "role", ...role, reason: "加权限", effect: "allow", include_descendants: false, target_type: "person" }} data={{ ...base, roles: [role], catalog: roleCatalog }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权" })).not.toBeChecked();
  fireEvent.click(screen.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权" }));
  fireEvent.click(screen.getByRole("button", { name: "添加权限" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "编辑本人项目" }));
  fireEvent.click(screen.getByRole("button", { name: "加入待保存配置" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({
    body: expect.objectContaining({
      sync_existing_bindings: true,
      sync_scopes: [{ permission_code: "annotation.change_project", scope: "all", department_ids: [], person_ids: [] }],
    }),
  })));
  await pick("编辑本人项目同步数据范围", "本人 / 本人负责");
  fireEvent.click(screen.getByRole("button", { name: "添加权限" }));
  fireEvent.click(screen.getByRole("checkbox", { name: "可授权项目成员 · 报价" }));
  fireEvent.click(screen.getByRole("button", { name: "加入待保存配置" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({
    body: expect.objectContaining({
      sync_existing_bindings: true,
      sync_scopes: [
        { permission_code: "annotation.change_project", scope: "self", department_ids: [], person_ids: [] },
        { permission_code: "annotation.delegate_project_member_quote", scope: "self", department_ids: [], person_ids: [] },
      ],
    }),
  })));
  fireEvent.click(screen.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({ body: expect.objectContaining({ sync_existing_bindings: false, sync_scopes: [] }) })));
});

it("allows syncing existing role permission scopes and filtering sync_binding_ids without adding new permissions", async () => {
  const role = { id: 3, name: "QA", description: "", is_active: true, permission_codes: [catalog[0].code, catalog[1].code], version: 1 };
  const bindings: State["bindings"] = [
    {
      kind: "binding", id: 52, name: "", description: "", is_active: true, permission_codes: [], role_id: 3,
      target_type: "person", department_id: null, position_id: null, person_id: 101, person_ids: [],
      sync_existing_bindings: false, sync_scopes: [], sync_binding_ids: [], include_descendants: false,
      scopes: [{ permission_code: catalog[0].code, scope: "all", department_ids: [], person_ids: [] }],
      effect: "allow", valid_from: null, valid_until: null, reason: "原授权", is_legacy_source: false,
    },
    {
      kind: "binding", id: 53, name: "", description: "", is_active: true, permission_codes: [], role_id: 3,
      target_type: "person", department_id: null, position_id: null, person_id: 102, person_ids: [],
      sync_existing_bindings: false, sync_scopes: [], sync_binding_ids: [], include_descendants: false,
      scopes: [{ permission_code: catalog[0].code, scope: "all", department_ids: [], person_ids: [] }],
      effect: "allow", valid_from: null, valid_until: null, reason: "原授权", is_legacy_source: false,
    },
  ];
  const people = [{ id: 101, name: "何雪", status: "ACTIVE" }, { id: 102, name: "张伟", status: "ACTIVE" }];
  render(
    <AppProviders>
      <PermissionEditor
        initial={{ kind: "role", ...role, reason: "批量调整已有范围", effect: "allow", include_descendants: false, target_type: "person" }}
        data={{ ...base, roles: [role], catalog, bindings, people }}
        onClose={vi.fn()}
        onSaved={vi.fn()}
        onDenied={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权" }));
  // Attempting preview with empty sync_scopes shows validation error
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  expect(await screen.findByText("请至少选择一项需要同步数据范围的权限。")).toBeInTheDocument();

  // Select existing permission to sync (without exposing raw English permission code) and apply bulk scope "本人 / 本人负责"
  await pick("选择要同步范围的已有角色权限", "查看本人项目");
  expect(screen.queryByText("查看本人项目（annotation.view_project）")).not.toBeInTheDocument();
  expect(within(screen.getAllByRole("table")[0]).queryByText("annotation.view_project")).not.toBeInTheDocument();
  expect(screen.getByText("全部（2）")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "设为本人 / 本人负责" }));
  await pick("指定同步授权对象", "何雪 (#52)");

  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({
    body: expect.objectContaining({
      kind: "role",
      id: 3,
      sync_existing_bindings: true,
      sync_binding_ids: [52],
      sync_scopes: [{ permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] }],
    }),
  })));
});
it("saves an edited role with its preview token and only writable fields", async () => {
  get.mockResolvedValue(ok({ ...base, roles: [{ id: 3, name: "旧角色", description: "说明", is_active: true, permission_codes: [], version: 8 }] }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  await openRoles();
  expect((await screen.findByText("启用配置")).closest(".erp-value-tag")).not.toBeNull();
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  const dialog = await screen.findByRole("dialog", { name: "角色配置" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "变更原因" }), { target: { value: "修订" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "预览影响" }));
  expect(await within(dialog).findByText("影响预览：0 人", {}, { timeout: 5_000 })).toBeInTheDocument();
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

it("hides historical items in picker and folds retained ones while editing a mixed live role", async () => {
  get.mockResolvedValue(ok({ ...base,
    roles: [{ id: 3, name: "混合角色", description: "说明", is_active: true, permission_codes: ["annotation.manage_all_projects", "annotation.view_project"], version: 1 }],
    catalog: [
      { code: "annotation.manage_all_projects", name: "旧全量管理", module: "annotation", object: "project", action: "manage", integration_status: "historical", deprecated: true, scope_description: "按业务归属限定范围", supported_scopes: ["all"] },
      { code: "annotation.view_project", name: "查看项目", module: "annotation", object: "project", action: "view", integration_status: "integrated", deprecated: false, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"] },
    ],
  }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  expect(screen.queryByText("旧全量管理")).not.toBeInTheDocument();
  expect(screen.getByText("保留的历史权限 · 只读（1 项，保存时原样保留）")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "添加权限" }));
  const picker = within(screen.getByRole("dialog", { name: "添加角色权限" }));
  expect(picker.queryByRole("checkbox", { name: "旧全量管理" })).not.toBeInTheDocument();
  expect(picker.getByRole("checkbox", { name: "查看项目" })).toBeChecked();
  fireEvent.click(picker.getByRole("button", { name: "取消" }));
  fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "维护后的角色" } });
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "合法维护" } });
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "确认保存配置" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  for (const [, options] of post.mock.calls) expect(options.body).toMatchObject({ name: "维护后的角色", permission_codes: ["annotation.manage_all_projects", "annotation.view_project"] });
});
it("does not copy or display historical permissions in a copied role", async () => {
  get.mockResolvedValue(ok({ ...base, roles: [{ id: 3, name: "含旧项角色", description: "", is_active: true, permission_codes: ["annotation.manage_all_projects"], version: 1 }], catalog: [{ code: "annotation.manage_all_projects", name: "旧全量管理", module: "annotation", object: "project", action: "manage", integration_status: "historical", deprecated: true, scope_description: "按业务归属限定范围", supported_scopes: ["all"] }] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: /^复\s*制$/ }));
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "复制角色" } });
  fireEvent.click(screen.getByRole("button", { name: "下一步：配置权限" }));
  expect(post).not.toHaveBeenCalled();
  expect(screen.queryByText(/保留的历史权限/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "添加权限" }));
  expect(screen.queryByRole("checkbox", { name: "旧全量管理" })).not.toBeInTheDocument();
});

const record: Schema["AuthorizationRecord"] = {
  kind: "exception", id: 1, reason: "初始配置", is_legacy_source: false, person_id: 1,
  name: "", description: "", is_active: true, permission_codes: [], role_id: null,
  target_type: "person", department_id: null, position_id: null, include_descendants: false,
  effect: "allow", valid_from: null, valid_until: null,
  scopes: [{ permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] }],
};
it("keeps unsaved role changes until discard is confirmed", async () => {
  const close = vi.fn();
  render(<AppProviders><PermissionEditor initial={{ kind: "role", name: "", description: "", reason: "", effect: "allow", include_descendants: false, is_active: true, target_type: "person", permission_codes: [] }} data={base} onClose={close} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "未保存角色" } });
  fireEvent.click(within(screen.getByRole("dialog", { name: "角色配置" })).getByRole("button", { name: /^取\s*消$/ }));
  expect(close).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
  const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
  expect(canLeavePage()).toBe(false);
  confirm.mockReturnValue(true);
  expect(canLeavePage()).toBe(true);
  confirm.mockRestore();
  fireEvent.click(screen.getByRole("button", { name: "放弃修改" }));
  expect(close).toHaveBeenCalledOnce();
});
it("keeps migration source rows read-only while live records remain editable", async () => {
  get.mockResolvedValue(ok({ ...base, exceptions: [{ ...record, is_legacy_source: true }, { ...record, id: 2 }], people: [{ id: 1, name: "员工", status: "ACTIVE", employee_no: "E1", department_id: null, parent_id: null }] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  expect(screen.queryByText("历史来源只读")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /展开授权明细/ }));
  expect(screen.getAllByRole("button", { name: "管理授权" })).toHaveLength(1);
  fireEvent.click(screen.getByRole("tab", { name: /历史迁移来源/ }));
  fireEvent.click(screen.getByRole("button", { name: /展开授权明细/ }));
  expect(screen.getByText("历史来源只读")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "管理授权" })).not.toBeInTheDocument();
  expect(screen.queryByText(/当前环境：GRANULAR/)).not.toBeInTheDocument();
});

it("preserves second-precision authorization instants and invalidates preview when cleared", async () => {
  get.mockResolvedValue(ok([]));
  render(<AppProviders><PermissionEditor initial={{ ...record, reason: "限时授权", valid_from: "2026-10-14T02:30:45Z", valid_until: "2026-10-15T02:30:45Z" }} data={base} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({ body: expect.objectContaining({ valid_from: "2026-10-14T02:30:45Z", valid_until: "2026-10-15T02:30:45Z" }) })));
  expect(await screen.findByRole("button", { name: "确认保存配置" })).toBeEnabled();
  const input = screen.getByLabelText("生效时间");
  fireEvent.click(within(input.closest(".ant-picker")!).getByRole("button", { name: /清除|Clear/ }));
  expect(screen.getByRole("button", { name: "确认保存配置" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith("/api/v1/iam/authorization/preview", expect.objectContaining({ body: expect.objectContaining({ valid_from: null, valid_until: "2026-10-15T02:30:45Z" }) })));
});
it("groups matching targets without merging descendant coverage or different object IDs", async () => {
  const binding = { ...record, kind: "binding", role_id: 1, target_type: "department", person_id: null, department_id: 2 };
  get.mockResolvedValue(ok({ ...base,
    roles: [{ id: 1, name: "PMO", description: "", is_active: true, permission_codes: [], version: 1 }],
    departments: [2, 3].map(id => ({ id, name: "PMO经营治理办公室", status: "ACTIVE", parent_id: null })),
    bindings: [binding, { ...binding, id: 2, is_active: false, reason: "独立有效期", valid_until: "2026-12-31T00:00:00Z" },
      { ...binding, id: 3, include_descendants: true }, { ...binding, id: 4, department_id: 3 }],
  }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  expect(screen.getAllByRole("button", { name: /展开授权明细/ })).toHaveLength(3);
  expect(screen.getByText("2 条记录")).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole("button", { name: /展开授权明细/ })[0]);
  expect(screen.getAllByRole("button", { name: "管理授权" })).toHaveLength(2);
  expect(screen.getByText("独立有效期")).toBeInTheDocument();
  expect(screen.getByText(/2026-12-31/)).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("keeps person grants and denies in separate read-only groups", async () => {
  get.mockResolvedValue(ok({ ...base, exceptions: [record, { ...record, id: 2, effect: "deny" }] }));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  expect(screen.getAllByRole("button", { name: /展开授权明细/ })).toHaveLength(2);
  fireEvent.click(screen.getAllByRole("button", { name: /展开授权明细/ })[0]);
  expect(screen.queryByRole("button", { name: "管理授权" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});
it("does not send output flags in preview or save for a live authorization record", async () => {
  const people = [{ id: 1, name: "员工", status: "ACTIVE", employee_no: "E1", department_id: null, parent_id: null }];
  get.mockImplementation(async (path: string) => ok(path.endsWith("/people-options") ? people : { ...base, exceptions: [record], catalog: [{ code: "annotation.view_project", name: "查看项目", module: "annotation", object: "project", action: "view", integration_status: "integrated", deprecated: false, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"] }], people }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  fireEvent.click(screen.getByRole("button", { name: /展开授权明细/ }));
  fireEvent.click(screen.getByRole("button", { name: "管理授权" }));
  const editor = within(await screen.findByRole("dialog"));
  expect(editor.getByText("人员例外配置", { exact: true })).toBeInTheDocument();
  fireEvent.click(editor.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(editor.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls[0][1].body).not.toHaveProperty("is_legacy_source");
  fireEvent.click(editor.getByRole("button", { name: "确认保存配置" }));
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
    await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
    fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "查看员" } });
    fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "新增" } });
    fireEvent.click(screen.getByRole("button", { name: "下一步：配置权限" }));
    fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(refreshed).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});
it("requires preview and invalidates it after the draft changes", async () => {
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  fireEvent.change(screen.getByRole("textbox", { name: "角色名称" }), { target: { value: "项目查看员" } });
  fireEvent.change(screen.getByRole("textbox", { name: "变更原因" }), { target: { value: "初始配置" } });
  fireEvent.click(screen.getByRole("button", { name: "下一步：配置权限" }));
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
  get.mockResolvedValue(ok({ count: 130, items: [{ user_id: 1, username: "feishu_technical", display_name: "历史账号", is_active: true, is_superuser: false, groups: [], permissions: [] }] }));
  render(<AppProviders><AuthorizationHistory kind="legacy" /></AppProviders>);
  expect(await screen.findByText("历史账号")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "", offset: 50, limit: 50 } } })));
  fireEvent.change(screen.getByLabelText("搜索当前兼容授权"), { target: { value: "早期账号" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/legacy", expect.objectContaining({ params: { query: { search: "早期账号", offset: 0, limit: 50 } } })));
});

it("groups role permissions and limits bulk selection to searched results without dropping other selections", async () => {
  get.mockResolvedValue(ok({ ...base, catalog }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  const dialog = screen.getByRole("dialog", { name: "角色配置" });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "角色名称" }), { target: { value: "分组角色" } });
  fireEvent.change(within(dialog).getByRole("textbox", { name: "变更原因" }), { target: { value: "按职责授权" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "下一步：配置权限" }));
  fireEvent.click(within(dialog).getByRole("button", { name: "添加权限" }));
  const picker = within(screen.getByRole("dialog", { name: "添加角色权限" }));
  expect(picker.getByRole("checkbox", { name: "维护人员" })).toBeDisabled();
  fireEvent.click(picker.getByRole("checkbox", { name: "编辑本人项目" }));
  fireEvent.change(picker.getByRole("searchbox", { name: "搜索权限" }), { target: { value: "查看本人项目" } });
  fireEvent.click(picker.getByRole("checkbox", { name: "选择当前筛选结果" }));
  fireEvent.change(picker.getByRole("searchbox", { name: "搜索权限" }), { target: { value: "" } });
  expect(picker.getByRole("checkbox", { name: "维护人员" })).not.toBeChecked();
  expect(picker.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  expect(picker.getByRole("checkbox", { name: "编辑本人项目" })).toBeChecked();
  fireEvent.click(picker.getByRole("button", { name: "加入待保存配置" }));
  fireEvent.click(within(dialog).getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.permission_codes).toEqual(["annotation.change_project", "annotation.view_project"]);
  fireEvent.click(within(dialog).getAllByRole("button", { name: "移除" })[0]);
  expect(within(dialog).getByRole("button", { name: "确认保存配置" })).toBeDisabled();
}, 30000);

const usageState = {
  ...base, catalog, people: [{ id: 7, name: "张三", status: "ACTIVE" }],
  roles: [{ id: 1, name: "项目角色", description: "", version: 1, is_active: true, permission_codes: ["annotation.view_project", "annotation.change_project"] }],
  bindings: [{ kind: "binding", id: 5, name: "", description: "", role_id: 1, target_type: "person", person_id: 7, is_active: true, include_descendants: false, effect: "allow", reason: "职责", is_legacy_source: false, scopes: [{ permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] }] }],
  exceptions: [{ kind: "exception", id: 9, name: "", description: "", person_id: 7, target_type: "person", is_active: true, include_descendants: false, effect: "deny", reason: "临时限制", is_legacy_source: false, scopes: [{ permission_code: "hr.manage_people", scope: "all", department_ids: [], person_ids: [] }] }],
} as State;

it("opens on the locator and finds permissions by menu page with every keyword", async () => {
  get.mockResolvedValue(ok({ ...base, catalog }));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  const tree = within(screen.getByRole("navigation", { name: "按菜单查找" }));
  expect(tree.getByText("项目中心（2）")).toBeInTheDocument();
  expect(tree.getByText("人事管理（1）")).toBeInTheDocument();
  expect(screen.getAllByText("已接入")).toHaveLength(2);
  expect(screen.getByText("待接入 · 不可新增授权")).toBeInTheDocument();
  expect(screen.getAllByText("项目中心 › 项目主库")).toHaveLength(2);
  fireEvent.change(screen.getByRole("searchbox", { name: "找权限" }), { target: { value: "项目主库 编辑" } });
  expect(screen.getByText("找到 1 项权限")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "编辑本人项目" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "查看本人项目" })).not.toBeInTheDocument();
  expect(window.location.search).toContain("q=");
});

it("explains who already holds a permission and flags grants missing its scope", async () => {
  get.mockResolvedValue(ok(usageState));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole("link", { name: "编辑本人项目" }));
  const detail = within(await screen.findByRole("region", { name: "使用情况" }));
  expect(screen.getByText(/不包含改派 PM/)).toBeInTheDocument();
  // Once as the containing role, once as the role of the grant row.
  expect(detail.getAllByText("项目角色")).toHaveLength(2);
  expect(detail.getByText("张三")).toBeInTheDocument();
  expect(detail.getByText("未配置此权限范围 · 不生效")).toBeInTheDocument();
  expect(detail.getByText(/有 1 条授权的角色包含此权限/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "加入角色" })).not.toBeInTheDocument();
  expect(new URLSearchParams(window.location.search).get("code")).toBe("annotation.change_project");
});

async function pick(label: string, option: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  // The most recently opened dropdown renders last.
  fireEvent.click((await screen.findAllByText(option, { selector: ".ant-select-item-option-content" })).at(-1)!);
}
const grantState = {
  ...usageState,
  catalog: catalog.map(item => item.code === "annotation.change_project" ? { ...item, dependencies: ["annotation.view_project"], dependency_names: ["查看本人项目"] } : item),
  roles: [...usageState.roles, { id: 2, name: "新角色", description: "", version: 3, is_active: true, permission_codes: [] }],
  bindings: [...usageState.bindings, { ...usageState.bindings[0], id: 6, role_id: 2, scopes: [] }],
} as State;
// antd labels every test-env dialog with id "test-id", so a modal over the detail drawer resolves to
// the drawer's title; find modals by their visible title instead.
const modalTitled = async (title: string) => within(await waitFor(() => {
  const node = [...document.querySelectorAll<HTMLElement>(".ant-modal[role='dialog']")].find(item => item.querySelector(".ant-modal-title")?.textContent === title);
  if (!node) throw new Error(`modal ${title} not open`);
  return node;
}));
const serve = (state: State) => get.mockImplementation(async (path: string) => ok(path.endsWith("/authorization/state") ? state : []));

it("adds a located permission to a role with opt-in prerequisites and syncs existing grants", async () => {
  serve(grantState);
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("link", { name: "编辑本人项目" }));
  fireEvent.click(await screen.findByRole("button", { name: "加入角色" }));
  const dialog = await modalTitled("加入角色");
  fireEvent.mouseDown(dialog.getByRole("combobox", { name: "选择角色" }));
  expect((await screen.findByText("项目角色（已包含）", { selector: ".ant-select-item-option-content" })).closest(".ant-select-item")).toHaveClass("ant-select-item-option-disabled");
  fireEvent.click(screen.getByText("新角色", { selector: ".ant-select-item-option-content" }));
  const prerequisite = dialog.getByRole("checkbox", { name: "查看本人项目" });
  expect(prerequisite).not.toBeChecked();
  expect(dialog.getByText(/未加入的前置权限/)).toBeInTheDocument();
  expect(dialog.getByText(/该角色已有 1 条有效授权/)).toBeInTheDocument();
  fireEvent.click(dialog.getByRole("button", { name: "全部加入" }));
  expect(prerequisite).toBeChecked();
  fireEvent.click(dialog.getByRole("button", { name: "下一步：同步范围并预览" }));
  const editor = within(await screen.findByRole("dialog", { name: "角色配置" }));
  expect(editor.getByRole("checkbox", { name: "同步权限及数据范围变更到已有授权" })).toBeChecked();
  expect(editor.getByText(/将为该角色已有的 1 条有效授权补充/)).toBeInTheDocument();
  // Both newly added permissions default to "全部"; narrowing one to "本人 / 本人负责" keeps the other as "全部".
  await pick("查看本人项目同步数据范围", "本人 / 本人负责");
  fireEvent.click(editor.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(editor.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  const body = post.mock.calls.at(-1)?.[1].body;
  expect(body).toMatchObject({ kind: "role", id: 2, permission_codes: ["annotation.change_project", "annotation.view_project"], sync_existing_bindings: true, reason: "加入权限：编辑本人项目" });
  expect(body.sync_scopes).toEqual([
    { permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] },
    { permission_code: "annotation.change_project", scope: "all", department_ids: [], person_ids: [] },
  ]);
  fireEvent.click(editor.getByRole("button", { name: "确认保存配置" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/save", expect.objectContaining({ body: expect.objectContaining({ preview_token: "token", id: 2 }) })));
  expect(await screen.findByText("权限配置已保存，找权限中的使用情况已刷新。")).toBeInTheDocument();
}, 30000);

it("fills a missing scope on an existing grant and opens prefilled person exceptions", async () => {
  serve(usageState);
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("link", { name: "编辑本人项目" }));
  fireEvent.click(await screen.findByRole("button", { name: "补范围" }));
  const binding = await modalTitled("授权配置");
  expect(binding.getByRole("checkbox", { name: "编辑本人项目" })).toBeChecked();
  expect(binding.getByRole("checkbox", { name: "查看本人项目" })).toBeChecked();
  expect(binding.getByRole("combobox", { name: "编辑本人项目数据范围" }).closest(".ant-select")).toHaveTextContent("全部");
  expect(binding.getByRole("textbox", { name: "变更原因" })).toHaveValue("补充权限范围：编辑本人项目");
  fireEvent.click(binding.getByRole("button", { name: /^取\s*消$/ }));
  fireEvent.click(await screen.findByRole("button", { name: "放弃修改" }));
  await waitFor(() => expect(document.querySelector(".ant-modal-title")?.textContent).not.toBe("授权配置"));
  fireEvent.click(screen.getByRole("button", { name: "明确禁止某人" }));
  const exception = await modalTitled("人员例外配置");
  expect(exception.getByRole("radio", { name: "编辑本人项目" })).toBeChecked();
  expect(exception.getByRole("combobox", { name: "编辑本人项目数据范围" }).closest(".ant-select")).toHaveTextContent("全部");
  expect(exception.getByText("明确禁止（优先扣除）")).toBeInTheDocument();
  expect(exception.getByRole("textbox", { name: "变更原因" })).toHaveValue("明确禁止：编辑本人项目");
}, 30000);

it("deep-links a permission, keeps the old catalog tab link working and lists person denies", async () => {
  window.history.replaceState(null, "", "/permissions?tab=catalog&code=hr.manage_people");
  get.mockResolvedValue(ok(usageState));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  const detail = within(await screen.findByRole("region", { name: "使用情况" }));
  expect(detail.getByText("尚未被任何角色包含")).toBeInTheDocument();
  expect(detail.getByText("明确禁止")).toBeInTheDocument();
  expect(detail.getByText("张三")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "角色管理" }));
  expect(new URLSearchParams(window.location.search).get("code")).toBeNull();
  expect(new URLSearchParams(window.location.search).get("tab")).toBe("roles");
});

it("bulk-selects role bindings without expanding existing scopes or adding permissions outside the role", async () => {
  get.mockResolvedValue(ok([]));
  render(<AppProviders><MenuPagesContext.Provider value={menuPagesFixture}><PermissionEditor initial={{ kind: "binding", name: "", description: "", effect: "allow", include_descendants: false, is_active: true, reason: "分配职责", role_id: 1, target_type: "person", person_id: 7, scopes: [
    { permission_code: "annotation.change_project", scope: "self", department_ids: [], person_ids: [] },
  ] }} data={{ ...base, catalog, roles: [{ id: 1, name: "项目角色", description: "", version: 1, is_active: true, permission_codes: ["annotation.view_project", "annotation.change_project"] }] } as State} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></MenuPagesContext.Provider></AppProviders>);
  expect(screen.queryByRole("checkbox", { name: "维护人员" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "选择项目中心 › 项目主库全部权限" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.scopes).toEqual([
    { permission_code: "annotation.change_project", scope: "self", department_ids: [], person_ids: [] },
    { permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] },
  ]);
}, 30000);

it("does not replace a selected person exception with an unavailable permission", async () => {
  get.mockResolvedValue(ok([]));
  render(<AppProviders><PermissionEditor initial={{ kind: "exception", name: "", description: "", target_type: "person", include_descendants: false, is_active: true, reason: "临时职责", person_id: 7, effect: "allow", scopes: [] }} data={{ ...base, catalog } as State} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("radio", { name: "查看本人项目" }));
  expect(screen.getByRole("radio", { name: "维护人员" })).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: "维护人员" }));
  expect(screen.getByRole("radio", { name: "查看本人项目" })).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认保存配置" })).toBeEnabled());
  expect(post.mock.calls.at(-1)?.[1].body.scopes).toEqual([
    { permission_code: "annotation.view_project", scope: "all", department_ids: [], person_ids: [] },
  ]);
}, 30000);

it("groups settlement operations by object and searches only the finance actions", async () => {
  get.mockResolvedValue(ok({ ...base, catalog: [
    { code: "annotation.view_settlement_invoice", name: "查看发票台账", module: "annotation", object: "settlement_invoice", action: "view", deprecated: false, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], integration_status: "integrated" },
    { code: "annotation.return_acceptance", name: "内部审核退回", module: "annotation", object: "acceptance", action: "return", deprecated: false, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], integration_status: "integrated" },
  ] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="LEGACY" /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "财务" } });
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "配置财务" } });
  fireEvent.click(screen.getByRole("button", { name: "下一步：配置权限" }));
  fireEvent.click(screen.getByRole("button", { name: "添加权限" }));
  const dialog = screen.getByRole("dialog", { name: "添加角色权限" });
  fireEvent.change(within(dialog).getByRole("searchbox", { name: "搜索权限" }), { target: { value: "发票" } });
  expect(within(dialog).getByRole("checkbox", { name: "选择当前筛选结果" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("checkbox", { name: "内部审核退回" })).not.toBeInTheDocument();
  expect(screen.queryByText(/当前环境：LEGACY/)).not.toBeInTheDocument();
});

it("preserves the exact three historical finance set in a mixed role", async () => {
  const old = ["annotation.view_settlement", "annotation.manage_settlement", "annotation.record_receipt"];
  const names = ["历史财务查看", "历史发票维护", "历史回款登记"];
  const codes = [old[0], old[2], "annotation.create_settlement_receipt"];
  get.mockResolvedValue(ok({ ...base, catalog: [
    ...old.map((code, index) => ({ code, name: names[index], module: "annotation", object: "settlement", action: "legacy", deprecated: true, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], integration_status: "historical" })),
    { code: codes[2], name: "登记回款", module: "annotation", object: "settlement_receipt", action: "create", deprecated: false, scope_description: "按业务归属限定范围", supported_scopes: ["self", "all"], integration_status: "integrated" },
  ], roles: [{ id: 2, name: "混合财务", description: "", is_active: true, version: 1, permission_codes: codes }] }));
  render(<AppProviders><PermissionManagementPage canManage permissionsMode="GRANULAR" /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: /^编\s*辑$/ }));
  const dialog = screen.getByRole("dialog", { name: "角色配置" });
  fireEvent.click(within(dialog).getByRole("button", { name: "添加权限" }));
  const picker = within(screen.getByRole("dialog", { name: "添加角色权限" }));
  for (const name of names) expect(picker.queryByRole("checkbox", { name })).not.toBeInTheDocument();
  expect(picker.getByRole("checkbox", { name: "登记回款" })).toBeChecked();
  expect(picker.getByText("已选择 1 项（另保留 2 项历史权限）")).toBeInTheDocument();
  fireEvent.click(picker.getByRole("button", { name: "取消" }));
  fireEvent.change(within(dialog).getByLabelText("变更原因"), { target: { value: "保留原权限集合" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  expect(post.mock.calls[0][1].body.permission_codes).toEqual(codes);
});

it("closes an open role editor when management permission is revoked", async () => {
  const view = render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  await openRoles();
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  view.rerender(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("deletes only the expanded current record, refreshes and keeps the authorization tab", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/state") ? { ...base, exceptions: [record] } : { count: 0, items: [] }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  expect(screen.queryByRole("button", { name: "删除授权" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /展开授权明细/ }));
  fireEvent.click(screen.getByRole("button", { name: "删除授权" }));
  expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeDisabled();
  fireEvent.change(screen.getByLabelText("删除原因"), { target: { value: "清理测试授权" } });
  fireEvent.click(screen.getByRole("button", { name: "预览删除影响" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "确认撤销并归档" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "确认撤销并归档" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post.mock.calls).toEqual([
    ["/api/v1/iam/authorization/delete-preview", { body: { kind: "exception", id: 1, reason: "清理测试授权" } }],
    ["/api/v1/iam/authorization/delete", { body: { kind: "exception", id: 1, reason: "清理测试授权", preview_token: "token" } }],
  ]);
  expect(await screen.findByRole("tab", { name: "授权管理" })).toHaveAttribute("aria-selected", "true");
  expect(screen.getByText("授权已撤销并永久归档")).toBeInTheDocument();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/state"))).toHaveLength(2);
});

it("closes a deletion dialog when management permission is revoked", async () => {
  get.mockResolvedValue(ok({ ...base, exceptions: [record] }));
  const view = render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "授权管理" }));
  fireEvent.click(screen.getByRole("button", { name: /展开授权明细/ }));
  fireEvent.click(screen.getByRole("button", { name: "删除授权" }));
  view.rerender(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "删除授权" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("pages read-only deleted snapshots and opens the original configuration", async () => {
  get.mockResolvedValue(ok({ count: 51, items: [{ id: 8, action: "authorization.deleted", actor_name: "管理员", object_id: "1", reason: "清理测试授权", created_at: "2026-10-14T10:00:00Z", before: { configuration: { kind: "exception", id: 1, reason: "原始原因" } }, after: { configuration: { archived: true } }, person_names: {} }] }));
  const onEvent = vi.fn();
  render(<AppProviders><AuthorizationHistory kind="archives" onEvent={onEvent} /></AppProviders>);
  expect(await screen.findByText("清理测试授权")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "删除授权" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "原始配置" }));
  expect(onEvent.mock.calls[0][0].before.configuration.reason).toBe("原始原因");
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/archives", expect.objectContaining({ params: { query: { search: "", offset: 50, limit: 50 } } })));
});

it("retains original person IDs in archived configuration detail", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/state") ? base : { count: 1, items: [{ id: 8, action: "authorization.deleted", actor_name: "管理员", object_id: "12", reason: "清理", created_at: "2026-10-14T10:00:00Z", before: { configuration: { kind: "exception", id: 12, person_id: 4, scopes: [{ id: 88, person_ids: [4], effect: "deny", reason: "范围原因" }] } }, after: { configuration: { archived: true } }, person_names: { "4": "员工甲" } }] }));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "已删除授权" }));
  fireEvent.click(await screen.findByRole("button", { name: "原始配置" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getAllByText("员工甲 (#4)")).toHaveLength(2);
  expect(dialog.getByText("88")).toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: "删除授权" })).not.toBeInTheDocument();
});

it("omits the redundant page header bar and enables sticky-list layout", async () => {
  get.mockResolvedValue(ok({ ...base, catalog }));
  const { container } = render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "权限管理" })).not.toBeInTheDocument();
  expect(container.querySelector(".erp-page-header")).toBeNull();
  const root = container.querySelector("#page-title");
  expect(root).toHaveClass("erp-sticky-list");
  expect(root).toHaveAttribute("aria-label", "权限管理");
});

it("selects and clears all grantable role permissions in one click while keeping historical ones", async () => {
  const mixedCatalog: State["catalog"] = [
    ...catalog,
    catalogPermission({ code: "annotation.manage_all_projects", name: "旧全量管理", object: "project", action: "manage", integration_status: "historical", deprecated: true, supported_scopes: ["all"], page_key: "projects" }),
    catalogPermission({ code: "iam.fin_bank_account_view", name: "银行账户 · 账号 · 完整查看", module: "iam", object: "bank", action: "view", page_key: "banking", finance_resource: "bank", finance_resource_label: "银行账户", finance_field: "account", finance_field_name: "账号", finance_action: "view", finance_action_label: "完整查看" }),
  ];
  const role = { id: 3, name: "全部职位", description: "", is_active: true, permission_codes: ["annotation.manage_all_projects"], version: 1 };
  render(<AppProviders><MenuPagesContext.Provider value={menuPagesFixture}><PermissionEditor initial={{ kind: "role", ...role, reason: "全选角色权限", effect: "allow", include_descendants: false, target_type: "person" }} data={{ ...base, roles: [role], catalog: mixedCatalog }} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></MenuPagesContext.Provider></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "一键全选全部权限" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.permission_codes).toEqual(["annotation.manage_all_projects", "annotation.view_project", "annotation.change_project", "iam.fin_bank_account_view"]);
  fireEvent.click(screen.getByRole("button", { name: "清空已选权限" }));
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.permission_codes).toEqual(["annotation.manage_all_projects"]);
});

it("one-click selects and clears all permissions of a role during person binding across pages and finance fields", async () => {
  get.mockResolvedValue(ok([]));
  const roleCatalog: State["catalog"] = [
    catalogPermission({ code: "annotation.view_project", name: "查看本人项目", object: "project", action: "view", supported_scopes: ["self", "all"], page_key: "projects" }),
    catalogPermission({ code: "annotation.delegate_project_member_quote", name: "可授权项目成员 · 报价", object: "project_member_delegation", action: "delegate_project_member_quote", supported_scopes: ["self"], page_key: "projects" }),
    catalogPermission({ code: "annotation.view_bank_accounts", name: "查看银行账户", object: "bank_accounts", action: "view", supported_scopes: ["all"], page_key: "banking" }),
    catalogPermission({ code: "iam.fin_bank_account_view", name: "银行账户 · 账号 · 完整查看", module: "iam", object: "bank", action: "view", supported_scopes: ["self", "all"], page_key: "banking", finance_resource: "bank", finance_resource_label: "银行账户", finance_field: "account", finance_field_name: "账号", finance_action: "view", finance_action_label: "完整查看" }),
    catalogPermission({ code: "hr.manage_people", name: "维护人员", object: "person", action: "manage", integration_status: "pending", supported_scopes: ["all"], page_key: "people" }),
    catalogPermission({ code: "annotation.outside_role", name: "角色外权限", object: "other", action: "view", supported_scopes: ["all"], page_key: "projects" }),
  ];
  const role = { id: 8, name: "全能角色", description: "", version: 1, is_active: true, permission_codes: ["annotation.view_project", "annotation.delegate_project_member_quote", "annotation.view_bank_accounts", "iam.fin_bank_account_view", "hr.manage_people"] };
  render(<AppProviders><MenuPagesContext.Provider value={menuPagesFixture}><PermissionEditor initial={{ kind: "binding", name: "", description: "", effect: "allow", include_descendants: false, is_active: true, reason: "整角授权", role_id: 8, target_type: "person", person_ids: [7], scopes: [
    { permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] },
  ] }} data={{ ...base, catalog: roleCatalog, people: [{ id: 7, name: "张三", status: "ACTIVE" }], roles: [role] } as State} onClose={vi.fn()} onSaved={vi.fn()} onDenied={vi.fn()} /></MenuPagesContext.Provider></AppProviders>);
  const toggleAll = screen.getByRole("checkbox", { name: "一键全选该角色权限" });
  expect(toggleAll).not.toBeChecked();
  fireEvent.click(toggleAll);
  expect(toggleAll).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.scopes).toEqual([
    { permission_code: "annotation.view_project", scope: "self", department_ids: [], person_ids: [] },
    { permission_code: "annotation.view_bank_accounts", scope: "all", department_ids: [], person_ids: [] },
    { permission_code: "annotation.delegate_project_member_quote", scope: "self", department_ids: [], person_ids: [] },
    { permission_code: "iam.fin_bank_account_view", scope: "all", department_ids: [], person_ids: [] },
  ]);
  fireEvent.click(toggleAll);
  expect(toggleAll).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body.scopes).toEqual([]);
}, 30000);

it("hides historical permissions by default across locator, role detail, binding and exception editors", async () => {
  const retired = catalogPermission({ code: "annotation.manage_all_projects", name: "管理全部项目与立项（历史）", object: "project", action: "legacy_manage_all", integration_status: "historical", deprecated: true, supported_scopes: ["all"], page_key: "projects" });
  const mixedRole = { id: 10, name: "含历史角色", description: "", version: 1, is_active: true, permission_codes: [catalog[0].code, retired.code] };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/people-options") ? [] : { ...base, catalog: [...catalog, retired], roles: [mixedRole] }));
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: retired.name })).not.toBeInTheDocument();
  expect(screen.queryByText("历史权限 · 只读")).not.toBeInTheDocument();
  // Opt-in toggle reveals historical permissions for audit lookup.
  fireEvent.click(screen.getByRole("checkbox", { name: "显示历史权限" }));
  expect(screen.getByRole("link", { name: retired.name })).toBeInTheDocument();
  expect(screen.getByText("历史权限 · 只读")).toBeInTheDocument();
  // Switching tabs clears the historical filter param.
  await openRoles();
  expect(new URLSearchParams(window.location.search).get("historical")).toBeNull();
  // Role list counts active permissions and role detail folds retained historical permissions.
  const roleRow = (await screen.findByRole("button", { name: "含历史角色" })).closest("tr")!;
  expect(within(roleRow).getByText("1")).toBeInTheDocument();
  fireEvent.click(within(roleRow).getByRole("button", { name: "含历史角色" }));
  expect(screen.getByRole("tab", { name: "角色权限（1）" })).toBeInTheDocument();
  expect(screen.queryByText(retired.name)).not.toBeInTheDocument();
  expect(screen.getByText("历史权限 · 只读（1 项）")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "授权对象" }));
  fireEvent.click(screen.getByRole("button", { name: "分配此角色" }));
  const bindingDialog = await modalTitled("授权配置");
  expect(bindingDialog.queryByRole("checkbox", { name: retired.name })).not.toBeInTheDocument();
  expect(bindingDialog.getByText(/共 1 项权限（可授予 1 项）/)).toBeInTheDocument();
  fireEvent.click(bindingDialog.getByRole("button", { name: /^取\s*消$/ }));
  fireEvent.click(screen.getByRole("tab", { name: "授权管理" }));
  fireEvent.click(screen.getByText("高级：人员例外"));
  fireEvent.click(await screen.findByRole("button", { name: "人员额外授予 / 禁止" }));
  const exceptionDialog = await modalTitled("人员例外配置");
  expect(exceptionDialog.queryByRole("radio", { name: retired.name })).not.toBeInTheDocument();
  expect(exceptionDialog.getByRole("radio", { name: "查看本人项目" })).toBeInTheDocument();
}, 30000);

it("still opens a deep-linked historical permission detail drawer while hidden in the locator table", async () => {
  const retired = catalogPermission({ code: "annotation.manage_all_projects", name: "管理全部项目与立项（历史）", object: "project", action: "legacy_manage_all", integration_status: "historical", deprecated: true, supported_scopes: ["all"], page_key: "projects" });
  window.history.replaceState(null, "", "/permissions?tab=locator&code=annotation.manage_all_projects");
  get.mockResolvedValue(ok({ ...base, catalog: [...catalog, retired] }));
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  expect(await screen.findByRole("region", { name: "使用情况" })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: retired.name })).not.toBeInTheDocument();
  expect(screen.getByText("历史权限 · 只读")).toBeInTheDocument();
});

it("preserves role workspace filters across opening and closing the role editor and restores tab on bare return", async () => {
  get.mockResolvedValue(ok({
    ...base,
    roles: [
      { id: 1, name: "项目查看角色", description: "查看说明", is_active: true, permission_codes: [], version: 1 },
      { id: 2, name: "财务审计角色", description: "审计说明", is_active: true, permission_codes: [], version: 1 },
    ],
  }));
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/permissions">
        <PermissionManagementPage canManage />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  await openRoles();
  const roleSearch = await screen.findByRole("searchbox", { name: "搜索角色" });
  fireEvent.change(roleSearch, { target: { value: "财务" } });
  expect(screen.getByRole("button", { name: "财务审计角色" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "项目查看角色" })).not.toBeInTheDocument();

  // Opening and closing the inline role editor keeps RoleWorkspace mounted & preserves search.
  fireEvent.click(screen.getByRole("button", { name: /^编\s*辑$/ }));
  const editorDialog = await screen.findByRole("dialog", { name: "角色配置" });
  fireEvent.click(within(editorDialog).getByRole("button", { name: "返回角色列表" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "角色配置" })).not.toBeInTheDocument());
  expect(screen.getByRole("searchbox", { name: "搜索角色" })).toHaveValue("财务");
  expect(screen.queryByRole("button", { name: "项目查看角色" })).not.toBeInTheDocument();
  view.unmount();

  // Bare /permissions remount restores the saved roles tab and RoleWorkspace search.
  window.history.replaceState(null, "", "/permissions");
  render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/permissions">
        <PermissionManagementPage canManage />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  expect(await screen.findByRole("tab", { name: "角色管理", selected: true })).toBeInTheDocument();
  expect(screen.getByRole("searchbox", { name: "搜索角色" })).toHaveValue("财务");
  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByRole("searchbox", { name: "搜索角色" })).toHaveValue("");
  expect(screen.getByRole("button", { name: "项目查看角色" })).toBeInTheDocument();
});

it("omits heavy legacy/events from initial state and lazily loads role history by role_id", async () => {
  const roleEvent = {
    id: 41,
    action: "authorization.changed",
    actor_name: "管理员",
    object_id: 1,
    reason: "仅角色一历史",
    created_at: "2026-12-09T10:00:00Z",
    before: { configuration: {} },
    after: { configuration: { id: 1, permission_codes: [] } },
    person_names: {},
  };
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/authorization/state")) {
      return ok({
        ...base,
        roles: [{ id: 1, name: "历史角色", description: "", is_active: true, permission_codes: [], version: 1 }],
      });
    }
    if (path.endsWith("/authorization/events")) {
      return ok({ count: 1, items: [roleEvent] });
    }
    return ok([]);
  });
  render(<AppProviders><PermissionManagementPage canManage={false} /></AppProviders>);
  await openRoles();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/iam/authorization/state",
    expect.objectContaining({ params: { query: { include_legacy: false, include_events: false } } }),
  );
  fireEvent.click(await screen.findByRole("button", { name: "历史角色" }));
  expect(get.mock.calls.some(([path]) => path === "/api/v1/iam/authorization/events")).toBe(false);
  fireEvent.click(screen.getAllByRole("tab", { name: "变更记录" }).at(-1)!);
  expect(await screen.findByText("仅角色一历史")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/iam/authorization/events",
    expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 50, role_id: 1 } } }),
  );
});

it("defers PersonSelect people-options fetches until opened and auto-folds large permission groups", async () => {
  const manyNonFinance = Array.from({ length: 28 }, (_, index) =>
    catalogPermission({
      code: `annotation.perm_${index}`,
      name: `常规权限 ${index}`,
      object: `obj_${index}`,
      action: "view",
      page_key: index % 2 === 0 ? "projects" : "people",
      supported_scopes: ["self", "all"],
    }),
  );
  const manyFinance = Array.from({ length: 28 }, (_, index) => {
    const resource = `res_${index % 4}`;
    return catalogPermission({
      code: `iam.fin_${resource}_f${index}_view`,
      name: `财务${index % 4} · 字段${index} · 完整查看`,
      module: "iam",
      object: resource,
      action: "view",
      page_key: "banking",
      finance_resource: resource,
      finance_resource_label: `财务资源${index % 4}`,
      finance_field: `field_${index}`,
      finance_field_name: `字段${index}`,
      finance_action: "view",
      finance_action_label: "完整查看",
      supported_scopes: ["self", "all"],
    });
  });
  const bigCatalog = [...manyNonFinance, ...manyFinance];
  const bigRole = {
    id: 99,
    name: "超大角色",
    description: "",
    is_active: true,
    version: 1,
    permission_codes: bigCatalog.map(item => item.code),
  };
  const people = [{ id: 7, name: "张三", status: "ACTIVE" }];
  get.mockResolvedValue(ok(people));
  render(
    <AppProviders>
      <MenuPagesContext.Provider value={menuPagesFixture}>
        <PermissionEditor
          initial={{
            kind: "binding",
            name: "",
            description: "",
            effect: "allow",
            include_descendants: false,
            is_active: true,
            reason: "大配置性能验证",
            role_id: 99,
            target_type: "person",
            person_ids: [7],
            scopes: [],
          }}
          data={{ ...base, catalog: bigCatalog, roles: [bigRole], people } as State}
          onClose={vi.fn()}
          onSaved={vi.fn()}
          onDenied={vi.fn()}
        />
      </MenuPagesContext.Provider>
    </AppProviders>,
  );
  // PersonSelect does not fire /people-options eagerly on mount.
  expect(get.mock.calls.some(([path]) => path === "/api/v1/iam/authorization/people-options")).toBe(false);
  // Large finance & non-finance panels start collapsed, avoiding eager mount of all rows.
  expect(screen.queryByRole("checkbox", { name: "常规权限 0" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: /展开全部分组/ })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /展开全部财务字段/ })).toBeInTheDocument();
  // Group bulk-select checkbox still works while collapsed.
  fireEvent.click(screen.getByRole("checkbox", { name: "选择项目中心 › 项目主库全部权限" }));
  expect(screen.getByText(/共 28 项权限，已选 14 项/)).toBeInTheDocument();
  // Searching automatically expands matching groups.
  fireEvent.change(screen.getByRole("searchbox", { name: "搜索权限" }), { target: { value: "常规权限 0" } });
  expect(screen.getByRole("checkbox", { name: "常规权限 0" })).toBeChecked();
  // Opening PersonSelect triggers lazy fetch.
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "授权人员" }));
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/iam/authorization/people-options",
      expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 50 } } }),
    ),
  );
  // AUTH-02: sticky modal footer holds action buttons and no external prev/next person buttons exist.
  const modalFooter = document.querySelector(".ant-modal-footer");
  expect(modalFooter).not.toBeNull();
  expect(within(modalFooter as HTMLElement).getByRole("button", { name: "预览影响" })).toBeInTheDocument();
  expect(within(modalFooter as HTMLElement).getByRole("button", { name: "确认保存配置" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "上一页人员" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "下一页人员" })).not.toBeInTheDocument();
});

it("AUTH-03 & AUTH-04: syncs role-config URL query for breadcrumb and shows readable object_label in history", async () => {
  window.history.replaceState(null, "", "/permissions");
  get.mockImplementation((path: string) => {
    if (path === "/api/v1/iam/authorization/events") {
      return Promise.resolve(ok({
        count: 1,
        items: [{
          id: 1,
          revision: 5,
          actor_id: 1,
          actor_name: "管理员",
          action: "authorization.changed",
          object_type: "authorization",
          object_id: "16592",
          object_label: "王核验 · 项目复核",
          reason: "调整授权范围",
          before: {},
          after: {},
          created_at: "2026-12-24T01:00:00Z",
        }],
      }));
    }
    return Promise.resolve(ok({
      ...base,
      roles: [{ id: 1, name: "项目查看", description: "", is_active: true, version: 1, permission_codes: ["annotation.view_project"] }],
    }));
  });
  render(
    <AppProviders>
      <MenuPagesContext.Provider value={menuPagesFixture}>
        <PermissionManagementPage canManage />
      </MenuPagesContext.Provider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "角色管理" }));
  fireEvent.click(await screen.findByRole("button", { name: /编\s*辑/ }));
  expect(window.location.search).toContain("view=role-config");
  fireEvent.click(screen.getByRole("button", { name: "返回角色列表" }));
  expect(window.location.search).not.toContain("view=role-config");

  fireEvent.click(screen.getByRole("tab", { name: "变更记录" }));
  expect(await screen.findByRole("columnheader", { name: "变更对象" })).toBeInTheDocument();
  expect(await screen.findByText("王核验 · 项目复核")).toBeInTheDocument();
  expect(screen.queryByText("16592")).not.toBeInTheDocument();
});

it("MJ-577BA73FC9D4 #1: formats legacy deleted authorization dict text in history without raw dict leak", async () => {
  window.history.replaceState(null, "", "/permissions");
  get.mockImplementation((path: string) => {
    if (path === "/api/v1/iam/authorization/events") {
      return Promise.resolve(ok({
        count: 2,
        items: [
          {
            id: 101,
            actor_id: 1,
            actor_name: "管理员",
            action: "authorization.deleted",
            object_id: 201,
            object_label: "{'employee_no': 'MCE000000000003', 'person_name': '刘纯洁1', 'department_name': None, 'position_name': None} → {'id': 9, 'name': '标注查看'}",
            reason: "历史删除授权",
            before: {},
            after: { configuration: { kind: "binding", id: 201, archived: true } },
            created_at: "2026-12-22T04:36:00Z",
            person_names: {},
          },
          {
            id: 102,
            actor_id: 1,
            actor_name: "管理员",
            action: "authorization.deleted",
            object_id: 202,
            object_label: "",
            reason: "归档对象兜底",
            before: {
              configuration: {
                kind: "exception",
                effect: "deny",
                target: { person_name: "李核对", employee_no: "MCE000000000008" },
              },
            },
            after: { configuration: { kind: "exception", id: 202, archived: true } },
            created_at: "2026-12-22T04:40:00Z",
            person_names: {},
          },
        ],
      }));
    }
    return Promise.resolve(ok(base));
  });
  render(
    <AppProviders>
      <MenuPagesContext.Provider value={menuPagesFixture}>
        <PermissionManagementPage canManage />
      </MenuPagesContext.Provider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("tab", { name: "变更记录" }));
  expect(await screen.findByText("刘纯洁1（MCE000000000003） → 标注查看")).toBeInTheDocument();
  expect(screen.getByText("李核对（MCE000000000008） · 明确禁止")).toBeInTheDocument();
  expect(screen.queryByText(/employee_no/)).not.toBeInTheDocument();
});
