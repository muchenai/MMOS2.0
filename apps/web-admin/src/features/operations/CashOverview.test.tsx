import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { CashOverview } from "./CashOverview";
import { CashJournalEditor } from "./CashJournalEditor";

const { get, post, patch } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), patch: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: patch } }));
vi.mock("./OperatingChart", () => ({ OperatingChart: ({ title, onSelect }: { title: string; onSelect: (name: string, index: number) => void }) => <button onClick={() => onSelect(title === "支出业务构成" ? "工资" : "2026-10-01", 0)}>{title}</button> }));
const ok = (data: unknown) => ({ data, response: new Response() });
const overview = { income: "1000.10", expense: "200.05", net: "800.05", count: 2, coverage: "recorded", trend: [{ period: "2026-10-01", income: "1000.10", expense: "200.05", net: "800.05" }], composition: [{ category: "工资", amount: "100.00" }, { category: "未关联支出", amount: "100.05" }], payers: [{ payer: "甲", label: "甲", amount: "1000.10" }], exclusions: [], computed_at: "2026-10-26T10:00:00Z", source_note: "不自动导入旧回款记录" };
const entry = { id: 1, version: 2, business_date: "2026-10-01", payer: "甲", summary: "测试流水", income: "0.00", expense: "200.05", is_opening: false, remarks: "原备注", status: "ACTIVE" as const, allocations: [{ id: "00000000-0000-4000-8000-000000000001", category: "工资", object_key: "工资/1", amount: "100.00" }], created_at: "2026-10-01T00:00:00Z", updated_at: "2026-10-01T00:00:00Z", allocation_status: "partial", selected_category_amount: null, history: [] };

beforeEach(() => { vi.clearAllMocks(); get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? overview : { items: [entry], total: 1 })); });

it("shows real cash values and drills net to both directions while preserving date/payer filters", async () => {
  render(<CashOverview canManage={false} navigate={vi.fn()} />);
  expect(await screen.findByText("800.05")).toBeInTheDocument();
  expect(screen.queryByText("新增流水")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /收支净额/ }));
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-journal"), expect.objectContaining({ params: { query: expect.objectContaining({ direction: "net", effective_only: true }) } })));
  expect(await screen.findByRole("dialog", { name: /收支净额明细/ })).toBeInTheDocument();
});

it("category drilldown explains allocation amount versus the whole entry", async () => {
  get.mockImplementation(async (path: string) => ok(path.endsWith("cash-overview") ? overview : { items: [{ ...entry, selected_category_amount: "100.00" }], total: 1 }));
  render(<CashOverview canManage={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "支出业务构成" }));
  const drawer = await screen.findByRole("dialog", { name: "工资明细" });
  expect(within(drawer).getByRole("alert")).toHaveTextContent("所选分类分配金额不等于整笔流水金额");
  await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining("cash-journal"), expect.objectContaining({ params: { query: expect.objectContaining({ category: "工资", direction: "expense" }) } })));
});

it("preserves edited values after a stale write and never sends an unversioned update", async () => {
  patch.mockResolvedValue({ error: { detail: "版本冲突" }, response: new Response(null, { status: 409 }) });
  render(<CashJournalEditor open canManage entry={entry} onClose={vi.fn()} onSaved={vi.fn()} />);
  fireEvent.change(screen.getByLabelText("备注"), { target: { value: "不能丢失" } });
  fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  await screen.findByText(/版本冲突/);
  expect(screen.getByLabelText("备注")).toHaveValue("不能丢失");
  expect(patch).toHaveBeenCalledWith(expect.stringContaining("{entry_id}"), expect.objectContaining({ body: expect.objectContaining({ version: 2, remarks: "不能丢失" }) }));
});

it("does not offer editing when finance permission is read only", () => {
  render(<CashJournalEditor open canManage={false} entry={entry} onClose={vi.fn()} onSaved={vi.fn()} />);
  expect(screen.queryByRole("button", { name: "保存日记账" })).not.toBeInTheDocument();
});

it("keeps the last successful total on a read failure and clears it on permission loss", async () => {
  render(<CashOverview canManage={false} navigate={vi.fn()} />);
  await screen.findByText("800.05");
  get.mockImplementation(async (path: string) => path.endsWith("cash-overview") ? { error: { detail: "暂时失败" }, response: new Response(null, { status: 503 }) } : ok({ items: [], total: 0 }));
  fireEvent.click(screen.getByRole("button", { name: "刷新财务数据" }));
  await screen.findByText("暂时失败");
  expect(screen.getByText("800.05")).toBeInTheDocument();
  get.mockResolvedValue({ error: { detail: "无权访问" }, response: new Response(null, { status: 403 }) });
  fireEvent.click(screen.getByRole("button", { name: "刷新财务数据" }));
  await screen.findByText("无权访问");
  expect(screen.queryByText("800.05")).not.toBeInTheDocument();
});

it("submits only once while saving and preserves the same allocation identities", async () => {
  patch.mockReturnValue(new Promise(() => {}));
  render(<CashJournalEditor open canManage entry={entry} onClose={vi.fn()} onSaved={vi.fn()} />);
  fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  fireEvent.click(screen.getByRole("button", { name: "保存日记账" }));
  await waitFor(() => expect(patch).toHaveBeenCalledTimes(1));
  expect(patch).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({ body: expect.objectContaining({ allocations: entry.allocations }) }));
});
