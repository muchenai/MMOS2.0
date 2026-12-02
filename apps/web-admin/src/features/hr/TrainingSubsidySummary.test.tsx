import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { TrainingSubsidySummary } from "./TrainingSubsidySummary";
import { hrApi } from "./api";

vi.mock("./api", () => ({ hrApi: { recordLocalTrainingAction: vi.fn() } }));

it("shows a real zero amount and lets restricted views see state without any amount", () => {
  const { rerender } = render(<TrainingSubsidySummary candidateId={1} reload={() => {}}
    subsidy={{ state: "generated", basis: "day_one", can_retry: false, money: { days: "0.0", unit_rate: 80, amount: 0, history: [] } }} />);
  expect(screen.getByText("0 元")).toBeInTheDocument();
  rerender(<TrainingSubsidySummary candidateId={1} reload={() => {}}
    subsidy={{ state: "generated", basis: "day_one", can_retry: false, money: null }} />);
  expect(screen.getByText("应发已生成")).toBeInTheDocument();
  expect(screen.queryByText("0 元")).not.toBeInTheDocument();
  expect(screen.queryByText("单价")).not.toBeInTheDocument();
});

it("keeps training days visible and hides payroll amounts in project profiles", () => {
  render(<TrainingSubsidySummary showAmounts={false} reload={() => {}}
    subsidy={{ state: "generated", basis: "day_one", can_retry: false, money: { days: "2", unit_rate: 80, amount: 160, history: [] } }} />);
  expect(screen.getByText("2 天")).toBeInTheDocument();
  expect(screen.queryByText(/单价|应发金额|160 元|80 元/)).not.toBeInTheDocument();
});

it("reads failed state without writing and retries the same candidate only on action", async () => {
  const submit = vi.mocked(hrApi.recordLocalTrainingAction).mockResolvedValue(true);
  const reload = vi.fn();
  render(<TrainingSubsidySummary candidateId={39} reload={reload}
    subsidy={{ state: "failed", basis: "corrected", can_retry: true, money: null }} />);
  expect(screen.getByText("培训应发生成失败")).toBeInTheDocument();
  expect(submit).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "重试生成培训应发" }));
  expect(submit).toHaveBeenCalledWith(39, { action: "retry_subsidy" });
  await vi.waitFor(() => expect(reload).toHaveBeenCalledOnce());
});
