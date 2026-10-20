import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ApplicationList } from "./ApplicationList";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
import { applicationFixture } from "../../test/fixtures";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => {
  vi.resetAllMocks();
  get.mockImplementation((path: string) => Promise.resolve(ok(path.endsWith("/pmo/requirements") ? { count: 1, items: [{ id: 12, label: "可用需求 · 客户", version: 7 }] } : path.endsWith("/pm-options") ? { count: 1, items: [{ id: 42, label: "指定PM · E42" }] } : path.endsWith("/summary") ? { visible: 0, pending: 0, my_drafts: 0, my_returned: 0 } : { count: 0, can_claim: false, items: [] })));
  post.mockResolvedValue(ok({ ...applicationFixture, id: 91, responsible_pm_id: 42, initiation_entry: "PMO", initiator_id: 8, initiator_name: "发起PMO", can_assign_pm: true }));
});
async function choose() {
  fireEvent.click(screen.getByRole("button", { name: "发起项目立项申请" }));
  fireEvent.click(await screen.findByRole("radio", { name: "选择需求 可用需求 · 客户" }));
  expect(screen.getByRole("button", { name: "创建草稿并填写" })).toBeDisabled();
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "项目 PM" }));
  fireEvent.click(await screen.findByText("指定PM · E42"));
}
it("creates a draft for the explicitly selected PM and retries unchanged input with the same key", async () => {
  const navigate = vi.fn();
  post.mockRejectedValueOnce(new Error("响应丢失"));
  render(<ApplicationList navigate={navigate} canClaim={false} canPmoInitiate />);
  await choose();
  fireEvent.click(screen.getByRole("button", { name: "创建草稿并填写" }));
  expect(await screen.findByText("响应丢失")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "创建草稿并填写" }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith("/applications/91"));
  expect(post.mock.calls[0][0]).toBe("/api/v1/annotation-projects/applications/pmo");
  expect(post.mock.calls[0][1].body).toMatchObject({ requirement_id: 12, version: 7, pm_id: 42, idempotency_key: expect.any(String) });
  expect(post.mock.calls[1][1].body).toEqual(post.mock.calls[0][1].body);
});
it("clears PMO choices on permission change and ignores a late creation response", async () => {
  const navigate = vi.fn();
  let finish!: (value: unknown) => void;
  post.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  render(<ApplicationList navigate={navigate} canClaim={false} canPmoInitiate />);
  await choose();
  fireEvent.click(screen.getByRole("button", { name: "创建草稿并填写" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(1));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await act(async () => finish(ok({ ...applicationFixture, id: 91 })));
  expect(navigate).not.toHaveBeenCalled();
});
it("refreshes conflicting requirements and requires a fresh selection", async () => {
  post.mockResolvedValue({ response: new Response(null, { status: 409 }), error: { detail: "需求已被使用" } });
  render(<ApplicationList navigate={vi.fn()} canClaim={false} canPmoInitiate />);
  await choose();
  fireEvent.click(screen.getByRole("button", { name: "创建草稿并填写" }));
  expect(await screen.findByText(/需求已被使用/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "创建草稿并填写" })).toBeDisabled();
  expect(get.mock.calls.filter(([path]) => path.endsWith("/pmo/requirements"))).toHaveLength(2);
});
