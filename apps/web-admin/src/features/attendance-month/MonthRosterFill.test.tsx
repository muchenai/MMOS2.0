import { fireEvent, render, screen, waitFor } from "@testing-library/react";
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
  api.fill.mockResolvedValue({ id: 21, status: "APPLIED" });
  const created = vi.fn();
  render(
    <AppProviders>
      <MonthRosterFill
        ownerId={3}
        month="2026-10"
        onCreated={created}
        onDenied={() => {}}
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
  fireEvent.click(screen.getByRole("button", { name: "提交所选人员填补" }));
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
  expect(created).toHaveBeenCalledWith(21);
});
