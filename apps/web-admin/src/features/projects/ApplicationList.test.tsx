import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationList } from "./ApplicationList";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

const application = {
  id: 9,
  requirement_id: 2,
  responsible_pm_id: 7,
  status: "EDITING",
  version: 1,
  snapshot: { project_name: "语音标注试点", purpose: "试标" },
  project_id: null,
  review: null,
  created_at: "2026-09-24T08:00:00Z",
  updated_at: "2026-09-24T08:00:00Z",
};

beforeEach(() => {
  vi.resetAllMocks();
  get.mockResolvedValue({
    data: { count: 1, items: [application] },
    response: new Response(),
  });
});

it("shows scoped application fields and opens the selected detail", async () => {
  const navigate = vi.fn();
  render(<ApplicationList navigate={navigate} />);

  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
  expect(screen.getByText("9")).toBeInTheDocument();
  expect(screen.getByText("2")).toBeInTheDocument();
  expect(screen.getByText("7")).toBeInTheDocument();
  expect(screen.getByText("EDITING")).toBeInTheDocument();
  expect(screen.getByText(/2026/)).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { offset: 0, limit: 20 } } }),
  );

  fireEvent.click(screen.getByRole("button", { name: "语音标注试点" }));
  expect(navigate).toHaveBeenCalledWith("/applications/9");
});

it("shows an empty list", async () => {
  get.mockResolvedValue({ data: { count: 0, items: [] }, response: new Response() });
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("暂无立项申请")).toBeInTheDocument();
});

it("requests the next server page", async () => {
  get.mockImplementation((_path, config) =>
    Promise.resolve({
      data: {
        count: 21,
        items: [{ ...application, id: config.params.query.offset === 0 ? 9 : 10 }],
      },
      response: new Response(),
    }),
  );
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("语音标注试点");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));
  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  expect(await screen.findByText("10")).toBeInTheDocument();
});

it("clears stale rows and offers retry when the next page fails", async () => {
  let secondPageAttempts = 0;
  let failSecondPage: ((reason?: unknown) => void) | undefined;
  get.mockImplementation((_path, config) => {
    if (config.params.query.offset === 0)
      return Promise.resolve({
        data: { count: 21, items: [application] },
        response: new Response(),
      });
    secondPageAttempts += 1;
    if (secondPageAttempts === 1)
      return new Promise((_resolve, reject) => { failSecondPage = reject; });
    return Promise.resolve({
      data: { count: 21, items: [{ ...application, id: 10 }] },
      response: new Response(),
    });
  });
  render(<ApplicationList navigate={vi.fn()} />);

  await screen.findByText("9");
  fireEvent.click(screen.getByRole("listitem", { name: "2" }));

  await waitFor(() => expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  ));
  expect(screen.queryByText("9")).not.toBeInTheDocument();
  await act(async () => failSecondPage?.(new Error("第二页加载失败")));
  expect(await screen.findByText("第二页加载失败")).toBeInTheDocument();
  expect(screen.queryByText("9")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  expect(await screen.findByText("10")).toBeInTheDocument();
  expect(get).toHaveBeenLastCalledWith(
    "/api/v1/annotation-projects/applications",
    expect.objectContaining({ params: { query: { offset: 20, limit: 20 } } }),
  );
});

it("offers retry after a failed request", async () => {
  get.mockRejectedValueOnce(new Error("网络中断"));
  render(<ApplicationList navigate={vi.fn()} />);

  expect(await screen.findByText("网络中断")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /刷\s*新/ }));
  expect(await screen.findByText("语音标注试点")).toBeInTheDocument();
});
