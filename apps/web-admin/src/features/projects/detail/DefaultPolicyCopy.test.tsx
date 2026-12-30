import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { Schema } from "../api";
import { DefaultPolicyCopy } from "./DefaultPolicyCopy";

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../../shared/api/client", () => ({
  erpApi: { GET: get, PUT: put }, AUTH_EXPIRED_EVENT: "erp:auth-expired",
}));

const actions: Schema["ProjectMemberAction"][] = [
  { key: "project_read", label: "项目资料", kind: "read", delegable: true, pa_allowed: true, qa_allowed: true },
  { key: "weekly_read", label: "查看周报", kind: "read", delegable: true, pa_allowed: true, qa_allowed: true },
  { key: "management_link", label: "维护管理文档链接", kind: "write", delegable: true, pa_allowed: true, qa_allowed: true },
  { key: "cost", label: "成本", kind: "amount", delegable: false, pa_allowed: true, qa_allowed: true },
  { key: "quote", label: "报价", kind: "amount", delegable: true, pa_allowed: true, qa_allowed: true },
];
const projects = { count: 3, items: [
  { project_id: 27, project_name: "来源甲", project_code: "A", pm_id: 7 },
  { project_id: 32, project_name: "当前项目", project_code: "B", pm_id: 7 },
  { project_id: 69, project_name: "其他人的项目", project_code: "C", pm_id: 8 },
] };
const source = {
  defaults: { PA: ["project_read", "weekly_read", "trial_pass", "management_link", "cost", "quote"], QA: ["weekly_read", "quote", "management_link", "trial_fail"] },
  members: [{ person_id: 901, overrides: { cost: true, weekly_read: false } }],
};

async function chooseSource() {
  fireEvent.click(screen.getByRole("button", { name: "复制默认" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "来源项目" }));
  fireEvent.click(await screen.findByText("A · 来源甲"));
}

it("copies only role defaults permitted in the target, from an explicitly selected owned project", async () => {
  const onCopy = vi.fn();
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/projects") ? projects : source, response: new Response() }));
  const view = render(<DefaultPolicyCopy projectId={32} pmId={7} actions={actions} onCopy={onCopy} />);
  expect(get).not.toHaveBeenCalled();
  await chooseSource();
  expect(get).toHaveBeenCalledWith(expect.stringMatching(/\/projects$/), expect.objectContaining({
    params: { query: { pm_id: 7, search: "", offset: 0, limit: 20 } },
  }));
  expect(screen.queryByText(/当前项目|其他人的项目/)).not.toBeInTheDocument();
  expect(onCopy).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: /套\s*用/ }));
  await waitFor(() => expect(onCopy).toHaveBeenCalledWith({
    PA: ["project_read", "weekly_read", "management_link", "quote"], QA: ["project_read", "weekly_read", "management_link", "quote"],
  }));
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/member-permissions"), expect.objectContaining({ params: { path: { project_id: 27 } } }));
  expect(put).not.toHaveBeenCalled();
  view.unmount();
});

it("discards a source response when the target project changes during the request", async () => {
  const onCopy = vi.fn();
  let finish: () => void = () => { throw new Error("请求尚未发出"); };
  get.mockImplementation((path: string) => path.endsWith("/projects")
    ? Promise.resolve({ data: projects, response: new Response() })
    : new Promise(resolve => { finish = () => resolve({ data: source, response: new Response() }); }));
  const view = render(<DefaultPolicyCopy projectId={32} pmId={7} actions={actions} onCopy={onCopy} />);
  await chooseSource();
  fireEvent.click(screen.getByRole("button", { name: /套\s*用/ }));
  view.rerender(<DefaultPolicyCopy projectId={40} pmId={7} actions={actions} onCopy={onCopy} />);
  await act(async () => finish());
  expect(onCopy).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "复制默认" })).toBeEnabled();
});
