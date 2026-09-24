import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { TrialListPage } from "./TrialListPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get },
}));

function project(id: number, status: string, name: string) {
  return {
    project_id: id,
    project_code: `P-00${id}`,
    project_name: name,
    status,
    customer_name: "客户",
    pm_name: "张三",
    business_type: "语音",
  };
}

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: {
      count: 2,
      items: [
        project(4, "WAITING_TRIAL", "待试标项目"),
        project(5, "TRIAL", "试标中项目"),
      ],
    },
    response: new Response(),
  });
});

it("lists trial stages and opens a waiting project on the project page", async () => {
  const navigate = vi.fn();
  render(<TrialListPage manageAll={false} navigate={navigate} />);

  expect(await screen.findByRole("heading", { name: "我的试标" })).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/projects",
    expect.objectContaining({
      params: {
        query: expect.objectContaining({ lifecycle: "trial", offset: 0, limit: 20 }),
      },
    }),
  );

  fireEvent.click(screen.getByRole("button", { name: "查看项目" }));
  expect(navigate).toHaveBeenCalledTimes(1);
  expect(navigate).toHaveBeenCalledWith("/projects/4");

  fireEvent.click(screen.getByRole("button", { name: "登记结果" }));
  expect(navigate).toHaveBeenLastCalledWith("/projects/5/trial");
});

it("filters one trial status and sends PMO retrospective work to the trial page", async () => {
  const navigate = vi.fn();
  get.mockResolvedValue({
    data: {
      count: 1,
      items: [project(6, "RETROSPECTIVE", "待复盘项目")],
    },
    response: new Response(),
  });
  render(<TrialListPage manageAll navigate={navigate} />);

  expect(await screen.findByRole("heading", { name: "试标管理" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("tab", { name: "试标中" }));
  await waitFor(() =>
    expect(get).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/projects",
      expect.objectContaining({
        params: {
          query: expect.objectContaining({ lifecycle: "trial", status: "TRIAL" }),
        },
      }),
    ),
  );

  fireEvent.click(screen.getByRole("button", { name: "处理复盘" }));
  expect(navigate).toHaveBeenCalledWith("/projects/6/trial");
});
