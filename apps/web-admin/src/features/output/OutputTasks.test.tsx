import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { outputJobFixture } from "../../test/outputFixtures";
import type { Schema } from "../projects/api";
import { OutputJobDetail, OutputTasks } from "./OutputTasks";
const { job, jobs } = vi.hoisted(() => ({ job: vi.fn(), jobs: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  outputApi: { job, jobs },
}));
it("shows operator, immutable dates and paginated source anomalies without raw job snapshots", async () => {
  const detail: Schema["OutputJobDetail"] = {
    job: outputJobFixture,
    diagnostics: { evidence_status: "LEGACY" },
    error_count: 21,
    errors: [
      {
        id: 1,
        location_kind: "UNKNOWN",
        source_record_id: "",
        row_index: 2,
        source_record_key: "r1",
        code: "invalid_date",
        raw_fields: { 日期: "错误日期" },
        missing_columns: [],
      },
    ],
  };
  job.mockResolvedValue(detail);
  render(
    <AppProviders>
      <OutputJobDetail jobId={3} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("测试PM");
  expect(screen.getByText("日期格式无效")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "来源字段" }));
  await screen.findByText("错误日期");
});

it("refreshes job status manually after bounded polling is no longer active", async () => {
  job.mockReset();
  job
    .mockResolvedValueOnce({
      job: { ...outputJobFixture, status: "PARTIAL" },
      errors: [],
      error_count: 0,
    })
    .mockResolvedValue({
      job: { ...outputJobFixture, status: "SUCCEEDED" },
      errors: [],
      error_count: 0,
    });
  render(
    <AppProviders>
      <OutputJobDetail jobId={3} navigate={vi.fn()} />
    </AppProviders>,
  );
  await screen.findByText("部分完成");
  fireEvent.click(screen.getByRole("button", { name: "刷新状态" }));
  expect(await screen.findByText("已完成")).toBeVisible();
  await waitFor(() => expect(job).toHaveBeenCalledTimes(2));
  expect(job).toHaveBeenLastCalledWith(3, 0, expect.any(AbortSignal));
});

it("shows actual headers for a failed schema attempt while distinguishing saved mappings", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "FAILED", error_code: "invalid_field_mapping" }, errors: [], error_count: 0,
    schema_attempts: [{ attempt: 1, status: "FAILED", actual_columns: ["日期", "工号", "新产量"], field_mapping: { 产出量: "旧产量" } }],
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("字段映射无效，请检查来源列和标准字段映射；原有数据已保留")).toBeVisible();
  expect(screen.queryByText("新产量")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /同步诊断信息/ }));
  await waitFor(() => expect(screen.getByText("新产量")).toBeVisible());
  expect(screen.getByText("旧产量")).toBeVisible();
});

it("keeps completed results compact and returns to project output", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "SUCCEEDED", error_count: 0 }, errors: [], error_count: 0,
    schema_attempts: [{ attempt: 1, status: "VALIDATED", actual_columns: ["日期", "工号"], field_mapping: {}, missing_columns: ["优秀绩效"] }],
  });
  const navigate = vi.fn();
  render(<AppProviders><OutputJobDetail jobId={3} navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("无异常记录")).toBeVisible();
  expect(within(screen.getByRole("region", { name: "异常记录" })).queryByRole("table")).not.toBeInTheDocument();
  expect(screen.queryByText("来源版本")).not.toBeInTheDocument();
  expect(screen.queryByText(/本次缺失列/)).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /返回项目产出/ }));
  expect(navigate).toHaveBeenCalledWith("/outputs/projects/12");
});

it("opens jobs by task number and preserves server pagination", async () => {
  jobs.mockResolvedValue({ items: [outputJobFixture], count: 21 });
  const navigate = vi.fn();
  render(<AppProviders><OutputTasks projectId={12} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "#3" }));
  expect(navigate).toHaveBeenCalledWith("/outputs/jobs/3");
  expect(screen.queryByRole("columnheader", { name: "来源版本" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(jobs).toHaveBeenLastCalledWith(12, { offset: 20, limit: 20 }, expect.any(AbortSignal)));
});

it("shows version, deletion verification and safe failure context beside compact numeric counts", async () => {
  jobs.mockResolvedValue({ count: 2, items: [
    { ...outputJobFixture, id: 1, source_version: 7, status: "FAILED", deletion_status: "VERIFIED", error_code: "invalid_field_mapping", processed_count: 1024, updated_count: 12, error_count: 3, deleted_count: 0 },
    { ...outputJobFixture, id: 2, source_version: 8, deletion_status: "PENDING_VERIFICATION", error_code: "" },
  ] });
  render(<AppProviders><OutputTasks projectId={12} navigate={vi.fn()} /></AppProviders>);
  const first = (await screen.findByRole("button", { name: "#1" })).closest("tr")!;
  expect(within(first).getByText("来源 v7")).toBeVisible();
  expect(within(first).getByText("已核实")).toBeVisible();
  expect(within(first).getByText("1 / 4 次")).toBeVisible();
  for (const [label, count] of [["处理", "1,024"], ["更新", "12"], ["异常", "3"], ["删除", "0"]]) {
    expect(within(first).getByText(label).parentElement).toHaveTextContent(`${label}${count}`);
  }
  const reason = within(first).getByText(/字段映射无效/);
  fireEvent.mouseOver(reason);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("字段映射无效，请检查来源列和标准字段映射；原有数据已保留");
  const second = screen.getByRole("button", { name: "#2" }).closest("tr")!;
  expect(within(second).getByText("待核实")).toBeVisible();
  expect(within(second).queryByText(/字段映射无效/)).not.toBeInTheDocument();
  expect(screen.getAllByRole("columnheader")).toHaveLength(7);
});

it("distinguishes unmatched staff, unidentified people and duplicate rows", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "PARTIAL", error_code: "row_errors" },
    errors: ["person_not_found", "unidentified_person", "duplicate_business_key"].map((code, index) => ({
      id: index + 1,
      row_index: index + 2,
      source_record_key: `r${index}`,
      code,
      raw_fields: {},
      missing_columns: [],
    })),
    error_count: 3,
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("工号未匹配人员主库，请核对工号或补齐人员资料")).toBeVisible();
  expect(screen.getByText("无法识别人员，请填写工号；外部人员需明确人员类型和姓名")).toBeVisible();
  expect(screen.getByText("同组记录内容完全相同、来源标识冲突或含异常字段，请在源表核对；内容可区分的同人同日多条产出允许同步")).toBeVisible();
});

it("explains why a table belonging to another project imported no rows", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "FAILED", error_code: "project_name_not_found" },
    errors: [], error_count: 0,
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("未找到与当前项目名称一致的记录，请核对绑定的表格和项目名称，历史产出已保留")).toBeVisible();
});

it.each([
  ["row_reconciliation_unverified", "无法核实多条明细的新旧替换关系，已停止本次同步并保留旧记录；请核对完整原始来源，若修改过日期，请将新旧日期都纳入同步范围后重试。"],
  ["external_identity_reconciliation_required", "已拆分人员的源表明细发生变化，无法自动确定归属；旧产出已保留，请联系外部人员管理员核对后再同步。"],
  ["unsupported_source_formula", "计算结果兼容读取未启用，请联系管理员；历史数据已保留。"],
  ["calculated_source_incomplete", "公式计算结果未完整返回，已停止同步并保留历史记录。"],
  ["calculated_source_changed", "读取期间公式计算结果发生变化，将有限重试；历史记录已保留。"],
  ["source_formula_not_expanded", "公式未返回计算结果，已停止同步并保留历史记录，请检查源表。"],
  ["invalid_output_headers", "未识别到日期或人员标识列，已停止同步，请检查表头和字段映射。"],
])("explains safe sync failure %s without showing a generic failure", async (code, message) => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "FAILED", error_code: code },
    errors: [],
    error_count: 0,
  });
  render(
    <AppProviders>
      <OutputJobDetail jobId={3} navigate={vi.fn()} />
    </AppProviders>,
  );
  expect(await screen.findByText(message)).toBeVisible();
});
it("distinguishes retry waiting from queueing and shows attempts and an estimated retry", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "QUEUED", waiting_reason: "retry_wait", attempt: 2, max_attempts: 4, next_retry_at: "2026-11-04T08:05:00Z", error_code: "feishu_rate_limited" }, errors: [], error_count: 0 });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("等待重试")).toBeVisible();
  expect(screen.getByText("2 / 4")).toBeVisible();
  expect(screen.getByText("预计下次重试")).toBeVisible();
  expect(screen.getByText(/飞书请求频率受限/)).toBeVisible();
  expect(screen.queryByText("排队中")).not.toBeInTheDocument();
});

it("shows terminal retry exhaustion without claiming another retry is scheduled", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "FAILED", attempt: 4, max_attempts: 4, retry_exhausted: true, error_code: "feishu_unavailable" }, errors: [], error_count: 0 });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText(/已达到自动重试上限/)).toBeVisible();
  expect(screen.getByText("4 / 4")).toBeVisible();
  expect(screen.queryByText("预计下次重试")).not.toBeInTheDocument();
});
it("keeps a fresh queued task distinct from a retry in the task list", async () => {
  jobs.mockResolvedValue({ count: 2, items: [
    { ...outputJobFixture, id: 1, status: "QUEUED", waiting_reason: "queued", attempt: 0 },
    { ...outputJobFixture, id: 2, status: "QUEUED", waiting_reason: "retry_wait", attempt: 2 },
  ] });
  render(<AppProviders><OutputTasks projectId={12} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("排队中")).toBeVisible();
  expect(screen.getByText("等待重试")).toBeVisible();
  expect(screen.getByText("0 / 4 次")).toBeVisible();
  expect(screen.getByText("2 / 4 次")).toBeVisible();
});

it("shows captured counts, exact sheet location and every field problem", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "PARTIAL", error_code: "row_errors" },
    diagnostics: { evidence_status: "CAPTURED", source_row_count: 30, candidate_row_count: 24, accepted_row_count: 23, failed_row_count: 1, skipped_row_count: 6, issue_count: 2, categories: [{ category: "date", count: 1 }, { category: "number", count: 1 }], skip_reasons: [{ code: "outside_date_range", count: 6 }] },
    error_count: 1,
    errors: [{ id: 1, row_index: 2, source_record_key: "legacy", code: "invalid_date", raw_fields: {}, missing_columns: [], location_kind: "SHEET_ROW", source_row: 42, source_record_id: "", issues: [
      { code: "invalid_date", category: "date", field: "日期", source_value: "11月无效", expected: "有效日期", advice: "填写完整年月日" },
      { code: "invalid_number", category: "number", field: "产出量", source_value: "待补", expected: "有限数字", advice: "填写实际产出数值" },
    ] }],
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("第 42 行")).toBeVisible();
  expect(screen.getByText("11月无效")).toBeVisible();
  expect(screen.getByText("填写实际产出数值")).toBeVisible();
  expect(screen.getByText(/1 条异常记录.*2 项问题/)).toBeVisible();
  expect(screen.getByText("候选记录").parentElement).toHaveTextContent("24");
});

it("uses Base record IDs and explicitly marks unavailable historical row evidence", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: { ...outputJobFixture, status: "PARTIAL" },
    diagnostics: { evidence_status: "LEGACY", categories: [], skip_reasons: [] },
    error_count: 2,
    errors: [
      { id: 1, row_index: 9, source_record_key: "recABC", code: "invalid_date", raw_fields: {}, missing_columns: [], location_kind: "BASE_RECORD", source_record_id: "recABC", source_row: null, issues: [] },
      { id: 2, row_index: 12, source_record_key: "r12", code: "invalid_number", raw_fields: {}, missing_columns: [], location_kind: "UNKNOWN", source_record_id: "", source_row: null, issues: [] },
    ],
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("记录 recABC")).toBeVisible();
  expect(screen.getByText("历史任务未保存完整行级证据，无法还原准确行号及全部字段问题。")).toBeVisible();
  expect(screen.getByText("位置未记录")).toBeVisible();
  expect(screen.queryByText("第 9 行")).not.toBeInTheDocument();
});

it("filters diagnostic categories through the server and resets pagination", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: outputJobFixture, errors: [], error_count: 21, diagnostics: { evidence_status: "CAPTURED", categories: [{ category: "date", count: 21 }], skip_reasons: [] } });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByTitle("2"));
  await waitFor(() => expect(job).toHaveBeenLastCalledWith(3, 20, expect.any(AbortSignal)));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "异常类别筛选" }));
  fireEvent.click(await screen.findByText("日期问题（21）"));
  await waitFor(() => expect(job).toHaveBeenLastCalledWith(3, 0, expect.any(AbortSignal), true, "date", ""));
});

it("exports every authorized error page and protects CSV formula values", async () => {
  const create = vi.fn<(blob: Blob) => string>(() => "blob:diagnostics");
  const revoke = vi.fn();
  vi.stubGlobal("URL", class extends URL { static createObjectURL = create; static revokeObjectURL = revoke; });
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
  job.mockReset();
  const row = { id: 1, row_index: 1, code: "invalid_date", source_record_key: "", raw_fields: {}, missing_columns: [], location_kind: "SHEET_ROW", source_row: 42, source_record_id: "", issues: [{ code: "invalid_date", category: "date", field: "日期", source_value: "=HYPERLINK(1)", expected: "有效日期", advice: "填写完整年月日" }] };
  job.mockImplementation((_id, offset) => Promise.resolve({ job: { ...outputJobFixture, status: "PARTIAL" }, errors: offset ? [{ ...row, id: 2, source_row: 99 }] : [row], error_count: 2 }));
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "导出异常清单" }));
  await waitFor(() => expect(create).toHaveBeenCalledOnce());
  const blob = create.mock.calls[0][0] as Blob;
  const text = await new Promise<string>((resolve) => { const reader = new FileReader(); reader.onload = () => resolve(String(reader.result)); reader.readAsText(blob); });
  expect(text).toContain("第 42 行");
  expect(text).toContain("第 99 行");
  expect(text).toContain("'=HYPERLINK(1)");
  expect(job).toHaveBeenLastCalledWith(3, 1, expect.any(AbortSignal), true, "", "");
  expect(revoke).toHaveBeenCalledWith("blob:diagnostics");
  click.mockRestore();
  vi.unstubAllGlobals();
});

it("shows skip reasons and visible cause totals without conflating rows and issues", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "PARTIAL" }, errors: [], error_count: 1,
    diagnostics: { evidence_status: "CAPTURED", failed_row_count: 1, issue_count: 2, categories: [{ category: "date", count: 2 }], skip_reasons: [{ code: "outside_date_range", count: 6 }] },
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("同步范围外 6")).toBeVisible();
  expect(screen.getByText("日期问题 2")).toBeVisible();
});

it("does not download a partially read export if a later authorized request fails", async () => {
  const create = vi.fn();
  vi.stubGlobal("URL", class extends URL { static createObjectURL = create; });
  job.mockReset();
  job.mockImplementation((_id, offset) => offset ? Promise.reject(new Error("导出读取失败")) : Promise.resolve({
    job: { ...outputJobFixture, status: "PARTIAL" }, error_count: 2,
    errors: [{ id: 1, row_index: 1, code: "invalid_date", source_record_key: "", raw_fields: {}, missing_columns: [] }],
  }));
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "导出异常清单" }));
  expect(await screen.findByText("导出读取失败")).toBeVisible();
  expect(create).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it("applies a field filter from the first server page", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: outputJobFixture, errors: [], error_count: 21 });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  const field = await screen.findByRole("searchbox", { name: "异常字段筛选" });
  fireEvent.change(field, { target: { value: "产出量" } });
  fireEvent.keyDown(field, { key: "Enter", code: "Enter", charCode: 13, keyCode: 13 });
  await waitFor(() => expect(job).toHaveBeenLastCalledWith(3, 0, expect.any(AbortSignal), true, "", "产出量"));
});

it("rejects an export when the job version changes during pagination", async () => {
  const create = vi.fn();
  vi.stubGlobal("URL", class extends URL { static createObjectURL = create; });
  job.mockReset();
  job.mockResolvedValueOnce({ job: outputJobFixture, errors: [], error_count: 1 }).mockResolvedValue({ job: { ...outputJobFixture, version: outputJobFixture.version + 1 }, errors: [], error_count: 0 });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "导出异常清单" }));
  expect(await screen.findByText("任务状态已变化，请刷新后重新导出。")).toBeVisible();
  expect(create).not.toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it("marks unavailable read evidence instead of implying zero processed rows", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "FAILED", processed_count: 0 }, errors: [], error_count: 0, diagnostics: { evidence_status: "NOT_READ" } });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("尚未读取到行数据")).toBeVisible();
  expect(screen.getByText("处理").parentElement).toHaveTextContent("未获取");
});

it("shows the source failure instead of labeling an unread attempt as field validation", async () => {
  job.mockReset();
  job.mockResolvedValue({ job: { ...outputJobFixture, status: "FAILED", error_code: "source_permission_denied", error_message: "飞书来源授权不足，请检查应用权限与表格授权后重新同步" }, errors: [], error_count: 0,
    diagnostics: { evidence_status: "NOT_READ" }, schema_attempts: [{ attempt: 1, status: "FAILED", field_mapping: {}, missing_columns: ["优秀绩效"] }],
  });
  render(<AppProviders><OutputJobDetail jobId={3} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("飞书来源授权不足，请检查应用权限与表格授权后重新同步")).toBeVisible();
  expect(screen.queryByText("字段校验失败，历史产出保留")).not.toBeInTheDocument();
  expect(screen.queryByText(/本次缺失列/)).not.toBeInTheDocument();
});

it.each([
  ["/outputs", "返回产出收集", "/outputs"],
  ["/workbench/reports/9", "返回周报详情", "/workbench/reports/9"],
])("returns OutputJobDetail to its %s origin when entered from there", async (origin, label, expected) => {
  sessionStorage.clear();
  job.mockReset();
  job.mockResolvedValue({ job: outputJobFixture, errors: [], error_count: 0 });
  const navigate = vi.fn();
  const view = render(
    <AppProviders>
      <PilotNavigationProvider path={origin} userId={7}>
        <div>Origin</div>
      </PilotNavigationProvider>
    </AppProviders>,
  );
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider path="/outputs/jobs/3" userId={7}>
        <OutputJobDetail jobId={3} navigate={navigate} />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole("button", { name: label }));
  expect(navigate).toHaveBeenCalledWith(expected);
});

it("displays project name and sync time in OutputJobDetail title without internal auto-increment ID (R26-01)", async () => {
  job.mockReset();
  job.mockResolvedValue({
    job: {
      ...outputJobFixture,
      id: 3086,
      project_name: "QA-电商语音-甲",
      requested_at: "2026-12-20T02:30:00Z",
    },
    errors: [],
    error_count: 0,
  });
  render(<AppProviders><OutputJobDetail jobId={3086} navigate={vi.fn()} /></AppProviders>);
  expect(await screen.findByRole("heading", { name: "QA-电商语音-甲 · 产出同步任务（2026-12-20 10:30）" })).toBeVisible();
  expect(screen.queryByText(/同步任务 #3086/)).not.toBeInTheDocument();
});
