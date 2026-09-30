import { legacyCapabilities } from "../../test/fixtures";
import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import BusinessPages from "./BusinessPages";
import type { Capabilities } from "./api";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const capabilities: Capabilities = {
  ...legacyCapabilities,
  can_view_projects: true, can_edit_projects: false, manage_all_projects: false,
  can_direct_create_project: false, manage_customers: false, manage_people: false,
  manage_person_links: false, person_id: 7,
};
beforeEach(() => { get.mockReset(); });

it("opens a project-scoped reserved stage with real project information", async () => {
  get.mockImplementation(async (url: string) => ({ data: url.endsWith("/history")
    ? { application: { snapshot: {} }, statuses: [], operations: [] }
    : { project_id: 12, project_code: "P-12", project_name: "语音质检", status: "TRIAL", customer_name: "客户甲", pm_name: "李四", key_progress: "等待样本反馈" }, response: new Response() }));
  render(<BusinessPages path="/projects/12/stages/acceptance" capabilities={capabilities} navigate={vi.fn()} userId={7} />);
  expect(await screen.findByRole("heading", { name: "语音质检 · 验收" })).toBeInTheDocument();
  expect(screen.getByText("P-12")).toBeInTheDocument();
  expect(screen.getByText("等待样本反馈")).toBeInTheDocument();
  expect(screen.getByText("验收业务功能尚未开放")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "返回项目主库" })).toBeInTheDocument();
});

it("does not expose a project when the server denies a stage deep link", async () => {
  get.mockResolvedValue({ error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) });
  render(<BusinessPages path="/projects/12/stages/settlement" capabilities={capabilities} navigate={vi.fn()} userId={7} />);
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("P-12")).not.toBeInTheDocument();
});
