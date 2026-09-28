import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationList } from "./ApplicationList";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

const application = {
  id: 9,
  requirement_id: 2,
  responsible_pm_id: 7,
  status: "EDITING",
  version: 1,
  snapshot: { project_name: "语音标注试点", customer_name: "测试客户", pm_name: "测试 PM", task_type: "标注" },
  project_id: null,
  project_code: null,
  review: null,
  created_at: "2026-09-24T08:00:00Z",
  updated_at: "2026-09-24T08:00:00Z",
};
const availableRequirement = {
  id: 2,
  name: "开放需求",
  customer_id: 3,
  business_type: "文本标注",
  confidentiality_level: "",
  status: "AVAILABLE",
  version: 2,
};
const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith("/requirements/available")
      ? { count: 1, items: [availableRequirement] }
      : { count: 1, items: [application] },
  )));
});

it("offers the three approved application stages", async () => {
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByRole("tab", { name: "可申请的项目" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "待审核" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "申请通过项目" })).toBeInTheDocument();
});

it("shows submitted applications separately from approved projects", async () => {
  const navigate = vi.fn();
  get.mockImplementation((path, config) => Promise.resolve(ok(
    path.endsWith("/requirements/available")
      ? { count: 0, items: [] }
      : config.params.query.stage === "PENDING"
        ? { count: 1, items: [{ ...application, status: "SUBMITTED", snapshot: { ...application.snapshot, project_name: "待审项目" } }] }
        : config.params.query.stage === "APPROVED"
          ? { count: 1, items: [{ ...application, id: 10, status: "APPROVED", project_id: 42, project_code: "P0042", snapshot: { ...application.snapshot, project_name: "通过项目" } }] }
          : { count: 0, items: [] },
  )));
  render(<ApplicationList navigate={navigate} />);

  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  expect(await screen.findByText("待审项目")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看申请" }));
  expect(navigate).toHaveBeenCalledWith("/applications/9");

  fireEvent.click(screen.getByRole("tab", { name: "申请通过项目" }));
  expect(await screen.findByText("通过项目")).toBeInTheDocument();
  expect(screen.getByText("P0042")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看项目" }));
  expect(navigate).toHaveBeenCalledWith("/projects/42");
});

it("keeps drafts visible without exposing claimable requirements to an unlinked account", async () => {
  render(<ApplicationList navigate={vi.fn()} canClaim={false} />);

  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
  expect(screen.getByText("当前账号尚未关联有效内部人员，关联后才能发起申请。")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/available",
    expect.anything(),
  );
});

it("shows available requirements and own drafts with their separate actions", async () => {
  const navigate = vi.fn();
  render(<ApplicationList navigate={navigate} />);

  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
  expect(await screen.findByText("开放需求")).toBeInTheDocument();
  expect(screen.getByText("草稿")).toBeInTheDocument();
  expect(screen.getByText(/2026/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { stage: "ACTIONABLE", search: "", offset: 0, limit: 20 } } }),
  );

  fireEvent.click(screen.getByRole("button", { name: "继续填写" }));
  expect(navigate).toHaveBeenCalledWith("/applications/9");
  fireEvent.click(screen.getByRole("button", { name: "查看并申请" }));
  expect(navigate).toHaveBeenCalledWith("/requirements/2");
});

it("shows an empty list", async () => {
  get.mockResolvedValue(ok({ count: 0, items: [] }));
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("暂无待完善申请")).toBeInTheDocument();
  expect(await screen.findByText("暂无可申请的需求")).toBeInTheDocument();
});

it("requests the next server page", async () => {
  get.mockImplementation((path, config) => Promise.resolve(ok(
    path.endsWith("/requirements/available")
      ? { count: 0, items: [] }
      : { count: 21, items: [{ ...application, id: config.params.query.offset === 0 ? 9 : 10, snapshot: { ...application.snapshot, project_name: config.params.query.offset === 0 ? "语音标注试点" : "第二页项目" } }] },
  )));
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("语音标注试点");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { stage: "ACTIONABLE", search: "", offset: 20, limit: 20 } } }),
  ));
  expect(await screen.findByText("第二页项目")).toBeInTheDocument();
});

it("clears stale rows and offers retry when the next page fails", async () => {
  let secondPageAttempts = 0;
  let failSecondPage: ((reason?: unknown) => void) | undefined;
  get.mockImplementation((path, config) => {
    if (path.endsWith("/requirements/available"))
      return Promise.resolve(ok({ count: 0, items: [] }));
    if (config.params.query.offset === 0)
      return Promise.resolve(ok({ count: 21, items: [application] }));
    secondPageAttempts += 1;
    if (secondPageAttempts === 1)
      return new Promise((_resolve, reject) => { failSecondPage = reject; });
    return Promise.resolve(ok({ count: 21, items: [{ ...application, id: 10, snapshot: { ...application.snapshot, project_name: "重试后的项目" } }] }));
  });
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("语音标注试点");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));

  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { stage: "ACTIONABLE", search: "", offset: 20, limit: 20 } } }),
  ));
  expect(screen.queryByText("语音标注试点")).not.toBeInTheDocument();
  await act(async () => failSecondPage?.(new Error("第二页加载失败")));
  expect(await screen.findByText("第二页加载失败")).toBeInTheDocument();
  expect(screen.queryByText("语音标注试点")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  expect(await screen.findByText("重试后的项目")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { stage: "ACTIONABLE", search: "", offset: 20, limit: 20 } } }),
  );
});

it("offers retry after a failed request", async () => {
  let attempts = 0;
  get.mockImplementation((path) => {
    if (path.endsWith("/requirements/available"))
      return Promise.resolve(ok({ count: 0, items: [] }));
    attempts += 1;
    return attempts === 1
      ? Promise.reject(new Error("网络中断"))
      : Promise.resolve(ok({ count: 1, items: [application] }));
  });
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("网络中断")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
});
