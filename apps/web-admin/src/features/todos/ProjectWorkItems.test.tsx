import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectWorkItems } from "./ProjectWorkItems";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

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
