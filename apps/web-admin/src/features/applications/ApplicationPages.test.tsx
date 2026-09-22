import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationListPage } from "./ApplicationListPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
}));

beforeEach(() => {
  vi.resetAllMocks();
});

it("loads the PMO queue with a server-side submitted filter", async () => {
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [
        {
          id: 7,
          requirement_id: 3,
          requirement_name: "语音需求",
          responsible_pm_id: 9,
          responsible_pm_name: "张三",
          responsible_pm_employee_no: "E009",
          applicant_display_name: "张三",
          status: "SUBMITTED",
          version: 4,
          snapshot: { project_name: "语音试标", purpose: "客户验证" },
          project_id: null,
          project_code: null,
          review: null,
          submitted_at: "2026-09-22T02:00:00Z",
          created_at: "2026-09-22T01:00:00Z",
          updated_at: "2026-09-22T02:00:00Z",
        },
      ],
    },
    response: new Response(),
  });

  render(<ApplicationListPage manageAll navigate={vi.fn()} />);

  expect(await screen.findByText("语音试标")).toBeInTheDocument();
  expect(screen.getByText("张三 · E009")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: "SUBMITTED" }) },
    }),
  );
});
