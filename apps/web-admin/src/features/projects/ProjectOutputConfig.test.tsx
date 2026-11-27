import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectOutputConfig } from "./ProjectOutputConfig";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put, PATCH: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], validated_at: null, file_id: null, file_name: "", sheet_name: "", project_id: 12, version: 3, table_url: "", can_edit: true, collection_status: "NOT_CONNECTED" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(config)); put.mockResolvedValue(ok({ ...config, version: 4 })); });

it("protects dirty source changes when closing the complete source modal", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  await waitFor(() => expect(screen.getByRole("dialog", { name: "产出来源配置" })).toBeVisible());
  await waitFor(() => expect(screen.getAllByText("保存时校验")).toHaveLength(2));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/draft?sheet=s1" } });
  await screen.findByText("有未保存的修改");
  fireEvent.click(document.querySelector(".ant-modal-close")!);
  await waitFor(() => expect(screen.getByText("放弃未保存的产出配置？", { selector: ".ant-modal-confirm-title" })).toBeVisible());
  expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue("https://tenant.feishu.cn/sheets/draft?sheet=s1");
});

it("blocks closing while a source save is pending", async () => {
  let finish!: (value: ReturnType<typeof ok>) => void;
  put.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s1" } });
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(put).toHaveBeenCalledOnce());
  expect(document.querySelector(".ant-modal-close")).toBeNull();
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape", keyCode: 27 });
  expect(screen.getByLabelText("飞书产出表格链接")).toBeDisabled();
  await act(async () => finish(ok({ ...config, version: 4 })));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
});

it("blocks closing while the quantity basis is being saved", async () => {
  get.mockResolvedValue(ok({ ...config, metric_version: 1, quantity_basis: "OUTPUT" }));
  let finish!: (value: ReturnType<typeof ok>) => void;
  put.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} focusEditor /></ConfigProvider></AppProviders>);
  fireEvent.mouseDown(await screen.findByRole("combobox", { name: "产量统计口径" }));
  fireEvent.click(await screen.findByText("有效产量"));
  fireEvent.click(screen.getByRole("button", { name: "保存统计口径" }));
  await waitFor(() => expect(put).toHaveBeenCalledOnce());
  expect(document.querySelector(".ant-modal-close")).toBeNull();
  await act(async () => finish(ok({ ...config, metric_version: 2, quantity_basis: "EFFECTIVE" })));
});

it("includes the complete source summary and supports disabling the configured source", async () => {
  get.mockResolvedValue(ok({ ...config, status: "CONFIGURED", present_columns: ["实际产量"], field_mapping: { 产出量: "实际产量" }, validated_at: "2026-11-11T01:00:00Z" }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} projectCode="P12" projectName="合成项目" /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改产出表" }));
  await screen.findByRole("button", { name: "停用来源" });
  expect(screen.getByText("P12 · 合成项目")).toBeInTheDocument();
  expect(screen.getAllByText("产出量 ← 实际产量")).toHaveLength(2);
  fireEvent.click(screen.getByRole("button", { name: "停用来源" }));
  fireEvent.click(await screen.findByRole("button", { name: /确\s*定/ }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ version: 3, table_url: "", mapping_confirmed: false }) })));
});

it("initializes a historical URL only for version zero", async () => {
  get.mockResolvedValue(ok({ ...config, version: 0 }));
  render(<AppProviders><ProjectOutputConfig projectId={12} focusEditor initialUrl="https://tenant.feishu.cn/sheets/historical?sheet=s1" /></AppProviders>);
  expect(await screen.findByLabelText("飞书产出表格链接")).toHaveValue("https://tenant.feishu.cn/sheets/historical?sheet=s1");
});

it("saves the project-specific source with its version without presenting collection as connected", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" } });
  expect(screen.queryByText("飞书多维表格采集尚未接入")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
    params: { path: { project_id: 12 } }, body: { version: 3, mapping_confirmed: false, kind: "FEISHU", file_id: null, sheet_name: "", table_url: "https://company.feishu.cn/base/abc?table=tbl1&view=vew1" },
  })));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  await waitFor(() => expect(screen.getByText("产出配置已保存")).toBeVisible());
  expect(screen.queryByText("同步成功", { exact: true })).not.toBeInTheDocument();
});

it("renders a disabled source and no save action for read-only users", async () => {
  get.mockResolvedValue(ok({ ...config, can_edit: false }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
  expect(await screen.findByText("来源状态")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
});

it("keeps object-only revocation after a second refresh supersedes an in-flight output load", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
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
