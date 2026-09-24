import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { SyncCenterPage } from "./SyncCenterPage";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
const { post } = vi.hoisted(() => ({ post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));

it("shows failed sync items and a retry action", async () => {
  get.mockResolvedValue({
    data: {
      batch_id: 5,
      direction: "PUSH",
      status: "PARTIAL",
      counts: { departments: 1, people: 1 },
      conflicts: [],
      items: [
        { id: 10, kind: "PERSON", internal_id: 8, status: "FAILED", error_code: "feishu_unavailable", attempt_count: 5 },
      ],
    },
    response: new Response(),
  });
  render(
    <AppProviders>
      <SyncCenterPage />
    </AppProviders>,
  );
  fireEvent.change(screen.getByLabelText("批次编号"), { target: { value: "5" } });
  fireEvent.click(screen.getByRole("button", { name: "查看批次" }));

  expect(await screen.findByText("feishu_unavailable")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "重试失败项" })).toBeEnabled();
});

it("keeps the cutover action available after importing", async () => {
  post.mockImplementation(async (path: string) => ({
    data: path.endsWith("/preview")
      ? { batch_id: 11, version: "v1", status: "PREVIEWED", counts: { departments_new: 1 }, conflicts: [] }
      : { counts: { departments_new: 1 } },
    response: new Response(),
  }));
  get.mockResolvedValue({
    data: { batch_id: 11, direction: "IMPORT", status: "APPLIED", counts: {}, conflicts: [], items: [] },
    response: new Response(),
  });
  render(<AppProviders><SyncCenterPage /></AppProviders>);
  fireEvent.change(screen.getByLabelText("公司根节点映射"), { target: { value: "od-root=1" } });
  fireEvent.click(screen.getByRole("button", { name: "预览飞书导入" }));
  fireEvent.click(await screen.findByRole("button", { name: "确认导入" }));
  fireEvent.click(await screen.findByRole("button", { name: /确\s*定/ }));

  await waitFor(() =>
    expect(screen.getByRole("button", { name: "核对后切换 ERP 主数据" })).toBeEnabled(),
  );
});

it("recovers the cutover action from an applied import batch", async () => {
  get.mockResolvedValue({
    data: { batch_id: 11, direction: "IMPORT", status: "APPLIED", counts: {}, conflicts: [], items: [] },
    response: new Response(),
  });
  render(<AppProviders><SyncCenterPage /></AppProviders>);
  fireEvent.change(screen.getByLabelText("批次编号"), { target: { value: "11" } });
  fireEvent.click(screen.getByRole("button", { name: "查看批次" }));

  expect(await screen.findByRole("button", { name: "核对后切换 ERP 主数据" })).toBeEnabled();
});
