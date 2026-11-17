import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { CustomerSummaryPage } from "./CustomerSummaryPage";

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
