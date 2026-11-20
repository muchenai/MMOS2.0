import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import {
  EMPTY_CAPABILITIES,
  PERMISSIONS_CHANGED_EVENT,
} from "../projects/permissions";
import { LegacyAttendancePage as AttendancePage } from "./AttendancePage";
import { AttendanceBatchListPage } from "./AttendanceBatchHistory";
import { ApiError } from "../projects/api";
import { TODO_CHANGED } from "../todos/api";
const api = vi.hoisted(() => ({
  workspace: vi.fn(),
  capabilities: vi.fn(),
  projects: vi.fn(),
  roster: vi.fn(),
  submit: vi.fn(),
  batches: vi.fn(),
  createBatch: vi.fn(),
  batch: vi.fn(),
  batchRows: vi.fn(),
  confirmBatch: vi.fn(),
}));
vi.mock("./api", () => ({ attendanceApi: api }));
const caps = {
  ...EMPTY_CAPABILITIES,
  operations: {
    "annotation.view_monthly_attendance": true,
    "annotation.submit_monthly_attendance": true,
  },
};
it("removes the single-project write form when its month closes on focus", async () => {
  render(<AppProviders><AttendancePage capabilities={caps} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
  fireEvent.click(await screen.findByText("单项目提报", { exact: true }));
  fireEvent.mouseDown(await screen.findByLabelText("提报项目"));
  fireEvent.click(await screen.findByText("项目甲", { selector: ".ant-select-item-option-content" }));
  await screen.findByLabelText("飞书出勤表格链接");
  api.capabilities.mockResolvedValue({ can_submit: true, can_read: true, selectable_months: ["2026-12"] });
  fireEvent(window, new Event("focus"));
  expect(await screen.findByText("当前月份已不可提报，请重新选择月份。")).toBeInTheDocument();
  expect(screen.getByLabelText("提报月份")).toHaveValue("2026-10");
  expect(screen.queryByLabelText("飞书出勤表格链接")).not.toBeInTheDocument();
});
beforeEach(() => {
  vi.clearAllMocks();
  api.batches.mockResolvedValue({ count: 0, items: [] });
  api.workspace.mockResolvedValue({
    count: 1,
    items: [
      {
        id: 7,
        project_id: 12,
        project_code: "P12",
        project_name: "项目甲",
        pm_name: "王PM",
        month: "2026-09",
        source_kind: "FEISHU",
        actor_name: "王PM",
        submitted_at: "2026-10-01T08:00:00Z",
        read_status: "SUCCEEDED",
        approval_status: "APPROVED",
        effective_status: "PARTIALLY_EFFECTIVE",
        reviewer_name: "HR甲",
        reviewed_at: "2026-10-05T08:00:00Z",
        late: true,
        can_view_submission: true,
      },
    ],
  });
  api.capabilities.mockResolvedValue({
    can_submit: true,
    can_read: true,
    selectable_months: ["2026-10", "2026-09"],
  });
  api.projects.mockResolvedValue({
    count: 1,
    items: [
      {
        project_id: 12,
        project_code: "P12",
        project_name: "项目甲",
        can_submit: true,
        can_read: true,
      },
    ],
  });
  api.roster.mockResolvedValue({
    project_id: 12,
    project_code: "P12",
    project_name: "项目甲",
    month: "2026-10",
    pm_name: "王PM",
    can_read: false,
    can_submit: true,
    items: [],
  });
});
it("defaults to global history with separate read, approval and effective labels", async () => {
  render(
    <AppProviders>
      <AttendancePage capabilities={caps} />
    </AppProviders>,
  );
  await screen.findByText("部分有效");
  expect(screen.getByText("HR甲")).toBeVisible();
  expect(api.roster).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("出勤记录搜索"), {
    target: { value: "P12" },
  });
  fireEvent.keyDown(screen.getByLabelText("出勤记录搜索"), {
    key: "Enter",
    code: "Enter",
  });
  await waitFor(() =>
    expect(api.workspace).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: "P12", limit: 20 }),
      expect.any(AbortSignal),
    ),
  );
});
it("opens reusable submit form for submit-only accounts without ever fetching global history", async () => {
  render(
    <AppProviders>
      <AttendancePage
        capabilities={{
          ...caps,
          operations: { "annotation.submit_monthly_attendance": true },
        }}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
  fireEvent.click(await screen.findByText("单项目提报", { exact: true }));
  const select = await screen.findByLabelText("提报项目");
  fireEvent.mouseDown(select);
  fireEvent.click(
    await screen.findByText("项目甲", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await screen.findByLabelText("飞书出勤表格链接");
  expect(screen.getByLabelText("提报月份")).toBeInTheDocument();
  expect(api.workspace).not.toHaveBeenCalled();
  expect(api.roster).toHaveBeenCalledWith(
    12,
    "2026-10",
    expect.any(AbortSignal),
  );
});
it("closes protected submit form and ignores late roster after permission events", async () => {
  let resolve!: (value: unknown) => void;
  api.roster.mockImplementation(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  render(
    <AppProviders>
      <AttendancePage capabilities={caps} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
  fireEvent.click(await screen.findByText("单项目提报", { exact: true }));
  fireEvent.mouseDown(await screen.findByLabelText("提报项目"));
  fireEvent.click(
    await screen.findByText("项目甲", {
      selector: ".ant-select-item-option-content",
    }),
  );
  await waitFor(() => expect(api.roster).toHaveBeenCalled());
  await act(async () =>
    window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)),
  );
  await act(async () =>
    resolve({ project_id: 12, items: [], can_submit: true }),
  );
  expect(screen.queryByLabelText("飞书出勤表格链接")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("提报项目")).not.toBeInTheDocument();
});
it("opens whole-sheet submission without forcing project selection", async () => {
  render(
    <AppProviders>
      <AttendancePage capabilities={caps} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
  await screen.findByLabelText("提报月份");
  expect(
    screen.queryByRole("combobox", { name: "提报项目" }),
  ).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "解析出勤表" })).toBeEnabled();
  expect(api.projects).not.toHaveBeenCalled();
});
it("does not display raw denial details when a batch mutation closes the dialog", async () => {
  api.createBatch.mockRejectedValue(new ApiError(403, "private wage payload"));
  render(
    <AppProviders>
      <AttendancePage capabilities={caps} />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
  fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
    target: { value: "https://synthetic.feishu.cn/sheets/doc?sheet=sheet" },
  });
  fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
  await waitFor(() =>
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
  );
  expect(screen.queryByText("private wage payload")).not.toBeInTheDocument();
});
it("keeps batch navigation separate from attendance history", async () => {
  const created = {
    id: 9,
    month: "2026-10",
    created_at: "2026-10-22T01:00:00Z",
    confirmed_at: null,
    version: 1,
    read_status: "SUCCEEDED",
    status: "SUCCEEDED",
    error_code: "",
    row_count: 0,
    person_count: 0,
    valid_count: 0,
    error_count: 0,
    can_confirm: false,
    missing_columns: [],
    projects: [],
    submissions: [],
    source: {
      url: "https://synthetic.feishu.cn/sheets/doc?sheet=sheet",
      document_id: "doc",
      sheet_id: "sheet",
      revision: "r1",
      content_digest: "digest",
      read_at: "2026-10-22T01:00:00Z",
    },
  };
  api.createBatch.mockImplementation(async () => {
    api.batches.mockResolvedValue({ count: 1, items: [created] });
    return created;
  });
  api.batch.mockResolvedValue(created);
  api.batchRows.mockResolvedValue({ count: 0, items: [] });
  const todoChanged = vi.fn();
  window.addEventListener(TODO_CHANGED, todoChanged);
  try {
    const navigate = vi.fn();
    render(
      <AppProviders>
        <AttendancePage capabilities={caps} navigate={navigate} />
      </AppProviders>,
    );
    fireEvent.click(screen.getByRole("button", { name: "提交出勤" }));
    fireEvent.change(await screen.findByLabelText("飞书出勤表格链接"), {
      target: { value: created.source.url },
    });
    fireEvent.click(screen.getByRole("button", { name: "解析出勤表" }));
    await screen.findByText("批次 #9 · 2026-10");
    fireEvent.click(screen.getByRole("button", { name: /close|关闭/i }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
    fireEvent.click(screen.getByRole("button", { name: "整表批次" }));
    expect(navigate).toHaveBeenCalledWith("/attendance/batches");
    expect(api.confirmBatch).not.toHaveBeenCalled();
    expect(todoChanged).not.toHaveBeenCalled();
    expect(api.workspace).toHaveBeenCalledTimes(1);
  } finally {
    window.removeEventListener(TODO_CHANGED, todoChanged);
  }
});

it("lists batches on the independent batch page", async () => {
  const navigate = vi.fn();
  api.batches.mockResolvedValue({
    count: 1,
    items: [
      {
        id: 9,
        month: "2026-10",
        created_at: "2026-10-22T01:00:00Z",
        person_count: 2,
        row_count: 5,
        error_count: 0,
        status: "SUCCEEDED",
      },
    ],
  });
  render(
    <AppProviders>
      <AttendanceBatchListPage navigate={navigate} />
    </AppProviders>,
  );
  await screen.findByText("2026-10");
  fireEvent.click(screen.getByRole("button", { name: "查看批次" }));
  expect(navigate).toHaveBeenCalledWith("/attendance/batches/9");
});

it("routes the legacy attendance batch path to the independent page", async () => {
  api.batches.mockResolvedValue({
    count: 1,
    items: [
      {
        id: 9,
        month: "2026-10",
        created_at: "2026-10-22T01:00:00Z",
        person_count: 2,
        row_count: 5,
        error_count: 0,
        status: "SUCCEEDED",
      },
    ],
  });
  render(
    <AppProviders>
      <AttendancePage path="/attendance/batches" capabilities={caps} />
    </AppProviders>,
  );
  expect(await screen.findByText("2026-10")).toBeVisible();
});
