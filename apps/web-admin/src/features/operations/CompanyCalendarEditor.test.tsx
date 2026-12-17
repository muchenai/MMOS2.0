import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CompanyCalendarEditor } from "./CompanyCalendarEditor";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });

const yearMonth = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
}).format(new Date()).slice(0, 7);
const year = Number(yearMonth.slice(0, 4));

beforeEach(() => {
  vi.clearAllMocks();
  window.localStorage.clear();
  window.sessionStorage.clear();
  get.mockResolvedValue(ok({
    items: [
      { id: 1, company_id: 1, day: `${yearMonth}-03`, is_working_day: false, version: 1, source: "HOLIDAY_CN", category: "HOLIDAY", holiday_name: "清明节" },
      { id: 2, company_id: 1, day: `${yearMonth}-04`, is_working_day: true, version: 2, source: "MANUAL", category: "MANUAL", holiday_name: "" },
    ],
    missing_days: [],
  }));
  post.mockResolvedValue(ok({
    company_id: 1,
    year,
    token: "signed-preview",
    digest: "a".repeat(64),
    source_url: "https://example.com/calendar.json",
    papers: [],
    fetched_at: "2026-10-27T09:00:00Z",
    checked_at: "2026-10-27T09:00:00Z",
    expires_at: "2100-01-01T00:00:00Z",
    changed_count: 1,
    manual_count: 1,
    protected_count: 0,
    historical_effects: false,
    affected_months: [],
    changes: [{ day: `${yearMonth}-01`, previous: null, previous_version: null, is_working_day: true, category: "WEEKDAY", holiday_name: "", protected: false, financial: false }],
  }));
  put.mockResolvedValue(ok({ saved: 2, items: [] }));
});

it("renders clean month grid without intro banners or auto-refresh controls, and saves selected days in one batch request", async () => {
  render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  expect(screen.queryByText("请选择日历所属公司")).not.toBeInTheDocument();
  expect(screen.queryByText(/明确维护公司工作日历/)).not.toBeInTheDocument();
  expect(screen.queryByText(/自动刷新/)).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "重新读取日历" })).not.toBeInTheDocument();

  // Month grid renders holiday and manual markers cleanly
  expect(await screen.findByText("清明节")).toBeInTheDocument();
  expect(screen.getByText("人工")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalledWith(expect.stringContaining("sync-policy"), expect.anything());

  // Select two days from the grid and mark them working in one batch request
  const firstDay = screen.getByRole("checkbox", { name: `选择 ${yearMonth}-01` });
  const secondDay = screen.getByRole("checkbox", { name: `选择 ${yearMonth}-02` });
  fireEvent.click(firstDay);
  fireEvent.click(secondDay);
  expect(firstDay).toHaveAttribute("aria-checked", "true");
  expect(screen.getByText("已选 2 天")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "设为工作日" }));

  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith("/api/v1/organization/calendar-days/batch", {
    body: {
      company_id: 1,
      items: [
        { day: `${yearMonth}-01`, is_working_day: true, version: null },
        { day: `${yearMonth}-02`, is_working_day: true, version: null },
      ],
    },
  });
  await waitFor(() => expect(screen.queryByText("已选 2 天")).not.toBeInTheDocument());

  // Annual generation opens inside a modal
  fireEvent.click(screen.getByRole("button", { name: `生成 ${year} 年日历` }));
  expect(await screen.findByRole("button", { name: "确认应用" })).toBeInTheDocument();
});
