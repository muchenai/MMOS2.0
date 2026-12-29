import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectTrainingPanel } from "./ProjectTrainingPanel";
import { ProjectTrainingPolicy } from "./ProjectTrainingPolicy";
import { ProjectTrainingPolicySettings } from "./ProjectTrainingPolicySettings";
import { TrainingCheckoutPage } from "./TrainingCheckoutPage";
import { PersonAttendanceRecords } from "./PersonAttendanceRecords";
import type { Schema } from "../projects/api";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = <T,>(data: T) => ({ data, response: new Response(null, { status: 200 }) });
function shanghaiDateOffset(days: number): string {
  const target = new Date(Date.now() + days * 24 * 60 * 60 * 1000);
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(target);
  const byType = Object.fromEntries(parts.map((part) => [part.type, part.value]));
  return `${byType.year}-${byType.month}-${byType.day}`;
}

const scheduleDates = [
  shanghaiDateOffset(-3),
  shanghaiDateOffset(-2),
  shanghaiDateOffset(-1),
  shanghaiDateOffset(0),
  shanghaiDateOffset(1),
];

const training: Schema["ProjectTrainingOut"] = {
  id: 1,
  version: 1,
  project_id: 2,
  state: "training",
  locked_days: 5,
  started_on: scheduleDates[0],
  deadline_on: scheduleDates[4],
  calendar_issue: "",
  overdue: false,
  assessed_at: null,
  assessed_day: null,
  schedule_dates: scheduleDates,
  can_assess: true,
  subsidy_days: null,
  subsidy_amount: null,
  writeback_state: "pending",
  writeback_error: "",
  can_retry_writeback: false,
  can_repair_schedule: false,
};
const row = { id: 3, project_training: training, first_day_status: "培训中", onboarding_id: null };
function page(element: React.ReactNode) {
  return render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>{element}</ConfigProvider>
    </AppProviders>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  post.mockResolvedValue(ok({ ...training, state: "eliminated" }));
});

it("supports dynamic per-day assessment dropdowns with auto-completed past days and disabled future days", async () => {
  const saved = vi.fn();
  page(<ProjectTrainingPanel row={row} saved={saved} />);
  expect(screen.getByText("5 个工作日")).toBeVisible();
  expect(screen.getByText("可在培训周期内提前评定")).toBeVisible();
  expect(screen.getByText(/通过即衔接入职，不必等到周期结束/)).toBeVisible();
  expect(screen.queryByRole("button", { name: "首日通过" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "培训储备" })).not.toBeInTheDocument();
  expect(screen.queryByText("培训中")).not.toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "第一天评定" })).toBeEnabled();
  expect(screen.getByRole("combobox", { name: "第四天评定" })).toBeEnabled();
  expect(screen.getByRole("combobox", { name: "第五天评定" })).toBeDisabled();
  expect(screen.getAllByText("已完成").length).toBe(3);
  expect(screen.getByText("未开始")).toBeVisible();
  expect(screen.getByText(scheduleDates[1])).toBeVisible();

  fireEvent.mouseDown(screen.getByRole("combobox", { name: "第二天评定" }));
  fireEvent.click(await screen.findByText("培训通过"));
  expect(await screen.findByText("确认第二天评定通过")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/hr/candidates/{candidate_id}/project-assessment",
      expect.objectContaining({
        params: { path: { candidate_id: 3 } },
        body: { outcome: "passed", expected_version: 1, subsidy_days: undefined, day: 2 },
      }),
    ),
  );
  expect(saved).toHaveBeenCalledOnce();
});

it("caps elimination subsidy input at the selected elimination day and preserves explicit zero", async () => {
  page(<ProjectTrainingPanel row={row} saved={vi.fn()} />);
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "第一天评定" }));
  fireEvent.click(await screen.findByText("培训淘汰"));
  expect(await screen.findByText(/第一天淘汰最多补贴 1 天/)).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "确认淘汰" }));
  expect(await screen.findByText("请核定补贴天数")).toBeVisible();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "3" } });
  fireEvent.click(screen.getByRole("button", { name: "确认淘汰" }));
  expect(await screen.findByText("补贴天数不能超过 1 天")).toBeVisible();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole("spinbutton"), { target: { value: "0" } });
  fireEvent.click(screen.getByRole("button", { name: "确认淘汰" }));
  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/hr/candidates/{candidate_id}/project-assessment",
      expect.objectContaining({
        body: { outcome: "eliminated", expected_version: 1, subsidy_days: "0", day: 1 },
      }),
    ),
  );
});

it("renders the checkout form directly without Feishu login", async () => {
  get.mockResolvedValue(
    ok({
      authenticated: true,
      configured: true,
      locations: ["线上培训"],
      languages: ["日语"],
      submission: null,
    }),
  );
  page(<TrainingCheckoutPage />);
  expect(await screen.findByRole("button", { name: "确认签退" })).toBeVisible();
  expect(screen.queryByRole("link", { name: "使用飞书授权" })).not.toBeInTheDocument();
  expect(screen.getByText(/填写本人姓名与面试登记一致的电话号码完成签退/)).toBeVisible();
  expect(get).toHaveBeenCalledWith("/api/v1/hr/training-checkout/session", expect.anything());
});

it("returns the original completed submission without another editable form", async () => {
  get.mockResolvedValue(
    ok({
      authenticated: true,
      configured: true,
      locations: ["线上培训"],
      languages: [],
      submission: {
        id: "receipt",
        name: "新人",
        phone: "13800000000",
        intention: "decline",
        decline_reason: "个人安排",
        training_location: "线上培训",
        match_state: "pending",
        language: "",
        submitted_at: "2026-11-27T06:00:00Z",
        match_issue: "candidate_not_found",
      },
    }),
  );
  page(<TrainingCheckoutPage />);
  expect(await screen.findByText("签退已保存")).toBeVisible();
  expect(screen.getByText("个人安排")).toBeVisible();
  expect(screen.queryByRole("button", { name: "确认签退" })).not.toBeInTheDocument();

  put.mockResolvedValue(ok({ id: "receipt", match_state: "matched" }));
  fireEvent.click(screen.getByRole("button", { name: "修改信息重填" }));
  fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "【测试】新人" } });
  fireEvent.click(screen.getByRole("button", { name: "保存并重新提交" }));
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith(
      "/api/v1/hr/training-checkout",
      expect.objectContaining({
        body: expect.objectContaining({ name: "【测试】新人", phone: "13800000000" }),
      }),
    ),
  );
});

it("uses the same selected dates for the current person's leave and overtime tabs", async () => {
  get.mockImplementation((path: string) =>
    Promise.resolve(
      ok(
        path.endsWith("/attendance")
          ? {
              month: "2026-11",
              state: "NOT_CONNECTED",
              daily: [],
              history: [],
              source: "FEISHU_PERSONAL_ATTENDANCE",
            }
          : {
              count: 0,
              items: [],
              summary: {},
              statistics: {},
              pending_reads: 0,
              read_failures: 0,
            },
      ),
    ),
  );
  const view = page(<PersonAttendanceRecords personId={7} />);
  fireEvent.click(screen.getByRole("tab", { name: "请假记录" }));
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/hr/people/{person_id}/attendance-approvals",
      expect.objectContaining({
        params: {
          path: { person_id: 7 },
          query: expect.objectContaining({
            kind: "LEAVE",
            date_from: expect.stringMatching(/^\d{4}-\d{2}-01$/),
            date_to: expect.any(String),
          }),
        },
      }),
    ),
  );
  fireEvent.click(screen.getByRole("tab", { name: "加班记录" }));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/hr/people/{person_id}/attendance-approvals",
      expect.objectContaining({
        params: { path: { person_id: 7 }, query: expect.objectContaining({ kind: "OVERTIME" }) },
      }),
    ),
  );
  view.unmount();
  page(<PersonAttendanceRecords personId={8} />);
  fireEvent.click(screen.getByRole("tab", { name: "请假记录" }));
  await waitFor(() =>
    expect(get).toHaveBeenLastCalledWith(
      "/api/v1/hr/people/{person_id}/attendance-approvals",
      expect.objectContaining({
        params: { path: { person_id: 8 }, query: expect.objectContaining({ kind: "LEAVE" }) },
      }),
    ),
  );
});

it.each([false, true])(
  "uses the server attendance-sync capability %s and labels original reads",
  async (canRefresh) => {
    get.mockResolvedValue(
      ok({
        month: "2026-11",
        state: "AVAILABLE",
        can_refresh: canRefresh,
        total_hours: "80.000",
        total_days: "10.000",
        daily: [],
        source: "FEISHU_PERSONAL_ATTENDANCE",
        history: [
          {
            read_at: "2026-12-03T03:00:00+08:00",
            total_hours: "80.000",
            total_days: "10.000",
            source: "FEISHU_PERSONAL_ATTENDANCE",
            read_mode: "PREVIOUS_MONTH",
            version: 1,
            state: "SUCCESS",
            is_original_snapshot: true,
          },
        ],
      }),
    );
    page(<PersonAttendanceRecords personId={7} />);
    expect(await screen.findByText("每月3日自动读取 · 3日原始快照")).toBeVisible();
    expect(screen.queryByRole("button", { name: /刷新本月出勤|重读所选月份出勤/ }) !== null).toBe(
      canRefresh,
    );
  },
);

it("renders configured project training days in pre-checkout preview and saves policy in settings", async () => {
  const onOpenCheckouts = vi.fn();
  page(
    <ProjectTrainingPanel
      row={{
        id: 9,
        project_training: null,
        configured_training_days: 5,
        first_day_status: "培训中",
        onboarding_id: null,
      }}
      saved={vi.fn()}
      onOpenCheckouts={onOpenCheckouts}
    />,
  );
  expect(screen.getByText(/当前 5 个工作日/)).toBeVisible();
  expect(
    screen.getByText(/若新人已扫码仍显示待签退，请前往「签退记录与核对」手动关联/),
  ).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "前往核对签退" }));
  expect(onOpenCheckouts).toHaveBeenCalledOnce();
  expect(screen.getByText("第五天")).toBeVisible();

  get.mockResolvedValue(
    ok({
      items: [
        {
          project_id: 2,
          project_code: "TEST-HR",
          project_name: "测试项目",
          project_status: "OPERATING",
          days: 3,
          version: 0,
          updated_at: null,
          can_configure: true,
        },
      ],
    }),
  );
  put.mockResolvedValue(
    ok({ project_id: 2, days: 6, version: 1, can_configure: true }),
  );

  page(<ProjectTrainingPolicySettings />);
  const input = await screen.findByLabelText("测试项目培训工作日天数");
  fireEvent.change(input, { target: { value: "6" } });
  fireEvent.click(screen.getByRole("button", { name: "保存 测试项目 培训周期" }));
  await waitFor(() =>
    expect(put).toHaveBeenCalledWith(
      "/api/v1/hr/project-training-policies/{project_id}",
      expect.objectContaining({
        params: { path: { project_id: 2 } },
        body: { days: 6, expected_version: 0 },
      }),
    ),
  );
  expect(await screen.findByText(/已将「测试项目」的培训周期更新为 6 个工作日/)).toBeVisible();
});

it.each(["0", "-1", "1.5", "999", "abc", "   "])(
  "rejects invalid training days %j without silent rewriting in policy modal and settings table",
  async (invalid) => {
    get.mockResolvedValue(ok({ project_id: 2, days: 3, version: 1, can_configure: true }));
    const modal = page(<ProjectTrainingPolicy projectId={2} />);
    fireEvent.click(await screen.findByRole("button", { name: "培训周期配置" }));
    const modalInput = await screen.findByLabelText("培训工作日天数");
    fireEvent.change(modalInput, { target: { value: invalid } });
    fireEvent.blur(modalInput);
    expect(modalInput).toHaveValue(invalid);
    fireEvent.click(screen.getByRole("button", { name: "保存配置" }));
    await waitFor(() =>
      expect(screen.getByText("请填写 1～365 之间的正整数")).toBeVisible(),
    );
    expect(modalInput).toHaveValue(invalid);
    expect(put).not.toHaveBeenCalled();
    modal.unmount();

    get.mockResolvedValue(
      ok({
        items: [
          {
            project_id: 2,
            project_code: "TEST-HR",
            project_name: "测试项目",
            project_status: "OPERATING",
            days: 3,
            version: 1,
            updated_at: null,
            can_configure: true,
          },
        ],
      }),
    );
    page(<ProjectTrainingPolicySettings />);
    const tableInput = await screen.findByLabelText("测试项目培训工作日天数");
    fireEvent.change(tableInput, { target: { value: invalid } });
    fireEvent.blur(tableInput);
    expect(tableInput).toHaveValue(invalid);
    fireEvent.click(screen.getByRole("button", { name: "保存 测试项目 培训周期" }));
    await waitFor(() =>
      expect(screen.getByText("请填写 1～365 之间的正整数")).toBeVisible(),
    );
    expect(tableInput).toHaveValue(invalid);
    expect(put).not.toHaveBeenCalled();
  },
);

it("REG-L03: renders guidance placeholders on TrainingCheckoutPage inputs and selects", async () => {
  get.mockResolvedValue(
    ok({
      configured: true,
      locations: ["重庆-汉国中心", "线上"],
      languages: ["英语", "日语"],
      submission: null,
    }),
  );
  page(<TrainingCheckoutPage />);
  expect(await screen.findByPlaceholderText("请输入真实姓名")).toBeInTheDocument();
  expect(screen.getByPlaceholderText("请输入 11 位手机号")).toBeInTheDocument();
  expect(screen.getByText("请选择培训地点")).toBeInTheDocument();
  expect(screen.getByText("选填，请选择对应语言")).toBeInTheDocument();
  fireEvent.click(screen.getByLabelText("放弃培训"));
  expect(await screen.findByPlaceholderText("请说明放弃本次培训的原因")).toBeInTheDocument();
});
