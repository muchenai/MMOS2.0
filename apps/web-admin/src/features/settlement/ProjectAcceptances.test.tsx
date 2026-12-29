import { AppProviders } from "../../app/AppProviders";
import { ConfigProvider } from "antd";
import { projectFixture } from "../../test/fixtures";
import { EMPTY_CAPABILITIES } from "../projects/permissions";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AcceptanceTable } from "./AcceptancePage";
import type { Acceptance } from "./api";

import { ProjectAcceptances } from "./ProjectAcceptances";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => vi.clearAllMocks());
const batch = { acceptance_id: 1, project_id: 3, project_name: "项目", sequence: 2, title: "第二批", delivery_scope: "私有交付范围", amount: "120.00", status: "ACCEPTED", submission_number: 2, material_url: "https://example.com/material", evidence_url: "https://example.com/evidence", confirmed_on: "2026-09-30", can_view_history: true, revisions: [{ id: 1, action: "CONFIRM", reason: "客户书面确认", recorded_at: "2026-09-30" }] } as Acceptance;
it("opens and closes the batch detail modal with its scope and revision history", async () => {
  render(<ConfigProvider theme={{ token: { motion: false } }}>
    <AcceptanceTable items={[batch]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />
  </ConfigProvider>);
  expect(screen.queryByText("私有交付范围")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("第二批"));
  const modal = screen.getByRole("dialog", { name: "第 2 批 · 第二批" });
  expect(modal).toHaveTextContent("私有交付范围");
  expect(modal).toHaveTextContent("客户书面确认");
  fireEvent.click(within(modal).getByRole("button", { name: "关闭" }));
  await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  expect(screen.getByText("第二批")).toBeVisible();
});

it("loads only project acceptances and keeps finance out of the acceptance tab", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [batch] }));
  render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  await screen.findByText("第二批");
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(expect.stringContaining("/acceptances"), expect.objectContaining({ params: { query: { project_id: 3, offset: 0, limit: 20 } } }));
  expect(screen.queryByRole("columnheader", { name: "项目" })).not.toBeInTheDocument();
  expect(screen.queryByText("90000.00")).not.toBeInTheDocument();
  expect(screen.queryByText("新增验收批次")).not.toBeInTheDocument();
});

it("refreshes parent and project batches after a command", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [{ ...batch, workflow_version: 2, can_submit: true }] }));
  post.mockResolvedValue(ok(batch));
  const changed = vi.fn();
  render(<ProjectAcceptances projectId={3} canCreate navigate={vi.fn()} onChanged={changed} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByText("提交验收"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(await screen.findByText("新增验收批次")).toBeInTheDocument();
});

it("clears an open batch detail modal and notifies the parent after access is lost", async () => {
  get.mockResolvedValue(ok({ count: 1, items: [batch] }));
  const denied = vi.fn();
  const { rerender } = render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={vi.fn()} onDenied={denied} />);
  fireEvent.click(await screen.findByText("查看详情"));
  expect(screen.getByRole("dialog")).toHaveTextContent("私有交付范围");
  get.mockResolvedValue({ error: { detail: "无权限" }, response: new Response(null, { status: 403 }) });
  rerender(<ProjectAcceptances projectId={4} navigate={vi.fn()} onChanged={vi.fn()} onDenied={denied} />);
  await waitFor(() => expect(denied).toHaveBeenCalledOnce());
  expect(screen.queryByText("私有交付范围")).not.toBeInTheDocument();
  expect(screen.queryByText("第二批")).not.toBeInTheDocument();
});

it("keeps transient failures local without revoking the parent project", async () => {
  get.mockRejectedValue(new Error("网络暂不可用"));
  const denied = vi.fn();
  render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={vi.fn()} onDenied={denied} />);
  await screen.findByText("网络暂不可用");
  expect(denied).not.toHaveBeenCalled();
});

it.each([false, true])("loads the same pricing context only with summary authority (allowed=%s)", async allowed => {
  get.mockResolvedValue(ok({ acceptance_source: { project_code: "P3", project_name: "上下文项目", customer_name: "上下文客户", pm_name: "上下文PM", pricing_method: "按条计价", unit_price: "12.50", currency: "CNY" } }));
  render(<AppProviders><ProjectAcceptances projectId={3} projectSource={{ ...projectFixture, project_code: "P3", project_name: "上下文项目", customer_name: "上下文客户", pm_name: "上下文PM", can_view_settlement_summary: allowed }} capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.create_acceptance": true, "annotation.view_settlement_summary": allowed } }} canView={false} canCreate navigate={vi.fn()} onChanged={vi.fn()} /></AppProviders>);
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  expect(screen.getByText("P3 · 上下文项目")).toBeInTheDocument();
  expect(screen.getByText("上下文客户")).toBeInTheDocument();
  expect(screen.getByText("上下文PM")).toBeInTheDocument();
  if (allowed) {
    expect(await screen.findByText("12.50 CNY")).toBeInTheDocument();
    expect(screen.getByText("按条计价")).toBeInTheDocument();
    expect(get).toHaveBeenCalledExactlyOnceWith(expect.stringContaining("/settlement-summary"), expect.anything());
  } else {
    expect(screen.getByText("暂无可用报价单价")).toBeInTheDocument();
    expect(get).not.toHaveBeenCalled();
  }
});

it("shows tax fields and tax correction inside the project acceptance detail modal", async () => {
  get.mockResolvedValue(
    ok({
      count: 1,
      items: [
        {
          ...batch,
          workflow_version: 2,
          tax_basis: null,
          tax_amount: null,
          net_amount: null,
          tax_confirmed_at: null,
          can_correct_tax: true,
        },
      ],
    }),
  );
  render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  const modal = screen.getByRole("dialog");
  expect(within(modal).getByText("原单是否含税")).toBeInTheDocument();
  expect(within(modal).getByText("原单金额（税额待确认）")).toBeInTheDocument();
  expect(within(modal).getByRole("button", { name: "补录验收税额" })).toBeInTheDocument();
});

it.each([
  ["800.000000", "800.00 CNY"],
  ["0.012500", "0.0125 CNY"],
  ["12.5", "12.50 CNY"],
])("formats acceptance modal quote unit_price %s as %s", async (rawUnitPrice, expectedText) => {
  get.mockResolvedValue(
    ok({
      acceptance_source: {
        project_code: "P3",
        project_name: "报价精度项目",
        customer_name: "客户甲",
        pm_name: "张经理",
        pricing_method: "包天",
        unit_price: rawUnitPrice,
        currency: "CNY",
      },
    }),
  );
  render(
    <AppProviders>
      <ProjectAcceptances
        projectId={3}
        projectSource={{ ...projectFixture, project_code: "P3", project_name: "报价精度项目", can_view_settlement_summary: true }}
        capabilities={{ ...EMPTY_CAPABILITIES, operations: { "annotation.create_acceptance": true, "annotation.view_settlement_summary": true } }}
        canView={false}
        canCreate
        navigate={vi.fn()}
        onChanged={vi.fn()}
      />
    </AppProviders>,
  );
  fireEvent.click(screen.getByRole("button", { name: "新增验收批次" }));
  expect(await screen.findByText(expectedText)).toBeInTheDocument();
  expect(screen.queryByText(`${rawUnitPrice} CNY`)).not.toBeInTheDocument();
});
