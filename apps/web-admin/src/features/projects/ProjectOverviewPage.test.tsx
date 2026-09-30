import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectOverviewPage } from "./ProjectOverviewPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  get.mockReset();
  get.mockImplementation(async (path: string, options?: { params?: { query?: { stage?: string; pm_id?: number } } }) => {
    if (path.endsWith("overview-summary"))
      return { data: { projects: 1, applications: 1, trials: 1, quotations: 0, operating: 0, accepting: 0 }, response: new Response() };
    if (path.endsWith("applications"))
      return { data: { count: 1, items: [{
        id: 11,
        project_code: null,
        project_id: null,
        responsible_pm_id: 9,
        status: "SUBMITTED",
        snapshot: { project_name: "待审申请项目", customer_name: "客户甲", pm_name: "李经理" },
        updated_at: "2026-09-29T01:00:00Z",
        can_review: false,
        todo_id: null,
      }] }, response: new Response() };
    const visible = !options?.params?.query?.stage || options.params.query.stage === "TRIAL";
    return {
      data: {
        count: visible ? 1 : 0,
        items: visible ? [{
          project_id: 8,
          project_code: "PRJ-008",
          project_name: "测试标注项目",
          customer_name: "客户甲",
          pm_name: "李经理",
          status: "TRIAL",
        }] : [],
      },
      response: new Response(),
    };
  });
});

it("shows permission-scoped phase counts and navigates to real project details without demo identity", async () => {
  const navigate = vi.fn();
  render(<ProjectOverviewPage navigate={navigate} personId={9} />);
  await screen.findByText("测试标注项目");
  await screen.findByText("待审申请项目");

  expect(screen.getByRole("heading", { name: "项目总览" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "全部 2" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /立项申请（待审核）/ })).toBeInTheDocument();
  expect(screen.getByText("PRJ-008")).toBeInTheDocument();
  expect(screen.getAllByText("暂未接入").length).toBeGreaterThan(0);
  expect(screen.queryByText("演示身份")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/8");
});

it("filters a stage on the server and scopes mine by the current person", async () => {
  render(<ProjectOverviewPage navigate={vi.fn()} personId={9} />);
  await screen.findByText("测试标注项目");
  fireEvent.click(screen.getByRole("tab", { name: /试标/ }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ stage: "TRIAL" }) } }),
  ));
  fireEvent.click(screen.getByRole("button", { name: "我承接的项目" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({ params: { query: expect.objectContaining({ pm_id: 9 }) } }),
  ));
});
