import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { legacyCapabilities, projectFixture } from "../../test/fixtures";
import { EMPTY_CAPABILITIES } from "./permissions";
import { ProjectDetail } from "./ProjectDetail";
import type { Capabilities, Project } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const project: Project = { ...projectFixture, project_id: 7, project_code: "P-0007", project_name: "摘要验收项目", customer_name: "客户甲", pm_name: "李明", status: "OPERATING", commercial_workflow_version: 2, can_create_acceptance: true };
const capabilities: Capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.create_acceptance": true, "annotation.submit_acceptance": true } };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/personnel") ? [] : path.endsWith("/children") ? { items: [], count: 0 } : project)));
  post.mockResolvedValue(ok({ acceptance_id: 9, project_id: 7, status: "DRAFT", version: 1, can_submit: true }));
});
const detail = (caps = capabilities) => <AppProviders><ProjectDetail id={7} manageAll={false} navigate={vi.fn()} capabilities={caps} /></AppProviders>;

it.each(["OPERATING", "PAUSED"] as const)("opens the fixed-project V2 acceptance form from the %s detail header", async status => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/children") ? { items: [], count: 0 } : { ...project, status })));
  render(detail());
  const trigger = await screen.findByRole("button", { name: "发起验收" });
  expect(trigger.closest(".pd-screen-actions")).not.toBeNull();
  fireEvent.click(trigger);
  const dialog = screen.getByRole("dialog", { name: "发起验收" });
  expect(dialog).toHaveTextContent("P-0007 · 摘要验收项目");
  expect(dialog).toHaveTextContent("客户甲");
  expect(dialog).toHaveTextContent("李明");
  expect(within(dialog).queryByRole("combobox", { name: "项目" })).not.toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "提交验收" })).toBeInTheDocument();
  expect(get.mock.calls.every(([path]) => ["/api/v1/annotation-projects/projects/{project_id}", "/api/v1/annotation-projects/projects/{project_id}/children"].includes(path))).toBe(true);
});

it.each(["LEGACY", "GRANULAR"] as const)("does not expose acceptance on a project denied by the backend in %s mode", async permissions_mode => {
  get.mockResolvedValue(ok({ ...project, can_create_acceptance: false }));
  render(detail({ ...capabilities, permissions_mode, can_view_projects: true, can_edit_projects: true }));
  await screen.findByRole("heading", { name: project.project_name });
  expect(screen.queryByRole("button", { name: "发起验收" })).not.toBeInTheDocument();
});

it("does not expose a granted project action without the current functional permission", async () => {
  render(detail({ ...capabilities, operations: { "annotation.view_project": true } }));
  await screen.findByRole("heading", { name: project.project_name });
  expect(screen.queryByRole("button", { name: "发起验收" })).not.toBeInTheDocument();
});

it("saves a create-only V2 draft for the current project and refreshes the detail", async () => {
  render(detail({ ...capabilities, operations: { "annotation.view_project": true, "annotation.create_acceptance": true } }));
  fireEvent.click(await screen.findByRole("button", { name: "发起验收" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.queryByRole("button", { name: "提交验收" })).not.toBeInTheDocument();
  fireEvent.mouseDown(dialog.getByLabelText("验收类型"));
  fireEvent.click(await screen.findByText("阶段验收"));
  fireEvent.click(dialog.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/acceptances", expect.objectContaining({ body: expect.objectContaining({ project_id: 7, workflow_version: 2, is_final: false }) })));
  await screen.findByText("验收草稿已保存");
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await waitFor(() => expect(get.mock.calls.filter(([path]) => path === "/api/v1/annotation-projects/projects/{project_id}")).toHaveLength(2));
});

it("retains entered data after failure and prevents duplicate pending saves", async () => {
  let finish: ((value: unknown) => void) | undefined;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(detail());
  fireEvent.click(await screen.findByRole("button", { name: "发起验收" }));
  fireEvent.mouseDown(screen.getByLabelText("验收类型"));
  fireEvent.click(await screen.findByText("阶段验收"));
  fireEvent.change(screen.getByLabelText("备注（选填）"), { target: { value: "保留填写" } });
  const save = screen.getByRole("button", { name: "保存草稿" });
  fireEvent.click(save); fireEvent.click(save);
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  await act(async () => finish?.({ error: { detail: "服务暂不可用" }, response: new Response(null, { status: 500 }) }));
  expect(await screen.findByText("服务暂不可用")).toBeInTheDocument();
  expect(screen.getByLabelText("备注（选填）")).toHaveValue("保留填写");
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});

it("closes the form after the project loses creation permission", async () => {
  const view = render(detail());
  fireEvent.click(await screen.findByRole("button", { name: "发起验收" }));
  get.mockResolvedValue(ok({ ...project, can_create_acceptance: false }));
  view.rerender(detail({ ...capabilities, operations: { "annotation.view_project": true } }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});

it("opens the V1 form with project context and creates a fixed-project legacy batch", async () => {
  get.mockResolvedValue(ok({ ...project, commercial_workflow_version: 1 }));
  render(detail({ ...legacyCapabilities, can_view_projects: true, can_edit_projects: true }));
  fireEvent.click(await screen.findByRole("button", { name: "发起验收" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText("P-0007 · 摘要验收项目")).toBeInTheDocument();
  expect(dialog.getByText("客户甲")).toBeInTheDocument();
  expect(dialog.getByText("李明")).toBeInTheDocument();
  fireEvent.change(dialog.getByLabelText("批次名称"), { target: { value: "第一期" } });
  fireEvent.change(dialog.getByLabelText("交付范围"), { target: { value: "一期数据" } });
  fireEvent.change(dialog.getByLabelText("验收金额（CNY）"), { target: { value: "100" } });
  fireEvent.click(dialog.getByRole("button", { name: /^保\s*存$/ }));
  await waitFor(() => expect(post).toHaveBeenCalledExactlyOnceWith("/api/v1/annotation-projects/acceptances", expect.objectContaining({ body: expect.objectContaining({ project_id: 7, title: "第一期" }) })));
  await screen.findByText("验收批次已创建");
});
