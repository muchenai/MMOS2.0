import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectMetrics } from "./ProjectMetrics";
import { projectMetricsFixture } from "../../test/projectMetricsFixture";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";
const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => { get.mockReset(); get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? projectMetricsFixture : { count: 0, items: [] })); });
const mount = () => render(<ConfigProvider theme={{ token: { motion: false } }}><AppProviders><ProjectMetrics projectId={7} navigate={vi.fn()} onDocuments={vi.fn()} /></AppProviders></ConfigProvider>);
it("labels the selected effective quantity basis and offers numeric issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture, output: { ...projectMetricsFixture.output, quantity_basis: "EFFECTIVE", data_issue_count: 1,
      data_issue_summary: [{ column: "有效产出量", reason: "MISSING_COLUMN", count: 1 }] },
  } : path.endsWith("/data-issues") ? { count: 1, items: [{ key: "fact:1:effective_quantity", work_date: "2026-10-01", employee_no: "E1", person_name: "人员甲", column: "有效产出量", reason: "MISSING_COLUMN", source_value: "", job_id: null }] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("总有效产量")).toBeVisible();
  expect(screen.getByText("有效人效")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看数据异常" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("人员甲")).toBeInTheDocument();
  expect(within(dialog).getByText("缺少对应列或字段映射")).toBeInTheDocument();
});
it("shows zero and explains missing values while records use the same current source", async () => {
  mount();
  expect(await screen.findByText("内部产量")).toBeVisible();
  expect(screen.getAllByText("0").length).toBeGreaterThan(0);
  expect(screen.getAllByText("源表字段缺失或数值不完整").length).toBeGreaterThan(0);
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/output-records", expect.objectContaining({ params: { path: { project_id: 7 }, query: expect.objectContaining({ logical_source_id: "source-1", date_from: "2026-10-01", date_to: "2026-10-31" }) } })));
  expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(false);
  fireEvent.click(screen.getByRole("tab", { name: "月度出勤" }));
  await waitFor(() => expect(get.mock.calls.some(([path]) => path.endsWith("/effective"))).toBe(true));
});
it("does not request denied output or attendance details", async () => {
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  mount();
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
  expect(screen.getByText("无权查看出勤数据")).toBeVisible();
  expect(screen.queryByRole("button", { name: "手动同步产出" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});
it("clears loaded metrics when authority is revoked", async () => {
  mount(); await screen.findByText("内部产量");
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await screen.findByText("无权查看产出数据");
  expect(screen.queryByText("内部产量")).not.toBeInTheDocument();
});

it("shows issue counts, known subtotals and scoped issue details", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("/metrics") ? {
    ...projectMetricsFixture,
    output: { ...projectMetricsFixture.output, warnings: ["UNKNOWN_PERSON_TYPE"], unknown_type_rows: 3, unknown_type_people: 2,
      metrics: { ...projectMetricsFixture.output!.metrics, internal_output: { value: "120", reason: "", partial: true } } },
  } : path.endsWith("/person-type-issues") ? { count: 1, items: [
    { id: 5, employee_no: "E005", person_name: "待核对人员", work_date: "2026-10-02", work_type: "质检", source_person_type: "外部", master_person_type: "INTERNAL", reason: "IDENTITY_CONFLICT" },
  ] } : { count: 0, items: [] }));
  mount();
  expect(await screen.findByText("3 条明细涉及 2 位人员，内部／外部身份待核对。")).toBeVisible();
  expect(screen.getByText("120")).toBeVisible();
  expect(screen.getByText("已知数据小计，未含待核对或异常记录")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "查看待核对明细" }));
  // AntD uses the same test-only ID for Select and Modal; inspect the dialog's own title.
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByText("人员类型待核对")).toBeVisible());
  expect(await within(dialog).findByText("待核对人员")).toBeVisible();
  expect(within(dialog).getByText("源表与人员主库类型冲突")).toBeVisible();
  await waitFor(() => expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/metrics/person-type-issues", expect.objectContaining({ params: { path: { project_id: 7 }, query: { month: expect.any(String), confirmation_status: "", offset: 0, limit: 20 } } })));
  get.mockResolvedValue(ok({ ...projectMetricsFixture, output: null, attendance: null }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(await screen.findByText("无权查看产出数据")).toBeVisible();
});
