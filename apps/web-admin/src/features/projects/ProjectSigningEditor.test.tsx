import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { ProjectSigningDetails } from "./detail/ProjectSigning";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { TODO_CHANGED } from "../todos/api";
import { ProjectDetail } from "./ProjectDetail";
import { projectFixture } from "../../test/fixtures";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get, put, post } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const initial = { project_id: 12, required: true, state: "PENDING" as const, version: 1, aidp_project_id: "", aidp_subproject_id: "", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", remarks: "", updated_by_name: "", updated_at: null, can_manage: true, can_view_quotation: false, history: [] };
const summary = { ...initial, quote_id: null, quote_round: null, latest_quote_status: null, has_newer_quote: false, signing_confirmation_result: "" };
const notRequired = { ...summary, required: false, state: "NOT_REQUIRED" as const };
const confirmed = { ...initial, state: "CONFIRMED" as const, version: 2, signing_confirmed_at: "2026-10-28T02:30:00Z", signing_file_id: 73, signing_file_name: "签单.pdf", signing_file_content_type: "application/pdf", updated_by_name: "PMO甲", updated_at: "2026-10-28T03:00:00Z" };
const denied = vi.fn();
const changed = vi.fn();
const mount = () => render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectSigningDetails projectId={12} summary={summary} navigate={vi.fn()} onDenied={denied} onChanged={changed} /></AppProviders></ConfigProvider>);
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue(ok(initial)); put.mockResolvedValue(ok(confirmed)); post.mockResolvedValue(ok({ file_id: 73, original_name: "签单.pdf", purpose: "SIGNING", size: 3, content_type: "application/pdf" })); });
async function fill() {
  fireEvent.click(await screen.findByRole("button", { name: "填写签单" }));
  const dialog = screen.getByRole("dialog");
  await fillDateInput(within(dialog).getByLabelText("确认时间（北京时间）"), "2026-10-28 10:30");
  fireEvent.change(within(dialog).getByLabelText("上传受控文件"), { target: { files: [new File(["pdf"], "签单.pdf")] } });
  await within(dialog).findByRole("button", { name: "签单.pdf" });
  return dialog;
}
it("allows PMO to confirm before any quotation and refreshes the project and todo badge", async () => {
  const event = vi.fn(); window.addEventListener(TODO_CHANGED, event);
  try {
    mount(); const dialog = await fill();
    fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
    await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
    expect(put).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/signing", expect.objectContaining({ params: { path: { project_id: 12 } }, body: {
      version: 1, idempotency_key: expect.any(String), aidp_project_id: "", aidp_subproject_id: "", signing_confirmed_at: "2026-10-28T10:30:00+08:00", signing_file_id: 73, remarks: "", reason: "",
    } }));
    expect(event).toHaveBeenCalledTimes(1);
    expect(post.mock.calls[0][1].body.purpose).toBe("SIGNING");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  } finally { window.removeEventListener(TODO_CHANGED, event); }
});
it("requires confirmation time and a real uploaded attachment", async () => {
  mount(); fireEvent.click(await screen.findByRole("button", { name: "填写签单" }));
  fireEvent.click(screen.getByRole("button", { name: "保存签单" }));
  await waitFor(() => {
    expect(screen.getByText("请填写确认时间")).toBeVisible();
    expect(screen.getByText("请上传签单凭证")).toBeVisible();
  });
  expect(put).not.toHaveBeenCalled();
});
it("lets PM read signing without quotation access and has no edit control", async () => {
  get.mockResolvedValue(ok({ ...confirmed, can_manage: false }));
  mount(); expect(await screen.findByRole("button", { name: "签单.pdf" })).toBeVisible();
  expect(screen.getByText("已签单")).toBeVisible();
  expect(screen.queryByRole("button", { name: /填写签单|修改签单/ })).not.toBeInTheDocument();
  expect(get.mock.calls.map(([path]) => path)).toEqual(["/api/v1/annotation-projects/projects/{project_id}/signing"]);
});
it("hides restricted evidence even when project details are independently visible", async () => {
  get.mockResolvedValue(ok({ ...confirmed, can_manage: false, evidence_restricted: true, signing_file_id: null, signing_file_name: "", signing_file_content_type: "" }));
  mount();
  expect(await screen.findByText("已签单")).toBeVisible();
  expect(screen.queryByText("签单凭证")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "签单修改记录" })).not.toBeInTheDocument();
  expect(screen.queryByText("暂无签单修改记录")).not.toBeInTheDocument();
});
it("does not load or render signing details for a project that does not require signing", async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectSigningDetails projectId={12} summary={notRequired} navigate={vi.fn()} onDenied={denied} onChanged={changed} /></AppProviders></ConfigProvider>);
  await Promise.resolve();
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByText("签单修改记录")).not.toBeInTheDocument();
  expect(screen.queryByRole("region", { name: "签单资料" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /填写签单|修改签单/ })).not.toBeInTheDocument();
});
it("requires a reason when modifying a confirmed record and displays its history", async () => {
  get.mockResolvedValue(ok({ ...confirmed, history: [{ id: 4, version: 2, action: "CONFIRMED", actor_name: "PMO甲", recorded_at: "2026-10-28T03:00:00Z", reason: "", source_quote_id: null, before: initial, after: confirmed }] }));
  mount(); fireEvent.click(await screen.findByRole("button", { name: "修改签单" }));
  fireEvent.click(screen.getByRole("button", { name: "保存签单" }));
  await waitFor(() => expect(screen.getByText("请填写修改原因")).toBeVisible());
  expect(put).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("修改原因"), { target: { value: "更正客户编号" } });
  fireEvent.click(screen.getByRole("button", { name: "保存签单" }));
  await waitFor(() => expect(put).toHaveBeenCalled());
  expect(put.mock.calls[0][1].body.reason).toBe("更正客户编号");
  const history = await screen.findByRole("region", { name: "签单修改记录" });
  const action = within(history).getByText("确认签单");
  expect(action).not.toBeVisible();
  fireEvent.click(within(history).getByText("签单修改记录"));
  expect(action).toBeVisible();
  expect(within(history).getByText("PMO甲")).toBeVisible();
});
it.each([422, 409, 500])("keeps modal inputs and attachment after a %s save failure", async status => {
  put.mockResolvedValue({ error: { detail: "保存未完成" }, response: new Response(null, { status }) });
  mount(); const dialog = await fill();
  fireEvent.change(within(dialog).getByLabelText("备注"), { target: { value: "稍后补充客户说明" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
  await waitFor(() => expect(within(dialog).getByRole("alert")).toBeVisible());
  expect(within(dialog).getByLabelText("备注")).toHaveValue("稍后补充客户说明");
  expect(within(dialog).getByRole("button", { name: "签单.pdf" })).toBeVisible();
  expect(changed).not.toHaveBeenCalled();
});
it("prevents duplicate saves and clears modal on permission changes before a late successful response", async () => {
  let finish!: (value: unknown) => void;
  put.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  mount(); const dialog = await fill();
  fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(within(dialog).getByRole("button", { name: "保存签单" })).toBeDisabled();
  fireEvent.keyDown(dialog, { key: "Escape", code: "Escape", keyCode: 27 });
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await act(async () => finish(ok(confirmed)));
  expect(screen.queryByRole("button", { name: "签单.pdf" })).not.toBeInTheDocument();
  expect(changed).not.toHaveBeenCalled();
});
it("ignores an upload response after unmount", async () => {
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const view = mount(); fireEvent.click(await screen.findByRole("button", { name: "填写签单" }));
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["pdf"], "签单.pdf")] } });
  view.unmount();
  await act(async () => finish(ok({ file_id: 73, original_name: "签单.pdf" })));
  expect(changed).not.toHaveBeenCalled(); expect(put).not.toHaveBeenCalled();
});
it.each([true, false])("shows signing in project detail without any quotation (manage=%s)", async manage => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/signing") ? { ...initial, can_manage: manage } : { ...projectFixture, project_id: 12, signing_summary: summary }));
  render(<AppProviders><ProjectDetail id={12} manageAll={false} section="signing" navigate={vi.fn()} capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.manage_project_signing": manage } }} /></AppProviders>);
  expect(await screen.findByText("待签单", { exact: true })).toBeVisible();
  expect(Boolean(screen.queryByRole("button", { name: "填写签单" }))).toBe(manage);
  expect(get.mock.calls.some(([path]) => path.includes("quotation"))).toBe(false);
});
it("keeps inputs after upload failure and disables save while uploading", async () => {
  let reject!: (cause: Error) => void;
  post.mockImplementation(() => new Promise((_, rejectRequest) => { reject = rejectRequest; }));
  mount(); fireEvent.click(await screen.findByRole("button", { name: "填写签单" }));
  fireEvent.change(screen.getByLabelText("AIDP项目ID"), { target: { value: "客户项目123" } });
  fireEvent.change(screen.getByLabelText("上传受控文件"), { target: { files: [new File(["pdf"], "签单.pdf")] } });
  expect(screen.getByRole("button", { name: "保存签单" })).toBeDisabled();
  await act(async () => reject(new Error("上传失败，请重试")));
  await waitFor(() => expect(screen.getByText("上传失败，请重试")).toBeVisible());
  expect(screen.getByLabelText("AIDP项目ID")).toHaveValue("客户项目123");
  expect(screen.getByRole("button", { name: "保存签单" })).toBeEnabled();
  expect(put).not.toHaveBeenCalled();
});
it.each([401, 403, 404])("clears signing data and modal when save returns %s", async status => {
  put.mockResolvedValue({ error: { detail: "无权访问" }, response: new Response(null, { status }) });
  mount(); const dialog = await fill();
  fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
  expect(await screen.findByText(/已清除页面资料/)).toBeVisible();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "签单.pdf" })).not.toBeInTheDocument();
  expect(denied).toHaveBeenCalled();
});
it("reuses the same idempotency key when a save response is lost", async () => {
  put.mockRejectedValueOnce(new Error("网络响应丢失"));
  mount(); const dialog = await fill();
  fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
  await screen.findByText("网络响应丢失");
  fireEvent.click(within(dialog).getByRole("button", { name: "保存签单" }));
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
  expect(put.mock.calls[0][1].body).toEqual(put.mock.calls[1][1].body);
});
it("discards an earlier signing load after permission revocation", async () => {
  let finish!: (value: unknown) => void;
  get.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  mount();
  get.mockResolvedValue({ error: { detail: "无权访问" }, response: new Response(null, { status: 403 }) });
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText(/已清除页面资料/);
  await act(async () => finish(ok(confirmed)));
  expect(screen.queryByRole("button", { name: "签单.pdf" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "修改签单" })).not.toBeInTheDocument();
});
