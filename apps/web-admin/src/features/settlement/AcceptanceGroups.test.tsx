import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { AcceptancePage } from "./AcceptancePage";
import type { Acceptance } from "./api";

const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const rows = [1, 2].map(id => ({ company_id: 12, company_snapshot: { short_name: "主体甲", full_name: "公司甲" }, acceptance_id: id, project_id: id, project_code: `P${id}`, project_name: `项目${id}`, workflow_version: 2, flow_revision: 7, version: 3, title: `验收${id}`, amount: id === 1 ? "100.25" : "50.10", status: "SUBMITTED", sequence: 1, submission_number: 1, period_start: "2026-10-01", period_end: "2026-10-07", quantity_description: "一百条", evidence_file_id: id + 30, acceptance_no: `261000000${id}`, is_final: id === 2, can_approve: true, can_review: true, can_return: true, source: { customer_id: 7, customer_name: "同客户" }, revisions: [] }) as unknown as Acceptance);
beforeEach(() => { vi.clearAllMocks(); get.mockResolvedValue(ok({ count: 2, items: rows })); post.mockResolvedValue(ok({ id: 10 })); });

it("counts and clips merged review reasons by Unicode code points", async () => {
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "合并审核" }));
  const reason = await screen.findByLabelText("合并审核意见");
  fireEvent.change(reason, { target: { value: "中😀e\u0301" } });
  expect(screen.getByText("4 / 1000")).toBeInTheDocument();
  fireEvent.change(reason, { target: { value: "😀".repeat(1001) } });
  expect(reason).toHaveValue("😀".repeat(1000));
});

it("previews exact member amounts and submits original IDs and versions as one group", async () => {
  const navigate = vi.fn();
  render(<AppProviders><AcceptancePage canCreate={false} navigate={navigate} /></AppProviders>);
  await screen.findByText("项目1");
  fireEvent.click(screen.getByRole("button", { name: "合并审核" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("2610000001");
  fireEvent.click(within(dialog).getAllByRole("checkbox")[0]);
  expect(within(dialog).getByText(/合计.*150.35/)).toBeInTheDocument();
  fireEvent.click(within(dialog).getByRole("button", { name: "合并通过所选验收" }));
  await waitFor(() => expect(post).toHaveBeenCalledWith("/api/v1/annotation-projects/acceptance-groups/approve", expect.objectContaining({ body: expect.objectContaining({ items: [{ acceptance_id: 1, version: 3 }, { acceptance_id: 2, version: 3 }], idempotency_key: expect.any(String) }) })));
  expect(navigate).toHaveBeenCalledWith("/acceptance-groups/10");
});

it("blocks a mixed-customer selection without silently dropping any chosen member", async () => {
  get.mockResolvedValue(ok({ count: 2, items: [rows[0], { ...rows[1], source: { customer_id: 8, customer_name: "另一客户" } }] }));
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("项目1");
  fireEvent.click(screen.getByRole("button", { name: "合并审核" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("2610000001");
  fireEvent.click(within(dialog).getAllByRole("checkbox")[0]);
  expect(within(dialog).getByText(/已选 2 条/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "合并通过所选验收" })).toBeDisabled();
  expect(post).not.toHaveBeenCalled();
});

it("clears selected evidence when group submission loses authority", async () => {
  post.mockResolvedValue({ error: { detail: "权限已收回" }, response: new Response(null, { status: 403 }) });
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  await screen.findByText("项目1");
  fireEvent.click(screen.getByRole("button", { name: "合并审核" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("2610000001");
  fireEvent.click(within(dialog).getAllByRole("checkbox")[0]);
  fireEvent.click(within(dialog).getByRole("button", { name: "合并通过所选验收" }));
  await waitFor(() => expect(within(dialog).queryByText("2610000001")).not.toBeInTheDocument());
});

it("prevents grouping two subjects of the same business customer", async () => {
  get.mockResolvedValue(ok({ count: 2, items: [rows[0], { ...rows[1], company_id: 13, company_snapshot: { short_name: "主体乙", full_name: "公司乙" } }] }));
  render(<AppProviders><AcceptancePage canCreate={false} navigate={vi.fn()} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "合并审核" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByText("2610000001");
  const choices = within(dialog).getAllByRole("checkbox");
  fireEvent.click(choices[1]);
  expect(choices[2]).toBeDisabled();
  expect(within(dialog).getByText("主体乙 · 公司乙")).toBeInTheDocument();
});
