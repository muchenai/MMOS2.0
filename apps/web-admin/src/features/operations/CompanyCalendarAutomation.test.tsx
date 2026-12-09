import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CompanyCalendarAutomation } from "./CompanyCalendarAutomation";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const policy = { company_id: 1, enabled: false, version: 0, granted_by_id: null, scheduler_enabled: false, year_status: {} };
const preview = { company_id: 1, year: 2026, token: "signed-preview", digest: "a".repeat(64), source_url: "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json", papers: ["https://www.gov.cn/paper"], fetched_at: "2026-10-27T09:00:00Z", checked_at: "2026-10-27T09:00:00Z", expires_at: "2100-01-01T00:00:00Z", changed_count: 1, manual_count: 2, protected_count: 1, historical_effects: true, affected_months: ["2026-10"], changes: [{ day: "2026-10-10", previous: false, previous_version: 2, is_working_day: true, category: "MAKEUP", holiday_name: "国庆节", protected: true, financial: true }] };

beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(policy)); post.mockResolvedValue(ok(preview)); put.mockResolvedValue(ok({ ...policy, enabled: true, version: 1 })); });

it("previews explicitly and requires history acknowledgement before applying the pinned token", async () => {
  const applied = vi.fn();
  render(<CompanyCalendarAutomation companyId={1} year={2026} onApplied={applied} onDenied={vi.fn()} />);
  await screen.findByRole("switch", { name: "自动刷新公司日历" });
  expect(post).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "预览年度日历" }));
  await screen.findByText(/第三方辅助来源/);
  expect(screen.getByText("国庆节")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认应用年度日历" })).toBeDisabled();
  fireEvent.click(screen.getByRole("checkbox", { name: /确认影响历史周报并重新计算/ }));
  post.mockResolvedValue(ok({ changed_count: 1, pending_count: 0, affected_months: ["2026-10"], digest: preview.digest }));
  fireEvent.click(screen.getByRole("button", { name: "确认应用年度日历" }));
  await waitFor(() => expect(applied).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenLastCalledWith("/api/v1/organization/calendar-days/annual/apply", { body: { company_id: 1, token: "signed-preview", confirm_history: true } });
});

it("keeps a reviewed preview visible on unavailable-year errors and clears it on permission loss", async () => {
  const denied = vi.fn();
  render(<CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={denied} />);
  fireEvent.click(await screen.findByRole("button", { name: "预览年度日历" }));
  await screen.findByText("国庆节");
  post.mockResolvedValue({ error: { detail: "该年度尚未发布" }, response: new Response(null, { status: 422 }) });
  fireEvent.click(screen.getByRole("button", { name: "重新获取年度来源并预览" }));
  await screen.findByText("该年度尚未发布");
  expect(screen.getByText("国庆节")).toBeInTheDocument();
  post.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "重新获取年度来源并预览" }));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  expect(screen.queryByText("国庆节")).not.toBeInTheDocument();
});

it("saves explicit opt-in and disables actions while the request is pending", async () => {
  let finish: (value: unknown) => void = () => undefined;
  post.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  render(<CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByRole("switch", { name: "自动刷新公司日历" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith("/api/v1/organization/calendar-days/sync-policy", { body: { company_id: 1, enabled: true, version: 0 } }));
  await waitFor(() => expect(screen.getByRole("button", { name: "预览年度日历" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "预览年度日历" }));
  expect(screen.getByRole("button", { name: "预览年度日历" })).toBeDisabled();
  finish(ok(preview));
  await screen.findByText("国庆节");
});

it("drops a reviewed token immediately when permission context changes", async () => {
  render(<CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "预览年度日历" }));
  await screen.findByText("国庆节");
  fireEvent(window, new CustomEvent(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText("国庆节")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "确认应用年度日历" })).not.toBeInTheDocument();
});

it("does not resurrect a preview that finishes after permission invalidation", async () => {
  let finish: (value: unknown) => void = () => undefined;
  post.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  render(<CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "预览年度日历" }));
  fireEvent(window, new CustomEvent(PERMISSIONS_CHANGED_EVENT));
  finish(ok(preview));
  await waitFor(() => expect(screen.getByRole("button", { name: "预览年度日历" })).toBeEnabled());
  expect(screen.queryByText("国庆节")).not.toBeInTheDocument();
});

it("shows a cancelled authorization as cancelled rather than running", async () => {
  get.mockResolvedValue(ok({ ...policy, year_status: { "2026": { status: "CANCELLED", error_code: "AUTHORIZATION_CHANGED", checked_at: "2026-10-27T09:00:00Z", attempts: 1 } } }));
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  expect(await screen.findByText("2026 年：已取消（自动刷新授权已变更） · 待确认 0 天")).toBeInTheDocument();
  expect(screen.getByText("同步详情").closest("details")).not.toHaveAttribute("open");
  expect(screen.queryByText(/正在刷新/)).not.toBeInTheDocument();
  expect(screen.getByText(/最近检查：2026-10-27 17:00/)).toBeInTheDocument();
  expect(screen.getByText(/异常原因：自动刷新授权已变更/)).toBeInTheDocument();
  expect(screen.queryByText(/2026-10-27T09:00:00Z/)).not.toBeInTheDocument();
});

it("formats preview timestamps in Beijing time and keeps confirm button wrapped inside Space", async () => {
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "预览年度日历" }));
  await screen.findByText("国庆节");
  expect(screen.getByText(/首次抓取：2026-10-27 17:00/)).toBeInTheDocument();
  expect(screen.getByText(/本次检查：2026-10-27 17:00/)).toBeInTheDocument();
  expect(screen.getByText(/预览有效至：2100-01-01 08:00/)).toBeInTheDocument();
  expect(screen.queryByText(/2026-10-27T09:00:00Z/)).not.toBeInTheDocument();
  const applyButton = screen.getByRole("button", { name: "确认应用年度日历" });
  expect(applyButton.closest(".ant-space")).not.toBeNull();
});
