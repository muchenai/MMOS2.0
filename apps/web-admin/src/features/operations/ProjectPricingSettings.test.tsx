import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { PilotNavigationProvider } from "../../shared/navigation/PilotNavigationProvider";
import { ProjectPricingSettings } from "./ProjectPricingSettings";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const data = { can_manage: true, can_manage_external_rates: true, can_manage_month_days: true, approved_quote: { id: 4, pricing_method: "包月", unit_price: "3000.000000" }, person_types: ["兼职"], pricing_methods: ["包时", "计件"], work_stages: ["TRIAL", "PRODUCTION"], logical_source_id: "source", source_version: 1, present_columns: [], rates: [{ id: 2, project_id: 3, person_type: "兼职", work_stage: "PRODUCTION", pricing_method: "计件", effective_from: "2026-10-01", unit_rate: "1.25", version: 3 }], monthly_days: [] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(data)); post.mockResolvedValue(ok(data.rates[0])); });

it('displays current names and preserves immutable billing keys including disabled historical rates', async () => {
  get.mockResolvedValue(ok({ ...data, person_types: ['TYPE_NEW'], person_type_options: [{ value: '兼职', label: '历史兼职新名', enabled: false }, { value: 'TYPE_NEW', label: '新供应商', enabled: true }] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  expect(await screen.findByRole('cell', { name: '历史兼职新名（已停用）' })).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: '修改费率' }));
  expect(screen.getByLabelText('人员类型')).toBeDisabled();
  await waitFor(() => expect(within(screen.getByRole('dialog')).getByText('历史兼职新名（已停用）')).toBeVisible());
  fireEvent.change(screen.getByLabelText('成本单价（元/件）'), { target: { value: '1.5' } });
  fireEvent.click(screen.getByRole('button', { name: '保存费率' }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ person_type: '兼职' }) })));
  await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  fireEvent.click(screen.getByRole('button', { name: '新增费率' })); fireEvent.mouseDown(screen.getByLabelText('人员类型'));
  const disabled = await screen.findByText('历史兼职新名（已停用）', { selector: '.ant-select-item-option-content' });
  expect(disabled.closest('.ant-select-item-option')).toHaveClass('ant-select-item-option-disabled');
  fireEvent.click(await screen.findByText('新供应商', { selector: '.ant-select-item-option-content' }));
  fireEvent.change(screen.getByLabelText('生效日期'), { target: { value: '2026-11-01' } }); fireEvent.keyDown(screen.getByLabelText('生效日期'), { key: 'Enter' }); fireEvent.blur(screen.getByLabelText('生效日期'));
  fireEvent.change(screen.getByLabelText('成本单价（元/小时）'), { target: { value: '25' } }); fireEvent.click(screen.getByRole('button', { name: '保存费率' }));
  await waitFor(() => expect(post).toHaveBeenLastCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ person_type: 'TYPE_NEW' }) })));
});

it("removes customer pricing from operating rules while keeping current project cost settings", async () => {
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} canViewQuote />);
  expect(await screen.findByText("1.250")).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "客户计价" })).not.toBeInTheDocument();
  expect(screen.queryByText("3000.000000")).not.toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "选择经营项目" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/{project_id}"), expect.objectContaining({ params: { path: { project_id: 3 } } }));
});

it("keeps scoped readers read-only and hides irrelevant monthly controls", async () => {
  get.mockResolvedValue(ok({ ...data, can_manage: false, can_manage_external_rates: false, can_manage_month_days: false, approved_quote: { ...data.approved_quote, pricing_method: "计件" } }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  await screen.findByText("1.250");
  expect(screen.queryByRole("button", { name: "新增费率" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "修改费率" })).not.toBeInTheDocument();
  expect(screen.queryByText("客户包月要求天数")).not.toBeInTheDocument();
});

it("shows historical monthly rows for a non-monthly project", async () => {
  get.mockResolvedValue(ok({ ...data, approved_quote: null, monthly_days: [{ id: 9, project_id: 3, month: "2026-09-01", required_days: "22", version: 1 }] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  expect(await screen.findByText("2026-09")).toBeInTheDocument();
});

it("retains a conflicting edit and uses the current project and visible version", async () => {
  post.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  fireEvent.change(screen.getByLabelText("成本单价（元/件）"), { target: { value: "1.50" } });
  fireEvent.click(screen.getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalled());
  await screen.findByText(/版本冲突/);
  expect(screen.getByLabelText("成本单价（元/件）")).toHaveValue("1.50");
  expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ params: { path: { project_id: 3 } }, body: expect.objectContaining({ version: 3, unit_rate: "1.50" }) }));
});

it("closes editors on project change and permission revocation", async () => {
  const view = render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  view.rerender(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={4} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  get.mockResolvedValue(ok({ ...data, can_manage: false, can_manage_external_rates: false, can_manage_month_days: false }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(await screen.findByText("1.250")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新增费率" })).not.toBeInTheDocument();
});

it("offers independent cost settlement methods and preserves legacy hourly rates without converting them", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], pricing_method: "包月", unit_rate: "15" }] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  expect(screen.getByLabelText("成本结算方式")).toBeDisabled();
  expect(screen.getByLabelText("成本单价（元/小时）")).toHaveValue("15");
  await waitFor(() => expect(screen.getByText(/历史费率仅可改金额/)).toBeVisible());
  fireEvent.change(screen.getByLabelText("成本单价（元/小时）"), { target: { value: "16" } });
  fireEvent.click(screen.getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: expect.objectContaining({ pricing_method: "包月", unit_rate: "16", effective_from: "2026-10-01", version: 3 }) })));
});

it("does not offer customer monthly pricing as a new cost settlement method", async () => {
  get.mockResolvedValue(ok({ ...data, pricing_methods: ["计件", "包时", "包天", "包月"] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增费率" }));
  fireEvent.mouseDown(screen.getByLabelText("成本结算方式"));
  await waitFor(() => expect(screen.getByText("包时（元/小时）", { selector: ".ant-select-item-option-content" })).toBeVisible());
  expect(screen.getAllByText("计件（元/件）").some(element => element.classList.contains("ant-select-item-option-content"))).toBe(true);
  expect(screen.queryByRole("option", { name: "包月" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("包时（元/小时）", { selector: ".ant-select-item-option-content" }));
  expect(await screen.findByLabelText("成本单价（元/小时）")).toHaveValue("");
});

it("creates a stage-specific hourly cost before any customer quote", async () => {
  get.mockResolvedValue(ok({ ...data, approved_quote: null, rates: [] }));
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "新增费率" }));
  const dialog = screen.getByRole("dialog");
  fireEvent.mouseDown(within(dialog).getByLabelText("人员类型"));
  fireEvent.click(await screen.findByText("兼职", { selector: ".ant-select-item-option-content" }));
  fireEvent.mouseDown(within(dialog).getByLabelText("工作阶段"));
  fireEvent.click(await screen.findByText("试标", { selector: ".ant-select-item-option-content" }));
  expect(within(dialog).getByText("包时（元/小时）")).toBeInTheDocument();
  fireEvent.change(within(dialog).getByLabelText("生效日期"), { target: { value: "2026-10-30" } });
  fireEvent.keyDown(within(dialog).getByLabelText("生效日期"), { key: "Enter", code: "Enter" });
  fireEvent.blur(within(dialog).getByLabelText("生效日期"));
  fireEvent.change(within(dialog).getByLabelText("成本单价（元/小时）"), { target: { value: "25" } });
  fireEvent.click(within(dialog).getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: { person_type: "兼职", work_stage: "TRIAL", pricing_method: "包时", effective_from: "2026-10-30", unit_rate: "25", version: null } })));
});

it("labels legacy cost methods as hourly and preserves them while editing", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], pricing_method: "包月" }] }));
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} />);
  expect(await screen.findByText("包月（历史小时单价）")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "修改费率" }));
  fireEvent.change(screen.getByLabelText("成本单价（元/小时）"), { target: { value: "25" } });
  fireEvent.click(screen.getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: expect.objectContaining({ work_stage: "PRODUCTION", pricing_method: "包月", version: 3, unit_rate: "25" }) })));
});

it("keeps stored trial rates editable while making their exclusion from current trial costs explicit", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], work_stage: "TRIAL" }] }));
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} />);
  expect(await screen.findByText("不参与当前试标计算")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "修改费率" }));
  const dialog = within(screen.getByRole("dialog"));
  expect(dialog.getByText(/试标费率（不参与计算）/)).toBeInTheDocument();
  expect(dialog.queryByText(/费率成本 = 单价/)).not.toBeInTheDocument();
  fireEvent.change(dialog.getByLabelText("成本单价（元/件）"), { target: { value: "2.50" } });
  fireEvent.click(dialog.getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: expect.objectContaining({ work_stage: "TRIAL", pricing_method: "计件", unit_rate: "2.50", version: 3 }) })));
});

it("surfaces conflicting same-stage effective rates and explains how to supersede them", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [...data.rates, { ...data.rates[0], id: 5, pricing_method: "包时" }] }));
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} />);
  expect(await screen.findByText(/同一人员类型、工作阶段和生效日期存在多种成本方式/)).toBeInTheDocument();
  expect(screen.getByText(/请新增后续生效费率/)).toBeInTheDocument();
});

it("does not present retained trial rate conflicts as a current cost blocker", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], work_stage: "TRIAL" }, { ...data.rates[0], id: 5, work_stage: "TRIAL", pricing_method: "包时" }] }));
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} />);
  expect(await screen.findAllByText("不参与当前试标计算")).toHaveLength(2);
  expect(screen.queryByText(/冲突期间的成本无法确定/)).not.toBeInTheDocument();
});

it.each([
  [true, false, true, false],
  [false, true, false, true],
])("keeps rate=%s and month-day=%s editing independent", async (rates, days, rateButton, dayButton) => {
  get.mockResolvedValue(ok({ ...data, can_manage_external_rates: rates, can_manage_month_days: days }));
  render(<AppProviders><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("1.250");
  expect(Boolean(screen.queryByRole("button", { name: "新增费率" }))).toBe(rateButton);
  expect(Boolean(screen.queryByRole("button", { name: "新增月份天数" }))).toBe(dayButton);
});

it('keeps month-day configuration available without revealing the customer quote amount', async () => {
  get.mockResolvedValue(ok({...data,pricing_method:'包月',approved_quote:null,can_manage_external_rates:false,can_manage_month_days:true,amount_permissions:{value:false,cost:false,profit:false},rates:[]}));
  render(<AppProviders><ProjectPricingSettings projectId={3} navigate={vi.fn()}/></AppProviders>);
  expect(await screen.findByText('无成本费率查看权限')).toBeVisible();
  expect(screen.queryByRole('heading', { name: '客户计价' })).not.toBeInTheDocument();
  expect(screen.getByRole('button',{name:'新增月份天数'})).toBeVisible();
  expect(screen.queryByRole('button',{name:'新增费率'})).not.toBeInTheDocument();
  expect(screen.queryByText('暂无有效的已通过报价')).not.toBeInTheDocument();
});

it('rounds the displayed rate to three decimals and retains the stored rate when editing', async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], unit_rate: '0.0004' }] }));
  render(<AppProviders><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></AppProviders>);
  expect((await screen.findByText('0.000')).closest('td')).toHaveTextContent('元/件');
  fireEvent.click(screen.getByRole('button', { name: '修改费率' }));
  expect(await screen.findByLabelText('成本单价（元/件）')).toHaveValue('0.0004');
});

it('returns to weekly report detail when standalone pricing settings were opened from a report', async () => {
  sessionStorage.clear();
  get.mockResolvedValue(ok({ ...data, project_name: '甲项目', project_code: 'P03' }));
  const navigate = vi.fn();
  const view = render(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/workbench/reports/12">
        <div />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  view.rerender(
    <AppProviders>
      <PilotNavigationProvider userId={1} path="/projects/3/pricing" previousLocation="/workbench/reports/12">
        <ProjectPricingSettings projectId={3} navigate={navigate} standalone />
      </PilotNavigationProvider>
    </AppProviders>,
  );
  fireEvent.click(await screen.findByRole('button', { name: '返回周报详情' }));
  expect(navigate).toHaveBeenCalledWith('/workbench/reports/12');
});
