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

it("maintains statutory paid holidays (N) for unlocked months and locks archived months read-only", async () => {
  const daysInMonth = new Date(year, Number(yearMonth.slice(5, 7)), 0).getDate();
  const fullMonthItems = Array.from({ length: daysInMonth }, (_, i) => {
    const d = String(i + 1).padStart(2, "0");
    const isHoliday = i + 1 === 3;
    return {
      id: i + 1,
      company_id: 1,
      day: `${yearMonth}-${d}`,
      is_working_day: !isHoliday,
      is_statutory_paid_holiday: false,
      version: 1,
      source: "HOLIDAY_CN",
      category: isHoliday ? "HOLIDAY" : "WEEKDAY",
      holiday_name: isHoliday ? "清明节" : "",
    };
  });
  get.mockImplementation(async (path: string) => {
    if (path.includes("statutory-paid")) {
      return ok({
        company_id: 1,
        month: yearMonth,
        configured: false,
        source: "NONE",
        source_ref: "",
        calendar_digest: "",
        paid_dates: [],
        version: 0,
        editable: true,
        locked: false,
        lock_reason: "",
        stale: false,
      });
    }
    return ok({ items: fullMonthItems, missing_days: [] });
  });
  put.mockResolvedValue(ok({
    company_id: 1,
    month: yearMonth,
    configured: true,
    source: "DATABASE",
    source_ref: "国办发2026号",
    calendar_digest: "d".repeat(64),
    paid_dates: [`${yearMonth}-03`],
    version: 1,
    editable: true,
    locked: false,
    lock_reason: "",
    stale: false,
    recalculated_trial: true,
  }));

  const { unmount } = render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  expect(await screen.findByText("清明节")).toBeInTheDocument();
  expect(screen.getAllByText(/法定带薪假（N）/).length).toBeGreaterThanOrEqual(2);

  // Select holiday day and open statutory paid maintenance modal
  fireEvent.click(screen.getByRole("checkbox", { name: `选择 ${yearMonth}-03` }));
  fireEvent.click(screen.getByRole("button", { name: "设为法定带薪假" }));

  const refInput = await screen.findByLabelText("法定带薪假核定依据");
  fireEvent.change(refInput, { target: { value: "国办发2026号" } });
  fireEvent.click(screen.getByRole("button", { name: "保存并更新日历统计" }));

  await waitFor(() => expect(put).toHaveBeenCalledWith("/api/v1/organization/calendar-days/statutory-paid", {
    body: {
      company_id: 1,
      month: yearMonth,
      paid_dates: [`${yearMonth}-03`],
      source_ref: "国办发2026号",
    },
  }));
  unmount();

  // Archived/locked month stays read-only
  get.mockImplementation(async (path: string) => {
    if (path.includes("statutory-paid")) {
      return ok({
        company_id: 1,
        month: yearMonth,
        configured: true,
        source: "DATABASE",
        source_ref: "国办发2026号",
        calendar_digest: "d".repeat(64),
        paid_dates: [`${yearMonth}-03`],
        version: 1,
        editable: false,
        locked: true,
        lock_reason: "该月份月薪已归档锁定，法定带薪假配置保持只读",
        stale: false,
      });
    }
    return ok({ items: fullMonthItems, missing_days: [] });
  });
  render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  expect(await screen.findByText("已归档锁定（只读）")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "设为法定带薪假" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "查看法定带薪假（N）" }));
  expect(await screen.findByText("该月份月薪已归档锁定，法定带薪假配置保持只读")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存并更新日历统计" })).not.toBeInTheDocument();
});

it("prunes stale working days from statutory paid modal and displays save errors inside the modal", async () => {
  const daysInMonth = new Date(year, Number(yearMonth.slice(5, 7)), 0).getDate();
  const fullMonthItems = Array.from({ length: daysInMonth }, (_, i) => {
    const d = String(i + 1).padStart(2, "0");
    const isRest = i + 1 === 5;
    return {
      id: i + 1,
      company_id: 1,
      day: `${yearMonth}-${d}`,
      is_working_day: !isRest,
      is_statutory_paid_holiday: isRest,
      version: 1,
      source: "MANUAL",
      category: isRest ? "HOLIDAY" : "MANUAL",
      holiday_name: isRest ? "清明节" : "",
    };
  });
  get.mockImplementation(async (path: string) => {
    if (path.includes("statutory-paid")) {
      return ok({
        company_id: 1,
        month: yearMonth,
        configured: true,
        source: "DATABASE",
        source_ref: "国办发2026号",
        calendar_digest: "stale",
        paid_dates: [`${yearMonth}-03`, `${yearMonth}-05`], // -03 was turned into a working day!
        version: 1,
        editable: true,
        locked: false,
        lock_reason: "",
        stale: true,
      });
    }
    return ok({ items: fullMonthItems, missing_days: [] });
  });
  put.mockResolvedValueOnce({
    data: undefined,
    error: { detail: "测试校验失败：法定带薪假保存异常" },
    response: new Response(null, { status: 422 }),
  });

  render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  expect(await screen.findByText("清明节")).toBeInTheDocument();
  // Only non-working day -05 counts as statutory paid (not stale working day -03)
  expect(screen.getAllByText("法定带薪(N)")).toHaveLength(1);

  fireEvent.click(screen.getByRole("button", { name: "重新核对法定带薪假（N）" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(screen.getByRole("button", { name: "保存并更新日历统计" }));

  // Stale working day -03 must be pruned automatically from payload
  await waitFor(() => expect(put).toHaveBeenCalledWith("/api/v1/organization/calendar-days/statutory-paid", {
    body: {
      company_id: 1,
      month: yearMonth,
      paid_dates: [`${yearMonth}-05`],
      source_ref: "国办发2026号",
    },
  }));
  // Error feedback must appear visibly inside the open modal dialog
  await waitFor(() => expect(dialog).toHaveTextContent("测试校验失败：法定带薪假保存异常"));
});

it("highlights today cell using defined --mmos-accent tokens instead of undefined --mmos-action", async () => {
  const { readFileSync } = await import("node:fs");
  const { resolve } = await import("node:path");
  const css = readFileSync(resolve(import.meta.dirname, "companyCalendar.css"), "utf8");
  expect(css).not.toContain("--mmos-action");
  expect(css).not.toContain("--mmos-shadow-focus");
  expect(css).toMatch(/\.cal-cell--today\s+\.cal-cell__num\s*\{[^}]*background:\s*var\(--mmos-accent,\s*#2268e8\);[^}]*color:\s*#ffffff;/);

  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const todayMonth = today.slice(0, 7);
  const [y, m] = todayMonth.split("-").map(Number);
  const days = new Date(y, m, 0).getDate();
  const items = Array.from({ length: days }, (_, idx) => {
    const day = `${todayMonth}-${String(idx + 1).padStart(2, "0")}`;
    return { day, is_working_day: true, is_holiday: false, is_makeup_workday: false, is_manual_override: false, holiday_name: "", note: "" };
  });
  get.mockImplementation(async (path: string) => {
    if (path.includes("statutory-paid")) {
      return ok({ company_id: 1, month: todayMonth, configured: false, source: "NONE", source_ref: "", calendar_digest: "", paid_dates: [], version: 0, editable: true, locked: false, lock_reason: "", stale: false });
    }
    return ok({ items, missing_days: [] });
  });

  render(<AppProviders><CompanyCalendarEditor companies={[{ id: 1, label: "测试公司" }]} /></AppProviders>);
  const todayCell = await screen.findByRole("checkbox", { name: `选择 ${today}` });
  expect(todayCell).toHaveClass("cal-cell--today");
  const numEl = todayCell.querySelector(".cal-cell__num");
  expect(numEl).not.toBeNull();
  expect(numEl).toHaveTextContent(String(Number(today.slice(8, 10))));
});
