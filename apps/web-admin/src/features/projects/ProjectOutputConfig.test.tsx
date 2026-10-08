import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectOutputConfig } from "./ProjectOutputConfig";

const { get, put } = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const config = { project_id: 12, version: 3, table_url: "", can_edit: true, collection_status: "NOT_CONNECTED" };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(config)); put.mockResolvedValue(ok({ ...config, version: 4 })); });

it("saves the project-specific source with its version without presenting collection as connected", async () => {
  render(<AppProviders><ProjectOutputConfig projectId={12} /></AppProviders>);
  fireEvent.change(await screen.findByLabelText("飞书产出表格链接"), { target: { value: "https://company.feishu.cn/base/abc" } });
  expect(screen.getByText("飞书多维表格采集尚未接入")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "保存产出配置" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
    params: { path: { project_id: 12 } }, body: { version: 3, table_url: "https://company.feishu.cn/base/abc" },
  })));
});

it("renders a disabled source and no save action for read-only users", async () => {
  get.mockResolvedValue(ok({ ...config, can_edit: false }));
  render(<AppProviders><ProjectOutputConfig projectId={12} /></AppProviders>);
  expect(await screen.findByLabelText("飞书产出表格链接")).toBeDisabled();
  expect(screen.queryByRole("button", { name: "保存产出配置" })).not.toBeInTheDocument();
});
