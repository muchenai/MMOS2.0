import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CompanyCalendarAutomation } from "./CompanyCalendarAutomation";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const preview = {
  company_id: 1,
  year: 2026,
  token: "signed-preview",
  digest: "a".repeat(64),
  source_url: "https://raw.githubusercontent.com/NateScarlet/holiday-cn/master/2026.json",
  papers: ["https://www.gov.cn/paper"],
  fetched_at: "2026-10-27T09:00:00Z",
  checked_at: "2026-10-27T09:00:00Z",
  expires_at: "2100-01-01T00:00:00Z",
  changed_count: 1,
  manual_count: 2,
  protected_count: 1,
  historical_effects: true,
  affected_months: ["2026-10"],
  changes: [{ day: "2026-10-10", previous: false, previous_version: 2, is_working_day: true, category: "MAKEUP", holiday_name: "国庆节", protected: true, financial: true }],
};

beforeEach(() => {
  vi.clearAllMocks();
  post.mockResolvedValue(ok(preview));
});

it("opens preview modal without intro disclaimers or auto-refresh policy calls, and requires history acknowledgement before applying", async () => {
  const applied = vi.fn();
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={applied} onDenied={vi.fn()} /></AppProviders>);
  expect(get).not.toHaveBeenCalled();
  expect(post).not.toHaveBeenCalled();
  expect(screen.queryByRole("switch")).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "生成 2026 年日历" }));
  expect(await screen.findByText("国庆节")).toBeInTheDocument();
  expect(screen.queryByText(/第三方辅助来源/)).not.toBeInTheDocument();
  expect(screen.queryByText(/来源与有效期/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "确认应用" })).toBeDisabled();

  fireEvent.click(screen.getByRole("checkbox", { name: /确认影响历史周报并重新计算/ }));
  post.mockResolvedValue(ok({ changed_count: 1, pending_count: 0, affected_months: ["2026-10"], digest: preview.digest }));
  fireEvent.click(screen.getByRole("button", { name: "确认应用" }));

  await waitFor(() => expect(applied).toHaveBeenCalledTimes(1));
  expect(post).toHaveBeenLastCalledWith("/api/v1/organization/calendar-days/annual/apply", {
    body: { company_id: 1, token: "signed-preview", confirm_history: true },
  });
});

it("shows error inside modal with retry and clears preview on permission loss", async () => {
  const denied = vi.fn();
  post.mockResolvedValueOnce({ error: { detail: "该年度尚未发布" }, response: new Response(null, { status: 422 }) });
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={denied} /></AppProviders>);

  fireEvent.click(screen.getByRole("button", { name: "生成 2026 年日历" }));
  expect(await screen.findByText("该年度尚未发布")).toBeInTheDocument();

  post.mockResolvedValueOnce(ok(preview));
  fireEvent.click(screen.getByRole("button", { name: "重新获取" }));
  expect(await screen.findByText("国庆节")).toBeInTheDocument();

  post.mockResolvedValueOnce({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("checkbox", { name: /确认影响历史周报并重新计算/ }));
  fireEvent.click(screen.getByRole("button", { name: "确认应用" }));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  expect(screen.queryByText("国庆节")).not.toBeInTheDocument();
});

it("drops a reviewed token immediately when permission context changes", async () => {
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "生成 2026 年日历" }));
  await screen.findByText("国庆节");

  fireEvent(window, new CustomEvent(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByText("国庆节")).not.toBeInTheDocument());
  expect(screen.queryByRole("button", { name: "确认应用" })).not.toBeInTheDocument();
});

it("does not resurrect a preview that finishes after permission invalidation", async () => {
  let finish: (value: unknown) => void = () => undefined;
  post.mockReturnValue(new Promise((resolve) => { finish = resolve; }));
  render(<AppProviders><CompanyCalendarAutomation companyId={1} year={2026} onApplied={vi.fn()} onDenied={vi.fn()} /></AppProviders>);

  fireEvent.click(screen.getByRole("button", { name: "生成 2026 年日历" }));
  fireEvent(window, new CustomEvent(PERMISSIONS_CHANGED_EVENT));
  finish(ok(preview));

  await waitFor(() => expect(screen.getByRole("button", { name: "生成 2026 年日历" })).toBeEnabled());
  expect(screen.queryByText("国庆节")).not.toBeInTheDocument();
});
