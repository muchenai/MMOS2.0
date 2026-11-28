import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { App } from "../../app/App";
import { applicationFixture, legacyCapabilities, trialFixture } from "../../test/fixtures";
import BusinessPages from "./BusinessPages";
import TodoPage from "../todos/TodoPage";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch }, AUTH_EXPIRED_EVENT: "erp:auth-expired" }));
const ok = (data: unknown) => ({ data, response: new Response() });
const forbidden = () => ({ error: { detail: "权限已撤回" }, response: new Response(null, { status: 403 }) });
const caps = { ...legacyCapabilities, permissions_mode: "GRANULAR" as const, operations: {} };
const application = { ...applicationFixture, id: 9, can_edit: true, can_submit: true, snapshot: { project_name: "其他 PM 的申请", task_type: "标注" } };
const task = { id: 5, application_id: 9, type: "PROJECT_INITIATION", title: "审核申请", status: "PENDING", round: 1, initiator_id: 2, initiator_name: "PM", created_at: "2026-10-01T00:00:00Z", handled_at: null, can_review: true, submitted_snapshot: { project_name: "审核快照" }, application: { ...application, can_approve: true, can_return: true, review_history: [] } };
const person = { person_id: 1, employee_no: "E1", name: "员工", status: "ACTIVE", person_type: "INTERNAL", position_name: null, employment_status: null };
const department = { organization_id: 1, organization_code: "D1", organization_name: "部门甲", organization_type: "DEPARTMENT", parent_id: null, status: "ACTIVE" };
function page(path: string, operations: Record<string, boolean>) { return <AppProviders><BusinessPages path={path} capabilities={{ ...caps, operations }} navigate={vi.fn()} userId={1} /></AppProviders>; }
function changed() { act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT))); }
beforeEach(() => { vi.resetAllMocks(); window.history.replaceState(null, "", "/"); });

it("revalidates a mounted application after shell edit permission revocation while view stays true", async () => {
  let revoked = false;
  get.mockImplementation(async (path: string) => {
    if (path.endsWith("/session")) return ok({ authenticated: true, configured: true, sso_enabled: true, user: { id: 1, display_name: "PM", permissions: [] } });
    if (path.endsWith("/capabilities")) return ok({ ...caps, operations: { "annotation.view_application": true, "annotation.edit_application": !revoked } });
    if (path.includes("/options/")) return ok({ count: 0, items: [] });
    if (path.endsWith("{application_id}")) return ok({ ...application, can_edit: !revoked, can_submit: !revoked });
    return ok({ count: 0, items: [] });
  });
  window.history.replaceState(null, "", "/applications/9");
  render(<AppProviders><App /></AppProviders>);
  // The shell loads the route lazily; wait for its usable UI, not an intermediate request.
  expect(await screen.findByRole("button", { name: "保存草稿" }, { timeout: 5000 })).toBeEnabled();
  fireEvent.change(screen.getByLabelText("项目名称"), { target: { value: "尚未保存的修改" } });
  revoked = true;
  changed();
  await waitFor(() => expect(screen.getByLabelText("项目名称")).toBeDisabled());
  expect(screen.queryByRole("button", { name: "保存草稿" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交审核" })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

it.each([
  ["/applications/9", "annotation.view_application", application, "其他 PM 的申请"],
  ["/trials/12", "annotation.view_trial", { ...trialFixture, project_id: 12, failure_reason: "其他 PM 的试标" }, "其他 PM 的试标"],
] as const)("discards a late old detail on all-to-self narrowing with unchanged view boolean at %s", async (path, view, record, privateText) => {
  let resolveOld!: (value: ReturnType<typeof ok>) => void;
  let reads = 0;
  get.mockImplementation((url: string) => {
    if (url.includes("options")) return Promise.resolve(ok({ count: 0, items: [] }));
    reads++;
    if (reads === 1) return Promise.resolve(ok(record));
    if (reads === 2) return new Promise(resolve => { resolveOld = resolve; });
    return Promise.resolve(forbidden());
  });
  render(page(path, { [view]: true }));
  if (path.startsWith("/trials/")) fireEvent.click(await screen.findByRole("tab", { name: "失败复盘" }));
  expect(await screen.findByText(privateText)).toBeInTheDocument();
  changed();
  await waitFor(() => expect(reads).toBe(2));
  changed();
  expect(await screen.findByText(/已清除页面资料/)).toBeInTheDocument();
  await act(async () => resolveOld(ok(record)));
  expect(screen.queryByText(privateText)).not.toBeInTheDocument();
  changed();
  await act(async () => undefined);
  expect(screen.getByText(/已清除页面资料/)).toBeInTheDocument();
  expect(reads).toBe(3);
});

it("removes review controls from a mounted todo when review permission disappears", async () => {
  get.mockResolvedValue(ok(task));
  render(<AppProviders><TodoPage path="/todos/5" navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "通过并立项" })).toBeEnabled();
  get.mockResolvedValue(ok({ ...task, can_review: false, application: { ...task.application, can_approve: false, can_return: false } }));
  changed();
  await screen.findByText("审核快照");
  expect(screen.queryByRole("button", { name: "通过并立项" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "退回申请" })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([
  ["/applications", "annotation.view_application", { count: 1, can_claim: true, items: [{ row_key: "app-9", kind: "APPLICATION", application_id: 9, project_name: "敏感申请行", customer_name: "客户", pm_name: "PM", status: "EDITING" }] }, "敏感申请行"],
  ["/trials", "annotation.view_trial", { count: 1, items: [{ ...trialFixture, project_name: "敏感试标行", project_id: 12 }] }, "敏感试标行"],
  ["/todos", "", { count: 1, items: [task] }, "审核申请"],
] as const)("clears mounted list rows on permission invalidation at %s", async (path, view, data, privateText) => {
  get.mockResolvedValue(ok(data));
  render(path === "/todos" ? <AppProviders><TodoPage path={path} navigate={vi.fn()} /></AppProviders> : page(path, { [view]: true }));
  expect(await screen.findByText(privateText)).toBeInTheDocument();
  get.mockResolvedValue(forbidden());
  changed();
  await waitFor(() => expect(screen.getAllByText(/已清除页面资料/)).toHaveLength(1));
  expect(screen.queryByText(privateText)).not.toBeInTheDocument();
});

it("clears mounted startup work rows after selecting their todo category and revoking permission", async () => {
  const startup = { id: 91, project_code: "TEST-91", project_name: "敏感启动项目", title: "待补充产出表", status: "PENDING", created_at: task.created_at, completed_at: null, target_url: "/projects/91/startup/OUTPUT" };
  get.mockImplementation(async (url: string) => ok(url.endsWith("/project-work-items") ? { count: 1, items: [startup] } : { count: 0, items: [] }));
  render(<AppProviders><TodoPage path="/todos" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "项目事项" }));
  fireEvent.click(screen.getByRole("tab", { name: "项目资料待办" }));
  expect(await screen.findByText(startup.project_name)).toBeInTheDocument();
  get.mockResolvedValue(forbidden());
  changed();
  await waitFor(() => expect(screen.getAllByText(/已清除页面资料/)).toHaveLength(1));
  expect(screen.queryByText(startup.project_name)).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it.each([
  ["/organization", "organization.view_departments", "organization.edit_department", "编辑部门"],
  ["/organization", "organization.view_departments", "organization.set_department_status", "启停部门"],
] as const)("closes an already-open %s editor on exact %s/%s revocation", async (path, view, action, button) => {
  get.mockImplementation(async (url: string) => ok(url.endsWith("/people") ? { count: 1, items: [person] } : url.endsWith("/departments") ? [department] : []));
  const mounted = render(page(path, { [view]: true, [action]: true }));
  fireEvent.click(await screen.findByRole("button", { name: button }));
  expect(screen.getByRole("dialog", { name: button })).toBeInTheDocument();
  mounted.rerender(page(path, { [view]: true, [action]: false }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: button })).not.toBeInTheDocument());
  mounted.rerender(page(path, { [view]: true, [action]: true }));
  expect(screen.queryByRole("dialog", { name: button })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});

// Granular people writes moved off the master list; only LEGACY keeps the list editors.
it("offers no list-level people editors in granular mode even with write operations", async () => {
  get.mockImplementation(async (url: string) => ok(url.endsWith("/people") ? { count: 1, items: [person] } : []));
  render(page("/people", { "hr.view_people": true, "hr.edit_person": true, "hr.set_person_status": true }));
  expect(await screen.findByText(person.name)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑人员" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "启停人员" })).not.toBeInTheDocument();
});

it.each(["编辑人员", "启停人员"])("closes an already-open legacy /people %s editor when people management is revoked", async (button) => {
  get.mockImplementation(async (url: string) => ok(url.endsWith("/people") ? { count: 1, items: [person] } : []));
  const legacy = (manage_people: boolean) => <AppProviders><BusinessPages path="/people" capabilities={{ ...legacyCapabilities, manage_people }} navigate={vi.fn()} userId={1} /></AppProviders>;
  const mounted = render(legacy(true));
  fireEvent.click(await screen.findByRole("button", { name: button }));
  expect(screen.getByRole("dialog", { name: button })).toBeInTheDocument();
  mounted.rerender(legacy(false));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: button })).not.toBeInTheDocument());
  mounted.rerender(legacy(true));
  expect(screen.queryByRole("dialog", { name: button })).not.toBeInTheDocument();
  expect(patch).not.toHaveBeenCalled();
});
