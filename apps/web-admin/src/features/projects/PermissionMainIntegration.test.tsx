import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { projectFixture } from "../../test/fixtures";
import { ProjectDetail } from "./ProjectDetail";
import { ApplicationSummary, TrialSummary } from "./WorkflowSummary";
import { ProjectPersonnel } from "./detail/ProjectPersonnel";
import { EMPTY_CAPABILITIES, PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: vi.fn(), POST: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const forbidden = () => ({ error: { detail: "权限已撤回" }, response: new Response(null, { status: 403 }) });
beforeEach(() => vi.resetAllMocks());

it.each(["application", "trial"])("invalidates mounted %s summary and never restores its revoked counts", async (kind) => {
  const initial = kind === "application" ? { pending: 101, my_drafts: 102, my_returned: 103 }
    : { in_progress: 101, retrospective: 102, succeeded: 103, failed: 104 };
  let complete!: (value: ReturnType<typeof forbidden>) => void;
  get.mockResolvedValueOnce(ok(initial)).mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }));
  render(<AppProviders>{kind === "application" ? <ApplicationSummary /> : <TrialSummary />}</AppProviders>);
  expect(await screen.findByText("101")).toBeVisible();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByText("101")).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await act(async () => complete(forbidden()));
  expect(await screen.findByText("统计暂时无法加载，请稍后重新进入页面。")).toBeVisible();
  expect(screen.queryByText("101")).not.toBeInTheDocument();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(get).toHaveBeenCalledTimes(2);
});

it("clears mounted current-personnel rows before a revoked reload resolves", async () => {
  let complete!: (value: ReturnType<typeof forbidden>) => void;
  get.mockResolvedValueOnce(ok([{ key: "person:7", employee_no: "E007", name: "私有角色人员", position: "专员", roles: ["PA"] }]))
    .mockImplementationOnce(() => new Promise(resolve => { complete = resolve; }));
  const denied = vi.fn();
  render(<AppProviders><ProjectPersonnel projectId={7} onDenied={denied} /></AppProviders>);
  expect(await screen.findByText("私有角色人员")).toBeVisible();
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByText("私有角色人员")).not.toBeInTheDocument();
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  await act(async () => complete(forbidden()));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  expect(screen.queryByText("私有角色人员")).not.toBeInTheDocument();
});

it.each([["basics", "维护基础资料", "项目名称"], ["progress", "更新项目进展", "关键进展"]] as const)("closes the mounted %s editor when only its object action is revoked", async (kind, label, field) => {
  let revoked = false;
  get.mockImplementation(async (path: string) => ok(path.endsWith("/personnel") ? []
    : path.endsWith("/people-options") ? { count: 0, items: [] }
      : { ...projectFixture, can_edit_basics: !revoked && kind === "basics", can_update_progress: !revoked && kind === "progress" }));
  const capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.edit_project_basics": true, "annotation.update_project_progress": true } };
  render(<AppProviders><ProjectDetail id={1} capabilities={capabilities} manageAll={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: label }));
  const dialog = screen.getByRole("dialog");
  fireEvent.change(within(dialog).getByLabelText(field), { target: { value: "未提交私有编辑" } });
  revoked = true;
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByRole("heading", { name: projectFixture.project_name });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.queryByDisplayValue("未提交私有编辑")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: label })).not.toBeInTheDocument();
});

it("does not request history or offer forbidden compact history, trial, acceptance and finance nodes", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/personnel") ? [] : projectFixture));
  render(<AppProviders><ProjectDetail id={1} manageAll={false} navigate={vi.fn()} /></AppProviders>);
  const stages = await screen.findByRole("navigation", { name: "项目状态节点" });
  for (const label of ["立项申请", "试标", "验收", "开票与回款"])
    expect(within(stages).queryByRole("button", { name: new RegExp(label) })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => String(path).endsWith("/history"))).toBe(false);
});
