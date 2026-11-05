import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthRowEditor } from "./MonthRowEditor";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

it("edits business values while preserving the stable effective identity and version", () => {
  const save = vi.fn();
  render(
    <AppProviders>
      <MonthRowEditor
        row={{
          id: 8,
          version: 4,
          name: "员工甲",
          employee_no: "E1",
          target_name: "部门甲",
          values: {
            employee_type: "线上",
            wage_days: "5",
            attendance_days: "5",
          },
        }}
        ownerName="王PM"
        month="2026-10"
        pending={false}
        onSave={save}
      />
    </AppProviders>,
  );
  expect(screen.getByLabelText("工号")).toBeDisabled();
  expect(screen.getByLabelText("归集对象")).toBeDisabled();
  fireEvent.change(screen.getByLabelText("出勤天数"), {
    target: { value: "6" },
  });
  fireEvent.click(screen.getByRole("button", { name: "提交修改" }));
  expect(save).toHaveBeenCalledWith(
    8,
    4,
    expect.objectContaining({ attendance_days: "6" }),
  );
});

it("closes editing on permission changes before a stale save can be used", () => {
  const save = vi.fn();
  render(
    <AppProviders>
      <MonthRowEditor
        row={{
          id: 8,
          version: 4,
          name: "员工甲",
          employee_no: "E1",
          target_name: "部门甲",
          values: {},
        }}
        ownerName="王PM"
        month="2026-10"
        pending={false}
        onSave={save}
      />
    </AppProviders>,
  );
  expect(screen.getByRole("button", { name: "提交修改" })).toBeInTheDocument();
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  expect(
    screen.queryByRole("button", { name: "提交修改" }),
  ).not.toBeInTheDocument();
  expect(save).not.toHaveBeenCalled();
});
