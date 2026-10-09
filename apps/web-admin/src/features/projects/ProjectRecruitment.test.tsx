import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectRecruitment } from "./ProjectRecruitment";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok([])); post.mockResolvedValue(ok({ demand_id: 7, dispatch_status: "NOT_CONFIGURED" })); });

it("submits only the confirmed staffing fields with a project-scoped idempotency key", async () => {
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit operating /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "提交招聘需求" }));
  expect(await screen.findByText("请输入需求人数")).toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("需求人数"), { target: { value: "3" } });
  fireEvent.change(screen.getByLabelText("人员要求"), { target: { value: "需有标注经验，10月20日到位" } });
  fireEvent.click(screen.getByRole("button", { name: "提交招聘需求" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), {
    params: { path: { project_id: 12 } },
    body: { headcount: 3, requirement_text: "需有标注经验，10月20日到位", idempotency_key: expect.any(String) },
  }));
});

it("keeps existing recruitment visible while paused without allowing a new request", async () => {
  get.mockResolvedValue(ok([{ demand_id: 7, headcount: 3, requirement_text: "现有招聘", confirmed_count: 1, dispatch_status: "NOT_CONFIGURED", can_retry: false }]));
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit operating={false} /></AppProviders>);
  expect(await screen.findByText("现有招聘")).toBeInTheDocument();
  expect(screen.getByText("未配置", { exact: true })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "提交招聘需求" })).not.toBeInTheDocument();
});

it("allows retry without request permission", async () => {
  get.mockResolvedValue(ok([{ demand_id: 7, headcount: 3, requirement_text: "已有需求", confirmed_count: 0, dispatch_status: "FAILED", can_retry: true }]));
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit={false} canRetry operating /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /^重\s*试$/ }));
  expect(screen.queryByRole("button", { name: "提交招聘需求" })).not.toBeInTheDocument();
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/retry"), { params: { path: { project_id: 12, demand_id: 7 } } }));
});
