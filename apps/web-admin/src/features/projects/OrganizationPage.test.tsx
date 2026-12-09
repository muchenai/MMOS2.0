import { legacyCapabilities } from "../../test/fixtures";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { clearAllPersistedPageStates } from "../../shared/navigation/pageStateStore";
import { OrganizationPage } from "./OrganizationPage";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const capabilities = { ...legacyCapabilities, permissions_mode: "GRANULAR" as const, operations: Object.fromEntries(["view_departments", "view_positions", "view_work_locations", "edit_work_location", "create_department", "create_position", "delete_position", "set_department_status", "set_position_status"].map((action) => [`organization.${action}`, true])) };

beforeEach(() => {
  clearAllPersistedPageStates();
  window.history.replaceState(null, "", "/organization");
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/department-options") ? [{ id: 1, name: "本公司", company_id: 1, kind: "COMPANY", version: 0 }] : [])));
  post.mockResolvedValue(ok({ organization_id: 1 }));
});

it("creates a department through the generated organization route", async () => {
  render(<AppProviders><OrganizationPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建部门" }));
  fireEvent.change(await screen.findByRole("textbox", { name: "部门名称" }), { target: { value: "财务部" } });
  await waitFor(() => expect(screen.getByRole("button", { name: /^保\s*存$/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/structure/departments", { body: expect.objectContaining({ name: "财务部", parent_id: 1, company_id: 1, status: "ACTIVE", idempotency_key: expect.any(String), sort_order: 0, remarks: "", manager_user_id: null }) }));
});

it("uses scoped create options even when the company root is not selectable", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/department-options")
    ? [{ id: 9, name: "授权部门", company_id: 1, kind: "DEPARTMENT", version: 0 }]
    : [])));
  render(<AppProviders><OrganizationPage capabilities={{ ...capabilities, operations: {
    "organization.view_departments": true, "organization.create_department": true,
  } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新建部门" }));
  fireEvent.change(await screen.findByRole("textbox", { name: "部门名称" }), { target: { value: "下级小组" } });
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/organization/structure/departments", {
    body: expect.objectContaining({ name: "下级小组", parent_id: 9, company_id: 1, status: "ACTIVE", idempotency_key: expect.any(String) }),
  }));
  expect(get.mock.calls.find(([path]) => path.endsWith("/department-options"))?.[1].params.query)
    .toEqual({ operation: "create_department" });
});

it("requests reparent choices for the current source and sends its version", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/department-options")
    ? [{ id: 11, name: "允许的上级", company_id: 1, kind: "DEPARTMENT", version: 0 }]
    : [{ organization_id: 9, organization_code: "D9", organization_name: "源部门", parent_id: 2,
      company_id: 1, company_name: "本公司", status: "ACTIVE", version: 3 }])));
  patch.mockResolvedValue(ok({ organization_id: 9 }));
  render(<AppProviders><OrganizationPage capabilities={{ ...capabilities, operations: {
    "organization.view_departments": true, "organization.reparent_department": true,
  } }} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "调整部门层级" }));
  expect(await screen.findByText("调整后，该部门及所有下级部门将一起移动，相关权限范围也会同步变化。")).toBeInTheDocument();
  const select = await screen.findByRole("combobox", { name: "上级部门" });
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("允许的上级", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith("/api/v1/organization/departments/{organization_id}", {
    params: { path: { organization_id: 9 } }, body: { company_id: 1, expected_version: 3, parent_id: 11 },
  }));
  expect(get.mock.calls.find(([path]) => path.endsWith("/department-options"))?.[1].params.query)
    .toEqual({ operation: "reparent_department", department_id: 9 });
});

it("shows an authorized subtree without fetching its hidden ancestors or positions", async () => {
  get.mockResolvedValue(ok([
    { organization_id: 9, organization_code: "D9", organization_name: "可见子部门", parent_id: 2, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
    { organization_id: 10, organization_code: "D10", organization_name: "可见下级", parent_id: 9, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
  ]));
  render(<AppProviders><OrganizationPage capabilities={{ ...capabilities, operations: { "organization.view_departments": true } }} /></AppProviders>);
  await screen.findByRole("cell", { name: "可见子部门" });
  const tree = screen.getByRole("tree", { name: "部门树" });
  expect(within(tree).getByText("可见子部门")).toBeInTheDocument();
  expect(within(tree).getByText("可见下级")).toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/organization/departments"]);
  expect(screen.queryByRole("tab", { name: "职位" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新建部门" })).not.toBeInTheDocument();
});

it("shows company positions regardless of the selected department without department filtering", async () => {
  window.history.replaceState(null, "", "/organization?department=9");
  try {
    get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/department-options") ? [{ id: 1, name: "本公司", company_id: 1, kind: "COMPANY", version: 0 }] : path.endsWith("/departments") ? [
      { id: 9, name: "研发部", organization_id: 9, organization_code: "D9", organization_name: "研发部", parent_id: 1, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
      { id: 10, name: "销售部", organization_id: 10, organization_code: "D10", organization_name: "销售部", parent_id: 1, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
    ] : [
      { position_id: 1, position_code: "P1", position_name: "工程师", organization_id: null, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
      { position_id: 2, position_code: "P2", position_name: "销售", organization_id: null, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
    ])));
    render(<AppProviders><OrganizationPage capabilities={capabilities} /></AppProviders>);
    expect((await screen.findAllByText("启用"))[0].closest(".erp-value-tag")).not.toBeNull();
    fireEvent.click(await screen.findByRole("tab", { name: "职位" }));
    expect(screen.getByText("工程师")).toBeInTheDocument();
    expect(screen.getByText("销售")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "筛选所属部门" })).toBeInTheDocument();
    expect(screen.queryByText("研发部", { selector: ".ant-select-selection-item" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "新建职位" }));
    expect(await screen.findByText("本公司", { selector: ".ant-modal span" })).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "所属部门" })).toBeInTheDocument();
  } finally {
    window.history.replaceState(null, "", "/");
  }
});

it("persists active tab and department search across unmount and mirrors ?department= URL", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith("/department-options")
      ? [{ id: 1, name: "本公司", company_id: 1, kind: "COMPANY", version: 0 }]
      : path.endsWith("/departments")
        ? [{ organization_id: 9, organization_code: "D9", organization_name: "研发部", parent_id: 1, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 }]
        : [{ position_id: 1, position_code: "P1", position_name: "工程师", organization_id: null, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 }],
  )));
  const renderOrg = (show: boolean, userId = 1) => (
    <AppProviders>
      <PilotNavigationProvider key={userId} path={show ? "/organization" : "/people"} userId={userId}>
        {show ? <OrganizationPage capabilities={capabilities} /> : <div data-testid="away" />}
      </PilotNavigationProvider>
    </AppProviders>
  );
  const view = render(renderOrg(true, 1));
  await screen.findByRole("cell", { name: "研发部" });
  fireEvent.click(screen.getByRole("tab", { name: "职位" }));
  expect(screen.getByRole("tab", { name: "职位" })).toHaveAttribute("aria-selected", "true");
  view.rerender(renderOrg(false, 1));
  expect(screen.getByTestId("away")).toBeInTheDocument();
  view.rerender(renderOrg(true, 1));
  expect(await screen.findByRole("tab", { name: "职位" })).toHaveAttribute("aria-selected", "true");
  view.rerender(renderOrg(true, 2));
  expect(await screen.findByRole("tab", { name: "部门" })).toHaveAttribute("aria-selected", "true");
});

it("renders departments in a left-tree right-table split, shows company column, and filters subtree in place", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/departments") ? [
    { organization_id: 1, organization_code: "D1", organization_name: "总经办", parent_id: 100, company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", status: "ACTIVE", version: 0 },
    { organization_id: 2, organization_code: "D2", organization_name: "人才中心", parent_id: 100, company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", status: "ACTIVE", version: 0 },
    { organization_id: 3, organization_code: "D3", organization_name: "人才开发部", parent_id: 2, company_id: 1, company_name: "重庆沐晨人工智能科技有限公司", status: "ACTIVE", version: 0 },
  ] : [])));
  render(<AppProviders><OrganizationPage capabilities={{ ...capabilities, operations: { "organization.view_departments": true } }} /></AppProviders>);

  expect(await screen.findByRole("columnheader", { name: "所属公司" })).toBeInTheDocument();
  expect(screen.getAllByText("重庆沐晨人工智能科技有限公司").length).toBe(3);

  const treePanel = screen.getByRole("complementary", { name: "部门结构树" });
  expect(treePanel).toContainElement(screen.getByRole("tree", { name: "部门树" }));

  fireEvent.click(within(treePanel).getByText("人才中心"));
  expect(await screen.findByText("当前选中：人才中心")).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "人才中心" })).toBeInTheDocument();
  expect(screen.getByRole("cell", { name: "人才开发部" })).toBeInTheDocument();
  expect(screen.queryByRole("cell", { name: "总经办" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("checkbox", { name: "含子部门" }));
  expect(screen.queryByRole("cell", { name: "人才开发部" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "查看全部部门" }));
  expect(screen.getByRole("cell", { name: "总经办" })).toBeInTheDocument();

  fireEvent.click(within(treePanel).getByRole("button", { name: "全部收起" }));
  expect(await within(treePanel).findByRole("button", { name: "全部展开" })).toBeInTheDocument();
});

it("filters positions by department and status and resets cleanly", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/departments") ? [
    { organization_id: 9, organization_code: "D9", organization_name: "研发部", parent_id: 1, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
    { organization_id: 10, organization_code: "D10", organization_name: "销售部", parent_id: 1, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
  ] : [
    { position_id: 1, position_code: "P1", position_name: "后端工程师", department_id: 9, department_name: "研发部", company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
    { position_id: 2, position_code: "P2", position_name: "大客户销售", department_id: 10, department_name: "销售部", company_id: 1, company_name: "本公司", status: "INACTIVE", version: 0 },
  ])));
  render(<AppProviders><OrganizationPage capabilities={capabilities} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "职位" }));
  expect(await screen.findByText("后端工程师")).toBeInTheDocument();
  expect(screen.getByText("大客户销售")).toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选所属部门" }));
  fireEvent.click(await screen.findByText("研发部", { selector: ".ant-select-item-option-content" }));
  expect(screen.getByText("后端工程师")).toBeInTheDocument();
  expect(screen.queryByText("大客户销售")).not.toBeInTheDocument();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "筛选职位状态" }));
  fireEvent.click(await screen.findByText("停用", { selector: ".ant-select-item-option-content" }));
  expect(screen.queryByText("后端工程师")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByText("后端工程师")).toBeInTheDocument();
  expect(screen.getByText("大客户销售")).toBeInTheDocument();
});

it("unifies refresh entry across work locations tab, syncs department tree search, and unifies 职位 wording", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith("/department-options") ? [{ id: 1, name: "本公司", company_id: 1, kind: "COMPANY", version: 0 }, { id: 2, name: "研发部", company_id: 1, kind: "DEPARTMENT", version: 0 }]
      : path.endsWith("/departments") ? [
        { organization_id: 1, organization_code: "D1", organization_name: "总经办", parent_id: 100, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
        { organization_id: 2, organization_code: "D2", organization_name: "人才中心", parent_id: 100, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
        { organization_id: 3, organization_code: "D3", organization_name: "人才开发部", parent_id: 2, company_id: 1, company_name: "本公司", status: "ACTIVE", version: 0 },
      ]
      : path.endsWith("/positions") ? [
        { position_id: 1, position_code: "P1", position_name: "后端工程师", department_id: 2, department_name: "人才中心", company_id: 1, company_name: "本公司", validity_mode: "ALWAYS_ENABLED", valid_from: null, valid_until: null, status: "ACTIVE", version: 0 },
      ]
      : { items: [{ id: 1, code: "WL1", name: "金山职场", address: "A", status: "IN_USE", validity_mode: "ALWAYS_ENABLED", valid_from: null, valid_until: null, selectable: true, source_code: "", source_changed_location: "", version: 1 }] },
  )));
  render(<AppProviders><OrganizationPage capabilities={capabilities} /></AppProviders>);
  expect(await screen.findByRole("cell", { name: "总经办" })).toBeInTheDocument();

  // BUG-ORG-006: searching department filters & expands tree down to matched node
  const treePanel = screen.getByRole("complementary", { name: "部门结构树" });
  fireEvent.change(within(treePanel).getByRole("textbox", { name: "搜索部门" }), { target: { value: "开发" } });
  expect(within(treePanel).getByText("人才中心")).toBeInTheDocument();
  expect(within(treePanel).getByText("人才开发部")).toBeInTheDocument();
  expect(within(treePanel).queryByText("总经办")).not.toBeInTheDocument();

  // BUG-ORG-006: 新建部门 上级部门 supports search
  fireEvent.click(screen.getByRole("button", { name: "新建部门" }));
  const parentSelect = await screen.findByRole("combobox", { name: "上级部门" });
  expect(parentSelect).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));

  // BUG-ORG-005: 删除职位 wording and dash placeholder for empty dates
  fireEvent.click(screen.getByRole("tab", { name: "职位" }));
  expect(await screen.findByRole("button", { name: "删除职位" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "删除岗位" })).not.toBeInTheDocument();
  expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);

  // BUG-ORG-003 & BUG-ORG-005: 工作地点 has only ONE 刷新列表 button, colored Tag & link actions
  fireEvent.click(screen.getByRole("tab", { name: "工作地点" }));
  expect(await screen.findByText("金山职场")).toBeInTheDocument();
  const refreshButtons = screen.getAllByRole("button", { name: "刷新列表" });
  expect(refreshButtons).toHaveLength(1);
  expect(screen.getByText("在用").closest(".ant-tag-green")).not.toBeNull();
  expect(screen.getByRole("button", { name: /^编\s*辑$/ }).closest("button")).toHaveClass("ant-btn-link");

  const locationCallsBefore = get.mock.calls.filter(([path]) => String(path).endsWith("/work-locations")).length;
  fireEvent.click(refreshButtons[0]);
  await waitFor(() => expect(get.mock.calls.filter(([path]) => String(path).endsWith("/work-locations")).length).toBe(locationCallsBefore + 1));
});
