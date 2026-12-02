import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectOutputConfig } from "./ProjectOutputConfig";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put, PATCH: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { kind: "FEISHU", status: "UNCONFIGURED", missing_columns: [], present_columns: [], validated_at: null, file_id: null, file_name: "", sheet_name: "", project_id: 12, version: 3, table_url: "", can_edit: true, collection_status: "NOT_CONNECTED" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(config)); put.mockResolvedValue(ok({ ...config, version: 4 })); });

it("protects dirty source changes when closing the complete source modal", async () => {
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "配置产出表" }));
  const dialog = within(await screen.findByRole("dialog", { name: "产出来源配置" }));
  expect(await dialog.findByRole("tab", { name: "来源设置" })).toHaveAttribute("aria-selected", "true");
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/draft?sheet=s1" } });
  await screen.findByText("有未保存的修改");
  fireEvent.click(document.querySelector(".ant-modal-close")!);
  expect(await screen.findByText("放弃未保存的产出配置？", { selector: ".ant-modal-confirm-title" })).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "继续编辑" }));
  expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue("https://tenant.feishu.cn/sheets/draft?sheet=s1");
});

it("opens fully matched fields immediately and preserves the source draft across tabs", async () => {
  const columns = ["日期", "有效产出量"];
  post.mockResolvedValueOnce(ok({ actual_columns: columns, canonical_columns: columns, suggested_mapping: {} }));
  render(<AppProviders><ProjectOutputConfig projectId={12} focusEditor /></AppProviders>);
  const dialog = within(await screen.findByRole("dialog", { name: "产出来源配置" }));
  const url = "https://tenant.feishu.cn/sheets/draft?sheet=s1";
  fireEvent.change(await dialog.findByLabelText("飞书产出表格链接"), { target: { value: url } });
  fireEvent.click(dialog.getByRole("button", { name: "预览字段" }));
  const previewPane = within(await dialog.findByRole("tabpanel", { name: "字段预览" }));
  expect(await previewPane.findByText("已匹配 2")).toBeInTheDocument();
  expect(dialog.getByRole("tab", { name: "字段预览" })).toHaveAttribute("aria-selected", "true");
  expect(previewPane.getByRole("tab", { name: "未匹配（0）" })).toHaveAttribute("aria-disabled", "true");
  expect(previewPane.getByRole("tab", { name: "已匹配（2）" })).toHaveAttribute("aria-selected", "true");
  expect(previewPane.getByRole("rowheader", { name: "日期" })).toBeInTheDocument();
  fireEvent.click(dialog.getByRole("tab", { name: "已保存配置" }));
  const savedPane = within(await dialog.findByRole("tabpanel", { name: "已保存配置" }));
  expect(savedPane.getByText("尚未校验")).toBeInTheDocument();
  fireEvent.click(dialog.getByRole("tab", { name: "来源设置" }));
  expect(dialog.getByLabelText("飞书产出表格链接")).toHaveValue(url);
  expect(put).not.toHaveBeenCalled();
  fireEvent.change(dialog.getByLabelText("飞书产出表格链接"), { target: { value: url + "2" } });
  expect(dialog.getByRole("tab", { name: "字段预览" })).toHaveAttribute("aria-disabled", "true");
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

it.each([["OUTPUT", "产出量"], ["EFFECTIVE", "有效产量"]])("shows the %s basis as a single read-only description in the modal", async (basis, label) => {
  get.mockResolvedValue(ok({ ...config, metric_version: 1, quantity_basis: basis }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} focusEditor /></ConfigProvider></AppProviders>);
  const dialog = within(await screen.findByRole("dialog", { name: "产出来源配置" }));
  await waitFor(() => expect(dialog.getByText(label + "。人效按同一工作类型的有效产量合计 ÷ 出勤工时合计计算。")).toBeVisible());
  expect(dialog.getAllByText("产量统计口径")).toHaveLength(1);
  expect(dialog.queryByRole("combobox", { name: "产量统计口径" })).not.toBeInTheDocument();
  expect(dialog.queryByRole("button", { name: "保存统计口径" })).not.toBeInTheDocument();
  expect(dialog.getByRole("button", { name: "保存产出配置" })).toBeVisible();
  expect(put).not.toHaveBeenCalled();
});

it("includes the complete source summary and supports disabling the configured source", async () => {
  get.mockResolvedValue(ok({ ...config, status: "CONFIGURED", present_columns: ["实际产量"], field_mapping: { 产出量: "实际产量" }, validated_at: "2026-11-11T01:00:00Z" }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectOutputConfig projectId={12} projectCode="P12" projectName="合成项目" /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改产出表" }));
  await screen.findByRole("button", { name: "停用来源" });
  expect(screen.getByText("P12 · 合成项目")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "已保存配置" }));
  await waitFor(() => expect(within(screen.getByRole("dialog")).getByText("产出量 ← 实际产量")).toBeVisible());
  fireEvent.click(screen.getByRole("tab", { name: "来源设置" }));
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
