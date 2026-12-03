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

it("preserves zero and null values, validates typed days and requires remarks for a zero extra amount", () => {
  const save = vi.fn();
  render(<AppProviders><MonthRowEditor ownerName="归属 PM" month="2026-10" pending={false} onSave={save}
    row={{ id: 8, version: 4, name: "员工甲", employee_no: "E1", target_name: "项目甲",
      values: { employee_type: "线下", wage_days: 0, attendance_days: 8, extra_amount: null, remarks: null } }} /></AppProviders>);
  const days = screen.getByRole("textbox", { name: "工资天数" });
  const extra = screen.getByLabelText("额外金额");
  const submit = screen.getByRole("button", { name: "提交修改" });
  expect(days).toHaveValue("0");
  expect(days).toHaveAttribute("inputmode", "decimal");
  expect(screen.getByLabelText("出勤天数")).toHaveValue("8");
  expect(extra).toHaveValue("");
  fireEvent.change(days, { target: { value: "-1" } });
  fireEvent.click(submit);
  expect(screen.getByText("工资天数和出勤天数必填且须为非负数")).toBeVisible();
  fireEvent.change(days, { target: { value: "0" } });
  fireEvent.change(extra, { target: { value: "0" } });
  fireEvent.click(submit);
  expect(screen.getByText("额外金额须填写备注")).toBeVisible();
  expect(save).not.toHaveBeenCalled();
  const remarks = screen.getByRole("textbox", { name: "备注" });
  expect(remarks).toHaveAttribute("inputmode", "text");
  fireEvent.change(remarks, { target: { value: "更正" } });
  fireEvent.click(submit);
  expect(save).toHaveBeenCalledWith(8, 4, { employee_type: "线下", wage_days: "0", attendance_days: "8", performance_amount: "", extra_amount: "0", remarks: "更正" });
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
