import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectRecruitment } from "./ProjectRecruitment";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
vi.mock("../recruitment/RecruitmentEntry", () => ({ RecruitmentEntry: () => <button>招聘提报</button> }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok([])); post.mockResolvedValue(ok({ demand_id: 7, dispatch_status: "NOT_CONFIGURED" })); });

it("routes new requests to the unified form without the historical staffing inputs", async () => {
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit operating /></AppProviders>);
  expect(await screen.findByRole("button", { name: "招聘提报" })).toBeInTheDocument();
  expect(screen.queryByLabelText("需求人数")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("人员要求")).not.toBeInTheDocument();
  expect(post).not.toHaveBeenCalled();
});

it("keeps historical recruitment and the unified entry visible while paused", async () => {
  get.mockResolvedValue(ok([{ demand_id: 7, headcount: 3, requirement_text: "现有招聘", confirmed_count: 1, dispatch_status: "NOT_CONFIGURED", can_retry: false }]));
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit operating={false} /></AppProviders>);
  expect(await screen.findByText("现有招聘")).toBeInTheDocument();
  expect(screen.getByText("未配置", { exact: true })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "招聘提报" })).toBeInTheDocument();
});

it("allows retry without request permission", async () => {
  get.mockResolvedValue(ok([{ demand_id: 7, headcount: 3, requirement_text: "已有需求", confirmed_count: 0, dispatch_status: "FAILED", can_retry: true }]));
  render(<AppProviders><ProjectRecruitment projectId={12} canEdit={false} canRetry operating /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /^重\s*试$/ }));
  expect(screen.queryByRole("button", { name: "提交招聘需求" })).not.toBeInTheDocument();
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/retry"), { params: { path: { project_id: 12, demand_id: 7 } } }));
});
