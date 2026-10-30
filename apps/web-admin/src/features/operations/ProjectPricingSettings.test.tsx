import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ConfigProvider } from "antd";
import { AppProviders } from "../../app/AppProviders";
import { ProjectPricingSettings } from "./ProjectPricingSettings";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const data = { can_manage: true, approved_quote: { id: 4, pricing_method: "包月", unit_price: "3000.000000" }, person_types: ["兼职"], pricing_methods: ["计件", "包时"], logical_source_id: "source", source_version: 1, present_columns: [], rates: [{ id: 2, project_id: 3, person_type: "兼职", pricing_method: "计件", effective_from: "2026-10-01", unit_rate: "1.25", version: 3 }], monthly_days: [] };
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok(data)); post.mockResolvedValue(ok(data.rates[0])); });

it("loads the current project without another project selector and shows approved pricing", async () => {
  render(<ProjectPricingSettings projectId={3} navigate={vi.fn()} canViewQuote />);
  expect(await screen.findByText("3000.000000")).toBeInTheDocument();
  expect(screen.queryByRole("combobox", { name: "选择经营项目" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/{project_id}"), expect.objectContaining({ params: { path: { project_id: 3 } } }));
});

it("keeps scoped readers read-only and hides irrelevant monthly controls", async () => {
  get.mockResolvedValue(ok({ ...data, can_manage: false, approved_quote: { ...data.approved_quote, pricing_method: "计件" } }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  await screen.findByText("1.25");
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
  get.mockResolvedValue(ok({ ...data, can_manage: false }));
  fireEvent(window, new Event(PERMISSIONS_CHANGED_EVENT));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(await screen.findByText("1.25")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "新增费率" })).not.toBeInTheDocument();
});


it("offers independent cost settlement methods and preserves legacy hourly rates without converting them", async () => {
  get.mockResolvedValue(ok({ ...data, rates: [{ ...data.rates[0], pricing_method: "包月", unit_rate: "15" }] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "修改费率" }));
  expect(screen.getByLabelText("成本结算方式")).toBeDisabled();
  expect(screen.getByLabelText("成本单价（元/小时）")).toHaveValue("15");
  await waitFor(() => expect(screen.getByText(/历史费率按小时单价保存/)).toBeVisible());
  fireEvent.change(screen.getByLabelText("成本单价（元/小时）"), { target: { value: "16" } });
  fireEvent.click(screen.getByRole("button", { name: "保存费率" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith(expect.stringContaining("/rates"), expect.objectContaining({ body: expect.objectContaining({ pricing_method: "包月", unit_rate: "16", effective_from: "2026-10-01", version: 3 }) })));
});

it("does not offer customer monthly pricing as a new cost settlement method", async () => {
  get.mockResolvedValue(ok({ ...data, pricing_methods: ["计件", "包时", "包天", "包月"] }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><ProjectPricingSettings projectId={3} navigate={vi.fn()} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "新增费率" }));
  fireEvent.mouseDown(screen.getByLabelText("成本结算方式"));
  await waitFor(() => expect(screen.getByText("包时（元/小时）")).toBeVisible());
  expect(screen.getAllByText("计件（元/件）").some(element => element.classList.contains("ant-select-item-option-content"))).toBe(true);
  expect(screen.queryByRole("option", { name: "包月" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("包时（元/小时）"));
  expect(await screen.findByLabelText("成本单价（元/小时）")).toHaveValue("");
});
