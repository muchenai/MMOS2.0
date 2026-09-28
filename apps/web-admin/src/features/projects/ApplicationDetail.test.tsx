import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationDetail } from "./ApplicationDetail";

const { get, patch, post } = vi.hoisted(() => ({ get: vi.fn(), patch: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PATCH: patch, POST: post } }));

const application = {
  id: 9,
  requirement_id: 3,
  responsible_pm_id: 4,
  status: "EDITING",
  version: 1,
  project_id: null,
  project_code: null,
  review: null,
  snapshot: {
    name: "来源需求",
    project_name: "来源需求",
    customer_id: 5,
    customer_name: "来源客户",
    task_type: "标注",
    security_level: "L2",
    pm_name: "张 PM",
  },
};

beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : application,
    response: new Response(),
  }));
  patch.mockResolvedValue({ data: { ...application, version: 2 }, response: new Response() });
});

it("shows copied fields and saves an incomplete draft without changing system fields", async () => {
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  expect(await screen.findByDisplayValue("来源需求")).toBeInTheDocument();
  expect(screen.getByDisplayValue("标注")).toBeInTheDocument();
  expect(screen.getByText("张 PM")).toBeInTheDocument();
  expect(screen.getAllByText("审核通过后自动生成")).toHaveLength(2);

  fireEvent.change(screen.getByRole("textbox", { name: "项目名称" }), { target: { value: "申请项目" } });
  fireEvent.click(screen.getByRole("button", { name: "保存草稿" }));
  await waitFor(() => expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({
      body: expect.objectContaining({ project_name: "申请项目", customer_id: 5, version: 1 }),
    }),
  ));
  expect(post).not.toHaveBeenCalled();
});

it("returns from the application detail to the three-stage application page", async () => {
  const navigate = vi.fn();
  render(<ApplicationDetail id={9} navigate={navigate} />);

  fireEvent.click(await screen.findByRole("button", { name: "返回立项申请" }));

  expect(navigate).toHaveBeenCalledWith("/applications");
});

it("saves the current form before submitting its new version", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: {
        ...application.snapshot,
        start_date: "2026-10-01",
        risk_level: "低",
        purpose: "试标",
      } },
    response: new Response(),
  }));
  post.mockResolvedValue({ data: { ...application, status: "SUBMITTED", version: 3 }, response: new Response() });
  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByDisplayValue("来源需求");
  fireEvent.change(screen.getByRole("textbox", { name: "项目名称" }), { target: { value: "最终项目" } });
  fireEvent.click(screen.getByRole("button", { name: "提交审核" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/submit",
    expect.objectContaining({ body: { version: 2 } }),
  ));
  expect(patch).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}",
    expect.objectContaining({ body: expect.objectContaining({ project_name: "最终项目", version: 1 }) }),
  );
});

it("submits when risk level, purpose and security level are left blank", async () => {
  get.mockImplementation((path: string) => Promise.resolve({
    data: path.includes("/options/")
      ? { count: 1, items: [{ id: 5, label: "C5 · 来源客户" }] }
      : { ...application, snapshot: { ...application.snapshot, security_level: "", start_date: "2026-10-01" } },
    response: new Response(),
  }));
  post.mockResolvedValue({ data: { ...application, status: "SUBMITTED", version: 3 }, response: new Response() });

  render(<ApplicationDetail id={9} navigate={vi.fn()} />);
  await screen.findByDisplayValue("来源需求");
  fireEvent.click(screen.getByRole("button", { name: "提交审核" }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/submit",
    expect.objectContaining({ body: { version: 2 } }),
  ));
});
