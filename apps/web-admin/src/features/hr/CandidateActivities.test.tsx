import { ConfigProvider } from "antd";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import dayjs from "dayjs";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CandidateArrivals, CandidateCheckouts } from "./CandidateActivities";

const api = vi.hoisted(() => ({
  arrivals: vi.fn(),
  checkouts: vi.fn(),
  resolve: vi.fn(),
  retryWriteback: vi.fn(),
}));

vi.mock("./projectTrainingApi", () => ({
  projectTrainingApi: api,
}));

vi.mock("./api", () => ({
  hrApi: {
    candidatePage: vi.fn().mockResolvedValue({ items: [], total: 0 }),
  },
}));

vi.mock("@mmos/ui", async () => {
  const actual = await vi.importActual<typeof import("@mmos/ui")>("@mmos/ui");
  return {
    ...actual,
    copyNameText: vi.fn().mockResolvedValue(true),
  };
});

function renderWithProviders(ui: React.ReactNode) {
  return render(
    <AppProviders>
      <ConfigProvider theme={{ token: { motion: false } }}>{ui}</ConfigProvider>
    </AppProviders>,
  );
}

beforeEach(() => {
  vi.resetAllMocks();
  api.arrivals.mockResolvedValue({
    items: [
      {
        id: 11,
        name: "张筛选",
        recruitment_number: "REC-011",
        project: "项目A",
        project_owner: "负责人甲",
        recruiter: "联络甲",
        role: "标注专员",
        first_day_status: "待确定",
      },
      {
        id: 12,
        name: "李二",
        recruitment_number: "REC-012",
        project: "项目B",
        project_owner: "负责人乙",
        recruiter: "联络乙",
        role: "客服专员",
        first_day_status: "参与项目培训",
      },
    ],
    total: 2,
    filter_options: {
      projects: ["项目A", "项目B"],
      recruiters: ["联络甲", "联络乙"],
      first_day_statuses: ["待确定", "参与项目培训"],
    },
  });
  api.checkouts.mockResolvedValue({
    items: Array.from({ length: 20 }, (_, idx) => ({
      id: `chk-${idx + 1}`,
      version: 1,
      name: idx === 0 ? "张筛选" : `签退员${idx + 1}`,
      phone: `138000090${String(idx).padStart(2, "0")}`,
      submitted_at: "2026-12-08T18:00:00+08:00",
      intention: idx % 2 === 0 ? "participate" : "decline",
      training_location: idx % 2 === 0 ? "北京基地" : "线上培训",
      work_location: "北京",
      project: idx % 2 === 0 ? "项目A" : "项目B",
      group_link: "",
      decline_reason: "",
      match_state: idx % 2 === 0 ? "matched" : "pending",
      candidate_id: idx % 2 === 0 ? 11 : null,
      writeback_state: idx % 2 === 0 ? "succeeded" : null,
      can_retry_writeback: false,
    })),
    total: 25,
    can_resolve: true,
    filter_options: {
      projects: ["项目A", "项目B"],
      training_locations: ["北京基地", "线上培训"],
    },
  });
});

it("supports keyword, select filters, and reset in CandidateArrivals", async () => {
  const today = dayjs().format("YYYY-MM-DD");
  renderWithProviders(<CandidateArrivals unsigned={false} navigate={vi.fn()} />);

  expect(await screen.findByText("张筛选")).toBeVisible();
  expect(screen.getByText("REC-011")).toBeVisible();
  expect(screen.getByText("2 人")).toBeVisible();
  expect(api.arrivals).toHaveBeenCalledWith({ day: today, unsigned: false }, expect.any(AbortSignal));

  const keyword = screen.getByPlaceholderText("姓名、岗位或招聘编号");
  fireEvent.change(keyword, { target: { value: "张筛选" } });
  fireEvent.click(screen.getByRole("button", { name: "查询应到名单" }));

  await waitFor(() =>
    expect(api.arrivals).toHaveBeenLastCalledWith(
      expect.objectContaining({ day: today, unsigned: false, q: "张筛选" }),
      expect.any(AbortSignal),
    ),
  );

  fireEvent.click(screen.getByRole("button", { name: "重 置" }));
  await waitFor(() =>
    expect(api.arrivals).toHaveBeenLastCalledWith(
      { day: today, unsigned: false },
      expect.any(AbortSignal),
    ),
  );
});

it("passes unsigned=true for 未签退跟进", async () => {
  const today = dayjs().format("YYYY-MM-DD");
  renderWithProviders(<CandidateArrivals unsigned navigate={vi.fn()} />);
  expect(await screen.findByLabelText("未签退跟进筛选条件")).toBeInTheDocument();
  expect(api.arrivals).toHaveBeenCalledWith({ day: today, unsigned: true }, expect.any(AbortSignal));
});

it("resets page to 1 when filtering CandidateCheckouts and supports reset", async () => {
  renderWithProviders(<CandidateCheckouts navigate={vi.fn()} />);

  expect(await screen.findByText("共 25 条")).toBeVisible();
  expect(api.checkouts).toHaveBeenCalledWith({ page: 1, page_size: 20 }, expect.any(AbortSignal));

  fireEvent.click(screen.getByTitle("2"));
  await waitFor(() =>
    expect(api.checkouts).toHaveBeenLastCalledWith({ page: 2, page_size: 20 }, expect.any(AbortSignal)),
  );

  const searchInput = screen.getByPlaceholderText("姓名或电话号码");
  fireEvent.change(searchInput, { target: { value: "1380000" } });
  fireEvent.click(screen.getByRole("button", { name: "查询签退记录" }));

  await waitFor(() =>
    expect(api.checkouts).toHaveBeenLastCalledWith(
      expect.objectContaining({ page: 1, page_size: 20, q: "1380000" }),
      expect.any(AbortSignal),
    ),
  );

  fireEvent.click(screen.getByRole("button", { name: "重 置" }));
  await waitFor(() =>
    expect(api.checkouts).toHaveBeenLastCalledWith(
      { page: 1, page_size: 20 },
      expect.any(AbortSignal),
    ),
  );
});
