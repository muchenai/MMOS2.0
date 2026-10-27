import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectStartup } from "./ProjectStartup";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const initial = {
  project_id: 7, project_version: 4, flow_revision: 7, project_status: "WAITING_START",
  first_started_at: null, links: {}, missing_conditions: ["MANAGEMENT", "OUTPUT"],
  progression_status: "COMPLETE", can_submit: true, can_submit_management: true, can_manage_output: false,
};
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(initial)); });
const mount = () => render(<AppProviders><ProjectStartup projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
it("explains completed documents awaiting signing without asking for repeated submission", async () => {
  get.mockResolvedValue(ok({ ...initial, missing_conditions: ["SIGNING"], links: {
    MANAGEMENT: { url: "https://example.com/m" }, OUTPUT: { url: "https://example.com/o" },
  } }));
  mount();
  expect(await screen.findByText("启动资料已齐全，等待签单确认")).toBeVisible();
});

it("routes output to the canonical versioned editor while management keeps its own submission", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/output-config")
    ? { project_id: 7, version: 2, kind: "FEISHU", table_url: "", can_edit: true, status: "UNCONFIGURED", missing_columns: [], present_columns: [], field_mapping: {} }
    : { ...initial, can_manage_output: true })));
  put.mockResolvedValue(ok({}));
  mount();
  const management = await screen.findByLabelText("项目管理表链接");
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  const output = await screen.findByLabelText("飞书产出表格链接");
  fireEvent.change(management, { target: { value: "https://example.com/manage" } });
  fireEvent.change(output, { target: { value: "https://company.feishu.cn/sheets/book?sheet=s2" } });
  expect(management).toHaveValue("https://example.com/manage");
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/{project_id}/output-config",
    expect.objectContaining({ body: expect.objectContaining({ version: 2, table_url: "https://company.feishu.cn/sheets/book?sheet=s2" }) }),
  ));
  expect(post).not.toHaveBeenCalled();
});

it("focuses the task's requested field and refreshes the badge only after saving", async () => {
  const changed = vi.fn();
  window.addEventListener("erp:todos-changed", changed);
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/output-config")
    ? { project_id: 7, version: 2, kind: "FEISHU", table_url: "", can_edit: true, status: "UNCONFIGURED", missing_columns: [], present_columns: [], field_mapping: {} }
    : { ...initial, can_manage_output: true })));
  put.mockResolvedValue(ok({}));
  render(<AppProviders><ProjectStartup projectId={7} focusKind="OUTPUT" onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  const field = await screen.findByLabelText("飞书产出表格链接");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.change(field, { target: { value: "https://company.feishu.cn/sheets/book?sheet=s2" } });
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(1));
  window.removeEventListener("erp:todos-changed", changed);
});

it("saves one link without pretending the project has started", async () => {
  post.mockResolvedValue(ok({ ...initial, project_version: 5, missing_conditions: ["OUTPUT"] }));
  mount();
  fireEvent.change(await screen.findByLabelText("项目管理表链接"), { target: { value: "https://example.com/manage" } });
  fireEvent.click(screen.getByRole("button", { name: "保存项目管理表" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/{project_id}/startup/links",
    expect.objectContaining({ body: expect.objectContaining({ kind: "MANAGEMENT", url: "https://example.com/manage", version: 4 }) }),
  ));
  expect(await screen.findByText("资料与适用签单条件齐全后自动启动")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "申请启动" })).not.toBeInTheDocument();
});

it("keeps saved evidence visible when startup progression failed", async () => {
  get.mockResolvedValue(ok({ ...initial, can_submit: false, can_submit_management: false, progression_status: "FAILED", links: {
    MANAGEMENT: { url: "https://example.com/saved", submitted_by_id: 4, submitted_at: "2026-10-23T10:00:00+08:00" },
  } }));
  mount();
  expect(await screen.findByText("资料已保存，状态或待办更新暂未完成，请稍后刷新查看修复结果。")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "查看项目管理表" })).toHaveAttribute("href", "https://example.com/saved");
});

it("does not let supervisors submit another PM's startup links", async () => {
  get.mockResolvedValue(ok({ ...initial, can_submit: false, can_submit_management: false }));
  mount();
  await screen.findByText("由项目所属PM提交启动资料");
  expect(screen.queryByRole("button", { name: "保存项目管理表" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存产出表" })).not.toBeInTheDocument();
});

it("explains missing output-management permission without exposing a raw output bypass", async () => {
  mount();
  expect(await screen.findByText("当前账号没有本项目产出来源维护权限，请联系管理员为本人授权。" )).toBeVisible();
  expect(screen.queryByLabelText("产出表链接")).not.toBeInTheDocument();
});

it("keeps startup-only historical output visible as unvalidated when the manager opens canonical configuration", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/output-config")
    ? { project_id: 7, version: 0, kind: "FEISHU", table_url: "", can_edit: true, status: "UNCONFIGURED", missing_columns: [], present_columns: [], field_mapping: {} }
    : { ...initial, can_manage_output: true, links: { OUTPUT: { url: "https://example.com/historical", source_kind: "HISTORICAL", validated: false } } })));
  mount();
  expect(await screen.findByRole("link", { name: "查看历史产出资料" })).toHaveAttribute("href", "https://example.com/historical");
  expect(screen.getByText("历史产出资料尚未校验，请配置产出表完成来源校验。")).toBeVisible();
  expect(await screen.findByRole("button", { name: "配置产出表" })).toBeVisible();
});
