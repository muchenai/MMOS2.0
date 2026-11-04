import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectDocuments } from "./ProjectDocuments";
const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const detail = { project_id: 7, flow_revision: 7, project_version: 4, project_status: "WAITING_START", links: {}, missing_conditions: ["OUTPUT"], can_submit: true, can_submit_management: true, can_manage_output: true, can_view_output: true, can_retry: false, progression_status: "COMPLETE", management_document_url: "https://example.com/manage", latest_attendance_url: "https://example.com/attendance" };
const config = { project_id: 7, version: 3, kind: "FEISHU", table_url: "https://tenant.feishu.cn/sheets/book?sheet=s1", file_id: null, file_name: "", sheet_name: "", status: "CONFIGURED", can_edit: true, field_mapping: {}, present_columns: [], missing_columns: [], validated_at: null, schema_status: "NOT_READ", schema_error_code: "", collection_status: "NOT_CONNECTED", sync_ready: false, document_id: "book", table_id: "s1", view_id: "", resource_kind: "SHEETS", logical_source_id: "" };
beforeEach(() => {
  vi.clearAllMocks();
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
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectDocuments projectId={7} onChanged={changed} onDenied={vi.fn()} focusKind="OUTPUT" {...props} /></ConfigProvider></AppProviders>);
  return changed;
}
it("shows three document fields and a single save action for both edited documents", async () => {
  const changed = show();
  expect(await screen.findByRole("link", { name: "打开管理文档" })).toHaveAttribute("href", detail.management_document_url);
  expect(screen.getByRole("link", { name: "查看最近出勤表" })).toHaveAttribute("href", detail.latest_attendance_url);
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "停用来源" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/startup/documents", expect.objectContaining({ body: { version: 4, idempotency_key: expect.any(String), management_url: "https://example.com/new", output: { version: 3, kind: "FEISHU", table_url: "https://tenant.feishu.cn/sheets/new?sheet=s2", file_id: null, sheet_name: "", mapping_confirmed: false } } })));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "维护文档" })).not.toBeInTheDocument());
  expect(changed).toHaveBeenCalledTimes(1);
  expect(put).not.toHaveBeenCalled();
  expect(document.querySelector(".ant-message-notice")).toBeNull();
});
it("retains both drafts and reuses the command after a failed request", async () => {
  post.mockResolvedValue({ error: { detail: "来源暂时不可用" }, response: new Response(null, { status: 422 }) });
  const changed = show();
  const management = await screen.findByLabelText("项目管理文档链接");
  fireEvent.change(management, { target: { value: "https://example.com/new" } });
  await screen.findByLabelText("飞书产出表格链接");
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await screen.findByText("来源暂时不可用");
  expect(management).toHaveValue("https://example.com/new");
  expect(changed).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0][1].body).toEqual(post.mock.calls[1][1].body);
  expect(post.mock.calls[0][1].body.output).toBeUndefined();
});
it("saves output alone when management is read only", async () => {
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? config : { ...detail, can_submit_management: false }, response: new Response() }));
  show();
  const output = await screen.findByLabelText("飞书产出表格链接");
  expect(screen.queryByLabelText("项目管理文档链接")).not.toBeInTheDocument();
  fireEvent.change(output, { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  await waitFor(() => expect(screen.getByRole("button", { name: "保存资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.management_url).toBeUndefined();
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
  await screen.findByLabelText("飞书产出表格链接");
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
it("refreshes conflicting versions without replacing either edited document", async () => {
  post.mockResolvedValueOnce({ error: { detail: "配置已更新" }, response: new Response(null, { status: 409 }) });
  show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/new?sheet=s2" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await screen.findByText(/配置已更新/);
  get.mockImplementation(async (path: string) => ({ data: path.endsWith("/incentive-plans") ? { items: [], total: 0 } : path.endsWith("/output-config") ? { ...config, version: 8 } : { ...detail, project_version: 10 }, response: new Response() }));
  fireEvent.click(screen.getByRole("button", { name: "刷新版本并保留输入" }));
  await waitFor(() => expect(screen.queryByText(/配置已更新/)).not.toBeInTheDocument());
  expect(screen.getByLabelText("项目管理文档链接")).toHaveValue("https://example.com/new");
  expect(screen.getByLabelText("飞书产出表格链接")).toHaveValue("https://tenant.feishu.cn/sheets/new?sheet=s2");
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[1][1].body).toEqual(expect.objectContaining({ version: 10, output: expect.objectContaining({ version: 8 }) }));
  expect(post.mock.calls[1][1].body.idempotency_key).not.toBe(post.mock.calls[0][1].body.idempotency_key);
});
it("never submits an empty edited management link", async () => {
  show();
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: " " } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  expect(await screen.findByText("请填写链接")).toBeVisible();
  expect(post).not.toHaveBeenCalled();
});
it("clears the documents and both drafts when save authorization is revoked", async () => {
  const denied = vi.fn();
  post.mockResolvedValue({ error: { detail: "权限已撤销" }, response: new Response(null, { status: 403 }) });
  show({ onDenied: denied });
  fireEvent.change(await screen.findByLabelText("项目管理文档链接"), { target: { value: "https://example.com/private" } });
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://tenant.feishu.cn/sheets/private?sheet=s2" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(denied).toHaveBeenCalledTimes(1));
  expect(screen.queryByDisplayValue("https://example.com/private")).not.toBeInTheDocument();
  expect(screen.queryByDisplayValue("https://tenant.feishu.cn/sheets/private?sheet=s2")).not.toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "打开管理文档" })).not.toBeInTheDocument();
});
it("omits an output source restored to its original value when saving management", async () => {
  show();
  const output = await screen.findByLabelText("飞书产出表格链接");
  fireEvent.change(output, { target: { value: "https://tenant.feishu.cn/sheets/replacement?sheet=s2" } });
  fireEvent.change(output, { target: { value: config.table_url } });
  fireEvent.change(screen.getByLabelText("项目管理文档链接"), { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body).toEqual({ version: 4, management_url: "https://example.com/new", idempotency_key: expect.any(String) });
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
  expect(screen.getByRole("link", { name: "查看当前产出表" })).toHaveAttribute("href", "https://tenant.feishu.cn/sheets/existing?sheet=s1");
  fireEvent.change(management, { target: { value: "https://example.com/new" } });
  fireEvent.click(screen.getByRole("button", { name: "保存资料" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  expect(post.mock.calls[0][1].body.output).toBeUndefined();
});
