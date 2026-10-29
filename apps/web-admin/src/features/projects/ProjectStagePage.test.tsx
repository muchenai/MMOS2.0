import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import BusinessPages from "./BusinessPages";
import type { Capabilities } from "./api";
// Route behavior is tested with its module ready; import isolation has a separate test.
import "./ProjectDetail";
import { legacyCapabilities, projectFixture } from "../../test/fixtures";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const capabilities: Capabilities = {
  ...legacyCapabilities,
  can_view_projects: true, can_edit_projects: false, manage_all_projects: false,
  can_direct_create_project: false, manage_customers: false, manage_people: false,
  manage_person_links: false, person_id: 7,
};
beforeEach(() => { get.mockReset(); });

it("opens a legacy stage URL inside the project detail shell", async () => {
  get.mockImplementation(async (url: string) => ({ data: url.endsWith("/acceptances") ? { count: 0, items: [] } : url.endsWith("/history")
    ? { application: { snapshot: {} }, statuses: [], operations: [] }
    : { ...projectFixture, can_view_acceptance: true, project_id: 12, project_code: "P-12", project_name: "语音质检", status: "TRIAL", customer_name: "客户甲", pm_name: "李四", key_progress: "等待样本反馈" }, response: new Response() }));
  const navigate = vi.fn();
  const { rerender } = render(<BusinessPages path="/projects/12/stages/acceptance" capabilities={capabilities} navigate={navigate} userId={7} />);
  expect(await screen.findByRole("heading", { name: "语音质检" }, { timeout: 5_000 })).toBeInTheDocument();
  expect(screen.getByText("P-12")).toBeInTheDocument();
  expect(await screen.findByRole("columnheader", { name: "验收编号 / 批次" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "返回项目详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12");
  expect(screen.queryByText("验收业务功能尚未开放")).not.toBeInTheDocument();
  expect(screen.queryByRole("tab", { name: "阶段资料" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "返回项目列表" })).not.toBeInTheDocument();
  rerender(<BusinessPages path="/projects/12" capabilities={capabilities} navigate={navigate} userId={7} />);
  fireEvent.click(await screen.findByRole("button", { name: "返回项目列表" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects");
});

it("does not expose a project when the server denies a stage deep link", async () => {
  get.mockResolvedValue({ error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) });
  render(<BusinessPages path="/projects/12/stages/settlement" capabilities={capabilities} navigate={vi.fn()} userId={7} />);
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("P-12")).not.toBeInTheDocument();
});
