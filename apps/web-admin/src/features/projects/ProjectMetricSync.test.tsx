import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectMetricSync } from "./ProjectMetricSync";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
beforeEach(() => vi.clearAllMocks());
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
  render(<ProjectMetricSync projectId={1} from="2026-10-01" to="2026-10-02" onSaved={() => {}} onDenied={() => {}} />);
  expect(await screen.findByText(expected)).toBeVisible();
  expect(screen.queryByText(/检查权限、来源配置或/)).not.toBeInTheDocument();
});
