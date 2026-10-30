import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectWorkItems } from "./ProjectWorkItems";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("keeps compact pagination while excluding finance work on the server", async () => {
  sessionStorage.clear();
  get.mockResolvedValue({ data: { count: 21, items: [] }, response: new Response() });
  render(<AppProviders><ProjectWorkItems navigate={vi.fn()} compact /></AppProviders>);
  await screen.findByText("共 21 项");
  expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { offset: 0, limit: 10, pending_startup: false, category: "PROJECT" } } }));
  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ params: { query: { offset: 10, limit: 10, pending_startup: false, category: "PROJECT" } } })));
});

it("opens the business object without marking its task done", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 3, project_id: 7, project_name: "待启动项目", kind: "STARTUP_OUTPUT", title: "提交产出表链接", status: "OPEN", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/projects/7" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectWorkItems navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("提交产出表链接")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往处理" }));
  expect(navigate).toHaveBeenCalledWith("/projects/7");
  expect(screen.getByText("待处理")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "标记完成" })).not.toBeInTheDocument();
});

it("explains why the acceptance handoff needs attention", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ id: 4, project_id: 7, project_name: "项目", kind: "ACCEPTANCE_GROUP_EXCEPTION", title: "验收财务交接异常", status: "OPEN", error_code: "CUSTOMER_INACTIVE", created_at: "2026-10-23T10:00:00+08:00", completed_at: null, target_url: "/acceptance-groups/3" }] }, response: new Response() });
  const navigate = vi.fn();
  render(<AppProviders><ProjectWorkItems navigate={navigate} /></AppProviders>);
  expect(await screen.findByText("客户已停用，请启用后重试财务交接")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "前往处理" }));
  expect(navigate).toHaveBeenCalledWith("/acceptance-groups/3");
});
