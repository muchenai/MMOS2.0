import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthRemovalConfirmation } from "./MonthRemovalConfirmation";

it("keeps missing effective rows unless explicitly selected, and binds the chosen version", () => {
  const confirm = vi.fn();
  render(
    <AppProviders>
      <MonthRemovalConfirmation
        token="preview-a"
        rows={[{ id: 8, version: 4, name: "员工甲", target_name: "项目甲" }]}
        pending={false}
        onConfirm={confirm}
      />
    </AppProviders>,
  );
  expect(
    screen.getByRole("checkbox", { name: "移除 员工甲 项目甲" }),
  ).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "确认本次变更" }));
  expect(confirm).toHaveBeenLastCalledWith([]);
  fireEvent.click(screen.getByRole("checkbox", { name: "移除 员工甲 项目甲" }));
  fireEvent.click(screen.getByRole("button", { name: "确认本次变更" }));
  expect(confirm).toHaveBeenLastCalledWith([{ id: 8, version: 4 }]);
});

it("invalidates removal selections when the preview changes", () => {
  const confirm = vi.fn();
  const rows = [{ id: 8, version: 4, name: "员工甲", target_name: "项目甲" }];
  const view = render(
    <AppProviders>
      <MonthRemovalConfirmation
        token="preview-a"
        rows={rows}
        pending={false}
        onConfirm={confirm}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("checkbox", { name: "移除 员工甲 项目甲" }));
  view.rerender(
    <AppProviders>
      <MonthRemovalConfirmation
        token="preview-b"
        rows={[{ ...rows[0], version: 5 }]}
        pending={false}
        onConfirm={confirm}
      />
    </AppProviders>,
  );
  expect(
    screen.getByRole("checkbox", { name: "移除 员工甲 项目甲" }),
  ).not.toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "确认本次变更" }));
  expect(confirm).toHaveBeenLastCalledWith([]);
});
