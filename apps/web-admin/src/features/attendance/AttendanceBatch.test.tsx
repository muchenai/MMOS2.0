import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ApiError, type Schema } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { AttendanceBatchSubmit } from "./AttendanceBatchSubmit";
import { AttendanceBatchDetail } from "./AttendanceBatchDetail";
const api = vi.hoisted(() => ({
  capabilities: vi.fn(),
  createBatch: vi.fn(),
  batch: vi.fn(),
  batchRows: vi.fn(),
  previewBatch: vi.fn(),
  confirmBatch: vi.fn(),
}));
vi.mock("./api", () => ({ attendanceApi: api }));
const batch = {
  id: 3,
  month: "2026-10",
  created_at: "2026-10-22T01:00:00Z",
  confirmed_at: null,
  version: 4,
  read_status: "SUCCEEDED",
  status: "SUCCEEDED",
  error_code: "",
  row_count: 5,
  person_count: 2,
  valid_count: 3,
  error_count: 2,
  can_confirm: true,
  missing_columns: [],
  source: {
    url: "https://synthetic.feishu.cn/sheets/doc?sheet=sheet",
    document_id: "doc",
    sheet_id: "sheet",
    revision: "r1",
    content_digest: "digest",
    read_at: "2026-10-22T01:00:00Z",
  },
  projects: [
    {
      project_id: 12,
      project_code: "P12",
      project_name: "项目甲",
      source_project_names: ["项目甲旧名"],
      row_count: 5,
      person_count: 2,
      valid_count: 3,
      error_count: 2,
      name_mismatch: true,
      can_read: false,
      can_submit: true,
    },
  ],
  submissions: [],
} satisfies Schema["AttendanceBatchOut"];
const row = {
  source_row: 4,
  project_id: 12,
  project_code: "P12",
  source_project_name: "项目甲旧名",
  employee_no: "E1",
  source_name: "源表甲",
  name: "",
  role: "PM",
  available_roles: ["PM"],
  errors: ["duplicate_employee"],
  values: null,
  raw_values: null,
  can_read: false,
} satisfies Schema["AttendanceBatchRowOut"];
const props = () => ({
  onCreated: vi.fn(),
  onConfirmed: vi.fn(),
  onDenied: vi.fn(),
  navigate: vi.fn(),
});
beforeEach(() => {
  vi.resetAllMocks();
  api.capabilities.mockResolvedValue({
    can_submit: true,
    can_read: false,
    selectable_months: ["2026-10", "2026-09"],
  });
  api.createBatch.mockResolvedValue(batch);
  api.batch.mockResolvedValue(batch);
  api.batchRows.mockResolvedValue({ count: 1, items: [row] });
  api.previewBatch.mockResolvedValue(batch);
});
async function open() {
  const handlers = props();
  render(
    <AppProviders>
      <AttendanceBatchSubmit {...handlers} />
    </AppProviders>,
  );
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
    target: { value: batch.source.url },
  });
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  await screen.findByText("源表甲");
  return handlers;
}
function confirmChoices() {
  fireEvent.click(screen.getByLabelText("确认排除异常行并保留原有效值"));
}
it("preserves batch inputs but blocks parsing after its month closes", async () => {
  render(<AppProviders><AttendanceBatchSubmit {...props()} /></AppProviders>);
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), { target: { value: batch.source.url } });
  api.capabilities.mockResolvedValue({ can_submit: true, can_read: true, selectable_months: ["2026-12"] });
  fireEvent(window, new Event("focus"));
  await waitFor(() => expect(screen.getByRole("button", { name: "解析出勤表" })).toBeDisabled());
  expect(screen.getByLabelText("飞书出勤表格链接")).toHaveValue(batch.source.url);
  expect(screen.getByLabelText("提报月份")).toHaveValue("2026-10");
});
it("requires error exclusion and uses server person count without exposing payroll", async () => {
  await open();
  expect(
    screen.getByText("识别人数 2 人；源表 5 行；有效 3 行；异常 2 行。"),
  ).toBeVisible();
  expect(screen.getByText("同一人员重复")).toBeVisible();
  expect(screen.queryByLabelText("确认 P12 名称差异")).not.toBeInTheDocument();
  expect(screen.getByText("名称不一致，已跳过")).toBeVisible();
  expect(screen.getByRole("button", { name: "确认提交有效行" })).toBeDisabled();
  expect(screen.getAllByText("无读取权限").length).toBeGreaterThan(1);
  confirmChoices();
  expect(screen.getByRole("button", { name: "确认提交有效行" })).toBeEnabled();
});
it("preserves source and creation idempotency after a lost response, then invalidates preview on input edit", async () => {
  api.createBatch.mockRejectedValueOnce(new Error("private upstream payload"));
  const handlers = props();
  render(
    <AppProviders>
      <AttendanceBatchSubmit {...handlers} />
    </AppProviders>,
  );
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
    target: { value: batch.source.url },
  });
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  await screen.findByText(/请求结果尚未确认/);
  expect(handlers.onCreated).not.toHaveBeenCalled();
  expect(
    screen.queryByText("private upstream payload"),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("飞书出勤表格链接")).toHaveValue(
    batch.source.url,
  );
  fireEvent.click(await screen.findByRole("button", { name: "解析出勤表" }));
  await screen.findByText("源表甲");
  expect(api.createBatch.mock.calls[1][0]).toEqual(
    api.createBatch.mock.calls[0][0],
  );
  expect(handlers.onCreated).toHaveBeenCalledTimes(1);
  fireEvent.change(screen.getByLabelText("飞书出勤表格链接"), {
    target: { value: batch.source.url + "&v=2" },
  });
  expect(screen.queryByText("源表甲")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  await screen.findByText("源表甲");
  expect(api.createBatch.mock.calls[2][0].idempotency_key).not.toBe(
    api.createBatch.mock.calls[0][0].idempotency_key,
  );
});
it("retries uncertain confirmation with original version and key and keeps excluded evidence in results", async () => {
  api.confirmBatch
    .mockRejectedValueOnce(new Error("connection lost"))
    .mockImplementationOnce(async () => {
      api.batch.mockResolvedValue({
        ...batch,
        confirmed_at: "2026-10-22T02:00:00Z",
        version: 5,
        status: "COMPLETED",
        can_confirm: false,
        submissions: [
          {
            id: 9,
            project_id: 12,
            late: false,
            read_status: "SUCCEEDED",
            approval_status: "NOT_REQUIRED",
            can_view_submission: false,
          },
        ],
      });
      return batch;
    });
  const handlers = await open();
  confirmChoices();
  fireEvent.click(screen.getByRole("button", { name: "确认提交有效行" }));
  await screen.findByText(/请求结果尚未确认/);
  fireEvent.click(
    await screen.findByRole("button", { name: "确认提交有效行" }),
  );
  await screen.findByText(/异常行未导入/);
  expect(api.confirmBatch.mock.calls[0]).toEqual(
    api.confirmBatch.mock.calls[1],
  );
  expect(api.confirmBatch.mock.calls[1][1]).toMatchObject({
    version: 4,
    exclude_errors: true,
  });
  expect(api.confirmBatch.mock.calls[1][1]).not.toHaveProperty(
    "confirmed_name_project_ids",
  );
  expect(handlers.onConfirmed).toHaveBeenCalledTimes(1);
  expect(
    screen.queryByRole("button", { name: "查看详情" }),
  ).not.toBeInTheDocument();
});
it("requires preview after a multi-role selection and keys choices by source row", async () => {
  api.batchRows.mockResolvedValue({
    count: 1,
    items: [
      {
        ...row,
        errors: ["explicit_project_role_required"],
        role: "",
        available_roles: ["PM", "QA"],
      },
    ],
  });
  await open();
  confirmChoices();
  fireEvent.mouseDown(screen.getByLabelText("第 4 行项目岗位"));
  fireEvent.click(
    await screen.findByText("QA", {
      selector: ".ant-select-item-option-content",
    }),
  );
  expect(screen.getByRole("button", { name: "确认提交有效行" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "更新核对" }));
  await waitFor(() =>
    expect(api.previewBatch).toHaveBeenCalledWith(3, {
      version: 4,
      role_choices: { "4": "QA" },
    }),
  );
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "确认提交有效行" }),
    ).toBeEnabled(),
  );
});
it.each([401, 403, 404])(
  "clears protected preview on %s mutation denial",
  async (status) => {
    api.confirmBatch.mockRejectedValue(new ApiError(status, "sensitive error"));
    const handlers = await open();
    confirmChoices();
    fireEvent.click(screen.getByRole("button", { name: "确认提交有效行" }));
    await screen.findByText("权限已变化，请重新打开提报。");
    expect(screen.queryByText("源表甲")).not.toBeInTheDocument();
    expect(screen.queryByText("sensitive error")).not.toBeInTheDocument();
    expect(handlers.onDenied).toHaveBeenCalled();
  },
);
it("permission revocation fences a late create response and clears source input", async () => {
  let resolve!: (value: Schema["AttendanceBatchOut"]) => void;
  api.createBatch.mockReturnValue(
    new Promise((done) => {
      resolve = done;
    }),
  );
  render(
    <AppProviders>
      <AttendanceBatchSubmit {...props()} />
    </AppProviders>,
  );
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
    target: { value: batch.source.url },
  });
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  expect(screen.getByLabelText("飞书出勤表格链接")).toBeDisabled();
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  await act(async () => resolve(batch));
  expect(screen.queryByLabelText("飞书出勤表格链接")).not.toBeInTheDocument();
  expect(api.batch).not.toHaveBeenCalled();
});
it("scope-limited confirmed history never claims overall completion and only links readable children", async () => {
  api.batch.mockResolvedValue({
    ...batch,
    confirmed_at: "2026-10-22T02:00:00Z",
    status: "RESTRICTED",
    submissions: [
      {
        id: 9,
        project_id: 12,
        late: true,
        read_status: "SUCCEEDED",
        approval_status: "PENDING_REVIEW",
        can_view_submission: true,
      },
    ],
  });
  const handlers = props();
  render(
    <AppProviders>
      <AttendanceBatchDetail id={3} {...handlers} />
    </AppProviders>,
  );
  await screen.findByRole("button", { name: "查看详情" });
  expect(screen.getAllByText("部分项目权限受限").length).toBeGreaterThan(0);
  expect(
    screen.queryByText("已提交子单处理完成", { exact: true }),
  ).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看详情" }));
  expect(handlers.navigate).toHaveBeenCalledWith("/attendance/submissions/9");
});
it("polls an authorized pending child under a fixed restricted parent and stops after that child finishes", async () => {
  const visibleChild = {
    id: 9,
    project_id: 12,
    late: true,
    read_status: "SUCCEEDED",
    approval_status: "PENDING_REVIEW",
    can_view_submission: true,
  };
  const restricted = {
    ...batch,
    confirmed_at: "2026-10-22T02:00:00Z",
    status: "RESTRICTED",
    submissions: [visibleChild],
  };
  api.batch.mockResolvedValueOnce(restricted).mockResolvedValue({
    ...restricted,
    submissions: [{ ...visibleChild, approval_status: "APPROVED" }],
  });
  vi.useFakeTimers();
  try {
    await act(async () => {
      render(
        <AppProviders>
          <AttendanceBatchDetail id={3} {...props()} />
        </AppProviders>,
      );
    });
    expect(screen.getByText("待 HR 审核", { exact: true })).toBeVisible();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(screen.getByText("已通过", { exact: true })).toBeVisible();
    expect(screen.getAllByText("部分项目权限受限").length).toBeGreaterThan(0);
    expect(
      screen.queryByText("已提交子单处理完成", { exact: true }),
    ).not.toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2500);
    });
    expect(api.batch).toHaveBeenCalledTimes(2);
  } finally {
    vi.useRealTimers();
  }
});
it("blocks stale confirmation until server version is reloaded and re-previewed", async () => {
  api.confirmBatch.mockRejectedValue(new ApiError(409, "stale"));
  await open();
  confirmChoices();
  api.batch.mockResolvedValue({ ...batch, version: 7 });
  fireEvent.click(screen.getByRole("button", { name: "确认提交有效行" }));
  await screen.findByText(/预览已变化或已有待处理申请/);
  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: "确认提交有效行" }),
    ).toBeDisabled(),
  );
  fireEvent.click(screen.getByRole("button", { name: "更新核对" }));
  await waitFor(() =>
    expect(api.previewBatch).toHaveBeenCalledWith(3, {
      version: 7,
      role_choices: {},
    }),
  );
});
it("renders a safe readable failure without upstream codes or an enabled confirm", async () => {
  api.batch.mockResolvedValue({
    ...batch,
    read_status: "FAILED",
    status: "FAILED",
    error_code: "unexpected_upstream_payload",
    can_confirm: false,
    projects: [],
  });
  await open();
  expect(
    screen.getByText("来源解析未完成，请核对源表后重新解析。"),
  ).toBeVisible();
  expect(
    screen.queryByText("unexpected_upstream_payload"),
  ).not.toBeInTheDocument();
  expect(
    screen.queryByRole("button", { name: "确认提交有效行" }),
  ).not.toBeInTheDocument();
  expect(screen.getByLabelText("飞书出勤表格链接")).toHaveValue(
    batch.source.url,
  );
});
it("shows unknown row validation as a readable message", async () => {
  api.batchRows.mockResolvedValue({
    count: 1,
    items: [{ ...row, errors: ["unknown_row_code"] }],
  });
  await open();
  expect(screen.getByText("数据校验未通过，请核对源表")).toBeVisible();
  expect(screen.queryByText("unknown_row_code")).not.toBeInTheDocument();
});
it("an explicit reparse after a known response creates a new frozen snapshot for the same URL", async () => {
  await open();
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  await waitFor(() => expect(api.createBatch).toHaveBeenCalledTimes(2));
  expect(api.createBatch.mock.calls[1][0].idempotency_key).not.toBe(
    api.createBatch.mock.calls[0][0].idempotency_key,
  );
});


it("rereads source into a new preview without confirming old rows", async () => {
  api.previewBatch.mockResolvedValue({ ...batch, id: 9, read_status: "QUEUED", status: "QUEUED" });
  render(<AppProviders><AttendanceBatchDetail id={3} {...props()} /></AppProviders>);
  await screen.findByText("项目甲旧名");
  fireEvent.click(screen.getByRole("button", { name: "重新读取" }));
  await waitFor(() => expect(api.previewBatch).toHaveBeenCalledWith(3, { version: 4, refresh_source: true }));
  await waitFor(() => expect(api.batch).toHaveBeenCalledWith(9, expect.any(AbortSignal)));
  expect(api.confirmBatch).not.toHaveBeenCalled();
});
