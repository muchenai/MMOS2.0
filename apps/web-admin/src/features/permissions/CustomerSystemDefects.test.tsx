import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { catalogPermission, menuPagesFixture } from "../../test/permissionCatalogFixtures";
import type { State } from "./api";
import { AuthorizationBindings } from "./AuthorizationBindings";
import { AuthorizationHistory } from "./AuthorizationHistory";
import { PermissionEditor } from "./PermissionEditor";
import { PermissionLocator } from "./PermissionLocatorPanel";
import { PersonSelect } from "./PersonSelect";
import { buildCopiedRoleName, departmentTree } from "./permissionHelpers";
import { MenuPagesContext } from "./permissionLocator";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));

const ok = (data: unknown) => ({ data, response: new Response() });

const baseState: State = {
  revision: 1,
  notice: "拟生效",
  catalog: [
    catalogPermission({
      code: "annotation.view_project",
      name: "查看项目",
      object: "project",
      action: "view",
      scope_description: "按项目归属限定范围",
      supported_scopes: ["self", "all"],
      kind: "entry",
      kind_label: "页面入口",
      page_key: "projects",
    }),
  ],
  menu_pages: menuPagesFixture,
  roles: [{ id: 1, name: "PM 角色", description: "", is_active: true, permission_codes: ["annotation.view_project"], version: 1 }],
  bindings: [],
  exceptions: [],
  people: [{ id: 1, name: "张三", status: "ACTIVE" }],
  departments: [
    { id: 10, name: "总公司", parent_id: null, status: "ACTIVE", organization_type: "COMPANY" },
    { id: 11, name: "标注交付部", parent_id: 10, status: "ACTIVE", organization_type: "DEPARTMENT" },
    { id: 12, name: "停用部门", parent_id: 10, status: "INACTIVE", organization_type: "DEPARTMENT" },
  ],
  positions: [
    { id: 21, name: "项目经理", department_id: 11, status: "ACTIVE" },
    { id: 22, name: "质检专员", department_id: 12, status: "ACTIVE" },
  ],
  legacy: [],
  events: [],
};

beforeEach(() => {
  vi.clearAllMocks();
  sessionStorage.clear();
  window.history.replaceState(null, "", "/permissions");
});

describe("Batch A & D permission defect regressions", () => {
  it("BUG-SYS-001: disables COMPANY root in departmentTree and loads positions matching department_id", async () => {
    const tree = departmentTree(baseState.departments);
    expect(tree).toHaveLength(1);
    expect(tree[0]).toMatchObject({ value: 10, title: "总公司", disabled: true });
    expect(tree[0].children[0]).toMatchObject({ value: 11, title: "标注交付部", disabled: false });
    expect(tree[0].children[1]).toMatchObject({ value: 12, title: "停用部门", disabled: true });

    render(
      <AppProviders>
        <PermissionEditor
          initial={{
            kind: "binding",
            name: "",
            description: "",
            effect: "allow",
            include_descendants: false,
            is_active: true,
            reason: "部门职位授权",
            target_type: "department_position",
            department_id: 11,
            role_id: 1,
            scopes: [],
          }}
          data={baseState}
          onClose={vi.fn()}
          onSaved={vi.fn()}
          onDenied={vi.fn()}
        />
      </AppProviders>,
    );

    const posSelect = screen.getByRole("combobox", { name: "授权职位" });
    fireEvent.mouseDown(posSelect);
    expect(await screen.findByText("标注交付部 / 项目经理 (#21)", { selector: ".ant-select-item-option-content" })).toBeInTheDocument();
    expect(screen.queryByText(/质检专员/)).not.toBeInTheDocument();
  });

  it("BUG-SYS-003: separates binding validation error from role name error and blocks inverted validity window", async () => {
    render(
      <AppProviders>
        <PermissionEditor
          initial={{
            kind: "binding",
            name: "",
            description: "",
            effect: "allow",
            include_descendants: false,
            is_active: true,
            reason: "",
            target_type: "person",
            person_ids: [1],
            role_id: 1,
            scopes: [],
          }}
          data={baseState}
          onClose={vi.fn()}
          onSaved={vi.fn()}
          onDenied={vi.fn()}
        />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole("button", { name: "预览影响" }));
    expect(await screen.findByText("请填写变更原因。")).toBeInTheDocument();
    expect(screen.queryByText(/请填写名称（角色）/)).not.toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();

    // Inverted valid_from >= valid_until is blocked client-side without calling preview API
    render(
      <AppProviders>
        <PermissionEditor
          initial={{
            kind: "binding",
            name: "",
            description: "",
            effect: "allow",
            include_descendants: false,
            is_active: true,
            reason: "测试时间倒挂",
            target_type: "person",
            person_ids: [1],
            role_id: 1,
            valid_from: "2026-12-10T10:00:00+08:00",
            valid_until: "2026-12-09T10:00:00+08:00",
            scopes: [],
          }}
          data={baseState}
          onClose={vi.fn()}
          onSaved={vi.fn()}
          onDenied={vi.fn()}
        />
      </AppProviders>,
    );
    expect(screen.getAllByText(/失效时间必须晚于生效时间/).length).toBeGreaterThanOrEqual(1);
    const previewButtons = screen.getAllByRole("button", { name: "预览影响" });
    fireEvent.click(previewButtons[1]);
    expect(post).not.toHaveBeenCalled();
  });

  it("BUG-SYS-004: translates authorization.changed action to Chinese in AuthorizationHistory", async () => {
    get.mockResolvedValue(
      ok({
        count: 1,
        items: [
          {
            id: 42,
            action: "authorization.changed",
            actor_name: "管理员",
            object_id: 9,
            reason: "调整岗位角色",
            created_at: "2026-10-08T01:00:00Z",
            before: {},
            after: { target_type: "department_position" },
          },
        ],
      }),
    );
    render(
      <AppProviders>
        <AuthorizationHistory kind="events" />
      </AppProviders>,
    );
    const row = await screen.findByRole("row", { name: /调整岗位角色/ });
    const actionColumn = screen.getAllByRole("columnheader").findIndex(cell => cell.textContent === "动作");
    expect(within(row).getAllByRole("cell")[actionColumn]).toHaveTextContent(/^权限变更$/);
    expect(screen.queryByText("authorization.changed")).not.toBeInTheDocument();
  });

  it("selects a person by name and employee number without an avatar", async () => {
    const src = "/api/v1/iam/avatar/" + "e".repeat(64) + "?person_id=1";
    get.mockResolvedValue(ok([{ id: 1, name: "同名员工", employee_no: "E101", status: "ACTIVE", avatar_url: src }]));
    const onChange = vi.fn();
    render(<AppProviders><PersonSelect label="选择员工" known={[]} onChange={onChange} /></AppProviders>);
    fireEvent.mouseDown(screen.getByRole("combobox", { name: "选择员工" }));
    const option = await screen.findByText("同名员工 E101");
    expect(document.querySelector(".erp-person-avatar")).toBeNull();
    fireEvent.click(option);
    expect(onChange).toHaveBeenCalledWith(1, expect.objectContaining({ label: "同名员工 E101" }));
  });

  it("BUG-SYS-005: searches authorization bindings case-insensitively and debounces PersonSelect with allowClear", async () => {
    const dataWithBinding: State = {
      ...baseState,
      bindings: [
        {
          id: 5,
          kind: "binding",
          name: "",
          description: "",
          effect: "allow",
          role_id: 1,
          target_type: "person",
          person_id: 1,
          department_id: null,
          position_id: null,
          include_descendants: false,
          is_active: true,
          is_legacy_source: false,
          valid_from: null,
          valid_until: null,
          reason: "分配 PM",
          scopes: [],
        },
      ],
    };
    render(
      <AppProviders>
        <AuthorizationBindings data={dataWithBinding} canManage={false} onEdit={vi.fn()} onDelete={vi.fn()} persist={false} />
      </AppProviders>,
    );
    expect(screen.getByText("PM 角色")).toBeInTheDocument();
    const searchInput = screen.getByRole("searchbox", { name: "搜索授权对象或角色" });
    fireEvent.change(searchInput, { target: { value: "pm" } });
    expect(screen.getByText("PM 角色")).toBeInTheDocument();

    vi.useFakeTimers();
    try {
      get.mockResolvedValue(ok([{ id: 1, name: "张三", status: "ACTIVE" }]));
      const onChange = vi.fn();
      render(
        <AppProviders>
          <PersonSelect label="查询人员" value={1} known={baseState.people} onChange={onChange} />
        </AppProviders>,
      );
      get.mockClear();
      const combo = screen.getByRole("combobox", { name: "查询人员" });
      fireEvent.change(combo, { target: { value: "张" } });
      fireEvent.change(combo, { target: { value: "张三" } });
      expect(get).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(260);
      });
      expect(get).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it("BUG-SYS-006: renders usage column with non-wrapping class in PermissionLocator", () => {
    const { container } = render(
      <AppProviders>
        <MenuPagesContext.Provider value={menuPagesFixture}>
          <PermissionLocator data={baseState} canManage={false} />
        </MenuPagesContext.Provider>
      </AppProviders>,
    );
    expect(container.querySelector(".permission-locator-usage")).toBeInTheDocument();
  });

  it("SYS-S2: buildCopiedRoleName truncates oversized role names so result stays within 150 chars", () => {
    const longName = "角色".repeat(90); // 180 chars
    const copied = buildCopiedRoleName(longName);
    expect(copied.endsWith("（副本）")).toBe(true);
    expect(copied.length).toBeLessThanOrEqual(150);
    expect(buildCopiedRoleName("项目经理")).toBe("项目经理（副本）");
  });
});
