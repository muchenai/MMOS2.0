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
