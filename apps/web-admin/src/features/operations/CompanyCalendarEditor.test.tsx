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

beforeEach(() => {
  vi.clearAllMocks();
  get.mockImplementation((path: string) => {
    if (path.endsWith("/sync-policy")) {
      return Promise.resolve(ok({ company_id: 1, enabled: false, version: 0, granted_by_id: null, scheduler_enabled: false, year_status: {} }));
    }
    return Promise.resolve(ok({ items: [], missing_days: [] }));
  });
  post.mockResolvedValue(ok({
    company_id: 1,
    year: Number(yearMonth.slice(0, 4)),
    token: "signed-preview",
    digest: "a".repeat(64),
    source_url: "https://example.com/calendar.json",
    papers: [],
    fetched_at: "2026-10-27T09:00:00Z",
    checked_at: "2026-10-27T09:00:00Z",
    expires_at: "2100-01-01T00:00:00Z",
    changed_count: 1,
    manual_count: 0,
    protected_count: 0,
    historical_effects: false,
    affected_months: [],
    changes: [{ day: `${yearMonth}-01`, previous: null, previous_version: null, is_working_day: true, category: "WEEKDAY", holiday_name: "", protected: false, financial: false }],
  }));
  put.mockResolvedValue(ok({ saved: 2, items: [] }));
});

it("auto-selects sole company, preserves annual preview after manual save, and sends one batch request", async () => {
  render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  expect(screen.queryByText("请选择日历所属公司")).not.toBeInTheDocument();
  expect(await screen.findByText(/人工维护优先/)).toBeInTheDocument();

  // Open annual preview before manual save
  fireEvent.click(await screen.findByRole("button", { name: "预览年度日历" }));
  await screen.findByRole("button", { name: "确认应用年度日历" });

  // Select two days and mark them working in a single batch call
  fireEvent.click(await screen.findByRole("checkbox", { name: `选择 ${yearMonth}-01` }));
  fireEvent.click(screen.getByRole("checkbox", { name: `选择 ${yearMonth}-02` }));
  fireEvent.click(screen.getByRole("button", { name: "标记选中日为工作日" }));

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
  expect(await screen.findByText(/已保存 2 天/)).toBeInTheDocument();
  // Annual preview stays mounted and displays manual-update hint
  expect(screen.getByRole("button", { name: "确认应用年度日历" })).toBeInTheDocument();
  expect(screen.getByText(/手工日历已更新/)).toBeInTheDocument();
});
