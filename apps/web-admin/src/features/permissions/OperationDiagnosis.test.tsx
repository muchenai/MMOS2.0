import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import type { Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { PermissionManagementPage } from "./PermissionManagementPage";
import type { State } from "./api";
import { Suspense } from "react";
import { AppRoutes } from "../../app/AppRoutes";
import { legacyCapabilities } from "../../test/fixtures";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const base: State = { revision: 1, notice: "拟生效", catalog: [], roles: [], bindings: [], exceptions: [], people: [{ id: 1, name: "测试人员甲", status: "ACTIVE" }, { id: 2, name: "测试人员乙", status: "ACTIVE" }], departments: [], positions: [], legacy: [], events: [] };
const diagnosis: Schema["PermissionDiagnosisOut"] = {
  evaluated_at: "2026-11-06T10:00:00Z", evaluator_id: 9, person_id: 1, person_name: "测试人员甲", subject_user_id: 11,
  permissions_mode: "GRANULAR", authorization_revision: 8, object_type: "application", object_id: 31, object_label: "立项测试单", object_version: 4,
  operation: "application.approve", outcome: "conditional", entry: "approve", submission_mode: null,
  checks: [
    { key: "identity", layer: "identity", state: "pass", reason_code: "identity_ready", label: "登录关联有效", detail: "", blocking: true },
    { key: "permission", layer: "permission", state: "pass", reason_code: "permission_ready", label: "审核权限有效", detail: "", blocking: true },
    { key: "scope", layer: "scope", state: "pass", reason_code: "assigned", label: "属于当前审批范围", detail: "", blocking: true },
    { key: "business", layer: "business", state: "pass", reason_code: "candidate", label: "属于本轮候选人", detail: "", blocking: true },
    { key: "input", layer: "input", state: "pending", reason_code: "payload_pending", label: "需校验提交资料", detail: "真实操作会重新校验", blocking: true },
  ],
  permissions: [{ code: "annotation.approve_application", label: "审核立项", effective_scope: "assigned", allowed: true, sources: [
    { reference: "binding:1", kind: "binding", label: "历史角色授权", effect: "allow", scope: "all", state: "expired", matches_object: true, valid_from: null, valid_until: "2026-10-01T00:00:00Z" },
    { reference: "exception:2", kind: "exception", label: "人员禁止", effect: "deny", scope: "self", state: "effective", matches_object: false, valid_from: "2026-10-01T00:00:00Z", valid_until: null },
  ] }],
  versions: [{ kind: "approval_task", id: 21, version: 2 }, { kind: "unexpected_internal_name", id: 23, version: null }],
  field_access: [{ key: "cost", label: "成本汇总", allowed: true, reason_codes: ["field_allowed"] }, { key: "person_cost", label: "人员成本明细", allowed: false, reason_codes: ["detail_permission_missing"] }],
  pending_checks: ["payload_pending"], suggestions: ["review_authorization", "https://unsafe.example/test"],
};

function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>((done) => { resolve = done; }); return { promise, resolve }; }
function page(canDiagnose = true, account = 9) { return <AppProviders><PermissionManagementPage key={account} canManage canDiagnose={canDiagnose} /></AppProviders>; }
async function choose(label: string, text: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  fireEvent.click(await screen.findByText(text, {
    selector: ".ant-select-item-option-content, .ant-select-item-option-content > span",
  }));
}
async function openDiagnosis() { const view = render(page()); fireEvent.click(await screen.findByRole("tab", { name: "操作诊断" })); return view; }
async function selectApplication() { await choose("诊断人员", "测试人员甲"); await choose("诊断单据", "立项测试单"); }

beforeEach(() => {
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/permissions");
  get.mockImplementation(async (path: string, options?: { params?: { query?: { offset?: number; object_type?: string } } }) => {
    if (path.endsWith("/state")) return ok(base);
    if (path.endsWith("/people-options")) return ok(base.people);
    if (path.endsWith("/diagnosis/options")) return ok({ count: 21, items: [{ id: options?.params?.query?.offset ? 32 : 31, label: options?.params?.query?.object_type === "project" ? "项目测试单" : options?.params?.query?.offset ? "下一页立项" : "立项测试单" }] });
    return ok({ count: 0, items: [] });
  });
  post.mockResolvedValue(ok(diagnosis));
});

it("jumps from a diagnosed authorization source to the permission in the locator", async () => {
  const approve = { code: "annotation.approve_application", name: "审核通过", module: "annotation", object: "application", action: "approve", deprecated: false, integration_status: "integrated", supported_scopes: ["self", "all", "assigned"], scope_description: "", description: "", kind: "operation" as const, kind_label: "业务操作", page_key: "applications", page_area: "" };
  get.mockImplementation(async (path: string) => path.endsWith("/state") ? ok({ ...base, catalog: [approve] }) : path.endsWith("/people-options") ? ok(base.people) : ok({ count: 1, items: [{ id: 31, label: "立项测试单" }] }));
  await openDiagnosis();
  await selectApplication();
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  await screen.findByRole("region", { name: "诊断结果" });
  fireEvent.click(screen.getByText("检查详情"));
  fireEvent.click(await screen.findByRole("button", { name: "在找权限中查看" }));
  expect(await screen.findByRole("tab", { name: "找权限", selected: true })).toBeInTheDocument();
  expect(new URLSearchParams(window.location.search).get("code")).toBe(approve.code);
  expect(await screen.findByRole("region", { name: "使用情况" })).toBeInTheDocument();
});

it("does not expose diagnosis without the independent capability", async () => {
  render(<AppProviders><PermissionManagementPage canManage /></AppProviders>);
  await screen.findByRole("tab", { name: "角色管理" });
  expect(screen.queryByRole("tab", { name: "操作诊断" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/diagnosis/options"))).toBe(false);
});

it("diagnoses only an explicit click and renders safe layered results without business amounts", async () => {
  await openDiagnosis();
  await selectApplication();
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(await screen.findByRole("region", { name: "诊断结果" })).toBeVisible();
  expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/diagnosis", expect.objectContaining({ body: { person_id: 1, object_type: "application", object_id: 31, operation: "application.approve" }, signal: expect.any(AbortSignal) }));
  expect(screen.queryByRole("heading", { name: "身份与登录" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("检查详情"));
  for (const heading of ["身份与登录", "操作权限", "对象范围", "业务条件", "输入与并发校验"]) await waitFor(() => expect(screen.getByRole("heading", { name: heading })).toBeVisible());
  expect(screen.getByText("有条件通过")).toBeVisible();
  expect(screen.queryByText(/原因码：/)).not.toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "待校验事项" })).getByText("需校验提交资料")).toBeVisible();
  expect(screen.getByText("已过期")).toBeVisible();
  expect(screen.getByText("明确禁止")).toBeVisible();
  expect(screen.getByText(/截止 2026-10-01/)).toBeVisible();
  expect(screen.queryByText("其他关联记录 #23")).not.toBeInTheDocument();
  expect(screen.queryByText("unexpected_internal_name")).not.toBeInTheDocument();
  expect(within(screen.getByRole("row", { name: /人员成本明细/ })).getByText("不可见")).toBeVisible();
  expect(screen.getByRole("link", { name: "查看授权配置" })).toHaveAttribute("href", "/permissions");
  expect(document.querySelector('a[href^="https://unsafe"]')).toBeNull();
  expect(screen.queryByText(/¥|￥|工资金额|报价金额/)).not.toBeInTheDocument();
});

it("locks repeated clicks and discards a late result after changing person", async () => {
  const pending = deferred<ReturnType<typeof ok>>(); post.mockReturnValue(pending.promise);
  await openDiagnosis(); await selectApplication();
  const button = screen.getByRole("button", { name: "开始诊断" }); fireEvent.click(button); fireEvent.click(button);
  expect(post).toHaveBeenCalledTimes(1);
  const signal = post.mock.calls[0][1].signal as AbortSignal;
  await choose("诊断人员", "测试人员乙");
  expect(signal.aborted).toBe(true);
  expect(screen.getByRole("button", { name: "开始诊断" })).toBeDisabled();
  await act(async () => { pending.resolve(ok(diagnosis)); });
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
});

it("clears results and resets object search and page when the operation changes", async () => {
  await openDiagnosis(); await selectApplication();
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  await screen.findByRole("region", { name: "诊断结果" });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "诊断单据" }));
  fireEvent.click(screen.getByRole("button", { name: "下一页单据" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/diagnosis/options", expect.objectContaining({ params: { query: { object_type: "application", search: "", offset: 20, limit: 20 } } })));
  await choose("诊断操作", "立项退回");
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "上一页单据" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "开始诊断" })).toBeDisabled();
  await choose("诊断方向", "报价提交");
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/iam/authorization/diagnosis/options", expect.objectContaining({ params: { query: { object_type: "project", search: "", offset: 0, limit: 20 } } })));
  expect(post).toHaveBeenCalledTimes(1);
});

it("never installs obsolete object options when a different direction is selected", async () => {
  const pending = deferred<ReturnType<typeof ok>>();
  get.mockImplementation(async (path: string, options?: { params?: { query?: { object_type?: string } } }) => path.endsWith("/state") ? ok(base) : path.endsWith("/people-options") ? ok(base.people) : options?.params?.query?.object_type === "application" ? pending.promise : ok({ count: 1, items: [{ id: 71, label: "当前项目" }] }));
  await openDiagnosis(); await choose("诊断人员", "测试人员甲"); await choose("诊断方向", "项目成本查看");
  await choose("诊断单据", "当前项目");
  await act(async () => { pending.resolve(ok({ count: 1, items: [{ id: 99, label: "过时单据" }] })); });
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "诊断单据" }));
  expect(screen.queryByText("过时单据")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(post).toHaveBeenCalledWith("/api/v1/iam/authorization/diagnosis", expect.objectContaining({ body: { person_id: 1, object_type: "project", object_id: 71, operation: "project_cost.view" } }));
});

it("clears old result on 403 and blocks automatic and repeated requests", async () => {
  await openDiagnosis(); await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  await screen.findByRole("region", { name: "诊断结果" });
  post.mockResolvedValue({ response: new Response(null, { status: 403 }), error: { detail: "secret server internals" } });
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(await screen.findByText("诊断权限已失效，请刷新页面确认当前权限")).toBeVisible();
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
  expect(screen.queryByText("secret server internals")).not.toBeInTheDocument();
  const reads = get.mock.calls.length;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(get.mock.calls).toHaveLength(reads);
  expect(post).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole("button", { name: "开始诊断" })).not.toBeInTheDocument();
});

it.each([401, 404, 500])("replaces stale diagnosis with a safe HTTP %s error", async (status) => {
  await openDiagnosis(); await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  await screen.findByRole("region", { name: "诊断结果" });
  post.mockResolvedValue({ response: new Response(null, { status }), error: { detail: "private raw failure" } });
  fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(await screen.findByText(status === 401 ? "登录已失效，请重新登录" : status === 404 ? "单据不存在或不可诊断，请重新选择" : "诊断失败，请检查网络后重试")).toBeVisible();
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
  expect(screen.queryByText("private raw failure")).not.toBeInTheDocument();
});

it("removes diagnosis on revoked capability and aborts pending requests on account change", async () => {
  const pending = deferred<ReturnType<typeof ok>>(); post.mockReturnValue(pending.promise);
  const view = await openDiagnosis(); await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  const signal = post.mock.calls[0][1].signal as AbortSignal;
  view.rerender(page(true, 10));
  expect(signal.aborted).toBe(true);
  await act(async () => { pending.resolve(ok(diagnosis)); });
  fireEvent.click(await screen.findByRole("tab", { name: "操作诊断" }));
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
  view.rerender(page(false, 10));
  expect(screen.queryByRole("tab", { name: "操作诊断" })).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "诊断人员" })).not.toBeInTheDocument();
});

it("uses only the independent operation capability at the route and resets for a new signed-in account", async () => {
  function route(allowed: boolean, id = 9) { return <AppProviders><Suspense fallback={null}><AppRoutes path="/permissions" user={{ id, display_name: "当前管理员", employee_no: "A9", permissions: ["iam.diagnose_object_permissions"] }} capabilities={{ ...legacyCapabilities, view_permission_management: true, manage_permission_management: true, operations: { "iam.diagnose_object_permissions": allowed } }} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} /></Suspense></AppProviders>; }
  const view = render(route(false)); await screen.findByRole("tab", { name: "角色管理" });
  expect(screen.queryByRole("tab", { name: "操作诊断" })).not.toBeInTheDocument();
  view.rerender(route(true)); fireEvent.click(await screen.findByRole("tab", { name: "操作诊断" }));
  await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  await screen.findByRole("region", { name: "诊断结果" });
  view.rerender(route(true, 10));
  fireEvent.click(await screen.findByRole("tab", { name: "操作诊断" }));
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "开始诊断" })).toBeDisabled();
});

it("keeps empty candidates empty and clears object search when the person changes", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/state") ? base : path.endsWith("/people-options") ? base.people : { count: 0, items: [] }));
  await openDiagnosis(); await choose("诊断人员", "测试人员甲");
  const input = screen.getByRole("combobox", { name: "诊断单据" }); fireEvent.mouseDown(input);
  expect(await screen.findByText("暂无匹配单据")).toBeVisible();
  expect(screen.getByRole("button", { name: "开始诊断" })).toBeDisabled();
  fireEvent.change(input, { target: { value: "不存在单据" } });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/iam/authorization/diagnosis/options", expect.objectContaining({ params: { query: { object_type: "application", search: "不存在单据", offset: 0, limit: 20 } } })));
  await choose("诊断人员", "测试人员乙");
  expect(screen.getByRole("combobox", { name: "诊断单据" })).toHaveValue("");
  expect(post).not.toHaveBeenCalled();
});

it("clears the entire selector when candidate access is denied without retrying", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/state") ? ok(base) : path.endsWith("/people-options") ? ok(base.people) : { response: new Response(null, { status: 403 }) });
  await openDiagnosis(); await choose("诊断人员", "测试人员甲");
  expect(await screen.findByText("诊断权限已失效，请刷新页面确认当前权限")).toBeVisible();
  expect(screen.queryByRole("combobox", { name: "诊断单据" })).not.toBeInTheDocument();
  const reads = get.mock.calls.length; act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(get.mock.calls).toHaveLength(reads); expect(post).not.toHaveBeenCalled();
});

it("rejects a mismatched response snapshot even if the transport did not cancel it", async () => {
  post.mockResolvedValue(ok({ ...diagnosis, person_id: 2, object_label: "其他人员的单据" }));
  await openDiagnosis(); await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(await screen.findByText("诊断结果与当前选择不一致，请重新诊断")).toBeVisible();
  expect(screen.queryByText("其他人员的单据")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "诊断结果" })).not.toBeInTheDocument();
});

it("distinguishes every inactive source state and ignores unknown backend links and values", async () => {
  const sources = ["not_started", "inactive", "not_applicable", "legacy_ignored", "unavailable"] as const;
  post.mockResolvedValue(ok({ ...diagnosis, outcome: "blocked", entry: "constructor", versions: [{ kind: "constructor", id: 42, version: 1 }], total_amount: "98765.43", suggestions: ["constructor", "https://unsafe.example/path"], permissions: [{ ...diagnosis.permissions[0], sources: sources.map((state, index) => ({ ...diagnosis.permissions[0].sources[0], reference: `source:${index}`, state })) }] }));
  await openDiagnosis(); await selectApplication(); fireEvent.click(screen.getByRole("button", { name: "开始诊断" }));
  expect(await screen.findByText("当前不可执行")).toBeVisible();
  fireEvent.click(screen.getByText("检查详情"));
  for (const label of ["尚未生效", "已停用", "不适用", "旧兼容来源已忽略", "来源不可用"]) expect(screen.getAllByText(label).length).toBeGreaterThan(0);
  expect(screen.queryByText("其他关联记录 #42")).not.toBeInTheDocument();
  expect(screen.queryByText("98765.43")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "配置建议" })).not.toBeInTheDocument();
});
