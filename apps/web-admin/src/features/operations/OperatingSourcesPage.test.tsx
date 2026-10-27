import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import dayjs from "dayjs";
import { OperatingSourcesPage } from "./OperatingSourcesPage";

const { get, post, put } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PUT: put } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const options = { projects: [{ id: 3, label: "经营项目" }], companies: [{ id: 1, label: "测试公司" }], person_types: ["兼职"], pricing_methods: ["计件", "包月"], normalized_quantity_fields: ["effective_quantity"], quantity_units: ["件", "小时", "人天", "人月"], raw_quantity_fields: ["质检通过量"], external_type_fields: ["外部人员类型"] };
const sources = { logical_source_id: "real-source-1", source_version: 8, present_columns: ["质检通过量", "外部人员类型"], mapping: { id: 5, project_id: 3, logical_source_id: "real-source-1", source_version: 8, quantity_unit: "件", qc_passed_field: "raw:质检通过量", external_person_type_field: "raw:外部人员类型", calendar_company_id: 1, version: 4 }, rates: [{ id: 2, project_id: 3, person_type: "兼职", pricing_method: "计件", effective_from: "2026-10-01", unit_rate: "1.25", version: 3 }], monthly_days: [{ id: 2, project_id: 3, month: "2026-10-01", required_days: "22.00", version: 2 }] };

beforeEach(() => { vi.clearAllMocks(); get.mockImplementation(async (path: string) => ok(path.endsWith("/options") ? options : path.includes("calendar-days") ? { items: [], missing_days: [] } : sources)); put.mockResolvedValue(ok(sources.mapping)); post.mockResolvedValue(ok(sources.rates[0])); });
async function chooseProject() { fireEvent.mouseDown(await screen.findByRole("combobox", { name: "选择经营项目" })); fireEvent.click(await screen.findByText("经营项目")); }

it("shows upstream source and navigates to the project without a second mapping form", async () => {
  const navigate = vi.fn();
  render(<OperatingSourcesPage canManage navigate={navigate} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("请选择需要维护的项目");
  await chooseProject();
  await screen.findByText("real-source-1");
  expect(screen.queryByRole("button", { name: "保存来源映射" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "查看项目与维护产出来源" }));
  expect(navigate).toHaveBeenCalledWith("/projects/3");
  expect(put).not.toHaveBeenCalled();
});

it("retains rate edits on conflict and includes the displayed expected version", async () => {
  post.mockResolvedValue({ error: { detail: "来源版本已变化" }, response: new Response(null, { status: 409 }) });
  render(<OperatingSourcesPage canManage navigate={vi.fn()} />);
  await chooseProject();
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  fireEvent.change(screen.getByLabelText("外包单价"), { target: { value: "1.50" } });
  fireEvent.click(screen.getByRole("button", { name: "保存费率" }));
  await screen.findByText(/来源版本已变化/);
  expect(screen.getByLabelText("外包单价")).toHaveValue("1.50");
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: expect.objectContaining({ version: 3, unit_rate: "1.50" }) }));
});

it("allows explicit revalidation of existing custom rules without recreating a mapping form", async () => {
  const legacy = { ...sources, mapping: { ...sources.mapping, source_version: 7, qc_passed_field: "normalized:effective_quantity" } };
  get.mockImplementation(async (path: string) => ok(path.endsWith("/options") ? options : legacy));
  render(<OperatingSourcesPage canManage navigate={vi.fn()} />);
  await chooseProject();
  fireEvent.click(await screen.findByRole("button", { name: "复核历史口径" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("normalized:effective_quantity");
  expect(put).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "确认沿用历史口径" }));
  await waitFor(() => expect(put).toHaveBeenCalledWith(expect.stringContaining("/mapping"), expect.objectContaining({ body: expect.objectContaining({ source_version: 8, version: 4, qc_passed_field: "normalized:effective_quantity" }) })));
});

it("does not request or expose source maintenance without the capability", () => {
  render(<OperatingSourcesPage canManage={false} navigate={vi.fn()} />);
  expect(screen.getByText("无经营来源维护权限")).toBeInTheDocument();
  expect(get).not.toHaveBeenCalled();
});

it("keeps unspecified calendar dates missing and sends each selected day's visible version", async () => {
  const first = dayjs().startOf("month").format("YYYY-MM-DD");
  const second = dayjs().startOf("month").add(1, "day").format("YYYY-MM-DD");
  get.mockImplementation(async (path: string) => ok(path.endsWith("/options") ? options : path.includes("calendar-days") ? { items: [{ id: 1, company_id: 1, day: first, is_working_day: true, version: 3 }], missing_days: [second] } : sources));
  render(<OperatingSourcesPage canManage navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("tab", { name: "公司工作日历" }));
  fireEvent.mouseDown(screen.getByRole("combobox", { name: "日历所属公司" }));
  fireEvent.click(await screen.findByText("测试公司"));
  fireEvent.click(await screen.findByRole("checkbox", { name: `选择 ${first}` }));
  fireEvent.click(screen.getByRole("checkbox", { name: `选择 ${second}` }));
  expect(screen.getAllByText("未登记").length).toBeGreaterThan(0);
  fireEvent.click(screen.getByRole("button", { name: "标记选中日为休息日" }));
  await waitFor(() => expect(put).toHaveBeenCalledTimes(2));
  expect(put).toHaveBeenCalledWith(expect.stringContaining("calendar-days"), { body: { company_id: 1, day: first, is_working_day: false, version: 3 } });
  expect(put).toHaveBeenCalledWith(expect.stringContaining("calendar-days"), { body: { company_id: 1, day: second, is_working_day: false, version: null } });
});
