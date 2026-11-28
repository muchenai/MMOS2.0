import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CandidateDetailPage } from "./CandidateDetailPage";
import fixture from "../../test/candidateProfileFixture.json";
import { ApiError } from "../projects/api";

const api = vi.hoisted(() => ({ candidateDetail: vi.fn(), issueOnboardingMaterialsLink: vi.fn() }));

vi.mock("./api", () => ({ hrApi: api }));
vi.mock("./LocalCandidateTraining", () => ({
  CandidateTrainingPanel: () => <div>培训操作区</div>,
}));
vi.mock("./TrainingScopeDialog", () => ({ TrainingScopeDialog: () => null }));
vi.mock("./SubmittedMaterialDialog", () => ({ SubmittedMaterialDialog: () => null }));

const candidate = fixture;

beforeEach(() => {
  vi.resetAllMocks();
  api.candidateDetail.mockResolvedValue(candidate);
});

it("renders the seven document groups and returns to the candidate register", async () => {
  const navigate = vi.fn();
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}>
    <CandidateDetailPage id={42} navigate={navigate} />
  </ConfigProvider></AppProviders>);

  expect(await screen.findByRole("heading", { name: "候选甲" })).toBeVisible();
  for (const label of ["基础信息", "应聘与项目", "教育履历", "能力资料", "招聘跟进", "培训记录", "入职摘要"]) {
    expect(screen.getByText(label)).toBeVisible();
  }
  expect(screen.getByText("培训操作区")).toBeVisible();
  expect(screen.getByText("合成样本大学")).toBeVisible();
  expect(screen.getByText("日语N1")).toBeVisible();
  expect(screen.getByRole("link", { name: "合成简历.pdf" })).toHaveAttribute("href", expect.stringContaining("/api/v1/hr/candidates/42/attachments/"));
  expect(api.candidateDetail).toHaveBeenCalledWith(42, expect.any(AbortSignal), true);
  fireEvent.click(screen.getByRole("button", { name: "返回候选人库" }));
  expect(navigate).toHaveBeenCalledWith("/hr/candidates");
});

it("retains the source fields when the live read reports a failure", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockResolvedValueOnce({
    ...candidate, source_read: { state: "failed", error_code: "candidate_source_unavailable" },
  });
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  await waitFor(() => expect(screen.getByRole("button", { name: "刷新来源资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "刷新来源资料" }));
  expect(await screen.findByText("本次来源读取失败，当前展示已保存资料")).toBeVisible();
  expect(screen.getByText("合成样本大学")).toBeVisible();
});

it("clears the previous candidate profile when access is denied on refresh", async () => {
  api.candidateDetail.mockResolvedValueOnce(candidate).mockRejectedValueOnce(new ApiError(403, "无权查看候选人"));
  render(<AppProviders><CandidateDetailPage id={42} navigate={vi.fn()} /></AppProviders>);
  await screen.findByRole("heading", { name: "候选甲" });
  await waitFor(() => expect(screen.getByRole("button", { name: "刷新来源资料" })).toBeEnabled());
  fireEvent.click(screen.getByRole("button", { name: "刷新来源资料" }));
  expect(await screen.findByText("无权查看候选人")).toBeVisible();
  expect(screen.queryByText("合成样本大学")).not.toBeInTheDocument();
});
