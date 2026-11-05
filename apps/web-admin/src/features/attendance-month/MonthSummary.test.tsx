import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { MonthSummary } from "./MonthSummary";
const api = vi.hoisted(() => ({ summary: vi.fn() }));
vi.mock("./api", () => ({ monthApi: api }));
it("shows known totals with missing counts and expands the PM breakdown without zero-filling", async () => {
  api.summary.mockResolvedValue({
    scope: "GLOBAL",
    total: 1,
    items: [
      {
        person_id: 5,
        employee_no: "E5",
        name: "员工甲",
        project_days: "15",
        department_days: null,
        total_days: "15",
        missing_count: 1,
        duplicate_count: 1,
        owners: [
          {
            owner_pm_id: 3,
            owner_pm_name: "王PM",
            project_days: "15",
            department_days: null,
            total_days: "15",
            missing_count: 1,
          },
        ],
      },
    ],
  });
  render(
    <AppProviders>
      <MonthSummary month="2026-10" />
    </AppProviders>,
  );
  await screen.findByText("员工甲");
  expect(screen.getAllByText("—").length).toBeGreaterThan(0);
  expect(screen.getAllByText("15").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: /expand|展开/i }));
  expect(await screen.findByText("王PM")).toBeVisible();
  expect(screen.getAllByText("—").length).toBe(2);
});
