import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { RecruitmentEditor } from "./RecruitmentEntry";
import type { RecruitmentRequest } from "./api";
const { options, create, resubmit, detail } = vi.hoisted(() => ({ options: vi.fn(), create: vi.fn(), resubmit: vi.fn(), detail: vi.fn() }));
vi.mock("./api", () => ({ recruitmentApi: { options, create, resubmit, detail } }));
vi.mock("./RecruitmentRequestForm", () => ({ RecruitmentRequestForm: ({ onSubmit, lockProject }: { onSubmit: (form: object) => void; lockProject: boolean }) => <button data-locked={lockProject} onClick={() => onSubmit({ position_id: 8 })}>提交招聘提报</button> }));
beforeEach(() => { vi.clearAllMocks(); options.mockResolvedValue({ department_id: 2, capabilities: { can_submit: true } }); });
it("reuses the submit token after a response failure", async () => {
  create.mockRejectedValue(new Error("网络失败"));
  render(<AppProviders><RecruitmentEditor source="TRIAL" projectId={12} trialId={88} /></AppProviders>);
  const submit = await screen.findByRole("button", { name: "提交招聘提报" });
  expect(submit).toHaveAttribute("data-locked", "true");
  expect(options).toHaveBeenCalledWith(expect.any(AbortSignal), 12, true, 88);
  fireEvent.click(submit);
  await screen.findByText("网络失败");
  fireEvent.click(screen.getByRole("button", { name: "提交招聘提报" }));
  await waitFor(() => expect(create).toHaveBeenCalledTimes(2));
  expect(create.mock.calls[0][0].idempotency_key).toBe(create.mock.calls[1][0].idempotency_key);
  expect(create.mock.calls[0][0]).toMatchObject({ source: "TRIAL", context_project_id: 12, context_trial_id: 88 });
});
it("opens the saved trial request in its project instead of requiring HR navigation", async () => {
  const record = { id: 4, version: 1, status: "PENDING_REVIEW", form: {}, snapshot: {}, capabilities: {}, events: [], deliveries: [] };
  create.mockResolvedValue(record);
  detail.mockResolvedValue(record);
  render(<AppProviders><RecruitmentEditor source="TRIAL" projectId={12} trialId={88} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "提交招聘提报" }));
  fireEvent.click(await screen.findByRole("button", { name: "查看提报详情" }));
  await waitFor(() => expect(detail).toHaveBeenCalledWith(4, expect.any(AbortSignal), 12));
});
it("resubmits the rejected request using its identity, version and source", async () => {
  const request = { id: 4, version: 2, source: "PROJECT", form: { department_id: 2 }, capabilities: { can_resubmit: true } } as RecruitmentRequest;
  const saved = vi.fn();
  resubmit.mockResolvedValue({ ...request, version: 3 });
  render(<AppProviders><RecruitmentEditor request={request} onSaved={saved} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "提交招聘提报" }));
  await waitFor(() => expect(resubmit).toHaveBeenCalledWith(4, expect.objectContaining({ version: 2, source: "PROJECT" })));
  expect(saved).toHaveBeenCalledWith(expect.objectContaining({ id: 4, version: 3 }));
});

it("renders Chinese end reason label when saved request immediately ends", async () => {
  const request = { id: 9, version: 2, source: "PROJECT", form: { department_id: 2 }, capabilities: { can_resubmit: true } } as RecruitmentRequest;
  resubmit.mockResolvedValue({ ...request, status: "ENDED", end_reason: "TRIAL_FAILED", deliveries: [] });
  render(<AppProviders><RecruitmentEditor request={request} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "提交招聘提报" }));
  expect(await screen.findByText("招聘提报 #9 已结束")).toBeInTheDocument();
  expect(screen.getByText("试标未通过")).toBeInTheDocument();
  expect(screen.queryByText("TRIAL_FAILED")).not.toBeInTheDocument();
});
