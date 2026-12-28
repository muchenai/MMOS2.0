import { ConfigProvider } from "antd";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { RoutingAssignment } from "./RoutingAssignment";
import ProjectGroupSettings from "../project-groups/ProjectGroupSettings";
import { legacyCapabilities } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const policy = { project_type: "ORDINARY", configured: false, enabled: false, version: 0, person_ids: [], departments: [], candidates: [], history: [] };
const candidate = { person_id: 7, user_id: 8, name: "候选甲", sources: [{ kind: "person" as const, id: 7, name: "候选甲", include_descendants: false }], eligible: true, exclusion_reason: "", can_approve: true, can_return: true };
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
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 3, person_ids: [7], departments: [{ id: 99, include_descendants: true }] }) })));
 expect(get.mock.calls.every(([path]) => path.startsWith("/api/v1/approvals/project-routing"))).toBe(true);
});
it("approval-only settings mount independently without integration access", async () => {
 render(<ProjectGroupSettings capabilities={caps} />);
 expect(await screen.findByRole("heading", { name: "审批配置" })).toBeInTheDocument();
 expect(screen.getByRole("radio", { name: "主项目" })).toBeChecked();
 expect(screen.getByRole("radio", { name: "子项目" })).toBeInTheDocument();
 expect(screen.queryByRole("heading", { name: "自动建群设置" })).not.toBeInTheDocument();
 expect(get.mock.calls.every(([path]) => !path.includes("integrations"))).toBe(true);
 expect(screen.queryByText(/配置不会授予/)).not.toBeInTheDocument();
 expect(screen.queryByText(/配置版本|先预览候选，再/)).not.toBeInTheDocument();
});
it("requires a reason and fresh preview for publishing; edits invalidate candidates", async () => {
 render(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByRole("button", { name: "核对审批人" });
 expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "配置审核人员" } });
 expect(screen.getByLabelText("变更原因")).toHaveAttribute("maxlength", "1000");
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 expect(await screen.findByText("候选甲", { selector: "td" })).toBeInTheDocument();
 expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "修改原因" } });
 expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled());
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
 await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 0, reason: "修改原因", preview_token: "preview" }) })));
});
it("discards late previews after edits and permission refresh", async () => {
 let resolve!: (value: unknown) => void; post.mockImplementation(() => new Promise(r => { resolve = r; }));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "初始" } }); fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "更改" } });
 await act(async () => resolve(ok({ candidates: [candidate], preview_token: "late" })));
 expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
 act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
 await screen.findByLabelText("变更原因"); expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
});


it("removes reassignment tasks from project configuration", async () => {
 render(<ProjectGroupSettings capabilities={{ ...caps, operations: { ...caps.operations, "approval.reassign_project_approval": true } }} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByRole("tab", { name: "待办改派" })).not.toBeInTheDocument();
 expect(get.mock.calls.some(([path]) => path.endsWith("project-routing-tasks"))).toBe(false);
});




it("prevents publishing an enabled pool with only return candidates", async () => {
 post.mockResolvedValue(ok({ candidates: [{ ...candidate, can_approve: false }], preview_token: "return" }));
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 expect(screen.getByRole("switch", { name: "启用审批配置" })).toBeChecked();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "候选调整" } });
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 expect(await screen.findByText(/没有可通过审批/)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
});
it("clears rejected previews on conflict and reloads server versions", async () => {
 put.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因");
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "发布" } }); fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled()); await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
 expect(await screen.findByText(/版本冲突/)).toBeInTheDocument(); expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
 get.mockResolvedValue(ok({ items: [{ ...policy, version: 4 }], count: 1 })); fireEvent.click(screen.getByRole("button", { name: "重新加载最新版本" }));
 await screen.findByLabelText("变更原因");
 expect(screen.queryByText(/配置版本/)).not.toBeInTheDocument();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "重新预览" } }); fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(post).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 4 }) })));
});
it("clears sensitive controls after denied save and ignores permission events until explicit retry", async () => {
 put.mockResolvedValue({ error: { detail: "配置权限已撤销" }, response: new Response(null, { status: 403 }) });
 render(<ProjectGroupSettings capabilities={caps} />); await screen.findByLabelText("变更原因"); fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "尝试发布" } }); fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled()); await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).not.toHaveClass("ant-btn-loading")); fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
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
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "来源选择" } }); fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ person_ids: [7], departments: [{ id: 5, include_descendants: false }] }) })));
});

it("ignores a pending save after authorization refresh without clearing the newly loaded draft", async () => {
  let finishSave!: (response: ReturnType<typeof ok>) => void;
  put.mockReturnValueOnce(new Promise<ReturnType<typeof ok>>(resolve => { finishSave = resolve; }));
  render(<ProjectGroupSettings capabilities={caps} />);
  const reason = await screen.findByLabelText("变更原因");
  fireEvent.change(reason, { target: { value: "旧授权保存" } });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  });

  expect(screen.getByRole("region", { name: "审批人核对" })).toBeInTheDocument();
  const publish = screen.getByRole("button", { name: "保存并生效" });
  expect(publish).toBeEnabled();
  fireEvent.click(publish);
  expect(put).toHaveBeenCalledTimes(1);

  await act(async () => { window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)); });
  const freshReason = screen.getByLabelText("变更原因");
  expect(freshReason).toHaveValue("");
  fireEvent.change(freshReason, { target: { value: "重新授权后的新草稿" } });
  await act(async () => { finishSave(ok({ ...policy, version: 1 })); });

  expect(screen.getByLabelText("变更原因")).toHaveValue("重新授权后的新草稿");
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
});
it("reassignment previews use assignment version and omit policy-only input", async () => {
 get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing-tasks") ? { count: 1, items: [{ id: 3, title: "改派任务", application_id: 9, initiator_id: 1, routing_mode: "CONFIGURED", assignment_version: 2, candidates: [candidate], can_reassign: true }] } : { count: 1, items: [{ id: 7, name: "候选甲" }] })));
 render(<ConfigProvider theme={{ token: { motion: false } }}><RoutingAssignment assignment={{ routing_mode: "CONFIGURED", assignment_version: 2, candidates: [candidate], can_reassign: true }} taskId={3} onSaved={vi.fn()} onDenied={vi.fn()} /></ConfigProvider>);
 fireEvent.click(await screen.findByRole("button", { name: "改派" })); const dialog = await screen.findByRole("dialog");
 expect(within(dialog).getByText("改派审批任务", { exact: true })).toBeInTheDocument();
 fireEvent.change(within(dialog).getByLabelText("变更原因"), { target: { value: "轮换" } }); fireEvent.click(within(dialog).getByRole("button", { name: "核对审批人" }));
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
 await screen.findByText("暂无可用的建群公司配置，请联系管理员完成飞书企业开通。");
 expect(screen.queryByLabelText("变更原因")).not.toBeInTheDocument();
 get.mockResolvedValue(ok({ items: [policy], count: 1 }));
 mounted.rerender(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByRole("tab", { name: "自动建群" })).not.toBeInTheDocument();
 expect(screen.getByRole("tab", { name: "立项审批" })).toHaveAttribute("aria-selected", "true");
});
it("keeps published candidates collapsed until requested and displays actor_name instead of actor_id", async () => {
 get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("project-routing") ? { items: [{ ...policy, candidates: [candidate], history: [{ version: 1, enabled: true, reason: "首次启用", actor_id: 99, actor_name: "合成审批管理员", created_at: "2026-11-01T08:00:00Z" }] }] } : { items: [], count: 0 })));
 render(<ProjectGroupSettings capabilities={caps} />);
 await screen.findByLabelText("变更原因");
 expect(screen.queryByText("候选甲", { selector: "td" })).not.toBeInTheDocument();
 fireEvent.click(screen.getByRole("button", { name: /当前可审批人员/ }));
 await waitFor(() => expect(screen.getByText("候选甲", { selector: "td" })).toBeVisible());
 fireEvent.click(screen.getByRole("button", { name: /修改记录/ }));
 await waitFor(() => expect(screen.getByText("合成审批管理员")).toBeVisible());
 expect(screen.queryByText("操作人 ID")).not.toBeInTheDocument();
});

it("defaults unconfigured policy switch ON, switches button to 保存并停用 when toggled OFF, and requires confirmation modal before disabling (R28-06)", async () => {
 render(<ConfigProvider theme={{ token: { motion: false } }}><ProjectGroupSettings capabilities={caps} /></ConfigProvider>);
 const toggle = await screen.findByRole("switch", { name: "启用审批配置" });
 expect(toggle).toBeChecked();
 expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();

 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "首次启用立项审批" } });
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled());
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).not.toHaveClass("ant-btn-loading"));
 fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
 await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
   body: expect.objectContaining({ enabled: true, reason: "首次启用立项审批" }),
 })));

 put.mockClear();
 await waitFor(() => expect(screen.getByRole("switch", { name: "启用审批配置" })).toBeChecked());
 fireEvent.click(screen.getByRole("switch", { name: "启用审批配置" }));
 expect(screen.getByRole("switch", { name: "启用审批配置" })).not.toBeChecked();
 expect(screen.getByRole("button", { name: "保存并停用" })).toBeDisabled();
 fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "临时停用审批" } });
 fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并停用" })).toBeEnabled());
 await waitFor(() => expect(screen.getByRole("button", { name: "保存并停用" })).not.toHaveClass("ant-btn-loading"));
 fireEvent.click(screen.getByRole("button", { name: "保存并停用" }));
 expect(put).not.toHaveBeenCalled();

 const dialog = await screen.findByRole("dialog");
 expect(within(dialog).getByText(/停用将阻止需要该审批配置的新立项提交/)).toBeInTheDocument();
 fireEvent.click(within(dialog).getByRole("button", { name: /取\s*消/ }));
 expect(put).not.toHaveBeenCalled();

 fireEvent.click(screen.getByRole("button", { name: "保存并停用" }));
 const confirmDialog = await screen.findByRole("dialog");
 fireEvent.click(within(confirmDialog).getByRole("button", { name: "确认停用" }));
 await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
   body: expect.objectContaining({ enabled: false, reason: "临时停用审批" }),
 })));
});
