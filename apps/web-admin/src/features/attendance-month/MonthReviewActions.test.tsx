import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthReviewActions } from "./MonthReviewActions";
it("reviews the whole change once and requires a return reason", () => {
  const review = vi.fn();
  render(
    <AppProviders>
      <MonthReviewActions pending={false} onReview={review} />
    </AppProviders>,
  );
  expect(screen.queryByLabelText("出勤天数")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "驳回本次变更" }));
  expect(review).not.toHaveBeenCalled();
  expect(screen.getByText("请填写驳回原因")).toBeVisible();
  fireEvent.change(screen.getByLabelText("人事核对意见"), {
    target: { value: "请补全备注" },
  });
  fireEvent.click(screen.getByRole("button", { name: "驳回本次变更" }));
  expect(review).toHaveBeenCalledWith("RETURN", "请补全备注");
  fireEvent.click(screen.getByRole("button", { name: "通过本次变更" }));
  expect(review).toHaveBeenLastCalledWith("APPROVE", "请补全备注");
});
