import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationList } from "./ApplicationList";
import type { Schema } from "./api";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: (path: string, ...args: unknown[]) =>
  path.endsWith("/applications/summary")
    ? Promise.resolve({ data: { visible: 1, pending: 0, my_drafts: 1, my_returned: 0 }, response: new Response() })
    : get(path, ...args),
} }));

const application = {
  can_edit: true, can_withdraw: true, can_review: false, can_submit: true,
  can_direct_initiate: false, can_convert_to_direct: false, todo_id: null,
  initiation_method: null, initiation: null, review_history: [], project_status: null,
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
const draftCandidate: Schema["ApplicationCandidate"] = {
  project_type: "ORDINARY", parent_id: null, row_key: "APPLICATION:9", kind: "APPLICATION", requirement_id: 3,
  requirement_code: "REQ-003", application_id: 9, project_code: null,
  project_name: "语音标注试点", customer_name: "测试客户", pm_name: "测试 PM",
  task_type: "标注", status: "EDITING", updated_at: "2026-09-24T08:00:00Z",
};
const availableRequirement: Schema["ApplicationCandidate"] = {
  project_type: "ORDINARY", parent_id: null, row_key: "REQUIREMENT:2", kind: "REQUIREMENT", requirement_id: 2,
  requirement_code: "REQ-002", application_id: null, project_code: null,
  project_name: "开放需求", customer_name: "测试客户", pm_name: "", task_type: "文本标注",
  status: "AVAILABLE",
  updated_at: "2026-09-24T09:00:00Z",
};
const ok = (data: unknown) => ({ data, response: new Response() });

beforeEach(() => {
  sessionStorage.clear();
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(
    path.endsWith("/applications/candidates")
      ? { count: 2, can_claim: true, items: [availableRequirement, draftCandidate] }
      : { count: 1, items: [application] },
  )));
});

it("offers PMO initiation without claim permission and removes its dialog when permission is revoked", async () => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.includes("/pmo/") ? { count: 0, items: [] } : { count: 0, can_claim: false, items: [] })));
  const view = render(<ApplicationList navigate={vi.fn()} canClaim={false} canPmoInitiate />);
  fireEvent.click(screen.getByRole("button", { name: "发起项目立项申请" }));
  expect(await screen.findByRole("dialog", { name: "发起立项申请" })).toBeInTheDocument();
  expect(screen.getAllByRole("button", { name: "发起项目立项申请" })).toHaveLength(1);
  view.rerender(<ApplicationList navigate={vi.fn()} canClaim canPmoInitiate={false} />);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("does not present claiming or an unlinked-account warning in the PMO initiation mode", async () => {
  render(<ApplicationList navigate={vi.fn()} canClaim canPmoInitiate />);
  await screen.findByText("开放需求");
  expect(screen.queryByText("请先关联有效内部人员。")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看并申请" })).not.toBeInTheDocument();
});

it("navigates directly to unified initiation when unified mode is enabled, and keeps legacy menu otherwise", async () => {
  const navigate = vi.fn();
  const view = render(<ApplicationList navigate={navigate} canCreateSubproject unified />);
  fireEvent.click(screen.getByRole("button", { name: "发起项目立项申请" }));
  expect(navigate).toHaveBeenCalledWith("/applications/new");
  expect(screen.queryByRole("menuitem", { name: "主项目立项" })).not.toBeInTheDocument();

  view.rerender(<ApplicationList navigate={navigate} canCreateSubproject unified={false} />);
  fireEvent.click(screen.getByRole("button", { name: "发起项目立项申请" }));
  const main = await screen.findByRole("menuitem", { name: "主项目立项" });
  expect(screen.getByRole("menuitem", { name: "子项目立项" })).toBeInTheDocument();
  fireEvent.click(main);
  expect(await screen.findByRole("dialog", { name: "选择需求" })).toBeInTheDocument();
});

it("offers the three approved application stages", async () => {
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByRole("tab", { name: "可申请的项目" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "待审核" })).toBeInTheDocument();
  expect(screen.getByRole("tab", { name: "申请通过项目" })).toBeInTheDocument();
});

it("opens the requirement picker from the application page and hides the entry without claim permission", async () => {
  const view = render(<ApplicationList navigate={vi.fn()} />);
  expect(screen.queryByRole("heading", { name: "立项申请" })).not.toBeInTheDocument();
  const searchRow = within(screen.getByRole("search"));
  expect(searchRow.getByRole("searchbox", { name: "搜索立项申请" })).toBeVisible();
  fireEvent.click(searchRow.getByRole("button", { name: "发起项目立项申请" }));
  expect(await screen.findByRole("dialog", { name: "选择需求" })).toBeInTheDocument();
  view.rerender(<ApplicationList navigate={vi.fn()} canClaim={false} />);
  expect(screen.queryByRole("button", { name: "发起项目立项申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("dialog", { name: "选择需求" })).not.toBeInTheDocument();
});

it("opens requirements and drafts from their project name without creating an application", async () => {
  const navigate = vi.fn();
  render(<ApplicationList navigate={navigate} />);
  fireEvent.click(await screen.findByRole("button", { name: "开放需求" }));
  expect(navigate).toHaveBeenLastCalledWith("/requirements/2");
  fireEvent.click(screen.getByRole("button", { name: "语音标注试点" }));
  expect(navigate).toHaveBeenLastCalledWith("/applications/9");
});

it("shows submitted applications separately from approved projects", async () => {
  const navigate = vi.fn();
  get.mockImplementation((path, config) => Promise.resolve(ok(
    path.endsWith("/applications/candidates")
      ? { count: 0, can_claim: true, items: [] }
      : config.params.query.stage === "PENDING"
        ? { count: 1, items: [{ ...application, status: "SUBMITTED", snapshot: { ...application.snapshot, project_name: "待审项目" } }] }
        : config.params.query.stage === "APPROVED"
          ? { count: 1, items: [{ ...application, id: 10, status: "APPROVED", project_id: 42, project_code: "P0042", snapshot: { ...application.snapshot, project_name: "通过项目" } }] }
          : { count: 0, items: [] },
  )));
  render(<ApplicationList navigate={navigate} />);

  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  expect(await screen.findByText("待审项目")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "待审项目" }));
  expect(navigate).toHaveBeenLastCalledWith("/applications/9");
  fireEvent.click(screen.getByRole("button", { name: "查看申请" }));
  expect(navigate).toHaveBeenCalledWith("/applications/9");

  fireEvent.click(screen.getByRole("tab", { name: "申请通过项目" }));
  expect(await screen.findByText("通过项目")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "通过项目" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/42");
  expect(screen.getByText("P0042")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看项目" }));
  expect(navigate).toHaveBeenCalledWith("/projects/42");
});

it("keeps drafts visible without exposing claimable requirements to an unlinked account", async () => {
  get.mockResolvedValue(ok({ count: 1, can_claim: false, items: [draftCandidate] }));
  render(<ApplicationList navigate={vi.fn()} canClaim={false} />);

  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
  expect(screen.getByText("请先关联有效内部人员。")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看并申请" })).not.toBeInTheDocument();
  expect(get).not.toHaveBeenCalledWith(
    "/api/v1/annotation-projects/requirements/available",
    expect.anything(),
  );
});

it("shows available requirements and own drafts with their separate actions", async () => {
  const navigate = vi.fn();
  render(<ApplicationList navigate={navigate} />);

  const draftRow = await screen.findByRole("row", { name: /语音标注试点/ });
  const availableRow = await screen.findByRole("row", { name: /开放需求/ });
  expect(draftRow.closest("table")).toContainElement(availableRow);
  expect(screen.queryByRole("heading", { name: "待完善的申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "可承接需求" })).not.toBeInTheDocument();
  expect(screen.getByText("草稿")).toBeInTheDocument();
  expect(screen.getAllByText(/2026/)).toHaveLength(2);
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: { search: "", offset: 0, limit: 20 } } }),
  );

  fireEvent.click(screen.getByRole("button", { name: "继续填写" }));
  expect(navigate).toHaveBeenCalledWith("/applications/9");
  fireEvent.click(screen.getByRole("button", { name: "查看并申请" }));
  expect(navigate).toHaveBeenCalledWith("/requirements/2");
});

it("shows an empty list", async () => {
  get.mockResolvedValue(ok({ count: 0, can_claim: true, items: [] }));
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("暂无可申请项目或待完善申请")).toBeInTheDocument();
});

it("requests the next server page", async () => {
  get.mockImplementation((_path, config) => Promise.resolve(ok({
    count: 21, can_claim: true, items: [{ ...draftCandidate,
      row_key: config.params.query.offset === 0 ? "APPLICATION:9" : "APPLICATION:10",
      application_id: config.params.query.offset === 0 ? 9 : 10,
      project_name: config.params.query.offset === 0 ? "语音标注试点" : "第二页项目",
    }],
  })));
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("语音标注试点");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: { search: "", offset: 20, limit: 20 } } }),
  ));
  expect(await screen.findByText("第二页项目")).toBeInTheDocument();
});

it("clears stale rows and offers retry when the next page fails", async () => {
  let secondPageAttempts = 0;
  let failSecondPage: ((reason?: unknown) => void) | undefined;
  get.mockImplementation((_path, config) => {
    if (config.params.query.offset === 0)
      return Promise.resolve(ok({ count: 21, can_claim: true, items: [draftCandidate] }));
    secondPageAttempts += 1;
    if (secondPageAttempts === 1)
      return new Promise((_resolve, reject) => { failSecondPage = reject; });
    return Promise.resolve(ok({ count: 21, can_claim: true, items: [{ ...draftCandidate, row_key: "APPLICATION:10", application_id: 10, project_name: "重试后的项目" }] }));
  });
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("语音标注试点");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));

  await waitFor(() => expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: { search: "", offset: 20, limit: 20 } } }),
  ));
  expect(screen.queryByText("语音标注试点")).not.toBeInTheDocument();
  await act(async () => failSecondPage?.(new Error("第二页加载失败")));
  expect(await screen.findByText("第二页加载失败")).toBeInTheDocument();
  expect(screen.queryByText("语音标注试点")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  expect(await screen.findByText("重试后的项目")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: { search: "", offset: 20, limit: 20 } } }),
  );
});

it("offers retry after a failed request", async () => {
  let attempts = 0;
  get.mockImplementation(() => {
    attempts += 1;
    return attempts === 1
      ? Promise.reject(new Error("网络中断"))
      : Promise.resolve(ok({ count: 1, can_claim: true, items: [draftCandidate] }));
  });
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("网络中断")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /重\s*试/ }));
  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
});

it("restores the submitted search after returning from detail", async () => {
  const keyword = "QA-REQ-1116-9acf471039-0";
  const navigate = vi.fn();

  const list = <PilotNavigationProvider path="/applications"><ApplicationList navigate={navigate} /></PilotNavigationProvider>;
  const view = render(list);
  fireEvent.click(screen.getByRole("tab", { name: "待审核" }));
  const input = screen.getByRole("searchbox", { name: "搜索立项申请" });
  fireEvent.change(input, { target: { value: keyword } });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: keyword, stage: "PENDING" }) } })));
  fireEvent.click(await screen.findByRole("button", { name: "语音标注试点" }));
  expect(navigate).toHaveBeenLastCalledWith("/applications/9");
  view.rerender(<PilotNavigationProvider path="/applications/9"><div /></PilotNavigationProvider>);
  get.mockClear();
  view.rerender(list);
  expect(screen.getByRole("searchbox", { name: "搜索立项申请" })).toHaveValue(keyword);
  expect(screen.getByRole("tab", { name: "待审核" })).toHaveAttribute("aria-selected", "true");
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: keyword, stage: "PENDING" }) } })));
});

it("persists per-tab pagination across detail return and clears search and pages with 清除条件", async () => {
  get.mockImplementation((path: string, config: { params: { query: { offset: number } } }) => Promise.resolve(ok(
    path.endsWith("/applications/candidates")
      ? { count: 25, can_claim: true, items: [{ ...draftCandidate, project_name: config.params.query.offset ? "第二页候选" : "第一页候选" }] }
      : { count: 1, items: [application] },
  )));
  const renderList = () => (
    <PilotNavigationProvider path="/applications" userId={7}>
      <ApplicationList navigate={vi.fn()} />
    </PilotNavigationProvider>
  );
  const view = render(renderList());
  await screen.findByText("第一页候选");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await screen.findByText("第二页候选");

  view.unmount();
  get.mockClear();
  render(renderList());
  await screen.findByText("第二页候选");
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: expect.objectContaining({ offset: 20 }) } }));

  const input = screen.getByRole("searchbox", { name: "搜索立项申请" });
  fireEvent.change(input, { target: { value: "试点" } });
  fireEvent.keyDown(input, { key: "Enter", keyCode: 13 });
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: "试点", offset: 0 }) } })));

  fireEvent.click(screen.getByRole("button", { name: "清除条件" }));
  expect(screen.getByRole("searchbox", { name: "搜索立项申请" })).toHaveValue("");
  await waitFor(() => expect(get).toHaveBeenLastCalledWith("/api/v1/annotation-projects/applications/candidates",
    expect.objectContaining({ params: { query: expect.objectContaining({ search: "", offset: 0 }) } })));
});
