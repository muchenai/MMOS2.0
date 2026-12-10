import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import dayjs from "dayjs";
import { OperatingSourcesPage } from "./OperatingSourcesPage";
import { CompanyCalendarPage } from "./CompanyCalendarPage";
const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const options = { projects: [], companies: [{ id: 1, label: "测试公司" }], person_types: [], pricing_methods: [] };
const sources = {};
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(options)); put.mockResolvedValue(ok({})); });
it("keeps old bookmarks as navigation guidance without a duplicate editor", () => {
  const navigate = vi.fn();
  render(<OperatingSourcesPage canManageCalendar navigate={navigate} />);
  expect(screen.getByRole("region", { name: "配置入口已调整" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "经营数据配置入口" })).toBeVisible();
  expect(screen.getByText("项目主库与项目参数")).toBeVisible();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往项目主库" }));
  expect(navigate).toHaveBeenCalledWith("/projects");
  fireEvent.click(screen.getByRole("button", { name: "公司工作日历" }));
  expect(navigate).toHaveBeenCalledWith("/company-calendar");
  expect(get).not.toHaveBeenCalled();
});
it("does not load company calendar without its explicit permission", () => {
  render(<CompanyCalendarPage canManage={false} />);
  expect(get).not.toHaveBeenCalled();
  expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
});
it("keeps unspecified calendar dates missing and sends each selected day's visible version", async () => {
  const first = dayjs().startOf("month").format("YYYY-MM-DD");
  const second = dayjs().startOf("month").add(1, "day").format("YYYY-MM-DD");
  get.mockImplementation(async (path: string) => ok(path.endsWith("/options") ? options : path.includes("calendar-days") ? { items: [{ id: 1, company_id: 1, day: first, is_working_day: true, version: 3 }], missing_days: [second] } : sources));
  render(<CompanyCalendarPage canManage />);
  fireEvent.click(await screen.findByRole("checkbox", { name: `选择 ${first}` }));
  fireEvent.click(screen.getByRole("checkbox", { name: `选择 ${second}` }));
  expect(screen.getAllByText("未登记").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: "标记选中日为休息日" }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(1));
  expect(put).toHaveBeenCalledWith(expect.stringContaining("calendar-days/batch"), {
    body: {
      company_id: 1,
      items: [
        { day: first, is_working_day: false, version: 3 },
        { day: second, is_working_day: false, version: null },
      ],
    },
  });
});
