import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { TodoPage } from "./TodoPage";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  erpApi: { GET: get, POST: post },
}));

function application(
  id: number,
  name: string,
  status: "SUBMITTED" | "EDITING" | "RETURNED",
  updatedAt: string,
) {
  return {
    id,
    requirement_name: "语音需求",
    responsible_pm_name: "张三",
    status,
    version: 4,
    snapshot: { project_name: name },
    updated_at: updatedAt,
  };
}

function page(items: ReturnType<typeof application>[]) {
  return { data: { count: items.length, items }, response: new Response() };
}

beforeEach(() => {
  vi.resetAllMocks();
});

it("lets PMO approve a submitted application from the todo list", async () => {
  get.mockResolvedValue(page([application(7, "语音试标", "SUBMITTED", "2026-09-22T02:00:00Z")]));
  post.mockResolvedValue({
    data: application(7, "语音试标", "SUBMITTED", "2026-09-22T03:00:00Z"),
    response: new Response(),
  });
  render(<TodoPage manageAll navigate={vi.fn()} />);

  expect(await screen.findByText("语音试标")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: {
        query: expect.objectContaining({ status: "SUBMITTED", limit: 50 }),
      },
    }),
  );
  fireEvent.click(screen.getByRole("button", { name: "直接通过" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));

  await waitFor(() =>
    expect(post).toHaveBeenCalledWith(
      "/api/v1/annotation-projects/applications/{application_id}/review",
      expect.objectContaining({
        params: { path: { application_id: 7 } },
        body: { version: 4, decision: "APPROVE", reason: "" },
      }),
    ),
  );
});

it("shows a PM only drafts and returned applications", async () => {
  const navigate = vi.fn();
  get.mockImplementation(async (_path: string, init: { params: { query: { status?: string } } }) => {
    const status = init.params.query.status;
    if (status === "EDITING")
      return page([application(1, "草稿申请", "EDITING", "2026-09-22T01:00:00Z")]);
    if (status === "RETURNED")
      return page([application(2, "退回申请", "RETURNED", "2026-09-22T03:00:00Z")]);
    return page([]);
  });
  render(<TodoPage manageAll={false} navigate={navigate} />);

  expect(await screen.findByText("退回申请")).toBeInTheDocument();
  expect(screen.getByText("草稿申请")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "直接通过" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: "EDITING" }) },
    }),
  );
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({
      params: { query: expect.objectContaining({ status: "RETURNED" }) },
    }),
  );

  fireEvent.click(screen.getByRole("button", { name: "继续填写" }));
  expect(navigate).toHaveBeenCalledWith("/applications/1");
  fireEvent.click(screen.getByRole("button", { name: "修改并重新提交" }));
  expect(navigate).toHaveBeenCalledWith("/applications/2");
});
