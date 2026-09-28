import { Suspense } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppRoutes } from "../../app/AppRoutes";
import type { Capabilities } from "./api";
import { TrialDetail, TrialsList } from "./TrialsPage";

const { get, post, patch } = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  patch: vi.fn(),
}));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post, PATCH: patch },
}));

const ok = (data: unknown) => ({ data, response: new Response() });
const trialItem = {
  trial_id: 8,
  project_id: 12,
  project_code: "AC202609240012",
  project_name: "合成试标项目",
  status: "IN_PROGRESS",
  project_status: "TRIAL",
  result: "",
  started_at: "2026-09-24T08:00:00Z",
  updated_at: "2026-09-24T09:00:00Z",
};
const trial = {
  trial_id: 8,
  project_id: 12,
  status: "FAILED",
  project_status: "ENDED",
  can_record_result: false,
  can_start_retrospective: false,
  can_complete_retrospective: false,
  result: "FAILURE",
  started_at: "2026-09-24T08:00:00Z",
  first_result_at: "2026-09-24T09:00:00Z",
  retrospective_completed_at: "2026-09-24T10:00:00Z",
  failure_reason: "准确率不足",
  lessons_learned: "先核对样本难度",
  improvement_actions: "扩充训练样本",
  material_url: "https://example.com/trial-report",
  version: 2,
  revisions: [
    {
      revision: 1,
      result: "SUCCESS",
      failure_reason: "",
      lessons_learned: "",
      improvement_actions: "",
      material_url: "",
      is_correction: false,
      reason: "首次登记",
      recorded_by_id: 7,
      recorded_at: "2026-09-24T09:00:00Z",
    },
    {
      revision: 2,
      result: "FAILURE",
      failure_reason: "准确率不足",
      lessons_learned: "先核对样本难度",
      improvement_actions: "扩充训练样本",
      material_url: "https://example.com/trial-report",
      is_correction: true,
      reason: "复核后更正",
      recorded_by_id: 8,
      recorded_at: "2026-09-24T09:30:00Z",
    },
  ],
};
const capabilities: Capabilities = {
  can_direct_create_project: false,
  can_view_projects: true,
  can_edit_projects: false,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 7,
};

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue(ok({ count: 1, items: [trialItem] }));
});

it("shows a scoped trial row and opens its project trial detail", async () => {
  const navigate = vi.fn();
  render(<TrialsList navigate={navigate} />);

  expect(await screen.findByText("合成试标项目")).toBeInTheDocument();
  expect(screen.getAllByText("试标中")).toHaveLength(2);
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  );
  fireEvent.click(screen.getByRole("button", { name: "合成试标项目" }));
  expect(navigate).toHaveBeenCalledWith("/trials/12");
});

it.each(["/trials", "/trials/12"])("routes %s through the business pages", async (path) => {
  get.mockImplementation((url: string) =>
    Promise.resolve(ok(url.endsWith("/trial") ? trial : { count: 1, items: [trialItem] })),
  );
  render(
    <Suspense fallback="加载中">
      <AppRoutes
        path={path}
        user={{ id: 7, display_name: "张三", employee_no: "E007", permissions: [] }}
        capabilities={capabilities}
        capabilitiesFailed={false}
        canReadAudit={false}
        navigate={vi.fn()}
      />
    </Suspense>,
  );

  if (path === "/trials")
    expect(await screen.findByText("合成试标项目")).toBeInTheDocument();
  else
    expect(await screen.findByText("复核后更正")).toBeInTheDocument();
});

it("requests the next server page", async () => {
  get.mockImplementation((_path, config) =>
    Promise.resolve(ok({
      count: 21,
      items: [{ ...trialItem, project_id: config.params.query.offset === 0 ? 12 : 13 }],
    })),
  );
  render(<TrialsList navigate={vi.fn()} />);

  await screen.findByText("12");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  expect(await screen.findByText("13")).toBeInTheDocument();
});

it("clears old rows while a denied page is loading", async () => {
  let rejectPage: ((reason?: unknown) => void) | undefined;
  get.mockImplementation((_path, config) =>
    config.params.query.offset === 0
      ? Promise.resolve(ok({ count: 21, items: [trialItem] }))
      : new Promise((_resolve, reject) => { rejectPage = reject; }),
  );
  render(<TrialsList navigate={vi.fn()} />);

  await screen.findByText("合成试标项目");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  expect(screen.queryByText("合成试标项目")).not.toBeInTheDocument();
  await act(async () => rejectPage?.(new Error("试标列表不可访问")));
  expect(await screen.findByText("试标列表不可访问")).toBeInTheDocument();
  expect(screen.queryByText("合成试标项目")).not.toBeInTheDocument();
});

it("shows only the project trial GET detail and its revision history", async () => {
  get.mockResolvedValue(ok(trial));
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  expect(await screen.findByText("复核后更正")).toBeInTheDocument();
  expect(screen.getAllByText("扩充训练样本")).toHaveLength(2);
  expect(screen.getByText("试标失败")).toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects/{project_id}/trial",
    expect.objectContaining({ params: { path: { project_id: 12 } } }),
  );
  for (const name of ["登记结果", "更正结果", "提交复盘", "复盘确认"])
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  expect(patch).not.toHaveBeenCalled();
});

it("lets PMO start the retrospective and then finish the failed project", async () => {
  const failed = { ...trial, status: "RETROSPECTIVE", project_status: "TRIAL_FAILED",
    retrospective_completed_at: null, can_start_retrospective: true, version: 2 };
  const reviewing = { ...failed, project_status: "RETROSPECTIVE",
    can_start_retrospective: false, can_complete_retrospective: true, version: 3 };
  get.mockResolvedValueOnce(ok(failed)).mockResolvedValueOnce(ok(reviewing)).mockResolvedValue(ok(trial));
  post.mockResolvedValue(ok(reviewing));
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "进入复盘" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/retrospective/start",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: { version: 2 } }),
  ));
  fireEvent.click(await screen.findByRole("button", { name: "确认复盘完成并结束项目" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认结束" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: { version: 3 } }),
  ));
});

it("records a failure only after PM fills the retrospective material", async () => {
  const active = { ...trial, status: "IN_PROGRESS", result: "", project_status: "TRIAL",
    first_result_at: null, retrospective_completed_at: null, can_record_result: true, version: 1 };
  get.mockResolvedValue(ok(active));
  post.mockResolvedValue(ok({ ...active, project_status: "TRIAL_FAILED" }));
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  fireEvent.click(await screen.findByRole("button", { name: "登记试标结果" }));
  expect(screen.getByRole("dialog", { name: "登记试标结果" })).toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "试标结果" }));
  fireEvent.click(await screen.findByText("试标失败", { selector: ".ant-select-item-option-content" }));
  fireEvent.click(screen.getByRole("button", { name: "确认登记" }));
  expect(post).not.toHaveBeenCalled();

  fireEvent.change(screen.getByRole("textbox", { name: "失败原因" }), {
    target: { value: "样本不符合要求" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "经验总结" }), {
    target: { value: "先做样本预检" },
  });
  fireEvent.change(screen.getByRole("textbox", { name: "改进措施" }), {
    target: { value: "增加预检清单" },
  });
  fireEvent.click(screen.getByRole("button", { name: "确认登记" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/result",
    expect.objectContaining({ params: { path: { trial_id: 8 } }, body: expect.objectContaining({
      version: 1, result: "FAILURE", failure_reason: "样本不符合要求",
      lessons_learned: "先做样本预检", improvement_actions: "增加预检清单",
    }) }),
  ));
});

it.each([403, 404, 500])("clears old detail when refresh returns %s", async (status) => {
  get.mockResolvedValueOnce(ok(trial)).mockResolvedValueOnce({
    error: { detail: "不可访问" },
    response: new Response(null, { status }),
  });
  render(<TrialDetail id={12} navigate={vi.fn()} />);

  expect(await screen.findByText("复核后更正")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "刷新试标" }));
  await waitFor(() => expect(screen.queryByText("复核后更正")).not.toBeInTheDocument());
  expect(await screen.findByRole("alert")).toBeInTheDocument();
  expect(screen.queryByText("复核后更正")).not.toBeInTheDocument();
});
