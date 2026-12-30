import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { ConfigProvider } from "antd";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CustomerSummaryPage } from "./CustomerSummaryPage";
import { EMPTY_CAPABILITIES } from "./permissions";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("uses the read-only customer endpoint for the list and detail", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ customer_id: 7, customer_code: "KH000007", customer_name: "客户甲", customer_full_name: "客户甲有限公司" }] }, response: new Response() });
  render(<AppProviders><CustomerSummaryPage /></AppProviders>);
  expect(await screen.findByText("客户甲")).toBeInTheDocument();
  expect(get.mock.calls[0][0]).toBe("/api/v1/annotation-projects/customers/summary-fields");
  fireEvent.click(screen.getByRole("button", { name: "详情" }));
  const dialog = screen.getByRole("dialog");
  expect(within(dialog).getByText("KH000007")).toBeInTheDocument();
  expect(within(dialog).queryByText("客户甲有限公司")).not.toBeInTheDocument();
  expect(within(dialog).getByRole("tab", { name: "公司主体" })).toBeInTheDocument();
  expect(within(dialog).queryByText("纳税人识别号")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "编辑" })).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledTimes(1);
});

it("allows a visit-only reader to view and filter visits without reading contacts", async () => {
  get.mockClear();
  get.mockImplementation(async (path: string, request: { params: { query: { company_id?: number } } }) => ({
    data: path.endsWith("/summary-fields")
      ? { count: 1, items: [{ customer_id: 17, customer_code: "KH17", customer_name: "客户乙" }] }
      : path.endsWith("/customer-company-options")
        ? { count: 1, items: [{ company_id: 12, short_name: "主体甲", full_name: "甲有限公司" }] }
        : request.params.query.company_id
          ? { count: 0, items: [] }
          : { count: 1, items: [{ id: 23, content: "讨论合作", visit_date: "2026-12-01", company_snapshot: {}, contact_name: null }] },
    response: new Response(),
  }));
  render(<AppProviders><ConfigProvider theme={{ token: { motion: false } }}><CustomerSummaryPage capabilities={{
    ...EMPTY_CAPABILITIES, operations: { "annotation.view_customer_visits": true },
  }} /></ConfigProvider></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "详情" }));
  fireEvent.click(await screen.findByRole("tab", { name: "客户拜访" }));
  await waitFor(() => expect(screen.getByText("讨论合作")).toBeVisible());
  expect(screen.queryByRole("button", { name: "新增拜访" })).not.toBeInTheDocument();
  fireEvent.mouseDown(screen.getByRole("combobox"));
  fireEvent.click(await screen.findByText("主体甲 · 甲有限公司"));
  expect(await screen.findByText("暂无拜访记录")).toBeVisible();
  expect(screen.queryByText("讨论合作")).not.toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/customer-visits",
    expect.objectContaining({ params: { query: { customer_id: 17, company_id: 12, offset: 0, limit: 20 } } }));
  expect(get.mock.calls.some(([path]) => path.includes("contact"))).toBe(false);
});
