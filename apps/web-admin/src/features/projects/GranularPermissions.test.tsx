import { Suspense } from "react";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { App } from "../../app/App";
import { AppRoutes } from "../../app/AppRoutes";
import BusinessPages from "./BusinessPages";
import { ProjectDetail } from "./ProjectDetail";
import { ProjectHistory } from "./ProjectHistory";
import { buildNavigation } from "../../app/navigation";
import { PermissionManagementPage } from "../permissions/PermissionManagementPage";
import TodoPage from "../todos/TodoPage";
import type { Capabilities, Project, Schema } from "./api";
import { applicationFixture, requirementFixture, trialFixture } from "../../test/fixtures";
import { ApplicationDetail } from "./ApplicationDetail";
import { TrialDetail } from "./TrialsPage";
import { PERMISSIONS_CHANGED_EVENT, canOperate } from "./permissions";

const { get, post, patch, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch, PUT: put }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });
const forbidden = () => ({ error: { detail: "权限已撤回" }, response: new Response(null, { status: 403 }) });
const caps: Capabilities = {
  can_view_bank_accounts: false, finance_access: true,
  can_manage_project_signing: false, can_view_own_project_notifications: false, flow_revision: 1, can_view_settlement: false, can_manage_settlement: false, can_record_receipt: false,
  permissions_mode: "GRANULAR", operations: {}, person_id: 1,
  can_pmo_ordinary_initiate: false, can_direct_create_project: false, can_edit_projects: false, can_view_projects: false,
  manage_all_projects: false, manage_customers: false, manage_people: false, manage_person_links: false,
  manage_organization: false, manage_assignments: false, manage_directory_sync: false, manage_position_costs: false,
  view_permission_management: false, manage_permission_management: false,
};
const project: Project = {
  can_manual_close: false, can_supplement_quote: false,
  can_manage_member_permissions: false,
  flow_revision: 1,
  project_origin: "NATIVE",
  project_group_state: null, project_group_chat_id: "",
  project_type: "ORDINARY", non_applicable_stages: [],
  quoted_efficiency: null, quoted_efficiency_visible: false,
  terminal: "", project_tag: "", pa_name: "", qa_lead_name: "", deputy_pm_name: "", mentor_pm_name: "",
  can_create_acceptance: false, can_request_execution_recruitment: false, can_retry_execution_recruitment: false,
  execution_plan: "",
  commercial_workflow_version: 1, can_view_finance: false,
  lifecycle_actions: [], can_view_acceptance: false, can_view_settlement_summary: false,
  can_view_settlement_invoice: false, can_view_settlement_receipt: false, can_view_settlement_receivable: false,
  acceptance_summary: "尚无验收批次", invoice_status: "HIDDEN", receipt_status: "HIDDEN",
  project_id: 1, project_code: "AC1", project_name: "合成项目", requirement_id: 1, requirement_name: "需求",
  customer_id: 1, customer_name: "客户", pm_id: 1, pm_name: "PM", parent: null,
  purpose: "试标", remarks: "备注", key_progress: "开始", management_document_url: "",
  business_type: "标注", confidentiality_level: "内部", risk_level: null, started_on: null, ended_on: null,
  status: "TRIAL", version: 1, created_at: "2026-09-30T00:00:00Z", updated_at: "2026-09-30T00:00:00Z",
  can_edit: false, can_edit_basics: false, can_update_progress: false, can_reassign: false, can_void: false,
  can_view_history: false, can_view_trial: false,
};
const person: Schema["PersonOut"] = {
  person_id: 1, employee_no: "E1", name: "员工", status: "ACTIVE", person_type: "INTERNAL",
  organization_id: null, position_id: null, position_name: null, employment_status: null, probation_status: "UNKNOWN", manager_id: null,
};
const department: Schema["OrganizationOut"] = { sort_order: 0, remarks: "", organization_id: 1, organization_code: "D1", organization_name: "部门甲", organization_type: "DEPARTMENT", parent_id: 10, status: "ACTIVE", company_id: 10, company_name: "重庆沐晨人工智能科技有限公司", version: 0 };
const position: Schema["PositionOut"] = { bonus_level: "", key_position_type: "", validity_mode: "", position_id: 1, position_code: "P1", position_name: "职位甲", position_type: "STAFF", organization_id: null, status: "ACTIVE", company_id: 10, company_name: "重庆沐晨人工智能科技有限公司", version: 0 };
const baseState: Schema["AuthorizationState"] = { revision: 1, notice: "目录接入", catalog: [], roles: [], bindings: [], exceptions: [], people: [], departments: [], positions: [], legacy: [], events: [] };
const routeUser: Schema["SessionUser"] = { id: 1, display_name: "测试员工", employee_no: "E1", permissions: [] };
function mount(node: React.ReactNode) { return render(<AppProviders>{node}</AppProviders>); }
function page(path: string, operations: Record<string, boolean>) { return <BusinessPages path={path} capabilities={{ ...caps, operations }} navigate={vi.fn()} userId={1} />; }
function appRoute(path: string, operations: Record<string, boolean>) {
  return <Suspense fallback={<div>loading</div>}><AppRoutes path={path} user={routeUser} capabilities={{ ...caps, operations }} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} /></Suspense>;
}
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/manager-options")) return ok([]);
    if (path.endsWith("/personnel")) return ok([]);
    if (path.endsWith("/history")) return forbidden();
    if (path.endsWith("{project_id}")) return ok(project);
    if (path.endsWith("/people")) return ok({ count: 1, items: [person] });
    if (path.endsWith("/departments")) return ok([department]);
    if (path.endsWith("/positions")) return ok([position]);
    if (path.endsWith("/department-options")) return ok([{ id: 10, name: "重庆沐晨人工智能科技有限公司", company_id: 10, kind: "COMPANY", version: 0 }, { id: 1, name: "部门甲", company_id: 10, kind: "DEPARTMENT", version: 0 }]);
    return ok({ count: 0, items: [] });
  });
});
it("keeps project detail readable when history is forbidden", async () => {
  mount(<ProjectDetail id={1} manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "合成项目" })).toBeInTheDocument();
  expect(screen.queryByText("状态流转")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "改派 PM" })).not.toBeInTheDocument();
});

it('allows a configure-only operator to open the HR execution page by direct URL via AppRoutes', async () => {
  mount(appRoute('/directory-sync', { 'integration.configure_hr_approvals': true }));
  expect(await screen.findByLabelText('人事审批自动生效')).toBeInTheDocument();
  expect(screen.queryByRole('tab')).not.toBeInTheDocument();
  expect(await screen.findByText('暂无可配置的 HR 审批公司')).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith('/configs') || path.includes('/directory/'))).toBe(false);
});
it('blocks /directory-sync and /quotations in AppRoutes without their explicit permissions', async () => {
  const view = mount(appRoute('/directory-sync', { 'annotation.view_project': true }));
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  view.rerender(<AppProviders>{appRoute('/quotations', { 'annotation.view_project': true })}</AppProviders>);
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  view.rerender(<AppProviders>{appRoute('/quotations', { 'annotation.view_quotation': true })}</AppProviders>);
  expect(await screen.findByText('暂无报价项目')).toBeInTheDocument();
});
it("renders allowed history without an application snapshot", () => {
  mount(<ProjectHistory history={{ project_origin: "NATIVE", application: null, statuses: [], operations: [] }} />);
  expect(screen.getByText("状态流转")).toBeInTheDocument();
  expect(screen.queryByText("创建申请快照")).not.toBeInTheDocument();
});
it("allows requirement creation without showing the requirement read menu", async () => {
  mount(page("/requirements/new", { "annotation.create_requirement": true }));
  expect(await screen.findByLabelText("需求名称")).toBeInTheDocument();
  expect(JSON.stringify(buildNavigation({ capabilities: { ...caps, operations: { "annotation.create_requirement": true } }, canReadAudit: false }))).not.toContain("需求列表");
});
it.each(["LEGACY", "GRANULAR"] as const)("removes dedicated basics and progress actions in %s mode even with object permissions", async (permissions_mode) => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string) => path.endsWith("{project_id}") ? Promise.resolve(ok({ ...project, can_edit: true, can_edit_basics: true, can_update_progress: true })) : original(path));
  mount(<ProjectDetail id={1} capabilities={{ ...caps, permissions_mode }} manageAll navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "合成项目" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "维护基础资料" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更新项目进展" })).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
it("shows people to viewers without create, edit, status or assignment actions", async () => {
  mount(page("/people", { "hr.view_people": true }));
  expect(await screen.findByText("员工")).toBeInTheDocument();
  for (const name of ["新建人员", "编辑人员", "启停人员", "任职管理"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
});
it.each([["organization.view_departments", "部门", "职位"], ["organization.view_positions", "职位", "部门"]])("shows only the granted organization tab for %s", async (code, allowed, denied) => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string) => path.endsWith(denied === "职位" ? "/positions" : "/departments") ? Promise.resolve(forbidden()) : original(path));
  mount(page("/organization", { [code]: true }));
  expect(await screen.findByRole("tab", { name: allowed })).toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: denied })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: `新建${allowed}` })).not.toBeInTheDocument();
});
it("does not expose direct personnel editing in granular mode", async () => {
  mount(page("/people", { "hr.view_people": true, "hr.edit_person": true }));
  expect(await screen.findByText("员工")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑人员" })).not.toBeInTheDocument();
});
it("does not expose the retired project void action", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/personnel") ? ok([]) : ok({ ...project, can_void: true }));
  render(<AppProviders><ProjectDetail id={1} manageAll={false} navigate={vi.fn()} capabilities={{ ...caps, operations: { "annotation.view_project": true } }} /></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("button", { name: "更多操作" })).not.toBeInTheDocument());
});
it("hides deprecated historical actions from role picker while keeping them auditable and shows actual integration", async () => {
  get.mockResolvedValue(ok({ ...baseState, catalog: [
    { code: "annotation.manage_all_projects", name: "旧全量管理", module: "标注", object: "项目", action: "manage", supported_scopes: ["all"], integration_status: "historical", deprecated: true },
    { code: "annotation.update_project_progress", name: "更新项目进展", module: "标注", object: "项目", action: "progress", supported_scopes: ["self", "all"], integration_status: "integrated", deprecated: false },
  ] }));
  mount(<PermissionManagementPage canManage />);
  // 找权限 hides historical read-only permissions until opted in.
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "旧全量管理" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("checkbox", { name: "显示历史权限" }));
  expect(screen.getByRole("link", { name: "旧全量管理" })).toBeInTheDocument();
  expect(screen.getByText("历史权限 · 只读")).toBeInTheDocument();
  // Role creation hides deprecated historical items from the permission picker.
  fireEvent.click(screen.getByRole("tab", { name: "角色管理" }));
  fireEvent.click(await screen.findByRole("button", { name: "新建角色" }));
  fireEvent.change(screen.getByLabelText("角色名称"), { target: { value: "测试角色" } });
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "核对目录只读状态" } });
  fireEvent.click(screen.getByRole("button", { name: "下一步：配置权限" }));
  fireEvent.click(await screen.findByRole("button", { name: "添加权限" }));
  const picker = within(screen.getByRole("dialog", { name: "添加角色权限" }));
  expect(picker.queryByRole("checkbox", { name: "旧全量管理" })).not.toBeInTheDocument();
  expect(picker.getByRole("checkbox", { name: "更新项目进展" })).toBeEnabled();
  expect(picker.getByText("已接入")).toBeInTheDocument();
});
it("allows return-only reviewers to return without approving", async () => {
  const task: Schema["TodoDetail"] = { routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, id: 1, application_id: 1, title: "待审核", type: "PROJECT_INITIATION", customer_name: "客户", initiator_id: 2, round: 1, status: "PENDING", initiator_name: "PM", initiator_department_name: "部门", created_at: "2026-09-30T00:00:00Z", handled_at: null,
    can_review: true, submitted_snapshot: {}, application: { ...applicationFixture, routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: false, can_view_parent_project: false, can_approve: false, can_return: true } };
  get.mockResolvedValue(ok(task));
  mount(<TodoPage path="/todos/1" navigate={vi.fn()} />);
  expect(await screen.findByRole("button", { name: "退回申请" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
});
it.each<[string, Record<string, boolean>, boolean]>([
  ["creation-only", {}, false],
  ["create+available-only", { "annotation.view_available_requirements": true }, false],
  ["create+all-view", { "annotation.view_all_requirements": true }, true],
])("keeps %s success readable without navigating to a forbidden detail", async (_name, reads, canReadDraft) => {
  const navigate = vi.fn();
  get.mockResolvedValue(ok({ count: 1, items: [{ id: 1, label: "客户甲" }] }));
  post.mockResolvedValue(ok({ ...requirementFixture, id: 7, name: "创建成功需求", status: "AVAILABLE" }));
  mount(<BusinessPages path="/requirements/new" capabilities={{ ...caps, operations: { "annotation.create_requirement": true, ...reads } }} navigate={navigate} userId={1} />);
  fireEvent.change(await screen.findByLabelText("需求名称"), { target: { value: "创建成功需求" } });
  fireEvent.change(screen.getByLabelText("业务类型"), { target: { value: "标注" } });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "客户" }));
  fireEvent.click(await screen.findByText("客户甲"));
  fireEvent.click(screen.getByRole("button", { name: "创建需求" }));
  if (canReadDraft) {
    await waitFor(() => expect(navigate).toHaveBeenCalledWith("/requirements/7"));
    return;
  }
  expect(await screen.findByText("创建成功", { exact: true })).toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
  if ("annotation.view_available_requirements" in reads) {
    fireEvent.click(screen.getByRole("button", { name: "返回" }));
    expect(navigate).toHaveBeenCalledWith("/requirements");
  } else {
    fireEvent.click(screen.getByRole("button", { name: "返回" }));
    expect(navigate).toHaveBeenCalledWith("/");
  }
});
it("guides granular direct initiators through their own application instead of the old project form", async () => {
  mount(page("/projects/new", { "annotation.direct_create_project": true, "annotation.view_application": true }));
  expect(screen.queryByLabelText("项目 PM")).not.toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "前往立项申请" })).toBeInTheDocument();
});
it("does not expose claim, submit or withdraw for application viewers", async () => {
  get.mockResolvedValue(ok(applicationFixture));
  mount(<ApplicationDetail id={1} navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "申请" })).toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).includes("/options/"))).toBe(false);
  for (const name of ["提交审核", "撤回申请", "强制撤回申请", "确认立项", "保存草稿"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
});
it("lets a submit-only application user submit the saved snapshot without editing", async () => {
  get.mockResolvedValue(ok({ ...applicationFixture, routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: false, can_view_parent_project: false, can_submit: true }));
  post.mockResolvedValue(ok({ ...applicationFixture, routing_mode: "LEGACY", assignment_version: 0, can_reassign: false, can_view_project: false, can_view_parent_project: false, status: "SUBMITTED" }));
  mount(<ApplicationDetail id={1} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "提交审核" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/applications/{application_id}/submit", { params: { path: { application_id: 1 } }, body: { version: 1 } }));
  expect(patch).not.toHaveBeenCalled();
});
it("keeps trial start separate from result and completion while result correction stays retired", async () => {
  get.mockImplementation(async (path: string) => path === "/api/v1/hr/recruitment-requests/options"
    ? ok({ capabilities: { can_submit: false } })
    : ok({ ...trialFixture, result: "FAILURE", status: "RETROSPECTIVE", can_start_retrospective: true, can_correct_result: true }));
  mount(<TrialDetail id={1} navigate={vi.fn()} />);
  await waitFor(() => expect(screen.getByRole("button", { name: "启动试标复盘" })).toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "更正试标结果" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "试标成功" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交失败复盘" })).not.toBeInTheDocument();
});
it("does not infer operations from coarse flags or a linked owner", () => {
  const linked = { ...caps, person_id: 1, manage_all_projects: true, can_edit_projects: true };
  expect(canOperate(linked, "annotation.edit_project_basics")).toBe(false);
  expect(canOperate({ ...linked, operations: { "annotation.edit_project_basics": false } }, "annotation.edit_project_basics")).toBe(false);
});
it("does not render removed identity linking even when obsolete coarse flags are enabled", async () => {
  mount(<BusinessPages path="/person-links" capabilities={{ ...caps, manage_person_links: true, manage_people: true, manage_all_projects: true }} navigate={vi.fn()} userId={1} />);
  expect(await screen.findByText('对象不存在或当前账号无权访问')).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});
it("does not recursively refresh when the capabilities request itself is denied", async () => {
  const refreshed = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    const session = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试", employee_no: "E1", permissions: [] } };
    let calls = 0;
    get.mockImplementation(async (path: string) => {
      if (path.endsWith("/session")) return ok(session);
      if (path.endsWith("/capabilities")) { calls++; return calls === 1 ? forbidden() : ok(caps); }
      return ok({ count: 0, items: [] });
    });
    window.history.replaceState(null, "", "/projects");
    mount(<App />);
    await waitFor(() => expect(calls).toBeGreaterThan(0));
    expect(refreshed).not.toHaveBeenCalled();
    expect(await screen.findByText("读取失败，请重试")).toBeInTheDocument();
    expect(calls).toBe(1);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});
it("preserves object-scope denial without remounting when refreshed capabilities are unchanged", async () => {
  const session = { authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "测试", employee_no: "E1", permissions: [] } };
  const unchanged = { ...caps, operations: { "annotation.view_application": true } };
  let capabilitiesRequests = 0;
  let detailRequests = 0;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/session")) return ok(session);
    if (path.endsWith("/capabilities")) {
      capabilitiesRequests++;
      // Ordinary response latency keeps a broken retry loop bounded within this test.
      await new Promise((resolve) => setTimeout(resolve, 10));
      return ok(unchanged);
    }
    if (path.endsWith("{application_id}")) { detailRequests++; return forbidden(); }
    return ok({ count: 0, items: [] });
  });
  window.history.replaceState(null, "", "/applications/99");
  mount(<App />);
  await waitFor(() => expect(capabilitiesRequests).toBe(2));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.getByRole("menuitem", { name: "立项申请" })).toBeInTheDocument();
  expect(detailRequests).toBe(1);
  expect(capabilitiesRequests).toBe(2);
  fireEvent.click(screen.getByRole("button", { name: /^重\s*试$/ }));
  await waitFor(() => expect(capabilitiesRequests).toBe(3));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(detailRequests).toBe(2);
  window.history.pushState(null, "", "/account");
  fireEvent.popState(window);
  expect(await screen.findByRole("heading", { name: "我的账号" })).toBeInTheDocument();
  expect(detailRequests).toBe(2);
  expect(capabilitiesRequests).toBe(3);
});
it("closes the department editor and signals a capability refresh after 403", async () => {
  const refreshed = vi.fn();
  window.addEventListener(PERMISSIONS_CHANGED_EVENT, refreshed);
  try {
    put.mockResolvedValue(forbidden());
    mount(page("/organization", { "organization.view_departments": true, "organization.edit_department": true }));
    fireEvent.click(await screen.findByRole("button", { name: "编辑部门" }));
    await waitFor(() => expect(screen.getByRole("button", { name: /^保\s*存$/ })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(refreshed).toHaveBeenCalledTimes(1);
  } finally { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, refreshed); }
});
it("does not fetch assignment history or full organization lists for an assignment-only editor", async () => {
  const original = get.getMockImplementation()!;
  get.mockImplementation((path: string) => path.endsWith("/assignment-options") ? Promise.resolve(ok({ company_id: 1, company_name: "公司", assignment_version: 0, departments: [{ id: 1, name: "最小部门", code: "D1", version: 1 }], positions: [], managers: [] })) : path.endsWith("/people") ? original(path) : Promise.resolve(forbidden()));
  mount(page("/people", { "hr.view_people": true, "hr.change_primary_assignment": true }));
  fireEvent.click(await screen.findByRole("button", { name: "任职管理" }));
  expect(await screen.findByLabelText("主管")).toBeInTheDocument();
  await waitFor(() => expect(screen.getByRole("button", { name: "预览变更影响" })).toBeEnabled());
  expect(screen.queryByRole("columnheader", { name: "生效日期" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => /\/assignments$|\/departments$|\/positions$/.test(path))).toBe(false);
});
it("edits department data while preserving hierarchy and status without exposing those controls", async () => {
  put.mockResolvedValue(ok(department));
  mount(page("/organization", { "organization.view_departments": true, "organization.edit_department": true }));
  fireEvent.click(await screen.findByRole("button", { name: "编辑部门" }));
  expect(screen.queryByLabelText("上级部门")).not.toBeInTheDocument();
  expect(within(screen.getByRole("dialog")).queryByLabelText("状态")).not.toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText("部门名称"), { target: { value: "新名称" } });
  await waitFor(() => expect(screen.getByRole("button", { name: /^保\s*存$/ })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith("/api/v1/organization/structure/departments/{object_id}", { params: { path: { object_id: 1 } }, body: { name: "新名称", company_id: 10, expected_version: 0, parent_id: 10, status: "ACTIVE", sort_order: 0, remarks: "", manager_user_id: null, idempotency_key: null } }));
});

// Warm the lazy module transform; browser tests cover the real loading boundary.
beforeAll(async () => { await import("../../pages/requirement-create"); }, 60000);
