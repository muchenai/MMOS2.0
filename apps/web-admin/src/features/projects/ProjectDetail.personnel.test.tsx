import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { projectFixture, legacyCapabilities } from "../../test/fixtures";
import { ProjectDetail } from "./ProjectDetail";
import { EMPTY_CAPABILITIES } from "./permissions";
import type { Capabilities, Project } from "./api";

const { get, patch } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const caps: Capabilities = { ...EMPTY_CAPABILITIES, operations: { "annotation.view_project": true, "annotation.edit_project_basics": true } };
const initial: Project = { ...projectFixture, project_id: 25, project_name: "人员配置项目", project_code: "C0003202610190002", can_edit: true, can_edit_basics: true, status: "OPERATING", version: 3, mentor_pm_id: 53, mentor_pm_name: "带教甲" };
let current: Project;
beforeEach(() => {
  vi.resetAllMocks();
  current = { ...initial };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/people-options")
    ? { count: 2, items: [{ id: 77, label: "人员甲 · E077" }, { id: 78, label: "人员乙 · E078" }] }
    : path.endsWith("/personnel") ? [{ key: "pm", employee_no: "E001", name: current.pm_name, position: "经理", roles: ["PM"] }, ...(current.pa_people ?? []).map(person => ({ key: String(person.id), employee_no: person.employee_no, name: person.name, position: "助理", roles: ["PA", ...((current.qa_lead_ids ?? []).includes(person.id) ? ["QA"] : [])] }))] : current));
  patch.mockImplementation(async (_path: string, options: { body: Record<string, unknown> }) => {
    const people = (ids: unknown) => (Array.isArray(ids) ? ids : []).map(id => ({ id: Number(id), name: id === 77 ? "人员甲" : "人员乙", employee_no: `E0${id}`, status: "ACTIVE", employment_status: "EMPLOYED" }));
    current = { ...current, ...options.body, ...(options.body.pa_ids ? { pa_people: people(options.body.pa_ids) } : {}), ...(options.body.qa_lead_ids ? { qa_lead_people: people(options.body.qa_lead_ids) } : {}), version: current.version + 1 };
    return ok(current);
  });
});
const detail = (capabilities = caps) => <ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectDetail id={25} manageAll={false} navigate={vi.fn()} capabilities={capabilities} /></AppProviders></ConfigProvider>;
async function peopleTab() { fireEvent.click(await screen.findByRole("tab", { name: "项目人员" })); }
async function choose(label: string, option: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  fireEvent.click(await screen.findByText(option, { selector: ".ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option-content" }));
}

it("configures PA and QA from the personnel tab and refreshes the roster without losing that tab", async () => {
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "配置项目人员" }));
  const dialog = screen.getByRole("dialog", { name: "配置项目人员" });
  expect(dialog).toHaveTextContent(initial.project_code);
  expect(within(dialog).queryByLabelText("项目名称")).not.toBeInTheDocument();
  expect(within(dialog).getByRole("combobox", { name: "带教 PM" })).toBeInTheDocument();
  await choose("PA", "人员甲 · E077");
  await choose("PA", "人员乙 · E078");
  await choose("QA 负责人", "人员乙 · E078");
  await choose("QA 负责人", "人员甲 · E077");
  fireEvent.click(within(dialog).getByRole("button", { name: "保存人员配置" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch.mock.calls[0][1]).toMatchObject({ params: { path: { project_id: 25 } }, body: { version: 3, pa_ids: [77, 78], qa_lead_ids: [78, 77] } });
  expect(patch.mock.calls[0][1].body).toEqual({ version: 3, pa_ids: [77, 78], qa_lead_ids: [78, 77] });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "项目人员" })).toHaveAttribute("aria-selected", "true");
  expect(await screen.findByRole("cell", { name: /^人员甲$/ })).toBeVisible();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/personnel")).length).toBeGreaterThanOrEqual(2);
  fireEvent.click(screen.getByRole("button", { name: "配置项目人员" }));
  const reopened = screen.getByRole("dialog");
  expect(within(reopened).getAllByText("人员甲 · E077", { selector: ".ant-select-selection-item-content" })).toHaveLength(2);
  expect(within(reopened).getAllByText("人员乙 · E078", { selector: ".ant-select-selection-item-content" })).toHaveLength(2);
  fireEvent.click(within(reopened).getByRole("combobox", { name: "PA" }).closest(".ant-select")!.querySelector(".ant-select-clear")!);
  fireEvent.click(within(reopened).getByRole("combobox", { name: "QA 负责人" }).closest(".ant-select")!.querySelector(".ant-select-clear")!);
  fireEvent.click(within(reopened).getByRole("button", { name: "保存人员配置" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(2));
  expect(patch.mock.calls[1][1].body).toEqual({ version: 4, pa_ids: [], qa_lead_ids: [] });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: "配置项目人员" }));
  expect(screen.getByRole("dialog").querySelectorAll(".ant-select-selection-item-content")).toHaveLength(0);
});

it.each(["object-denied", "operation-denied", "progress-only", "ended"])("hides personnel configuration for %s", async kind => {
  if (kind === "object-denied") current.can_edit_basics = false;
  if (kind === "progress-only") { current.can_edit_basics = false; current.can_update_progress = true; }
  if (kind === "ended") { current.status = "ENDED"; current.can_edit = false; current.can_edit_basics = false; }
  render(detail(kind === "operation-denied" ? { ...caps, operations: { "annotation.view_project": true } } : caps));
  await peopleTab();
  expect(await screen.findByRole("columnheader", { name: "姓名" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "配置项目人员" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/people-options"))).toBe(false);
});

it("supports the existing legacy editor permission", async () => {
  current.can_edit_basics = false;
  render(detail(legacyCapabilities));
  await peopleTab();
  expect(await screen.findByRole("button", { name: "配置项目人员" })).toBeVisible();
});

it("retains selected personnel on conflict and offers an explicit project reload", async () => {
  patch.mockResolvedValue({ error: { detail: "项目版本冲突" }, response: new Response(null, { status: 409 }) });
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "配置项目人员" }));
  await choose("PA", "人员甲 · E077");
  await choose("PA", "人员乙 · E078");
  fireEvent.click(screen.getByRole("button", { name: "保存人员配置" }));
  expect(await screen.findByText(/项目版本冲突/)).toBeVisible();
  expect(screen.getByRole("dialog")).toHaveTextContent("人员甲 · E077");
  expect(screen.getByRole("dialog")).toHaveTextContent("人员乙 · E078");
  expect(screen.getByRole("button", { name: "保存人员配置" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "重新加载项目" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByRole("tab", { name: "项目人员" })).toHaveAttribute("aria-selected", "true");
});

it("closes an open personnel form when the current operation is revoked", async () => {
  const view = render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "配置项目人员" }));
  view.rerender(detail({ ...caps, operations: { "annotation.view_project": true } }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(patch).not.toHaveBeenCalled();
});

it("locks repeated saves while a personnel update is pending", async () => {
  let finish!: (value: unknown) => void;
  patch.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(detail());
  await peopleTab();
  fireEvent.click(await screen.findByRole("button", { name: "配置项目人员" }));
  await choose("PA", "人员甲 · E077");
  const save = screen.getByRole("button", { name: "保存人员配置" });
  fireEvent.click(save);
  fireEvent.click(save);
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("button", { name: /^取\s*消$/ })).toBeDisabled();
  await act(async () => finish(ok({ ...current, pa_ids: [77], version: 4 })));
});
