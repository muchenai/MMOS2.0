import { Suspense } from "react";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AppRoutes } from "../../app/AppRoutes";
import { legacyCapabilities } from "../../test/fixtures";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import OutputPage from "./OutputPage";
const { list, projects } = vi.hoisted(() => ({ list: vi.fn(), projects: vi.fn() }));
vi.mock("./api", () => ({ outputApi: { list, projects }, sourceStatus: { UNCONFIGURED: "未配置", CONFIGURED: "已校验" } }));
const row = { project_id: 12, project_code: "P12", project_name: "语音标注", pm_name: "王PM", pa_name: "李PA", kind: "FEISHU", status: "UNCONFIGURED", can_edit: false, missing_columns: [], present_columns: [], table_url: "", validated_at: null };
beforeEach(() => { vi.clearAllMocks(); list.mockResolvedValue({ count: 21, items: [row] }); });
it.each(["annotation.view_project_output_configuration", "annotation.manage_project_output_configuration"])("opens an independent PA route with %s", async permission => {
  render(<AppProviders><Suspense fallback="加载"><AppRoutes path="/outputs" user={{ id: 7, display_name: "李PA", employee_no: "E007", permissions: [] }} capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { [permission]: true } }} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} /></Suspense></AppProviders>);
  expect(await screen.findByText("语音标注")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看来源" }));
  expect(await screen.findByText("最近校验")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
});
it("searches and paginates then clears selected data on permission change", async () => {
  render(<AppProviders><OutputPage /></AppProviders>);
  await screen.findByText("语音标注");
  fireEvent.change(screen.getByLabelText("搜索产出项目"), { target: { value: "语音" } });
  fireEvent.keyDown(screen.getByLabelText("搜索产出项目"), { key: "Enter", code: "Enter" });
  await waitFor(() => expect(list).toHaveBeenLastCalledWith({ search: "语音", state: "", offset: 0, limit: 20 }, expect.any(AbortSignal)));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(list).toHaveBeenLastCalledWith({ search: "语音", state: "", offset: 20, limit: 20 }, expect.any(AbortSignal)));
  fireEvent.click(screen.getByRole("button", { name: "查看来源" }));
  await screen.findByText("最近校验");
  await act(async () => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("语音标注");
  expect(screen.queryByText("最近校验")).not.toBeInTheDocument();
});
it("renders actionable empty and failed loads", async () => {
  list.mockResolvedValueOnce({ count: 0, items: [] });
  const view = render(<AppProviders><OutputPage /></AppProviders>);
  await screen.findByText("暂无可访问项目，请确认项目 PM / PA 分工和产出来源权限。");
  view.unmount(); list.mockRejectedValue(new Error("来源列表读取失败"));
  render(<AppProviders><OutputPage /></AppProviders>);
  expect(await screen.findByText("来源列表读取失败")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /重\s*试/ })).toBeInTheDocument();
});

it('allows fact-only navigation without requesting source configurations', async () => {
  projects.mockResolvedValue({ count: 1, items: [{ project_id: 12, project_code: 'P12', project_name: '事实项目', can_view_output: true, can_sync: false, source_status: 'CONFIGURED', source_version: 1, logical_source_id: 'current', can_bypass_backfill: false }] });
  render(<AppProviders><Suspense fallback="加载"><AppRoutes path="/outputs" user={{ id: 7, display_name: "事实读者", employee_no: "E007", permissions: [] }} capabilities={{ ...legacyCapabilities, permissions_mode: "GRANULAR", operations: { 'annotation.view_project_output': true } }} capabilitiesFailed={false} canReadAudit={false} navigate={vi.fn()} /></Suspense></AppProviders>);
  await screen.findByText('事实项目');
  expect(list).not.toHaveBeenCalled();
  expect(screen.queryByRole('tab', { name: '来源配置' })).not.toBeInTheDocument();
});
