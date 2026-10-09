import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { DirectorySyncPage } from "./DirectorySyncPage";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const batch = { id: 3, created_at: "2026-09-28T00:00:00Z", mode: "DIFF", status: "PREVIEW", scope: {}, summary: {}, error_code: "", departments: [], items: [], tenant_key: "tenant", requested_by_id: 1, confirmed_at: null, confirmed_by_id: null };

beforeEach(() => {
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/batches") ? [batch] : path.includes("/batches/") ? batch : [])));
  post.mockResolvedValue(ok(batch));
});

it("shows later directory batches as read-only differences", async () => {
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  expect((await screen.findAllByText("待确认"))[0].closest(".erp-value-tag")).not.toBeNull();
  expect(await screen.findByText(/差异仅供查看/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "确认首次导入" })).not.toBeInTheDocument();
});

it("opens the corresponding maintenance page from each difference", async () => {
  const differences = { ...batch, departments: [{ external_id: "dep-1", name: "研发部", parent_external_id: "0", classification: "DIFF", decision: "KEEP", organization_id: 9 }], items: [{ open_id: "open-1", employee_no: "E 1", name: "张三", job_title: "工程师", department_ids: ["dep-1"], classification: "DIFF", decision: "SKIP", chosen_department_id: null, chosen_position_id: null, chosen_position_name: null, person_id: 1, status: "ACTIVE" }] };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/batches") ? [differences] : path.includes("/batches/") ? differences : [])));
  const navigate = vi.fn();
  render(<AppProviders><DirectorySyncPage navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  fireEvent.click(await screen.findByRole("button", { name: "维护部门" }));
  expect(navigate).toHaveBeenCalledWith("/organization?department=9");
  fireEvent.click(await screen.findByRole("tab", { name: "人员预览 (1)" }));
  fireEvent.click(await screen.findByRole("button", { name: "维护人员" }));
  expect(navigate).toHaveBeenCalledWith("/people?search=E%201");
});

it("requests a new directory batch with the generated route", async () => {
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "发起导入" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/integrations/feishu/directory/batches"));
});

it("syncs Feishu accounts from the latest complete preview", async () => {
  const completed = { ...batch, account_sync: { ready: 2, people_imported: 1, accounts_created: 2, people_linked: 2 } };
  post.mockResolvedValue(ok(completed));
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  fireEvent.click(await screen.findByRole("button", { name: "同步飞书账号" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/directory/batches/{batch_id}/accounts",
    expect.objectContaining({ params: { path: { batch_id: 3 } } }),
  ));
});

it("pages a large personnel preview in both directions without a refresh control", async () => {
  const largeBatch = { ...batch, items: Array.from({ length: 45 }, (_, index) => ({
    open_id: `open-${index}`, employee_no: `E${index}`, name: `人员${index}`, job_title: "", department_ids: [], classification: "MATCH", decision: "KEEP", chosen_department_id: null, chosen_position_id: null, chosen_position_name: null, person_id: index, status: "ACTIVE",
  })) };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/batches") ? [largeBatch] : path.includes("/batches/") ? largeBatch : [])));
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  fireEvent.click(await screen.findByRole("tab", { name: "人员预览 (45)" }));
  expect(screen.getByText("人员0")).toBeInTheDocument();
  expect(screen.queryByText("人员44")).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle("3"));
  expect(await screen.findByText("人员44")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /刷新/ })).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle("1"));
  expect(await screen.findByText("人员0")).toBeInTheDocument();
  fireEvent.click(screen.getByTitle("3"));
  expect(await screen.findByText("人员44")).toBeInTheDocument();
});

it("allows a mapped department to be reopened and changed to create", async () => {
  const initial = { ...batch, mode: "INITIAL", departments: [{ external_id: "dep-1", name: "运营部", parent_external_id: "", classification: "NEW", decision: "USE", organization_id: 9 }], items: [] };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/batches") ? [initial] : path.includes("/batches/") ? initial : [{ organization_id: 9, organization_name: "已有部门", status: "ACTIVE" }])));
  patch.mockResolvedValue(ok(initial));
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  fireEvent.click(await screen.findByRole("button", { name: /^处\s*理$/ }));
  expect(await screen.findByText("映射到已有部门")).toBeInTheDocument();
  expect(screen.getByRole("combobox", { name: "已有部门" }).closest(".ant-select")).toHaveTextContent("已有部门");
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "处理方式" }));
  fireEvent.click(await screen.findByText("创建部门"));
  fireEvent.click(screen.getByRole("button", { name: "保存处理" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/directory/batches/{batch_id}/departments/{external_id}",
    expect.objectContaining({ params: { path: { batch_id: 3, external_id: "dep-1" } }, body: { action: "CREATE" } }),
  ));
});

it("allows an imported person to be reopened with their choices and skipped", async () => {
  const initial = { ...batch, mode: "INITIAL", departments: [{ external_id: "dep-1", name: "运营部", parent_external_id: "", classification: "MATCH", decision: "KEEP", organization_id: 9 }], items: [{ open_id: "open-1", employee_no: "E1", name: "张三", job_title: "工程师", department_ids: ["dep-1"], classification: "NEW", decision: "IMPORT", chosen_department_id: "dep-1", chosen_position_id: 5, chosen_position_name: null, person_id: null, status: "ACTIVE" }] };
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/batches") ? [initial] : path.includes("/batches/") ? initial : path.endsWith("/positions") ? [{ position_id: 5, position_name: "工程师", organization_id: 9, status: "ACTIVE" }] : [])));
  patch.mockResolvedValue(ok(initial));
  render(<AppProviders><DirectorySyncPage navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看预览" }));
  fireEvent.click(await screen.findByRole("tab", { name: "人员预览 (1)" }));
  fireEvent.click(await screen.findByRole("button", { name: /^处\s*理$/ }));
  expect(screen.getByRole("combobox", { name: "处理方式" }).closest(".ant-select")).toHaveTextContent("导入");
  expect(screen.getByRole("combobox", { name: "导入部门" }).closest(".ant-select")).toHaveTextContent("运营部");
  await waitFor(() => expect(screen.getByRole("combobox", { name: "已有职位" }).closest(".ant-select")).toHaveTextContent("工程师"));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "处理方式" }));
  fireEvent.click(await screen.findByText("跳过"));
  fireEvent.click(screen.getByRole("button", { name: "保存处理" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/directory/batches/{batch_id}/items/{open_id}",
    expect.objectContaining({ params: { path: { batch_id: 3, open_id: "open-1" } }, body: { action: "SKIP" } }),
  ));
}, 30_000);
