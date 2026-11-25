import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { peopleDashboardApi } from "./peopleDashboardApi";
import { PeopleDashboardPage } from "./PeopleDashboardPage";

vi.mock("../operations/OperatingChart", () => ({ OperatingChart: () => null }));
vi.mock("./peopleDashboardApi", () => ({
  peopleDashboardApi: {
    read: vi.fn(),
    details: vi.fn(),
  },
}));

const summary = {
  period: { date_from: "2026-11-01", date_to: "2026-11-25", available_until: "2026-11-25", timezone: "Asia/Shanghai" },
  computed_at: "2026-11-25T10:00:00+08:00",
  data_state: "INCOMPLETE",
  source_status: "NEEDS_CONFIRMATION",
  source_fields: { hire_date: "hr.Person.hire_date" },
  source_field_status: { hire_date: "NEEDS_CONFIRMATION" },
  cards: {
    active: { people_count: 2, event_count: 0 },
    hire: { people_count: 0, event_count: 0 },
    leave: { people_count: 1, event_count: 1 },
  },
  dimension: "department",
  structure: [{ key: "department:1", label: "研发", people_count: 2, ratio: 1, state: "VALID" }],
  trend: [{ period_start: "2026-11-01", period_end: "2026-11-25", hire_people: 0, leave_people: 1 }],
  issues: [{ code: "hire_date_missing", count: 2, message: "部分人员缺少可核实的入职日期" }],
};

const details = {
  count: 1,
  people_count: 1,
  data_state: "INCOMPLETE",
  issues: summary.issues,
  items: [{
    person_id: 2,
    employee_no: "E2",
    name: "李四",
    event_type: "LEAVE",
    business_date: "2026-11-20",
    period: "2026-11",
    on_duty_days: 20,
    department_id: 1,
    department_name: "研发",
    position_id: 2,
    position_name: "工程师",
    employment_type: "FULL_TIME",
    source_type: "RESIGNATION",
    source_id: 12,
    source_version: 1,
    validity: "VALID",
  }],
};

it("renders shared period cards, source status, structure and drill-down details", async () => {
  vi.mocked(peopleDashboardApi.read).mockResolvedValue(summary as never);
  vi.mocked(peopleDashboardApi.details).mockResolvedValue(details as never);

  render(
    <AppProviders>
      <PeopleDashboardPage />
    </AppProviders>,
  );

  expect(await screen.findByRole("heading", { name: "人事看板" })).toBeVisible();
  expect(screen.getByText("部分人员缺少可核实的入职日期")).toBeVisible();
  expect(screen.getAllByText("研发").length).toBeGreaterThan(0);
  expect(screen.getAllByText("2").length).toBeGreaterThan(0);

  fireEvent.click(screen.getByRole("button", { name: /离职/ }));
  await waitFor(() => expect(peopleDashboardApi.details).toHaveBeenCalled());
  expect(await screen.findByText("李四")).toBeVisible();
  const tables = screen.getAllByRole("table");
  expect(within(tables[tables.length - 1]).getByText("2026-11-20")).toBeVisible();
});
