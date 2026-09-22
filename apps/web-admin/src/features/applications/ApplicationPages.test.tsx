import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationListPage } from "./ApplicationListPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
}));

beforeEach(() => {
  vi.resetAllMocks();
});

function application(id: number, projectName: string) {
  return {
    id,
    requirement_id: 3,
    requirement_name: "语音需求",
    responsible_pm_id: 9,
    responsible_pm_name: "张三",
    responsible_pm_employee_no: "E009",
    applicant_display_name: "张三",
    status: "SUBMITTED" as const,
    version: 4,
    snapshot: { project_name: projectName, purpose: "客户验证" },
    project_id: null,
    project_code: null,
    review: null,
    submitted_at: "2026-09-22T02:00:00Z",
    created_at: "2026-09-22T01:00:00Z",
    updated_at: "2026-09-22T02:00:00Z",
  };
}

function ok(items: ReturnType<typeof application>[], count = items.length) {
  return {
    data: { count, items },
    response: new Response(),
  };
}

it("loads the PMO queue with a server-side submitted filter", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [application(7, "语音试标")],
    },
    response: new Response(),
  });

  render(<ApplicationListPage manageAll navigate={vi.fn()} />);

  expect(await screen.findByText("语音试标")).toBeInTheDocument();
  expect(screen.getByText("张三 · E009")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: "SUBMITTED" }) },
    }),
  );
});

it("loads the PM queue without a status filter and navigates from a row", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue(ok([application(7, "语音试标")]));

  render(<ApplicationListPage manageAll={false} navigate={navigate} />);

  fireEvent.click(await screen.findByText("语音试标"));
  expect(navigate).toHaveBeenCalledWith("/applications/7");
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: { search: "", offset: 0, limit: 20 } },
    }),
  );
});

it("invalidates rows across query transitions and ignores an obsolete late response", async () => {
  const resolvers: ((value: ReturnType<typeof ok>) => void)[] = [];
  const navigate = vi.fn();
  get.mockImplementation(
    () =>
      new Promise<ReturnType<typeof ok>>((resolve) => {
        resolvers.push(resolve);
      }),
  );
  render(<ApplicationListPage manageAll={false} navigate={navigate} />);
  await waitFor(() => expect(resolvers).toHaveLength(1));
  await act(async () => resolvers[0](ok([application(1, "初始申请")], 21)));
  expect(await screen.findByText("初始申请")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  expect(screen.queryByText("初始申请")).not.toBeInTheDocument();
  expect(navigate).not.toHaveBeenCalled();
  await waitFor(() => expect(resolvers).toHaveLength(2));
  await act(async () => resolvers[1](ok([application(2, "待审核申请")], 21)));
  expect(await screen.findByText("待审核申请")).toBeInTheDocument();

  const search = screen.getByLabelText("搜索申请");
  fireEvent.change(search, { target: { value: "客户语音" } });
  fireEvent.keyDown(search, { key: "Enter", code: "Enter" });
  expect(screen.queryByText("待审核申请")).not.toBeInTheDocument();
  await waitFor(() => expect(resolvers).toHaveLength(3));
  await act(async () => resolvers[2](ok([application(3, "搜索结果")], 21)));
  expect(await screen.findByText("搜索结果")).toBeInTheDocument();

  fireEvent.click(screen.getByTitle("Next Page"));
  expect(screen.queryByText("搜索结果")).not.toBeInTheDocument();
  await waitFor(() => expect(resolvers).toHaveLength(4));
  expect(get.mock.calls[3][1]).toEqual(
    expect.objectContaining({
      params: {
        query: expect.objectContaining({ offset: 20, search: "客户语音" }),
      },
    }),
  );

  fireEvent.click(screen.getByRole("tab", { name: "已通过" }));
  await waitFor(() => expect(resolvers).toHaveLength(5));
  await act(async () => resolvers[4](ok([application(5, "当前结果")])));
  expect(await screen.findByText("当前结果")).toBeInTheDocument();

  await act(async () => resolvers[3](ok([application(4, "过时结果")])));
  expect(screen.getByText("当前结果")).toBeInTheDocument();
  expect(screen.queryByText("过时结果")).not.toBeInTheDocument();
});
