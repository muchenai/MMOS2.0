import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ProjectDetailOverview } from "./ProjectDetailOverview";
import { projectFixture } from "../../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../permissions";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../../shared/api/client", () => ({ erpApi: { GET: get } }));

const child = { project_id: 70, project_code: "SUB-70", project_name: "关联子项目完整名称", pm_name: "王经理", status: "PAUSED", started_on: "2026-11-01" };
function Overview({ navigate = vi.fn(), onDenied = vi.fn(), childProject = false }: { navigate?: (path: string) => void; onDenied?: (error: Error) => void; childProject?: boolean }) {
  return <ProjectDetailOverview project={{ ...projectFixture, project_id: 42, project_type: childProject ? "SUBPROJECT" : "ORDINARY" }} navigate={navigate} onDenied={onDenied} onChanged={vi.fn()} onCategoryChange={vi.fn()} manageAll={false} />;
}

it("shows authorized child rows in basic information and pages before navigating", async () => {
  get.mockImplementation(async (path: string, request: { params: { query?: { offset: number } } }) => ({ data: path.endsWith("/children") ? { count: 21, items: [{ ...child, project_id: request.params.query?.offset ? 90 : 70, project_name: request.params.query?.offset ? "末页子项目" : child.project_name }] } : {}, response: new Response() }));
  const navigate = vi.fn();
  render(<Overview navigate={navigate} />);
  const list = await screen.findByRole("region", { name: "关联子项目" });
  expect(await within(list).findByText(child.project_name)).toBeInTheDocument();
  expect(within(list).getByText("王经理")).toBeInTheDocument();
  expect(within(list).getByText("2026-11-01")).toBeInTheDocument();
  expect(within(list).getByText(/21/)).toBeInTheDocument();
  fireEvent.click(within(list).getByRole("button", { name: "下一页子项目" }));
  expect(await within(list).findByText("末页子项目")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/children", expect.objectContaining({ params: { path: { project_id: 42 }, query: { offset: 20, limit: 20 } } }));
  fireEvent.click(within(list).getByRole("button", { name: "查看" }));
  expect(navigate).toHaveBeenCalledWith("/projects/90");
});

it("clears previously visible children after permission denial", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/children") ? { count: 1, items: [child] } : {}, response: new Response() }));
  const deny = vi.fn();
  render(<Overview onDenied={deny} />);
  await screen.findByText(child.project_name);
  get.mockImplementation(async (path: string) => path.endsWith("/children") ? { error: { detail: "无权限" }, response: new Response(null, { status: 403 }) } : { data: {}, response: new Response() });
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText(child.project_name)).not.toBeInTheDocument());
  await waitFor(() => expect(deny).toHaveBeenCalled());
});

it("shows the empty state and does not request descendants for a subproject", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  const view = render(<Overview />);
  expect(await screen.findByText("暂无可查看的子项目")).toBeInTheDocument();
  view.unmount();
  get.mockClear();
  render(<Overview childProject />);
  expect(screen.queryByRole("region", { name: "关联子项目" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/children"))).toBe(false);
});

it.each([10, null])("links back to the real parent only when its authorized id is present (%s)", (parentId) => {
  const navigate = vi.fn();
  const parent = { project_id: parentId, project_code: "MAIN-10", project_name: "实际主项目" };
  render(<ProjectDetailOverview project={{ ...projectFixture, project_type: "SUBPROJECT", parent }} navigate={navigate} onDenied={vi.fn()} onChanged={vi.fn()} onCategoryChange={vi.fn()} manageAll={false} />);
  if (parentId) {
    fireEvent.click(screen.getByRole("button", { name: "MAIN-10 · 实际主项目" }));
    expect(navigate).toHaveBeenCalledWith("/projects/10");
  } else {
    expect(screen.getByText("MAIN-10 · 实际主项目")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "MAIN-10 · 实际主项目" })).not.toBeInTheDocument();
    expect(navigate).not.toHaveBeenCalled();
  }
});
