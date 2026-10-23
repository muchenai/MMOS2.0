import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { Project } from "./api";
import { ProjectStageContent } from "./ProjectStageContent";
import { ProjectHistoryPanel } from "./ProjectHistoryPanel";
import { projectFixture } from "../../test/fixtures";
const { get, lifecycle } = vi.hoisted(() => ({ get: vi.fn(), lifecycle: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
vi.mock("./ProjectLifecycle", () => ({ ProjectLifecycle: (props: { actions: string[]; projectVersion: number }) => { lifecycle(props); return <div>{props.actions.join(",")}</div>; } }));
const project: Project = { ...projectFixture, project_id: 12, project_name: "当前项目名", status: "CLOSED", version: 5, key_progress: "已交付", invoice_status: "HIDDEN", lifecycle_actions: ["ESTABLISH"] };
const history = { application: { snapshot: { project_name: "原始项目名" }, created_at: "2026-01-01T00:00:00Z", actor_id: 1 }, statuses: [{ history_id: 1, from_status: "TRIAL", to_status: "QUOTING", changed_at: "2026-01-02T00:00:00Z", reason: "试标成功" }], operations: [{ id: 1, action: "project.delivery", created_at: "2026-01-03T00:00:00Z", before: {}, after: { evidence: { internal_approval_url: "https://example.com/internal", customer_confirmation_url: "https://example.com/customer", archive_url: "https://example.com/archive" } } }] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue({ data: history, response: new Response() }); });
function mount(stageKey: Parameters<typeof ProjectStageContent>[0]["stageKey"]) { const navigate = vi.fn(); const onDenied = vi.fn(); render(<ProjectStageContent project={project} stageKey={stageKey} navigate={navigate} onChanged={vi.fn()} onDenied={onDenied} />); return { navigate, onDenied }; }
it.each(["trial", "quotation"] as const)("describes missing historical %s evidence without offering fake workflow", async stageKey => {
  get.mockResolvedValue({ data: { application: null, operations: [], statuses: [], project_origin: "HISTORICAL_IMPORT", historical_import_metadata: {} }, response: new Response() });
  render(<ProjectStageContent project={{ ...project, status: "OPERATING", project_origin: "HISTORICAL_IMPORT" }} stageKey={stageKey} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(await screen.findByText("历史资料未提供")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交项目报价" })).not.toBeInTheDocument();
});
it("preserves trial record navigation after project closure using actual history", async () => {
  const { navigate } = mount("trial");
  fireEvent.click(await screen.findByRole("button", { name: "查看试标记录" }));
  expect(navigate).toHaveBeenCalledWith("/trials/12");
});
it("shows the historical creation snapshot only in initiation", async () => {
  mount("initiation");
  expect(await screen.findByText("原始项目名")).toBeInTheDocument();
  expect(screen.queryByText("当前项目名")).not.toBeInTheDocument();
  expect(screen.queryByText("状态流转")).not.toBeInTheDocument();
});
it("loads quotation evidence from business history", async () => {
  const { navigate } = mount("quotation");
  const links = await screen.findAllByRole("link", { name: "查看资料" });
  expect(links.map((link) => link.getAttribute("href"))).toEqual(["https://example.com/internal", "https://example.com/customer"]);
  expect(screen.queryByText("ESTABLISH")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "提交项目报价" }));
  expect(navigate).toHaveBeenCalledWith("/quotations/12");
});
it("execution shows progress without fetching unrelated history", () => {
  mount("execution"); expect(screen.getByText("已交付")).toBeInTheDocument(); expect(get).not.toHaveBeenCalled();
});
it("history keeps its creation snapshot collapsed until requested", async () => {
  render(<ProjectHistoryPanel projectId={12} onDenied={vi.fn()} />);
  await screen.findByText("状态流转"); expect(screen.queryByText("原始项目名")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("创建申请快照")); expect(await screen.findByText("原始项目名")).toBeInTheDocument();
});
it("propagates history authorization denial to the detail shell", async () => {
  get.mockResolvedValue({ error: { detail: "Forbidden" }, response: new Response(null, { status: 403 }) });
  const { onDenied } = mount("quotation");
  await screen.findByText("当前无权访问或记录不存在，已清除页面资料。"); expect(onDenied).toHaveBeenCalled();
});

it("passes current project version and only stage actions also granted on the project", () => {
  render(<ProjectStageContent project={{ ...project, lifecycle_actions: ["START", "CLOSE"] }} stageKey="execution" navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(lifecycle).toHaveBeenCalledWith(expect.objectContaining({ projectId: 12, projectVersion: 5, actions: ["START"] }));
  expect(screen.queryByText("FINAL_REVIEW")).not.toBeInTheDocument();
  expect(screen.queryByText("CLOSE")).not.toBeInTheDocument();
});
