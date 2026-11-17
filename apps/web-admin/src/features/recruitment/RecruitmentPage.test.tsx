import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import RecruitmentPage from "./RecruitmentPage";
const { detail, options, review, assign, reassign, list } = vi.hoisted(() => ({ detail: vi.fn(), options: vi.fn(), review: vi.fn(), assign: vi.fn(), reassign: vi.fn(), list: vi.fn() }));
vi.mock("./api", () => ({ recruitmentApi: { detail, options, review, assign, reassign, list } }));
const record = { id: 4, version: 2, assignment_version: 1, status: "PENDING_REVIEW", applicant_name: "张经理", department_name: "开发部", ownership_name: "项目甲", position_name: "标注员", headcount: 3, deadline: "2026-12-31", form: {}, snapshot: {}, events: [], deliveries: [], capabilities: { can_review: true } };
beforeEach(() => { vi.clearAllMocks(); detail.mockResolvedValue(record); options.mockResolvedValue({ hr_people: [{ id: 9, name: "招聘HR" }], capabilities: {} }); review.mockResolvedValue(record); });
it("requires a rejection reason and reviews the current version", async () => {
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: /驳\s*回/ }));
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  expect(await screen.findByText("请填写驳回原因")).toBeInTheDocument();
  expect(review).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("驳回原因"), { target: { value: "请补充要求" } });
  fireEvent.click(screen.getByRole("button", { name: "确认驳回" }));
  await waitFor(() => expect(review).toHaveBeenCalledWith(4, expect.objectContaining({ version: 2, decision: "REJECTED", reason: "请补充要求" })));
});
it("hides mutation controls when the backend denies capabilities", async () => {
  detail.mockResolvedValue({ ...record, capabilities: {} });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("项目甲");
  expect(screen.queryByRole("button", { name: "审批通过" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "更换HR" })).not.toBeInTheDocument();
});


it("retains a failed approval and displays the server error", async () => {
  review.mockRejectedValue(new Error("版本已变更，请刷新"));
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "审批通过" }));
  expect(await screen.findByText("版本已变更，请刷新")).toBeInTheDocument();
  expect(screen.getByText("项目甲")).toBeInTheDocument();
});

it("requires a reassignment reason and submits the chosen HR against the current version", async () => {
  detail.mockResolvedValue({ ...record, status: "ACTIVE", hr_name: "原HR", capabilities: { can_reassign: true } });
  reassign.mockResolvedValue(record);
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "更换HR" }));
  const select = await screen.findByRole("combobox");
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("招聘HR"));
  fireEvent.click(screen.getByRole("button", { name: "保存分配" }));
  expect(await screen.findByText("请填写更换原因")).toBeInTheDocument();
  expect(reassign).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("更换原因"), { target: { value: "工作交接" } });
  fireEvent.click(screen.getByRole("button", { name: "保存分配" }));
  await waitFor(() => expect(reassign).toHaveBeenCalledWith(4, expect.objectContaining({ version: 2, hr_person_id: 9, reason: "工作交接" })));
});

it("shows each result when batch assignment partially succeeds", async () => {
  const rows = [{ ...record, id: 4, capabilities: { can_assign: true } }, { ...record, id: 5, capabilities: { can_assign: true } }];
  list.mockResolvedValue({ items: rows, total: 2 });
  options.mockResolvedValue({ hr_people: [{ id: 9, name: "招聘HR" }], capabilities: { can_assign: true } });
  assign.mockResolvedValue({ batch_id: 8, results: [{ id: 4, success: true }, { id: 5, success: false, error: "该需求已结束" }] });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests" navigate={vi.fn()} /></AppProviders>);
  const checkboxes = await screen.findAllByRole("checkbox");
  fireEvent.click(checkboxes[0]);
  fireEvent.click(screen.getByRole("button", { name: "批量分配HR（2）" }));
  const dialog = screen.getByRole("dialog");
  const select = await within(dialog).findByRole("combobox");
  fireEvent.mouseDown(select);
  fireEvent.click(await screen.findByText("招聘HR"));
  fireEvent.click(screen.getByRole("button", { name: "保存分配" }));
  expect(await screen.findByText("分配成功")).toBeInTheDocument();
  expect(screen.getByText("该需求已结束")).toBeInTheDocument();
  expect(assign).toHaveBeenCalledWith(expect.objectContaining({ hr_person_id: 9, items: [{ id: 4, version: 2 }, { id: 5, version: 2 }] }));
});

it("retains external identifiers for imported requests without delivery jobs", async () => {
  detail.mockResolvedValue({ ...record, external_number: "HR-IMPORT-9", external_record_id: "rec-import-9", deliveries: [] });
  render(<AppProviders><RecruitmentPage path="/recruitment-requests/4" navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("tab", { name: "操作记录" }));
  fireEvent.click(screen.getByText("回写记录"));
  expect(await screen.findByText("HR-IMPORT-9")).toBeInTheDocument();
  expect(screen.getByText("rec-import-9")).toBeInTheDocument();
});
