import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthRosterFill } from "./MonthRosterFill";
const api = vi.hoisted(() => ({
  targets: vi.fn(),
  ensure: vi.fn(),
  roster: vi.fn(),
  fill: vi.fn(),
}));
vi.mock("./api", () => ({ monthApi: api }));
it("fills selected people only within the chosen stable target while preserving selections across searches", async () => {
  api.targets.mockResolvedValue({
    total: 1,
    items: [
      {
        target_type: "DEPARTMENT",
        target_id: 13,
        code: "D13",
        name: "交付线甲",
      },
    ],
  });
  api.ensure.mockResolvedValue({ id: 11 });
  api.roster.mockResolvedValue({
    items: [
      {
        person_id: 5,
        person_key: "p5",
        employee_no: "E5",
        name: "员工甲",
        eligible: true,
        roles: [],
        reason: "",
      },
      {
        person_id: 6,
        person_key: "p6",
        employee_no: "E6",
        name: "员工乙",
        eligible: true,
        roles: [],
        reason: "",
      },
    ],
  });
  let complete!: (value: { id: number; status: string }) => void;
  api.fill.mockImplementationOnce(
    () =>
      new Promise((resolve) => {
        complete = resolve;
      }),
  );
  const created = vi.fn();
  const pending = vi.fn();
  render(
    <AppProviders>
      <MonthRosterFill
        ownerId={3}
        month="2026-10"
        onCreated={created}
        onDenied={() => {}}
        onPendingChange={pending}
      />
    </AppProviders>,
  );
  fireEvent.mouseDown(await screen.findByLabelText("填补归集对象"));
  fireEvent.click(
    await screen.findByText("部门 · 交付线甲", {
      selector: ".ant-select-item-option-content",
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "载入对象人员名单" }));
  fireEvent.click(await screen.findByRole("checkbox", { name: "填补 员工甲" }));
  fireEvent.change(screen.getByLabelText("员工甲 出勤天数"), {
    target: { value: "5" },
  });
  fireEvent.change(screen.getByLabelText("填补人员搜索"), {
    target: { value: "员工乙" },
  });
  fireEvent.keyDown(screen.getByLabelText("填补人员搜索"), {
    key: "Enter",
    code: "Enter",
  });
  fireEvent.click(screen.getByRole("checkbox", { name: "填补 员工乙" }));
  fireEvent.click(screen.getByRole("button", { name: "预览所选人员" }));
  expect(api.fill).not.toHaveBeenCalled();
  expect(screen.getByText("确认填报内容")).toBeVisible();
  expect(screen.getByText("员工甲")).toBeVisible();
  expect(screen.getByText("员工乙")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "确认提交出勤" }));
  await waitFor(() =>
    expect(api.fill).toHaveBeenCalledWith(
      11,
      expect.objectContaining({
        target_kind: "DEPARTMENT",
        target_id: 13,
        rows: [
          expect.objectContaining({ person_id: 5, attendance_days: "5" }),
          expect.objectContaining({ person_id: 6 }),
        ],
      }),
    ),
  );
  expect(screen.getByLabelText("填补归集对象")).toBeDisabled();
  expect(pending).toHaveBeenLastCalledWith(true);
  await act(async () => complete({ id: 21, status: "APPLIED" }));
  expect(created).toHaveBeenCalledWith(21);
  expect(pending).toHaveBeenLastCalledWith(false);
});
