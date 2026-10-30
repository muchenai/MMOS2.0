import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectOutputConfig } from "./ProjectOutputConfig";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], validated_at: null, file_id: null, file_name: "", sheet_name: "", project_id: 12, version: 3, table_url: "", can_edit: true, collection_status: "NOT_CONNECTED" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(config)); put.mockResolvedValue(ok({ ...config, version: 4 })); });

it("saves the project-specific source with its version without presenting collection as connected", async () => {
  render(<AppProviders><ProjectOutputConfig projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" } });
  expect(screen.queryByText("飞书多维表格采集尚未接入")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
    params: { path: { project_id: 12 } }, body: { version: 3, mapping_confirmed: false, kind: "FEISHU", file_id: null, sheet_name: "", table_url: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" },
  })));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(document.querySelector(".ant-message-notice")).toBeNull();
});

it("renders a disabled source and no save action for read-only users", async () => {
  get.mockResolvedValue(ok({ ...config, can_edit: false }));
  render(<AppProviders><ProjectOutputConfig projectId={12} /></AppProviders>);
  expect(await screen.findByText("来源状态")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
});

it("keeps object-only revocation after a second refresh supersedes an in-flight output load", async () => {
  render(<AppProviders><ProjectOutputConfig projectId={12} /></AppProviders>);
  await screen.findByRole("button", { name: "配置产出表" });
  let resolveOld!: (value: ReturnType<typeof ok>) => void;
  get.mockImplementationOnce(() => new Promise<ReturnType<typeof ok>>((resolve) => { resolveOld = resolve; }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  get.mockResolvedValue(ok({ ...config, can_edit: false }));
  // The global grant still exists; only this project's object eligibility changed.
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await act(async () => resolveOld(ok(config)));
  expect(await screen.findByText("来源状态")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
  expect(put).not.toHaveBeenCalled();
});
