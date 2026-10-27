import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDocuments } from "./ProjectDocuments";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
vi.mock("./ProjectOutputConfig", () => ({ ProjectOutputConfig: () => <div>产出表配置表单</div> }));
const detail = { project_id: 7, flow_revision: 7, project_version: 4, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT"], can_submit: true, can_submit_management: true, progression_status: "COMPLETE", management_document_url: "https://example.com/manage", latest_attendance_url: "https://example.com/attendance" };
beforeEach(() => { get.mockResolvedValue({ data: detail, response: new Response() }); });
it("shows three document fields and edits output only inside the dialog", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDocuments projectId={7} onChanged={vi.fn()} onDenied={vi.fn()} /></ConfigProvider></AppProviders>);
  expect(await screen.findByRole("link", { name: "打开管理文档" })).toHaveAttribute("href", detail.management_document_url);
  expect(screen.getByRole("link", { name: "查看最近出勤表" })).toHaveAttribute("href", detail.latest_attendance_url);
  expect(screen.getByText("激励方案")).toBeVisible();
  expect(screen.queryByText("启动资料")).not.toBeInTheDocument();
  expect(screen.queryByText("产出表配置表单")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "维护文档" }));
  expect(await screen.findByLabelText("项目管理文档链接")).toHaveValue(detail.management_document_url);
  await waitFor(() => expect(screen.getByText("产出表配置表单")).toBeVisible());
});
it("opens document maintenance directly from the output startup todo", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDocuments projectId={7} focusKind="OUTPUT" onChanged={vi.fn()} onDenied={vi.fn()} /></ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.getByRole("dialog", { name: "维护文档" })).toBeVisible());
  expect(screen.getByText("产出表配置表单")).toBeVisible();
});
it("uses the explicit management permission instead of the legacy combined flag", async () => {
  get.mockResolvedValue({ data: { ...detail, can_submit_management: false }, response: new Response() });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDocuments projectId={7} focusKind="MANAGEMENT" onChanged={vi.fn()} onDenied={vi.fn()} /></ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.getByRole("dialog", { name: "维护文档" })).toBeVisible());
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
});
