import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectRecruitmentPanel } from "./ProjectRecruitmentPanel";

const { list, options, detail } = vi.hoisted(() => ({ list: vi.fn(), options: vi.fn(), detail: vi.fn() }));
vi.mock("../recruitment/api", () => ({ recruitmentApi: { list, options, detail } }));
const record = { id: 4, version: 1, position_name: "标注员", headcount: 3, status: "PENDING_REVIEW", ownership_name: "项目甲", form: {}, snapshot: {}, capabilities: {}, events: [], deliveries: [] };
beforeEach(() => {
  vi.clearAllMocks();
  list.mockResolvedValue({ items: [record], total: 1 });
  options.mockResolvedValue({ capabilities: { can_submit: false } });
  detail.mockResolvedValue(record);
});
it("offers the unified entry when the project-scoped options allow submission", async () => {
  options.mockResolvedValue({ capabilities: { can_submit: true } });
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "发起提报" })).toBeInTheDocument();
  expect(options).toHaveBeenCalledWith(expect.any(AbortSignal), 12, false);
});
it("queries the project and opens its scoped detail without leaving the list", async () => {
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看" }));
  expect(await screen.findByRole("tab", { name: "招聘进度" })).toBeInTheDocument();
  expect(list).toHaveBeenCalledWith(expect.objectContaining({ project_id: 12, offset: 0 }), expect.any(AbortSignal));
  expect(detail).toHaveBeenCalledWith(4, expect.any(AbortSignal), 12);
  expect(screen.queryByRole("button", { name: "发起提报" })).not.toBeInTheDocument();
});
it("lets a delegated applicant reopen their own scoped request without HR access", async () => {
  options.mockResolvedValue({ capabilities: { can_submit: true } });
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} memberActions={["project_read", "recruitment"]} /></AppProviders>);
  expect(await screen.findByRole("button", { name: "发起提报" })).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: "查看" }));
  await waitFor(() => expect(detail).toHaveBeenCalledWith(4, expect.any(AbortSignal), 12));
  expect(screen.queryByText("历史记录")).not.toBeInTheDocument();
});
it("does not request the full list or submit options for a member without delegated write access", () => {
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} memberActions={["project_read"]} /></AppProviders>);
  expect(list).not.toHaveBeenCalled();
  expect(options).not.toHaveBeenCalled();
});
it("discards the previous project's late list response when switching projects", async () => {
  let complete!: (value: unknown) => void;
  list.mockImplementation(({ project_id }: { project_id: number }) => project_id === 12 ? new Promise(resolve => { complete = resolve; }) : Promise.resolve({ items: [{ ...record, position_name: "项目乙岗位" }], total: 1 }));
  const view = render(<AppProviders><ProjectRecruitmentPanel projectId={12} /></AppProviders>);
  await waitFor(() => expect(list).toHaveBeenCalled());
  view.rerender(<AppProviders><ProjectRecruitmentPanel projectId={13} /></AppProviders>);
  await screen.findByText("项目乙岗位");
  complete({ items: [record], total: 1 });
  await waitFor(() => expect(screen.queryByText("标注员")).not.toBeInTheDocument());
});

it("shows 待分配 only when status is PENDING_ASSIGNMENT", async () => {
  list.mockResolvedValue({
    items: [
      { ...record, id: 4, position_name: "待审批岗", status: "PENDING_REVIEW", hr_name: "" },
      { ...record, id: 5, position_name: "待分配岗", status: "PENDING_ASSIGNMENT", hr_name: "" },
    ],
    total: 2,
  });
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} /></AppProviders>);
  const pendingReviewRow = (await screen.findByText("待审批岗")).closest("tr")!;
  expect(pendingReviewRow).toHaveTextContent("—");
  expect(pendingReviewRow).not.toHaveTextContent("待分配");
  const pendingAssignRow = screen.getByText("待分配岗").closest("tr")!;
  expect(pendingAssignRow).toHaveTextContent("待分配");
});
