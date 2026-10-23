import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { fillDateInput } from "../../test/dateInput";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { GroupInvoiceEditor } from "./GroupInvoiceEditor";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const group = { id: 3, customer_name: "同一客户", current_target_amount: "0.30", can_create_invoice: true,
  members: [{ batch_id: 1, project_name: "甲项目", acceptance_no: "A1", current_target_amount: "0.10" },
    { batch_id: 2, project_name: "乙项目", acceptance_no: "A2", current_target_amount: "0.20" }] };
beforeEach(() => { vi.resetAllMocks(); get.mockResolvedValue(ok(group)); post.mockResolvedValue(ok({ id: 9 })); });

it("registers one exact-decimal invoice with every group allocation and reuses failed request identity", async () => {
  post.mockRejectedValueOnce(new Error("响应丢失"));
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  fireEvent.change(screen.getByLabelText("发票号码"), { target: { value: "TICKET-ONE" } });
  fillDateInput(screen.getByLabelText("开票日期"), "2026-10-23");
  fireEvent.change(screen.getByLabelText("凭证链接"), { target: { value: "https://example.com/invoice" } });
  fillDateInput(screen.getByLabelText("甲项目 · A1 到期日"), "2026-11-23");
  fillDateInput(screen.getByLabelText("乙项目 · A2 到期日"), "2026-12-23");
  expect(screen.getByLabelText("票面金额（CNY）")).toHaveValue("0.30");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await screen.findByText("响应丢失");
  fireEvent.click(screen.getByRole("button", { name: "登记发票" }));
  await waitFor(() => expect(post).toHaveBeenCalledTimes(2));
  expect(post.mock.calls[0]).toEqual(post.mock.calls[1]);
  expect(post.mock.calls[0][1].body).toMatchObject({ group_id: 3, amount: "0.30", allocations: [
    { batch_id: 1, amount: "0.10", due_date: "2026-11-23" },
    { batch_id: 2, amount: "0.20", due_date: "2026-12-23" },
  ] });
});

it("removes the open invoice form when actual group permission is revoked", async () => {
  render(<AppProviders><GroupInvoiceEditor groupId={3} onChanged={vi.fn()} onDenied={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "登记整组发票" }));
  get.mockResolvedValue(ok({ ...group, can_create_invoice: false }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  await waitFor(() => expect(screen.queryByLabelText("发票号码")).not.toBeInTheDocument());
  expect(post).not.toHaveBeenCalled();
});
