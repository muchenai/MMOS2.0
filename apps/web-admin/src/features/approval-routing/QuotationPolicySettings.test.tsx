import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import ProjectGroupSettings from "../project-groups/ProjectGroupSettings";
import { legacyCapabilities } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const policy = { kind: "ORDINARY_QUOTATION", configured: false, mode: "AUTHORIZED_BYPASS", version: 0, person_ids: [7], departments: [], department_labels: [], candidates: [], history: [] };
const candidate = { person_id: 7, user_id: 8, name: "审核候选", sources: [{ kind: "person", id: 7, name: "审核候选", include_descendants: false }], eligible: true, exclusion_reason: "", can_approve: true, can_return: true };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("quotation-policies") ? { items: [policy, { ...policy, kind: "SUBPROJECT_INITIAL" }, { ...policy, kind: "QUOTATION_AMENDMENT" }] } : path.endsWith("project-routing") ? { items: [] } : { items: [{ id: 7, name: "审核候选" }], count: 1 })));
  post.mockResolvedValue(ok({ candidates: [candidate], preview_token: "accepted-preview" }));
  put.mockResolvedValue(ok({ ...policy, version: 1, configured: true }));
});
async function open() {
  render(<ProjectGroupSettings capabilities={{ ...legacyCapabilities, operations: { "approval.configure_project_approval": true } }} />);
  fireEvent.click(await screen.findByRole("tab", { name: "报价审批" }));
  return screen.findByRole("region", { name: "报价审批策略" });
}
async function preview() {
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "报价必须经他人审核" } });
  fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled());
  await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).not.toHaveClass("ant-btn-loading"));
}
it("hides the legacy-only quotation tab when new orders use flow revision 7", async () => {
  // 旧流程环境下打开并记住“报价审批”页签。
  expect(await open()).toBeInTheDocument();
  cleanup();
  get.mockClear();
  render(<ProjectGroupSettings capabilities={{ ...legacyCapabilities, flow_revision: 7, operations: { "approval.configure_project_approval": true } }} />);
  // rev7 下三类报价策略对任何单据都不生效：页签不再显示，记住的页签回退到立项审批。
  expect(await screen.findByRole("tab", { name: "立项审批" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("tab", { name: "报价审批" })).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "报价审批策略" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).endsWith("quotation-policies"))).toBe(false);
});

it("publishes an independent mode only after a fresh preview and reports success", async () => {
  const region = await open();
  expect(within(region).getByText(/仅适用于沿用旧版报价流程的历史项目/)).toBeInTheDocument();
  expect(screen.queryByText(/配置不会授予|配置版本|先预览候选，再|修订 7|操作人 ID/)).not.toBeInTheDocument();
  expect(within(region).getByText("系统默认规则 · 有免审权限可直通")).toBeInTheDocument();
  expect(screen.queryByRole("switch", { name: "启用审批配置" })).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
  fireEvent.click(screen.getByRole("radio", { name: "必须审批" }));
  await preview();
  expect(post).toHaveBeenCalledWith("/api/v1/approvals/quotation-policies/{kind}/preview", expect.objectContaining({ params: { path: { kind: "ORDINARY_QUOTATION" } }, body: { version: 0, mode: "REQUIRED", person_ids: [7], departments: [], reason: "报价必须经他人审核" } }));
  fireEvent.click(screen.getByRole("radio", { name: "有免审权限可直通" }));
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
  await preview();
  fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
  expect(await screen.findByText("报价审批设置已保存生效")).toBeInTheDocument();
  expect(put).toHaveBeenCalledWith("/api/v1/approvals/quotation-policies/{kind}", expect.objectContaining({ body: expect.objectContaining({ mode: "AUTHORIZED_BYPASS", preview_token: "accepted-preview" }) }));
  fireEvent.change(await screen.findByLabelText("变更原因"), { target: { value: "下一次尚未发布的变更" } });
  expect(screen.queryByText("报价审批设置已保存生效")).not.toBeInTheDocument();
});
it("allows an empty bypass policy but still requires a finishing candidate for mandatory review", async () => {
  post.mockResolvedValue(ok({ candidates: [], preview_token: "empty-bypass-preview" }));
  await open();
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "仅独立免审权限可直接处理，无候选时其他提交仍由后端阻止" } });
  fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  await waitFor(() => expect(screen.getByRole("button", { name: "保存并生效" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
  expect(await screen.findByText("报价审批设置已保存生效")).toBeInTheDocument();
  expect(put).toHaveBeenCalledWith("/api/v1/approvals/quotation-policies/{kind}", expect.objectContaining({ body: expect.objectContaining({ mode: "AUTHORIZED_BYPASS", preview_token: "empty-bypass-preview" }) }));
  fireEvent.click(screen.getByRole("radio", { name: "必须审批" }));
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "必须审批不能使用空候选" } });
  fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.getByRole("button", { name: "核对审批人" })).not.toHaveClass("ant-btn-loading"));
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
  expect(put).toHaveBeenCalledTimes(1);
});
it.each([409, 422, 500])("keeps a rejected publish visible without success (HTTP %s)", async status => {
  put.mockResolvedValue({ error: { detail: "策略发布失败，请重新预览" }, response: new Response(null, { status }) });
  await open(); await preview(); fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
  expect(await screen.findByText(/策略发布失败，请重新预览/)).toBeInTheDocument();
  expect(screen.queryByText("报价审批设置已保存生效")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
  if (status === 409) {
    fireEvent.click(screen.getByRole("button", { name: "重新加载最新版本" }));
    await screen.findByLabelText("变更原因");
    expect(screen.queryByText("报价审批设置已保存生效")).not.toBeInTheDocument();
  }
});
it("cancels a late preview on mode change or permission change", async () => {
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  await open();
  fireEvent.change(screen.getByLabelText("变更原因"), { target: { value: "预览" } });
  fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  fireEvent.click(screen.getByRole("radio", { name: "必须审批" }));
  await act(async () => finish(ok({ candidates: [candidate], preview_token: "stale" })));
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "核对审批人" }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByLabelText("变更原因");
  await act(async () => finish(ok({ candidates: [candidate], preview_token: "old-authority" })));
  expect(screen.getByRole("button", { name: "保存并生效" })).toBeDisabled();
});
it("clears the settings after an authorization denial", async () => {
  put.mockResolvedValue({ error: { detail: "权限已撤销" }, response: new Response(null, { status: 403 }) });
  await open(); await preview(); fireEvent.click(screen.getByRole("button", { name: "保存并生效" }));
  await waitFor(() => expect(screen.queryByLabelText("变更原因")).not.toBeInTheDocument());
  expect(screen.queryByText("报价审批设置已保存生效")).not.toBeInTheDocument();
});
