import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import type { components } from "@enterprise-erp/api-client";
import { beforeEach, expect, it, vi } from "vitest";
import { TrialDetailPage } from "./TrialDetailPage";
import BusinessPages from "../projects/BusinessPages";
import { ProjectDetail } from "../projects/ProjectDetail";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
}));

type Schema = components["schemas"];
const project: Schema["ProjectOut"] = {
  project_id: 12,
  project_name: "语音试标项目",
  project_code: "P-0012",
  status: "TRIAL",
  version: 1,
  can_edit: true,
  can_reassign: false,
  can_void: false,
  business_type: "",
  confidentiality_level: "",
  created_at: "2026-09-22T01:00:00Z",
  customer_id: 2,
  customer_name: "客户",
  ended_on: null,
  key_progress: "",
  management_document_url: "",
  parent: null,
  pm_id: 9,
  pm_name: "张三",
  purpose: "验证",
  remarks: "",
  requirement_id: 3,
  requirement_name: "语音需求",
  started_on: null,
  updated_at: "2026-09-22T01:00:00Z",
};
const inProgress: Schema["TrialOut"] = {
  trial_id: 8,
  project_id: 12,
  status: "IN_PROGRESS",
  result: "",
  version: 1,
  started_at: "2026-09-22T01:00:00Z",
  first_result_at: null,
  retrospective_completed_at: null,
  failure_reason: "",
  lessons_learned: "",
  improvement_actions: "",
  material_url: "",
  revisions: [],
};
const failed: Schema["TrialOut"] = {
  ...inProgress,
  status: "RETROSPECTIVE",
  result: "FAILURE",
  version: 2,
  failure_reason: "样本不足",
  lessons_learned: "预检不足",
  improvement_actions: "增加预检",
  first_result_at: "2026-09-22T02:00:00Z",
};
const succeeded: Schema["TrialOut"] = {
  ...inProgress,
  status: "SUCCEEDED",
  result: "SUCCESS",
  version: 2,
};
const capabilities: Schema["Capabilities"] = {
  can_edit_projects: true,
  can_view_projects: true,
  manage_all_projects: false,
  manage_customers: false,
  manage_people: false,
  manage_person_links: false,
  person_id: 9,
};
const ok = (data: unknown) => ({ data, response: new Response() });
const history: Schema["ProjectHistory"] = {
  application: {
    id: 4,
    actor_id: 9,
    created_at: "2026-09-22T01:00:00Z",
    reviews: [],
    snapshot: {},
    source: "ERP_WEB",
    status: "CREATED",
    version: 1,
  },
  statuses: [],
  operations: [],
};
function load(trial = inProgress, currentProject = project) {
  get.mockImplementation(async (path: string) =>
    ok(
      path.endsWith("/trial")
        ? trial
        : path.endsWith("/history")
          ? history
          : currentProject,
    ),
  );
}
function page(manageAll = false, canEdit = true) {
  return render(
    <TrialDetailPage
      projectId={12}
      canEdit={canEdit}
      manageAll={manageAll}
      navigate={vi.fn()}
    />,
  );
}
function fillFailure() {
  fireEvent.change(screen.getByLabelText("失败原因"), {
    target: { value: "样本不足" },
  });
  fireEvent.change(screen.getByLabelText("经验总结"), {
    target: { value: "预检不足" },
  });
  fireEvent.change(screen.getByLabelText("改进措施"), {
    target: { value: "增加预检" },
  });
}
beforeEach(() => {
  vi.resetAllMocks();
});

it("records a failed result with complete retrospective material and updates actions", async () => {
  load();
  post.mockResolvedValue(ok(failed));
  page();
  fireEvent.click(await screen.findByRole("button", { name: "登记失败" }));
  fillFailure();
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/trials/{trial_id}/result",
      expect.objectContaining({
        params: { path: { trial_id: 8 } },
        body: {
          version: 1,
          result: "FAILURE",
          failure_reason: "样本不足",
          lessons_learned: "预检不足",
          improvement_actions: "增加预检",
          material_url: "",
        },
      }),
    ),
  );
  expect(await screen.findByText("待复盘")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "登记失败" }),
  ).not.toBeInTheDocument();
  expect(screen.getByText("增加预检")).toBeInTheDocument();
});

it("rejects missing or whitespace-only failure material before sending a result", async () => {
  load();
  page();
  fireEvent.click(await screen.findByRole("button", { name: "登记失败" }));
  fireEvent.change(screen.getByLabelText("失败原因"), {
    target: { value: "   " },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  expect(await screen.findByText("请填写失败原因")).toBeInTheDocument();
  expect(screen.getByText("请填写经验总结")).toBeInTheDocument();
  expect(screen.getByText("请填写改进措施")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("records success without carrying previously entered failure material", async () => {
  load();
  post.mockResolvedValue(ok(succeeded));
  page();
  fireEvent.click(await screen.findByRole("button", { name: "登记失败" }));
  fillFailure();
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  fireEvent.click(screen.getByRole("button", { name: "登记成功" }));
  expect(screen.queryByLabelText("失败原因")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/trials/{trial_id}/result",
      expect.objectContaining({
        body: {
          version: 1,
          result: "SUCCESS",
          failure_reason: "",
          lessons_learned: "",
          improvement_actions: "",
          material_url: "",
        },
      }),
    ),
  );
  expect(await screen.findByText("试标成功")).toBeInTheDocument();
});

it.each([failed, succeeded])(
  "does not expose PMO actions to a PM ($status)",
  async (trial) => {
    load(trial);
    page();
    expect(await screen.findByText("P-0012")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "纠正结果" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "完成复盘" }),
    ).not.toBeInTheDocument();
  },
);

it("does not expose result registration without edit capability", async () => {
  load();
  page(false, false);
  expect(await screen.findByText("P-0012")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "登记成功" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "登记失败" }),
  ).not.toBeInTheDocument();
});

it.each(["FAILED", "CANCELLED", "IN_PROGRESS"])(
  "does not expose PMO corrections or completion in %s",
  async (status) => {
    load({ ...inProgress, status });
    page(true);
    expect(await screen.findByText("P-0012")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "纠正结果" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "完成复盘" }),
    ).not.toBeInTheDocument();
  },
);

it.each([succeeded, failed])(
  "corrects $result to the opposite result with a required reason",
  async (trial) => {
    load(trial);
    post.mockResolvedValue(ok(trial.result === "SUCCESS" ? failed : succeeded));
    page(true);
    fireEvent.click(await screen.findByRole("button", { name: "纠正结果" }));
    fireEvent.click(screen.getByRole("button", { name: "提交纠正" }));
    expect(await screen.findByText("请填写纠正原因")).toBeInTheDocument();
    expect(post).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText("纠正原因"), {
      target: { value: "客户更正验收结论" },
    });
    if (trial.result === "SUCCESS") fillFailure();
    fireEvent.click(screen.getByRole("button", { name: "提交纠正" }));
    await waitFor(() =>
      expect(post).toHaveBeenCalledWith(
        "/api/v1/annotation-projects/trials/{trial_id}/correction",
        expect.objectContaining({
          body: {
            version: 2,
            reason: "客户更正验收结论",
            result: trial.result === "SUCCESS" ? "FAILURE" : "SUCCESS",
            failure_reason: trial.result === "SUCCESS" ? "样本不足" : "",
            lessons_learned: trial.result === "SUCCESS" ? "预检不足" : "",
            improvement_actions: trial.result === "SUCCESS" ? "增加预检" : "",
            material_url: "",
          },
        }),
      ),
    );
  },
);

it.each(["result", "correction"])(
  "preserves the %s form after a 409 conflict",
  async (action) => {
    load(action === "result" ? inProgress : succeeded);
    post.mockResolvedValue({
      error: { detail: "版本冲突" },
      response: new Response(null, { status: 409 }),
    });
    page(true);
    fireEvent.click(
      await screen.findByRole("button", {
        name: action === "result" ? "登记失败" : "纠正结果",
      }),
    );
    fillFailure();
    if (action === "correction")
      fireEvent.change(screen.getByLabelText("纠正原因"), {
        target: { value: "客户更正" },
      });
    fireEvent.click(
      screen.getByRole("button", {
        name: action === "result" ? "提交试标结果" : "提交纠正",
      }),
    );
    expect(await screen.findByText(/数据已更新/)).toBeInTheDocument();
    expect(screen.getByDisplayValue("样本不足")).toBeInTheDocument();
    expect(screen.getByDisplayValue("预检不足")).toBeInTheDocument();
    expect(screen.getByDisplayValue("增加预检")).toBeInTheDocument();
  },
);

it.each([401, 403, 404])(
  "clears project and trial data after a %s mutation denial",
  async (status) => {
    load(failed);
    post.mockResolvedValue({
      error: { detail: "无权访问" },
      response: new Response(null, { status }),
    });
    page(true);
    fireEvent.click(await screen.findByRole("button", { name: "纠正结果" }));
    fireEvent.change(screen.getByLabelText("纠正原因"), {
      target: { value: "客户更正" },
    });
    fireEvent.click(screen.getByRole("button", { name: "提交纠正" }));
    expect(
      await screen.findByText("当前无权访问或记录不存在，已清除页面资料。"),
    ).toBeInTheDocument();
    expect(screen.queryByText("P-0012")).not.toBeInTheDocument();
    expect(screen.queryByText("语音试标项目")).not.toBeInTheDocument();
    expect(screen.queryByText("样本不足")).not.toBeInTheDocument();
  },
);

it("confirms retrospective completion using only the current version", async () => {
  load(failed);
  post.mockResolvedValue(ok({ ...failed, status: "FAILED", version: 3 }));
  page(true);
  fireEvent.click(await screen.findByRole("button", { name: "完成复盘" }));
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "确认完成" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
      expect.objectContaining({
        params: { path: { trial_id: 8 } },
        body: { version: 2 },
      }),
    ),
  );
  expect(await screen.findByText("试标失败")).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "完成复盘" }),
  ).not.toBeInTheDocument();
});

it("preserves the retrospective confirmation after a conflict", async () => {
  load(failed);
  post.mockResolvedValue({
    error: { detail: "版本冲突" },
    response: new Response(null, { status: 409 }),
  });
  page(true);
  fireEvent.click(await screen.findByRole("button", { name: "完成复盘" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认完成" }));
  expect(await screen.findByText(/数据已更新/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认完成" })).toBeInTheDocument();
});

it("removes the retrospective confirmation when management capability is revoked", async () => {
  load(failed);
  const view = page(true);
  fireEvent.click(await screen.findByRole("button", { name: "完成复盘" }));
  expect(
    await screen.findByRole("button", { name: "确认完成" }),
  ).toBeInTheDocument();
  view.rerender(
    <TrialDetailPage
      projectId={12}
      canEdit
      manageAll={false}
      navigate={vi.fn()}
    />,
  );
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: "确认完成" }),
    ).not.toBeInTheDocument(),
  );
  expect(post).not.toHaveBeenCalled();
});

it("renders revision history in revision order with its recorded material and correction reason", async () => {
  const revision = {
    revision: 1,
    result: "SUCCESS",
    failure_reason: "",
    lessons_learned: "",
    improvement_actions: "",
    material_url: "",
    is_correction: false,
    reason: "",
    recorded_by_id: 9,
    recorded_at: "2026-09-22T02:00:00Z",
  };
  load({
    ...failed,
    revisions: [
      {
        ...revision,
        revision: 2,
        result: "FAILURE",
        is_correction: true,
        reason: "客户更正",
        failure_reason: "历史失败原因",
        lessons_learned: "历史总结",
        improvement_actions: "历史措施",
      },
      revision,
    ],
  });
  page(true);
  const history = await screen.findByRole("region", { name: "结果修订历史" });
  const rows = within(history).getAllByRole("row");
  expect(rows[1]).toHaveTextContent("1");
  expect(rows[1]).toHaveTextContent("成功");
  expect(rows[2]).toHaveTextContent("2");
  expect(rows[2]).toHaveTextContent("客户更正");
  expect(rows[2]).toHaveTextContent("历史失败原因");
  expect(rows[2]).toHaveTextContent("历史总结");
  expect(rows[2]).toHaveTextContent("历史措施");
});

it("ignores obsolete project and trial responses after navigation", async () => {
  const resolve: ((value: ReturnType<typeof ok>) => void)[] = [];
  get.mockImplementation(() => new Promise((done) => resolve.push(done)));
  const view = page();
  await waitFor(() => expect(resolve).toHaveLength(2));
  view.rerender(
    <TrialDetailPage
      projectId={13}
      canEdit
      manageAll={false}
      navigate={vi.fn()}
    />,
  );
  await waitFor(() => expect(resolve).toHaveLength(4));
  await act(async () => {
    resolve[2](ok({ ...project, project_id: 13, project_code: "P-0013" }));
    resolve[3](ok({ ...inProgress, project_id: 13 }));
  });
  expect(await screen.findByText("P-0013")).toBeInTheDocument();
  await act(async () => {
    resolve[0](ok(project));
    resolve[1](ok(inProgress));
  });
  expect(screen.queryByText("P-0012")).not.toBeInTheDocument();
});

it("routes project trial pages with capability gating and returns to the project", async () => {
  load();
  const navigate = vi.fn();
  render(
    <BusinessPages
      path="/projects/12/trial"
      capabilities={{ ...capabilities, can_edit_projects: false }}
      navigate={navigate}
    />,
  );
  fireEvent.click(await screen.findByRole("button", { name: "返回项目" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12");
  expect(
    screen.queryByRole("button", { name: "登记成功" }),
  ).not.toBeInTheDocument();
});

it("adopts a pending result response after refreshing the same project", async () => {
  load();
  let finish!: (value: unknown) => void;
  post.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  page();
  fireEvent.click(await screen.findByRole("button", { name: "登记成功" }));
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

  fireEvent.click(screen.getByRole("button", { name: "刷新试标" }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(4));
  expect(await screen.findByText("试标中")).toBeInTheDocument();
  await act(async () => finish(ok(succeeded)));

  expect(await screen.findByText("试标成功")).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /版本 2/ })).toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "登记成功" }),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "登记失败" }),
  ).not.toBeInTheDocument();
});

it("keeps a newer refreshed trial and its material when an older mutation completes late", async () => {
  load();
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise((resolve) => { finish = resolve; }));
  page(true);
  fireEvent.click(await screen.findByRole("button", { name: "登记成功" }));
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

  load({ ...failed, version: 3, failure_reason: "客户核定失败" });
  fireEvent.click(screen.getByRole("button", { name: "刷新试标" }));
  expect(await screen.findByText("待复盘")).toBeInTheDocument();
  await act(async () => finish(ok(succeeded)));

  expect(screen.getByText("待复盘")).toBeInTheDocument();
  expect(screen.getByText("客户核定失败")).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /版本 3/ })).toBeInTheDocument();
  expect(screen.queryByText("试标成功")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "完成复盘" }));
  post.mockResolvedValue(ok({ ...failed, status: "FAILED", version: 4 }));
  fireEvent.click(await screen.findByRole("button", { name: "确认完成" }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/trials/{trial_id}/retrospective/complete",
    expect.objectContaining({ body: { version: 3 } }),
  ));
  expect(await screen.findByText("试标失败")).toBeInTheDocument();
});

it("keeps a confirmed mutation version when a following refresh reads an older version", async () => {
  load();
  post.mockResolvedValue(ok(succeeded));
  page();
  fireEvent.click(await screen.findByRole("button", { name: "登记成功" }));
  fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
  expect(await screen.findByText("试标成功")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "刷新试标" }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(4));
  expect(await screen.findByText("试标成功")).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /版本 2/ })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "登记成功" })).not.toBeInTheDocument();
});

it("clears a late correction denial after management capability is revoked", async () => {
  load(failed);
  let finish!: (value: unknown) => void;
  post.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = resolve;
      }),
  );
  const view = page(true);
  fireEvent.click(await screen.findByRole("button", { name: "纠正结果" }));
  fireEvent.change(screen.getByLabelText("纠正原因"), {
    target: { value: "客户更正" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交纠正" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

  view.rerender(
    <TrialDetailPage
      projectId={12}
      canEdit
      manageAll={false}
      navigate={vi.fn()}
    />,
  );
  expect(
    screen.queryByRole("button", { name: "提交纠正" }),
  ).not.toBeInTheDocument();
  await act(async () =>
    finish({
      error: { detail: "无权访问" },
      response: new Response(null, { status: 403 }),
    }),
  );

  expect(
    await screen.findByText("当前无权访问或记录不存在，已清除页面资料。"),
  ).toBeInTheDocument();
  expect(screen.queryByText("P-0012")).not.toBeInTheDocument();
  expect(screen.queryByText("语音试标项目")).not.toBeInTheDocument();
  expect(screen.queryByText("样本不足")).not.toBeInTheDocument();
  expect(screen.queryByText("预检不足")).not.toBeInTheDocument();
  expect(screen.queryByText("增加预检")).not.toBeInTheDocument();
});

it.each(["success", "denied"])(
  "ignores a late %s mutation response after changing projects",
  async (outcome) => {
    load();
    let finish!: (value: unknown) => void;
    post.mockImplementation(
      () =>
        new Promise((resolve) => {
          finish = resolve;
        }),
    );
    const view = page();
    fireEvent.click(await screen.findByRole("button", { name: "登记成功" }));
    fireEvent.click(screen.getByRole("button", { name: "提交试标结果" }));
    await waitFor(() => expect(post).toHaveBeenCalledTimes(1));

    load(
      { ...inProgress, project_id: 13 },
      { ...project, project_id: 13, project_code: "P-0013" },
    );
    view.rerender(
      <TrialDetailPage
        projectId={13}
        canEdit
        manageAll={false}
        navigate={vi.fn()}
      />,
    );
    expect(await screen.findByText("P-0013")).toBeInTheDocument();
    await act(async () =>
      finish(
        outcome === "success"
          ? ok(succeeded)
          : {
              error: { detail: "无权访问" },
              response: new Response(null, { status: 403 }),
            },
      ),
    );

    expect(screen.getByText("P-0013")).toBeInTheDocument();
    expect(screen.getByText("试标中")).toBeInTheDocument();
    expect(screen.queryByText("P-0012")).not.toBeInTheDocument();
    expect(screen.queryByText("试标成功")).not.toBeInTheDocument();
    expect(
      screen.queryByText("当前无权访问或记录不存在，已清除页面资料。"),
    ).not.toBeInTheDocument();
  },
);

it.each([
  "TRIAL",
  "TRIAL_SUCCEEDED",
  "RETROSPECTIVE",
  "TRIAL_FAILED",
  "WAITING_TRIAL",
  "VOIDED",
] as const)("gates the project entry for %s", async (status) => {
  load(inProgress, { ...project, status });
  const navigate = vi.fn();
  render(<ProjectDetail id={12} manageAll={false} navigate={navigate} />);
  expect(await screen.findByText("P-0012")).toBeInTheDocument();
  if (["WAITING_TRIAL", "VOIDED"].includes(status)) {
    expect(
      screen.queryByRole("button", { name: "试标管理" }),
    ).not.toBeInTheDocument();
  } else {
    fireEvent.click(screen.getByRole("button", { name: "试标管理" }));
    expect(navigate).toHaveBeenCalledWith("/projects/12/trial");
  }
});
