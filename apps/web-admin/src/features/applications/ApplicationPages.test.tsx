import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { Modal } from "antd";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationDetailPage } from "./ApplicationDetailPage";
import { ApplicationListPage } from "./ApplicationListPage";

const { get, patch, post } = vi.hoisted(() => ({
  get: vi.fn(),
  patch: vi.fn(),
  post: vi.fn(),
}));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, PATCH: patch, POST: post },
}));

beforeEach(() => {
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

function application(
  id: number,
  projectName: string,
  status: "SUBMITTED" | "EDITING" | "RETURNED" = "SUBMITTED",
) {
  return {
    id,
    requirement_id: 3,
    requirement_name: "语音需求",
    responsible_pm_id: 9,
    responsible_pm_name: "张三",
    responsible_pm_employee_no: "E009",
    applicant_display_name: "张三",
    status,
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

const submittedApplication = application(7, "语音试标");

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

it("opens the role-specific application action without triggering the row twice", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue(ok([application(7, "语音试标")]));
  const view = render(<ApplicationListPage manageAll navigate={navigate} />);

  fireEvent.click(await screen.findByRole("button", { name: "审核" }));
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(navigate).toHaveBeenCalledWith("/applications/7");
  view.unmount();

  get.mockResolvedValue(ok([application(8, "退回草稿", "RETURNED")]));
  render(<ApplicationListPage manageAll={false} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "继续处理" }));
  expect(navigate).toHaveBeenLastCalledWith("/applications/8");
});

it("requires a return reason and sends the current application version", async () => {
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  post.mockResolvedValue({
    data: { ...submittedApplication, status: "RETURNED", version: 5 },
    response: new Response(),
  });
  render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "退回申请" }));
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  expect(await screen.findByText("请填写退回原因")).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText("退回原因"), {
    target: { value: "请补充试标范围" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/applications/{application_id}/review",
      expect.objectContaining({
        body: {
          version: 4,
          decision: "RETURN",
          reason: "请补充试标范围",
        },
      }),
    ),
  );
});

it("renders the projected application details and stored review result", async () => {
  get.mockResolvedValue({
    data: {
      ...submittedApplication,
      status: "RETURNED",
      project_code: "P-0007",
      review: { decision: "RETURNED", reason: "请补充试标范围" },
    },
    response: new Response(),
  });

  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);

  expect(await screen.findByText("语音需求")).toBeInTheDocument();
  expect(screen.getByText("张三 · E009")).toBeInTheDocument();
  expect(screen.getByText("P-0007")).toBeInTheDocument();
  expect(screen.getByText("退回 · 请补充试标范围")).toBeInTheDocument();
});

it("does not show review actions to a PM", async () => {
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });

  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);

  expect(
    await screen.findByRole("heading", { name: "语音试标" }),
  ).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "通过申请" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "退回申请" }),
  ).not.toBeInTheDocument();
});

it("does not let PMO edit, submit, or withdraw an application", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  render(<ApplicationDetailPage id={7} manageAll navigate={navigate} />);

  expect(await screen.findByRole("button", { name: "通过申请" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回立项审核" }));
  expect(navigate).toHaveBeenCalledWith("/applications");
  expect(screen.queryByRole("button", { name: "编辑申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交审核" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "撤回申请" })).not.toBeInTheDocument();
});

it("confirms approval and opens the created project", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  post.mockResolvedValue({
    data: {
      ...submittedApplication,
      status: "CREATED",
      version: 5,
      project_id: 12,
      project_code: "P-0012",
    },
    response: new Response(),
  });
  render(<ApplicationDetailPage id={7} manageAll navigate={navigate} />);

  fireEvent.click(await screen.findByRole("button", { name: "通过申请" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看项目" }));

  expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/review",
    expect.objectContaining({
      body: { version: 4, decision: "APPROVE", reason: "" },
    }),
  );
  expect(navigate).toHaveBeenCalledWith("/projects/12");
});

it("destroys an obsolete approval confirmation and ignores its callback", async () => {
  const confirm = vi.spyOn(Modal, "confirm");
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  const view = render(
    <ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />,
  );

  fireEvent.click(await screen.findByRole("button", { name: "通过申请" }));
  expect(
    await screen.findByRole("button", { name: "确认通过" }),
  ).toBeInTheDocument();
  const obsoleteOnOk = confirm.mock.calls[0]?.[0].onOk;
  expect(obsoleteOnOk).toBeTypeOf("function");

  view.rerender(
    <ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />,
  );
  await act(async () => {
    await obsoleteOnOk?.();
  });

  expect(post).not.toHaveBeenCalled();
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "确认通过" }),
    ).not.toBeInTheDocument(),
  );
});

it("keeps the return form and reason after a conflict", async () => {
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  post.mockResolvedValue({
    error: { detail: "申请版本已变化" },
    response: new Response(null, { status: 409 }),
  });
  render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "退回申请" }));
  fireEvent.change(screen.getByLabelText("退回原因"), {
    target: { value: "请补充试标范围" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认退回" }));

  expect(
    await screen.findByDisplayValue("请补充试标范围"),
  ).toBeInTheDocument();
  expect(await screen.findByText(/数据已更新/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认退回" })).toBeInTheDocument();
});

it("keeps PM edits after an update conflict", async () => {
  const returnedApplication = {
    ...submittedApplication,
    status: "RETURNED" as const,
  };
  get.mockResolvedValue({ data: returnedApplication, response: new Response() });
  patch.mockResolvedValue({
    error: { detail: "申请版本已变化" },
    response: new Response(null, { status: 409 }),
  });
  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "编辑申请" }));
  fireEvent.change(screen.getByLabelText("项目名称"), {
    target: { value: "语音试标（补充）" },
  });
  fireEvent.click(screen.getByRole("button", { name: "保存申请" }));

  expect(await screen.findByDisplayValue("语音试标（补充）")).toBeInTheDocument();
  expect(await screen.findByText(/数据已更新/)).toBeInTheDocument();
  expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({
      body: {
        project_name: "语音试标（补充）",
        purpose: "客户验证",
        version: 4,
      },
    }),
  );
});

it("clears the application snapshot after a denied review", async () => {
  get.mockResolvedValue({ data: submittedApplication, response: new Response() });
  post.mockResolvedValue({
    error: { detail: "无权审核" },
    response: new Response(null, { status: 403 }),
  });
  render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);

  expect(
    await screen.findByRole("heading", { name: "语音试标" }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "通过申请" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));

  expect(
    await screen.findByText("当前无权访问或记录不存在，已清除页面资料。"),
  ).toBeInTheDocument();
  expect(screen.queryByText("语音试标")).not.toBeInTheDocument();
});
