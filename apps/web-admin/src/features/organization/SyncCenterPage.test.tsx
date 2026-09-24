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

it("shows each proposed value before confirmation", async () => {
  post.mockResolvedValue({
    data: {
      batch_id: 12, version: "v2", status: "PREVIEWED", counts: { departments: 1 }, conflicts: [],
      items: [{ kind: "DEPARTMENT", external_id: "od-1", before: { name: "旧部门" }, after: { name: "新部门" } }],
    },
    response: new Response(),
  });
  render(<AppProviders><SyncCenterPage /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "预览待同步变更" }));

  expect(await screen.findByText(/旧部门/)).toBeInTheDocument();
  expect(screen.getByText(/新部门/)).toBeInTheDocument();
});

it("offers a reviewed ERP re-push for reconciliation drift", async () => {
  get.mockResolvedValue({
    data: { batch_id: 20, direction: "RECONCILE", status: "CONFLICT", counts: { conflicts: 1 }, conflicts: [], items: [] },
    response: new Response(),
  });
  post.mockResolvedValue({
    data: { batch_id: 21, version: "v3", status: "PREVIEWED", counts: { departments: 1 }, conflicts: [], items: [{ kind: "DEPARTMENT", external_id: "od-1", before: { name: "飞书侧改名" }, after: { name: "ERP 部门" } }] },
    response: new Response(),
  });
  render(<AppProviders><SyncCenterPage /></AppProviders>);
  fireEvent.change(screen.getByLabelText("批次编号"), { target: { value: "20" } });
  fireEvent.click(screen.getByRole("button", { name: "查看批次" }));
  fireEvent.click(await screen.findByRole("button", { name: "按 ERP 值重新推送预览" }));

  expect(await screen.findByText(/飞书侧改名/)).toBeInTheDocument();
  expect(screen.getByText(/ERP 部门/)).toBeInTheDocument();
});

it("requires exact IDs and confirmation before linking an existing Feishu title", async () => {
  post.mockResolvedValue({
    data: { position_id: 17, job_title_id: "jt-existing" },
    response: new Response(),
  });
  render(<AppProviders><SyncCenterPage /></AppProviders>);

  const link = screen.getByRole("button", { name: "核对后关联" });
  expect(link).toBeDisabled();
  fireEvent.change(screen.getByLabelText("ERP 职位 ID"), { target: { value: "17" } });
  fireEvent.change(screen.getByLabelText("飞书职务 ID"), { target: { value: "jt-existing" } });
  fireEvent.click(link);
  fireEvent.click(await screen.findByRole("button", { name: /确\s*定/ }));

  await waitFor(() => expect(post).toHaveBeenCalledWith(
    "/api/v1/integrations/feishu/organization/positions/{position_id}/feishu-title/link",
    { params: { path: { position_id: 17 } }, body: { job_title_id: "jt-existing" } },
  ));
  expect(await screen.findByText("飞书职务已关联，请重新预览待同步变更。")).toBeInTheDocument();
});
