import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ApiError } from "../projects/api";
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

it("clears terminal 404 denial and loads data when switching to another ownerId", async () => {
  api.summary.mockReset();
  api.summary.mockImplementation((_month: string, _offset: number, _signal: AbortSignal, ownerId?: number) => {
    if (ownerId === 101) return Promise.reject(new ApiError(404, "未找到 PM 汇总"));
    return Promise.resolve({
      scope: "PM",
      total: 1,
      items: [
        {
          person_id: 6,
          employee_no: "E6",
          name: "员工乙",
          project_days: "12",
          department_days: null,
          total_days: "12",
          missing_count: 0,
          duplicate_count: 0,
          owners: [],
        },
      ],
    });
  });
  const view = render(
    <AppProviders>
      <MonthSummary month="2026-10" ownerId={101} />
    </AppProviders>,
  );
  expect(await screen.findByText(/当前无权访问或记录不存在/)).toBeVisible();
  view.rerender(
    <AppProviders>
      <MonthSummary month="2026-10" ownerId={202} />
    </AppProviders>,
  );
  expect(await screen.findByText("员工乙")).toBeVisible();
});
