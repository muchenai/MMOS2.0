import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { RecruitmentEntry } from "./RecruitmentEntry";
const { options } = vi.hoisted(() => ({ options: vi.fn() }));
vi.mock("./api", () => ({ recruitmentApi: { options } }));
vi.mock("./RecruitmentRequestForm", () => ({ RecruitmentRequestForm: ({ projectId }: { projectId: number }) => <div>统一表单项目 {projectId}</div> }));
beforeEach(() => { vi.clearAllMocks(); });
it.each(["PROJECT", "TRIAL"] as const)("opens the same authorized form with the project from %s", async source => {
  options.mockResolvedValue({ capabilities: { can_submit: true } });
  render(<AppProviders><RecruitmentEntry source={source} projectId={12} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "招聘提报" }));
  expect(await screen.findByText("统一表单项目 12")).toBeInTheDocument();
});
it("hides the entry when the server denies submit capability", async () => {
  options.mockResolvedValue({ capabilities: { can_submit: false } });
  render(<AppProviders><RecruitmentEntry source="PROJECT" projectId={12} /></AppProviders>);
  await vi.waitFor(() => expect(options).toHaveBeenCalled());
  expect(screen.queryByRole("button", { name: "招聘提报" })).not.toBeInTheDocument();
});
it("passes trialId when gating a TRIAL entry", async () => {
  options.mockResolvedValue({ capabilities: { can_submit: false } });
  render(<AppProviders><RecruitmentEntry source="TRIAL" projectId={12} trialId={88} /></AppProviders>);
  await vi.waitFor(() => expect(options).toHaveBeenCalledWith(expect.any(AbortSignal), undefined, false, 88));
});
