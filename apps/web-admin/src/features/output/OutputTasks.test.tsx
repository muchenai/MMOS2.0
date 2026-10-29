import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { outputJobFixture } from "../../test/outputFixtures";
import type { Schema } from "../projects/api";
import { OutputJobDetail } from "./OutputTasks";
const { job } = vi.hoisted(() => ({ job: vi.fn() }));
vi.mock("./api", async (original) => ({
  ...(await original<object>()),
  outputApi: { job },
}));
it("shows operator, immutable dates and paginated source anomalies without raw job snapshots", async () => {
  const detail: Schema["OutputJobDetail"] = {
    job: outputJobFixture,
    error_count: 21,
    errors: [
      {
        id: 1,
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
  expect(await screen.findByText("实际表头：日期、工号、新产量")).toBeVisible();
  expect(screen.getByText("保存的映射：产出量 ← 旧产量")).toBeVisible();
  expect(screen.getByText("第 1 次字段校验失败，历史产出保留")).toBeVisible();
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
