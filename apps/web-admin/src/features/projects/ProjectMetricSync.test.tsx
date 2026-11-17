import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectMetricSync } from "./ProjectMetricSync";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => vi.clearAllMocks());
it("shows the shared sync title and project context while retaining selected dates", async () => {
  get.mockResolvedValue({ data: { project_id: 1, project_code: "P001", project_name: "日期项目", can_sync: true, source_status: "CONFIGURED", active_job: null, today: "2026-11-11", recent_date_from: "2026-10-28" }, response: new Response() });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectMetricSync projectId={1} from="2026-11-01" to="2026-11-03" onSaved={() => {}} onDenied={() => {}} /></ConfigProvider></AppProviders>);
  expect(await screen.findByRole("dialog", { name: "同步产出" })).toBeInTheDocument();
  expect(await screen.findByText("P001 · 日期项目")).toBeInTheDocument();
  expect(screen.getByLabelText("开始日期")).toHaveValue("2026-11-01");
  expect(screen.getByLabelText("结束日期")).toHaveValue("2026-11-03");
});
it.each([
  [{ can_sync: true, source_status: "CONFIGURED", active_job: { id: 1, status: "RUNNING" } }, "同步中，请勿重复提交"],
  [{ can_sync: true, source_status: "CONFIGURED", active_job: { id: 1, status: "QUEUED" } }, "同步任务排队中，请勿重复提交"],
  [{ can_sync: true, source_status: "CONFIGURED", active_job: { id: 1, status: "PENDING_APPROVAL" } }, "补采申请待审核，请勿重复提交"],
  [{ can_sync: true, source_status: "DISABLED", active_job: null }, "产出来源已停用，请检查来源配置"],
  [{ can_sync: true, source_status: "NEEDS_VALIDATION", active_job: null }, "产出来源待校验，请检查字段映射"],
  [{ can_sync: true, source_status: "UNCONFIGURED", active_job: null }, "请先配置产出表"],
  [{ can_sync: false, source_status: "CONFIGURED", active_job: null }, "当前无同步权限"],
])("explains the specific known blocking condition", async (project, expected) => {
  get.mockResolvedValue({ data: project, response: new Response() });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectMetricSync projectId={1} from="2026-10-01" to="2026-10-02" onSaved={() => {}} onDenied={() => {}} /></ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.getByText(expected)).toBeVisible());
  expect(screen.queryByText(/检查权限、来源配置或/)).not.toBeInTheDocument();
});
