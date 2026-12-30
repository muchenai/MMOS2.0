import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDocuments } from "./ProjectDocuments";
const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const detail = { project_id: 7, flow_revision: 7, project_version: 4, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT"], can_submit: true, can_submit_management: true, can_manage_output: true, can_view_output: true, can_retry: false, progression_status: "COMPLETE", management_document_url: "https://example.com/manage", latest_attendance_url: "https://example.com/attendance" };
const config = { project_id: 7, version: 3, kind: "FEISHU", table_url: "https://tenant.feishu.cn/sheets/book?sheet=s1", file_id: null, file_name: "", sheet_name: "", status: "CONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [], validated_at: null, schema_status: "NOT_READ", schema_error_code: "", collection_status: "NOT_CONNECTED", sync_ready: false, document_id: "book", table_id: "s1", view_id: "", resource_kind: "SHEETS", logical_source_id: "" };
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : detail, response: new Response() }));
  post.mockResolvedValue({ data: detail, response: new Response() });
});

it("keeps management editing available when optional incentive access is denied", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/incentive-plans")
    ? { error: { detail: "无激励方案权限" }, response: new Response(null, { status: 403 }) }
    : { data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : detail, response: new Response() });
  const denied = vi.fn();
  show({ focusKind: undefined, onDenied: denied });
  expect(await screen.findByText("暂无激励方案查看权限")).toBeVisible();
  expect(screen.getByRole("link", { name: "打开管理文档" })).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "维护文档" }));
  await waitFor(() => expect(screen.getByLabelText("项目管理文档链接")).toBeVisible());
  expect(denied).not.toHaveBeenCalled();
});

it("startup management entry contains only the management form", async () => {
  show({ focusKind: "MANAGEMENT" });
  await waitFor(() => expect(screen.getByLabelText("项目管理文档链接")).toBeVisible());
  expect(screen.queryByLabelText("飞书产出表格链接")).not.toBeInTheDocument();
});
function show(props: Partial<Parameters<typeof ProjectDocuments>[0]> = {}) {
  const changed = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDocuments projectId={7} onChanged={changed} onDenied={vi.fn()} focusKind="MANAGEMENT" {...props} /></ConfigProvider></AppProviders>);
  return changed;
}
it("opens only the source modal for OUTPUT focus and saves through output configuration", async () => {
  put.mockResolvedValue({ data: { ...config, version: 4 }, response: new Response() });
  const changed = show({ focusKind: "OUTPUT" });
  const dialog = within(await screen.findByRole("dialog", { name: "产出来源配置" }));
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
  fireEvent.click(await dialog.findByRole("button", { name: "查看已保存配置" }));
  await waitFor(() => expect(dialog.getByText("保存时校验")).toBeVisible());
  fireEvent.click(dialog.getByRole("button", { name: "收起已保存配置" }));
  await waitFor(() => expect(dialog.getByLabelText("飞书产出表格链接")).toBeVisible());
  expect(dialog.getByRole("button", { name: "停用来源" })).toBeVisible();
  fireEvent.change(dialog.getByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  fireEvent.click(dialog.getByRole("button", { name: "跳过预览直接保存" }));
  await waitFor(() => expect(put).toHaveBeenCalledOnce());
  expect(put.mock.calls[0][1].body).toMatchObject({ version: 3, table_url: "https://tenant.feishu.cn/sheets/new?sheet=s2" });
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(changed).toHaveBeenCalledOnce();
  expect(post).not.toHaveBeenCalled();
});
it("offers separate permitted document and source actions in the default view", async () => {
  show({ focusKind: undefined });
  expect(await screen.findByRole("button", { name: "维护文档" })).toBeVisible();
  expect(screen.getByRole("button", { name: "配置产出表" })).toBeVisible();
  expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(false);
});
it("refreshes startup conditions after management then source saves in the same document view", async () => {
  const changed = show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/updated" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : { ...detail, project_status: "OPERATING", missing_conditions: [], management_document_url: "https://example.com/updated" }, response: new Response() }));
  put.mockResolvedValue({ data: { ...config, version: 4 }, response: new Response() });
  fireEvent.click(screen.getByRole("button", { name: "配置产出表" }));
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  fireEvent.click(screen.getByRole("button", { name: "跳过预览直接保存" }));
  await waitFor(() => expect(changed).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.queryByText("待完成：产出表")).not.toBeInTheDocument());
  expect(screen.getByRole("link", { name: "打开管理文档" })).toHaveAttribute("href", "https://example.com/updated");
});
it("retains the management draft and reuses the command after a failed request", async () => {
  post.mockResolvedValue({ error: { detail: "来源暂时不可用" }, response: new Response(null, { status: 422 }) });
  const changed = show();
  const management = await screen.findByLabelText("项目管理文档链接");
  fireEvent.change(management, { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await screen.findByText("来源暂时不可用");
  expect(management).toHaveValue("https://example.com/new");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0][1].body).toEqual(post.mock.calls[1][1].body);
  expect(post.mock.calls[0][1].body.output).toBeUndefined();
  expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(false);
});
it("supports source configuration when management is read only", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : { ...detail, can_submit_management: false }, response: new Response() }));
  show({ focusKind: "OUTPUT" });
  await waitFor(() => expect(screen.getByLabelText("飞书产出表格链接")).toBeVisible());
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
});
it("confirms discarding drafts and never submits on cancel", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/draft" } });
  fireEvent.click(screen.getByRole("button", { name: "取消" }));
  await waitFor(() => expect(screen.getByText("放弃未保存的资料？", { selector: ".ant-modal-confirm-title" })).toBeVisible());
  fireEvent.click(screen.getByRole("button", { name: "放弃修改" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
it("closes successful saves even when asynchronous progression fails", async () => {
  post.mockResolvedValue({ data: { ...detail, progression_status: "FAILED", can_retry: true }, response: new Response() });
  const changed = show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());
  expect(await screen.findByText("资料已保存，流程更新未完成")).toBeVisible();
  expect(screen.getByRole("button", { name: "重试更新" })).toBeEnabled();
  expect(document.querySelector(".ant-message-notice")).toBeNull();
  expect(changed).toHaveBeenCalledTimes(1);
});
it("prevents opening an editor while a page-level progression retry may reload the project", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : { ...detail, progression_status: "FAILED", can_retry: true }, response: new Response() }));
  let finish!: (value: unknown) => void;
  post.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const changed = show({ focusKind: undefined });
  fireEvent.click(await screen.findByRole("button", { name: "重试更新" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(screen.getByRole("button", { name: "维护文档" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "维护文档" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await act(async () => finish({ data: detail, response: new Response() }));
  expect(changed).toHaveBeenCalledOnce();
  expect(screen.getByRole("button", { name: "维护文档" })).toBeEnabled();
});
it("refreshes conflicting versions without replacing the edited management document", async () => {
  post.mockResolvedValueOnce({ error: { detail: "配置已更新" }, response: new Response(null, { status: 409 }) });
  show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await screen.findByText(/配置已更新/);
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? { ...config, version: 8 } : { ...detail, project_version: 10 }, response: new Response() }));
  fireEvent.click(screen.getByRole("button", { name: "刷新版本并保留输入" }));
  await waitFor(() => expect(screen.queryByText(/配置已更新/)).not.toBeInTheDocument());
  expect(screen.getByLabelText("项目管理文档链接")).toHaveValue("https://example.com/new");
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(expect.objectContaining({ version: 10, management_url: "https://example.com/new" }));
  expect(post.mock.calls[1][1].body.idempotency_key).not.toBe(post.mock.calls[0][1].body.idempotency_key);
});
it("never submits an empty edited management link", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: " " } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(screen.getByText("请填写有效管理文档链接")).toBeVisible());
  expect(post).not.toHaveBeenCalled();
});
it("clears the documents and management draft when save authorization is revoked", async () => {
  const denied = vi.fn();
  post.mockResolvedValue({ error: { detail: "权限已撤销" }, response: new Response(null, { status: 403 }) });
  show({ onDenied: denied });
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/private" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  expect(screen.queryByDisplayValue("https://example.com/private")).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue("https://tenant.feishu.cn/sheets/private?sheet=s2")).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "打开管理文档" })).not.toBeInTheDocument();
});
it("protects unsaved document edits from a progression-only retry", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : { ...detail, progression_status: "FAILED", can_retry: true }, response: new Response() }));
  show();
  const retry = await screen.findByRole("button", { name: "重试更新" });
  expect(retry).toBeEnabled();
  fireEvent.change(screen.getByLabelText("项目管理文档链接"), { target: { value: "https://example.com/unsaved" } });
  expect(retry).toBeDisabled();
});
it("saves management without reading output configuration when output read access is absent", async () => {
  get.mockImplementation(async (path: string) => path.endsWith("/output-config")
    ? { error: { detail: "无产出配置查看权限" }, response: new Response(null, { status: 403 }) }
    : { data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : { ...detail, can_view_output: false, can_manage_output: false, links: { OUTPUT: { url: "https://tenant.feishu.cn/sheets/existing?sheet=s1", source_kind: "FEISHU" } } }, response: new Response() });
  show();
  const management = await screen.findByLabelText("项目管理文档链接");
  expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(false);
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(screen.getByRole("link", { name: "查看当前产出表" })).toHaveAttribute("href", "https://tenant.feishu.cn/sheets/existing?sheet=s1");
  fireEvent.change(management, { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.output).toBeUndefined();
  expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(false);
});

it("shows a startup-authorized output file without loading configuration", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : { ...detail, can_view_output: false, can_manage_output: false, links: { OUTPUT: { source_kind: "FILE", file_name: "启动产出.xlsx" } } }, response: new Response() }));
  show({ focusKind: undefined });
  expect(await screen.findByText("已上传产出文件：启动产出.xlsx")).toBeVisible();
  expect(screen.queryByRole("button", { name: "配置产出表" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看产出表" })).not.toBeInTheDocument();
  expect(get.mock.calls.some(([path]) => path.endsWith("/output-config"))).toBe(false);
});

it("keeps inherited links without a separate startup confirmation", async () => {
  show();
  const field = await screen.findByLabelText("项目管理文档链接");
  expect(field).toHaveValue(detail.management_document_url);
  expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存资料" })).toBeDisabled();
  fireEvent.change(field, { target: { value: "https://example.com/replacement" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledOnce());
  expect(post.mock.calls[0][1].body).toEqual({
    version: detail.project_version,
    idempotency_key: expect.any(String),
    management_url: "https://example.com/replacement",
  });
});

it("offers a delegated editor only the management field and refreshes the PM task on save", async () => {
  get.mockResolvedValue({ data: { ...detail, project_status: "OPERATING", can_view_output: false, can_manage_output: false }, response: new Response() });
  const refreshed = vi.fn();
  window.addEventListener("erp:todos-changed", refreshed);
  try {
    show({ memberOnly: true });
    const field = await screen.findByLabelText("项目管理文档链接");
    expect(screen.queryByText("出勤表")).not.toBeInTheDocument();
    expect(screen.queryByText("产出表")).not.toBeInTheDocument();
    expect(get.mock.calls.some(([path]) => path.endsWith("/incentive-plans"))).toBe(false);
    expect(refreshed).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "https://example.com/replacement" } });
    fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
    await waitFor(() => expect(refreshed).toHaveBeenCalledOnce());
  } finally {
    window.removeEventListener("erp:todos-changed", refreshed);
  }
});

it("does not open a management form through a stale link without permission", async () => {
  get.mockResolvedValue({ data: { ...detail, can_submit_management: false }, response: new Response() });
  show({ memberOnly: true });
  expect(await screen.findByRole("button", { name: "配置产出表" })).toBeVisible();
  expect(screen.queryByRole("button", { name: "维护文档" })).not.toBeInTheDocument();
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "打开管理文档" })).not.toBeInTheDocument();
});
