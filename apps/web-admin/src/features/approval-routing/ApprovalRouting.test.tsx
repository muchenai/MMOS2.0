import { ConfigProvider } from "antd";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { RoutingTaskQueue } from "./RoutingTaskQueue";
import ProjectGroupSettings from "../project-groups/ProjectGroupSettings";
import { legacyCapabilities } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const policy = { project_type: "ORDINARY", configured: false, enabled: false, version: 0, person_ids: [], departments: [], candidates: [], history: [] };
const candidate = { person_id: 7, user_id: 8, name: "候选甲", sources: [{ kind: "person", id: 7, name: "候选甲", include_descendants: false }], eligible: true, exclusion_reason: "", can_approve: true, can_return: true };
const caps = { ...legacyCapabilities, operations: { "approval.configure_project_approval": true } };
beforeEach(() => { vi.resetAllMocks(); sessionStorage.clear(); get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing") ? { items: [policy], count: 1 } : { items: [{ id: 7, name: "候选甲" }], count: 1 }))); post.mockResolvedValue(ok({ candidates: [candidate], preview_token: "preview" })); put.mockResolvedValue(ok({ ...policy, configured: true, version: 1 })); });
it("reloads a selected empty department name without loading its option page or a directory", async () => {
 const saved = { ...policy, configured: true, version: 3, person_ids: [7], candidates: [candidate], departments: [{ id: 99, include_descendants: true }], department_labels: [{ id: 99, name: "已选空部门当前名" }] };
 get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing") ? { items: [saved] } : { items: [{ id: 7, name: "其他选项" }], count: 100 })));
 const mounted = render(<ProjectGroupSettings capabilities={caps} />);
 expect(mounted.container.querySelector(".ant-pagination")).not.toBeInTheDocument();
 expect(await screen.findByRole("checkbox", { name: "已选空部门当前名 包含子部门" })).toBeChecked();
 expect(screen.getByText("已选空部门当前名", { selector: ".ant-select-selection-item-content" })).toBeInTheDocument();
 mounted.unmount();
 render(<ProjectGroupSettings capabilities={caps} />);
 expect(await screen.findByRole("checkbox", { name: "已选空部门当前名 包含子部门" })).toBeChecked();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "保持已选空部门" } });
 fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 3, person_ids: [7], departments: [{ id: 99, include_descendants: true }] }) })));
 expect(get.mock.calls.every(([path]) => path.startsWith("/api/v1/approvals/project-routing"))).toBe(true);
});
it("approval-only settings mount independently without integration access", async () => {
 render(<ProjectGroupSettings capabilities={caps} />);
 expect(await screen.findByRole("heading", { name: "审批配置" })).toBeInTheDocument();
 expect(screen.queryByRole("heading", { name: "自动建群设置" })).not.toBeInTheDocument();
 expect(get.mock.calls.every(([path]) => !path.includes("integrations"))).toBe(true);
 expect(screen.queryByText(/配置不会授予/)).not.toBeInTheDocument();
 expect(screen.queryByText(/配置版本|先预览候选，再/)).not.toBeInTheDocument();
});
it("requires a reason and fresh preview for publishing; edits invalidate candidates", async () => {
 render(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByRole("button", { name: "预览候选" });
 expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "配置审核人员" } });
 expect(screen.getByLabelText("变更原因")).toHaveAttribute("maxlength", "1000");
 fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 expect(await screen.findByText("候选甲", { selector: "td" })).toBeInTheDocument();
 expect(screen.getByRole("button", { name: "发布配置" })).toBeEnabled();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "修改原因" } });
 expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
 fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).toBeEnabled());
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "发布配置" }));
 await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 0, reason: "修改原因", preview_token: "preview" }) })));
});
it("discards late previews after edits and permission refresh", async () => {
 let resolve!: (value: unknown) => void; post.mockImplementation(() => new Promise(r => { resolve = r; }));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "初始" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "更改" } });
 await act(async () => resolve(ok({ candidates: [candidate], preview_token: "late" })));
 expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
 act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
 await screen.findByLabelText("变更原因"); expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
});
it("management queue keeps assignment details collapsed", async () => {
 get.mockResolvedValue(ok({ count: 1, items: [{ id: 3, title: "改派任务", application_id: 9, initiator_id: 1, routing_mode: "CONFIGURED", assignment_version: 2, candidates: [candidate], can_reassign: true }] }));
 render(<ConfigProvider theme={{ token: { motion: false } }}><RoutingTaskQueue /></ConfigProvider>);
 expect(await screen.findByText("改派任务")).toBeInTheDocument();
 expect(get.mock.calls.every(([path]) => path.endsWith("project-routing-tasks"))).toBe(true);
 expect(within(screen.getByRole("row", { name: /改派任务/ })).getByRole("button", { name: "改派" })).toBeEnabled();
 expect(screen.queryByRole("columnheader", { name: "冻结来源" })).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole("button", { name: "查看分派" }));
 await waitFor(() => expect(within(screen.getByRole("dialog")).getByRole("columnheader", { name: "冻结来源" })).toBeVisible());
});

it("removes reassignment tasks from project configuration", async () => {
 render(<ProjectGroupSettings capabilities={{ ...caps, operations: { ...caps.operations, "approval.reassign_project_approval": true } }} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByRole("tab", { name: "待办改派" })).not.toBeInTheDocument();
 expect(get.mock.calls.some(([path]) => path.endsWith("project-routing-tasks"))).toBe(false);
});

it("searches management tasks on the server and starts from the first page", async () => {
 sessionStorage.setItem("mmos.todo-page.management", JSON.stringify({ page: 2, pageSize: 10 }));
 get.mockResolvedValue(ok({ count: 21, items: [] }));
 render(<ConfigProvider theme={{ token: { motion: false } }}><RoutingTaskQueue /></ConfigProvider>);
 await waitFor(() => expect(get).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ params: { query: { offset: 10, limit: 10, search: "", task_type: "" } } })));
 fireEvent.change(screen.getByRole("searchbox", { name: "搜索审批" }), { target: { value: "林清" } });
 fireEvent.keyDown(screen.getByRole("searchbox", { name: "搜索审批" }), { key: "Enter", code: "Enter", charCode: 13 });
 await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { offset: 0, limit: 10, search: "林清", task_type: "" } } })));
});
it("distinguishes quote and amendment objects in the reassignment queue", async () => {
 get.mockResolvedValue(ok({ count: 2, items: [{ id: 3, title: "首次报价任务", object_type: "project_quote", object_id: 21, routing_mode: "QUOTATION_POLICY", assignment_version: 2, candidates: [], can_reassign: false }, { id: 4, title: "调价任务", object_type: "quotation_amendment", object_id: 22, routing_mode: "QUOTATION_POLICY", assignment_version: 1, candidates: [], can_reassign: false }] }));
 render(<ConfigProvider theme={{ token: { motion: false } }}><RoutingTaskQueue /></ConfigProvider>);
 expect(await screen.findByText("首次报价")).toBeInTheDocument();
 expect(screen.getByText("报价修改")).toBeInTheDocument();
});

it("prevents publishing an enabled pool with only return candidates", async () => {
 post.mockResolvedValue(ok({ candidates: [{ ...candidate, can_approve: false }], preview_token: "return" }));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.click(screen.getByRole("switch", { name: "启用审批配置" }));
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "候选调整" } });
 fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 expect(await screen.findByText(/没有可通过审批/)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
});
it("clears rejected previews on conflict and reloads server versions", async () => {
 put.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "发布" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).toBeEnabled()); await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "发布配置" }));
 expect(await screen.findByText(/版本冲突/)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
 get.mockResolvedValue(ok({ items: [{ ...policy, version: 4 }], count: 1 })); fireEvent.click(screen.getByRole("button", { name: "重新加载最新版本" }));
 await screen.findByLabelText("变更原因");
 expect(screen.queryByText(/配置版本/)).not.toBeInTheDocument();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "重新预览" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(post).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 4 }) })));
});
it("clears sensitive controls after denied save and ignores permission events until explicit retry", async () => {
 put.mockResolvedValue({ error: { detail: "配置权限已撤销" }, response: new Response(null, { status: 403 }) });
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因"); fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "尝试发布" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).toBeEnabled()); await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "发布配置" }));
 await waitFor(() => expect(screen.queryByLabelText("变更原因")).not.toBeInTheDocument());
 act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT))); expect(screen.queryByLabelText("变更原因")).not.toBeInTheDocument();
});
it("keeps selected person labels across remote option changes and sends departments defaulting to no descendants", async () => {
 get.mockImplementation((path: string, request: { params?: { query?: { kind: string; search: string } } }) => Promise.resolve(ok(path.endsWith("project-routing") ? { items: [policy] } : { count: 1, items: request?.params?.query?.search ? [{ id: 99, name: "其他" }] : request?.params?.query?.kind === "department" ? [{ id: 5, name: "合成部门" }] : [{ id: 7, name: "候选甲" }] })));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("指定人员");
 fireEvent.mouseDown(screen.getByRole("combobox", { name: "指定人员" })); fireEvent.click(await screen.findByText("候选甲", { selector: ".ant-select-item-option-content" }));
 fireEvent.change(screen.getByRole("combobox", { name: "指定人员" }), { target: { value: "其他" } });
 expect(screen.getByText("候选甲", { selector: ".ant-select-selection-item-content" })).toBeInTheDocument();
 fireEvent.mouseDown(screen.getByRole("combobox", { name: "指定部门" })); fireEvent.click(await screen.findByText("合成部门", { selector: ".ant-select-item-option-content" }));
 expect(screen.getByRole("checkbox", { name: "合成部门 包含子部门" })).not.toBeChecked();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "来源选择" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ person_ids: [7], departments: [{ id: 5, include_descendants: false }] }) })));
});

it("ignores a pending save after authorization refresh without clearing the newly loaded draft", async () => {
 let resolve!: (value: unknown) => void; put.mockImplementation(() => new Promise(r => { resolve = r; }));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "旧授权保存" } }); fireEvent.click(screen.getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).not.toHaveClass("ant-btn-loading"));
 await waitFor(() => expect(screen.getByRole("button", { name: "发布配置" })).toBeEnabled()); fireEvent.click(screen.getByRole("button", { name: "发布配置" }));
 await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
 act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT))); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "重新授权后的新草稿" } });
 await act(async () => resolve(ok({ ...policy, version: 1 })));
 expect(screen.getByLabelText("变更原因")).toHaveValue("重新授权后的新草稿"); expect(screen.getByRole("button", { name: "发布配置" })).toBeDisabled();
});
it("reassignment previews use assignment version and omit policy-only input", async () => {
 get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing-tasks") ? { count: 1, items: [{ id: 3, title: "改派任务", application_id: 9, initiator_id: 1, routing_mode: "CONFIGURED", assignment_version: 2, candidates: [candidate], can_reassign: true }] } : { count: 1, items: [{ id: 7, name: "候选甲" }] })));
 render(<ConfigProvider theme={{ token: { motion: false } }}><RoutingTaskQueue /></ConfigProvider>);
 fireEvent.click(await screen.findByRole("button", { name: "改派" })); const dialog = await screen.findByRole("dialog");
 expect(within(dialog).getByText("改派审批任务", { exact: true })).toBeInTheDocument();
 fireEvent.change(within(dialog).getByLabelText("变更原因"), { target: { value: "轮换" } }); fireEvent.click(within(dialog).getByRole("button", { name: "预览候选" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/reassignment/preview", { params: { path: { task_id: 3 } }, body: { version: 2, person_ids: [7], departments: [], reason: "轮换" } }));
 await waitFor(() => expect(within(dialog).getByRole("button", { name: "确认改派" })).not.toHaveClass("ant-btn-loading"));
 await waitFor(() => expect(within(dialog).getByRole("button", { name: "确认改派" })).toBeEnabled()); fireEvent.click(within(dialog).getByRole("button", { name: "确认改派" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/approvals/todos/{task_id}/reassignment", { params: { path: { task_id: 3 } }, body: { version: 2, person_ids: [7], departments: [], reason: "轮换", preview_token: "preview" } }));
});
it("loads only the selected category and falls back when its permission is removed", async () => {
 const allCaps = { ...caps, operations: { ...caps.operations, "integration.configure_project_groups": true, "approval.reassign_project_approval": true } };
 const mounted = render(<ProjectGroupSettings capabilities={allCaps} />);
 await screen.findByLabelText("变更原因");
 expect(screen.getByRole("tab", { name: "立项审批" })).toHaveAttribute("aria-selected", "true");
 expect(get.mock.calls.some(([path]) => path.includes("project-groups") || path.endsWith("project-routing-tasks"))).toBe(false);
 get.mockResolvedValue(ok([]));
 fireEvent.click(screen.getByRole("tab", { name: "自动建群" }));
 await screen.findByText("暂无已验证的同步配置，请联系集成管理员完成公司与租户验证。");
 expect(screen.queryByLabelText("变更原因")).not.toBeInTheDocument();
 get.mockResolvedValue(ok({ items: [policy], count: 1 }));
 mounted.rerender(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByRole("tab", { name: "自动建群" })).not.toBeInTheDocument();
 expect(screen.getByRole("tab", { name: "立项审批" })).toHaveAttribute("aria-selected", "true");
});
it("keeps published candidates collapsed until requested", async () => {
 get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing") ? { items: [{ ...policy, candidates: [candidate] }] } : { items: [], count: 0 })));
 render(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByText("候选甲", { selector: "td" })).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole("button", { name: /已发布冻结候选/ }));
 await waitFor(() => expect(screen.getByText("候选甲", { selector: "td" })).toBeVisible());
});
