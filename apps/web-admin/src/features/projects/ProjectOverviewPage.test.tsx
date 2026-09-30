import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectOverviewPage } from "./ProjectOverviewPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

beforeEach(() => {
  get.mockReset();
  get.mockImplementation(async (path: string, options?: { params?: { query?: { stage?: string; status?: string } } }) => {
    if (path.endsWith("overview-summary"))
      return { data: { projects: 1, applications: 1, trials: 1, quotations: 0, operating: 0, accepting: 0 }, response: new Response() };
    if (path.endsWith("projects/overview")) {
      const rows = [{
        row_key: "project:8", kind: "PROJECT", project_id: 8, application_id: null,
        project_code: "PRJ-008", project_name: "测试标注项目",
        customer_name: "客户甲", pm_name: "李经理", status: "TRIAL",
      }, {
        row_key: "application:11", kind: "APPLICATION", project_id: null, application_id: 11,
        project_code: null, project_name: "待审申请项目",
        customer_name: "客户甲", pm_name: "李经理", status: "SUBMITTED",
      }];
      const stage = options?.params?.query?.stage;
      const staged = stage === "applications" ? rows.slice(1) : stage === "TRIAL" ? rows.slice(0, 1) : rows;
      const status = options?.params?.query?.status;
      const items = status ? staged.filter((row) => row.status === status) : staged;
      return { data: { count: items.length, items }, response: new Response() };
    }
    throw new Error(`Unexpected overview request: ${path}`);
  });
});

it("shows permission-scoped phase counts and navigates to real project details without demo identity", async () => {
  const navigate = vi.fn();
  render(<ProjectOverviewPage navigate={navigate} />);
  await screen.findByText("测试标注项目");
  await screen.findByText("待审申请项目");

  expect(screen.getByRole("heading", { name: "项目总览" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "全部 2" })).toBeInTheDocument();
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.queryByRole("heading", { name: "待审核立项申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "已创建项目" })).not.toBeInTheDocument();
  expect(screen.getByRole("tab", { name: /立项申请（待审核）/ })).toBeInTheDocument();
  expect(screen.getByText("PRJ-008")).toBeInTheDocument();
  expect(screen.getAllByText("暂未接入").length).toBeGreaterThan(0);
  expect(screen.queryByText("演示身份")).not.toBeInTheDocument();
  const projectRow = screen.getByText("测试标注项目").closest("tr");
  expect(projectRow).not.toBeNull();
  fireEvent.click(within(projectRow!).getByRole("button", { name: "详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/8");
  const applicationRow = screen.getByText("待审申请项目").closest("tr");
  fireEvent.click(within(applicationRow!).getByRole("button", { name: "详情" }));
  expect(navigate).toHaveBeenCalledWith("/applications/11");
});

it("combines stage and status filters and resets status when changing stage", async () => {
  render(<ProjectOverviewPage navigate={vi.fn()} />);
  await screen.findByText("测试标注项目");
  fireEvent.click(screen.getByRole("tab", { name: /试标/ }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/overview",
    expect.objectContaining({ params: { query: expect.objectContaining({ stage: "TRIAL" }) } }),
  ));
  expect(screen.queryByRole("button", { name: "我承接的项目" })).not.toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目状态" }));
  fireEvent.click(await screen.findByTitle("试标中"));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/overview",
    expect.objectContaining({ params: { query: expect.objectContaining({ stage: "TRIAL", status: "TRIAL", offset: 0 }) } }),
  ));
  await waitFor(() => expect(screen.queryByText("待审申请项目")).not.toBeInTheDocument());
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目阶段" }));
  fireEvent.click(await screen.findByTitle("立项申请（待审核）"));
  expect(await screen.findByText("待审申请项目")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText("测试标注项目")).not.toBeInTheDocument());
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/projects/overview",
    expect.objectContaining({ params: { query: expect.objectContaining({ stage: "applications", status: undefined, offset: 0 }) } }),
  );
});

it("filters pending applications in the same table and does not invent a project number", async () => {
  render(<ProjectOverviewPage navigate={vi.fn()} />);
  await screen.findByText("测试标注项目");
  fireEvent.click(screen.getByRole("tab", { name: /立项申请（待审核）/ }));
  await waitFor(() => expect(screen.queryByText("测试标注项目")).not.toBeInTheDocument());
  expect(await screen.findByText("待审申请项目")).toBeInTheDocument();
  expect(screen.getAllByRole("table")).toHaveLength(1);
  expect(screen.queryByText("PRJ-008")).not.toBeInTheDocument();
});
