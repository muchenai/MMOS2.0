import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationDetailPage } from "./ApplicationDetailPage";
import { ApplicationListPage } from "./ApplicationListPage";
import type { Application } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));

const submitted: Application = {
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
  submitted_at: "2026-09-22T10:15:00",
  created_at: "2026-09-22T09:00:00",
  updated_at: "2026-09-22T11:20:00",
};
const approved: Application = {
  ...submitted,
  status: "APPROVED",
  version: 5,
  project_id: 12,
  project_code: "P-0012",
};
const ok = (data: unknown) => ({ data, response: new Response() });
const denied = (status: number) => ({
  error: { detail: "无权访问" },
  response: new Response(null, { status }),
});

beforeEach(() => vi.resetAllMocks());

async function startApproval() {
  fireEvent.click(await screen.findByRole("button", { name: "通过申请" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认通过" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
}

function deferPost() {
  let resolve!: (value: unknown) => void;
  post.mockImplementation(() => new Promise((done) => { resolve = done; }));
  return (value: unknown) => resolve(value);
}

it("adopts an already sent approval after canceling its dialog and refreshing the same application", async () => {
  get.mockResolvedValue(ok(submitted));
  const finish = deferPost();
  render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);
  await startApproval();
  fireEvent.click(screen.getByRole("button", { name: /取\s*消/ }));
  fireEvent.click(screen.getByRole("button", { name: "刷新申请" }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(await screen.findByText("待审核")).toBeInTheDocument();

  await act(async () => finish(ok(approved)));
  expect(await screen.findByRole("button", { name: "查看项目" })).toBeInTheDocument();
  expect(screen.getByText("P-0012")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "通过申请" })).not.toBeInTheDocument();
});

it.each([403, 404])("clears an already sent review's %s response after its panel loses capability", async (status) => {
  get.mockResolvedValue(ok(submitted));
  const finish = deferPost();
  const view = render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);
  await startApproval();
  view.rerender(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "通过申请" })).not.toBeInTheDocument();

  await act(async () => finish(denied(status)));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("语音试标")).not.toBeInTheDocument();
  expect(screen.queryByText("客户验证")).not.toBeInTheDocument();
});

it.each(["success", "denied"])("ignores a late review %s after navigating to another application", async (outcome) => {
  get.mockResolvedValue(ok(submitted));
  const finish = deferPost();
  const view = render(<ApplicationDetailPage id={7} manageAll navigate={vi.fn()} />);
  await startApproval();
  get.mockResolvedValue(ok({
    ...submitted,
    id: 8,
    snapshot: { project_name: "当前申请", purpose: "当前用途" },
  } satisfies Application));
  view.rerender(<ApplicationDetailPage id={8} manageAll navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "当前申请" })).toBeInTheDocument();
  await act(async () => finish(outcome === "success" ? ok(approved) : denied(403)));
  expect(screen.getByRole("heading", { name: "当前申请" })).toBeInTheDocument();
  expect(screen.getByText("当前用途")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "查看项目" })).not.toBeInTheDocument();
  expect(screen.queryByText("当前无权访问或记录不存在，已清除页面资料。")).not.toBeInTheDocument();
});

it("lets the responsible PM withdraw a submitted application with its current version", async () => {
  const withdrawn: Application = { ...submitted, status: "WITHDRAWN", version: 5 };
  get.mockResolvedValueOnce(ok(submitted)).mockResolvedValue(ok(withdrawn));
  post.mockResolvedValue(ok(withdrawn));
  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "撤回申请" }));

  expect(await screen.findByText("已撤回")).toBeInTheDocument();
  expect(post).toHaveBeenCalledWith(
    "/api/v1/annotation-projects/applications/{application_id}/withdraw",
    expect.objectContaining({
      params: { path: { application_id: 7 } },
      body: { version: 4, reason: "PM 撤回申请" },
    }),
  );
  expect(screen.queryByRole("button", { name: "撤回申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑申请" })).not.toBeInTheDocument();
});

it.each(["APPROVED", "WITHDRAWN"] as const)("does not offer withdrawal for %s applications", async (status) => {
  get.mockResolvedValue(ok({ ...submitted, status } satisfies Application));
  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);
  expect(await screen.findByRole("heading", { name: "语音试标" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "撤回申请" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑申请" })).not.toBeInTheDocument();
});

it("preserves unsaved PM edits after a withdrawal conflict", async () => {
  get.mockResolvedValue(ok({ ...submitted, status: "RETURNED" } satisfies Application));
  post.mockResolvedValue(denied(409));
  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "编辑申请" }));
  fireEvent.change(screen.getByLabelText("创建用途"), { target: { value: "未保存的用途" } });
  fireEvent.click(screen.getByRole("button", { name: "撤回申请" }));
  expect(await screen.findByText(/数据已更新/)).toBeInTheDocument();
  expect(screen.getByDisplayValue("未保存的用途")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "保存申请" })).toBeInTheDocument();
});

it.each([403, 404])("clears submitted application data after withdrawal returns %s", async (status) => {
  get.mockResolvedValue(ok(submitted));
  post.mockResolvedValue(denied(status));
  render(<ApplicationDetailPage id={7} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "撤回申请" }));
  expect(await screen.findByText("当前无权访问或记录不存在，已清除页面资料。")).toBeInTheDocument();
  expect(screen.queryByText("语音试标")).not.toBeInTheDocument();
});

it("shows each application's number and timestamps, including an empty submission placeholder", async () => {
  get.mockResolvedValue(ok({ count: 2, items: [submitted, {
    ...submitted,
    id: 8,
    snapshot: { project_name: "未提交申请" },
    status: "EDITING",
    submitted_at: null,
  } satisfies Application] }));
  render(<ApplicationListPage manageAll={false} navigate={vi.fn()} />);
  const row = await screen.findByRole("row", { name: /语音试标/ });
  expect(screen.getByRole("columnheader", { name: "申请编号" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "提交时间" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "更新时间" })).toBeInTheDocument();
  expect(within(row).getByRole("cell", { name: "#7" })).toBeInTheDocument();
  expect(within(row).getByRole("cell", { name: "2026/9/22 10:15:00" })).toBeInTheDocument();
  expect(within(row).getByRole("cell", { name: "2026/9/22 11:20:00" })).toBeInTheDocument();
  const draft = screen.getByRole("row", { name: /未提交申请/ });
  expect(within(draft).getByRole("cell", { name: "#8" })).toBeInTheDocument();
  expect(within(draft).getByRole("cell", { name: "—" })).toBeInTheDocument();
});
