import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AcceptanceTable } from "./AcceptancePage";
import type { Acceptance } from "./api";

import { ProjectAcceptances } from "./ProjectAcceptances";
const { get, post } = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: post, PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
beforeEach(() => vi.clearAllMocks());
const batch = { acceptance_id: 1, project_id: 3, project_name: "项目", sequence: 2, title: "第二批", delivery_scope: "私有交付范围", amount: "120.00", status: "ACCEPTED", submission_number: 2, material_url: "https://example.com/material", evidence_url: "https://example.com/evidence", confirmed_on: "2026-09-30", revisions: [{ id: 1, action: "CONFIRM", reason: "客户书面确认", recorded_at: "2026-09-30" }] } as Acceptance;
it("shows scope and revision history only after opening the batch drawer", () => {
  render(<AcceptanceTable items={[batch]} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  expect(screen.queryByText("私有交付范围")).not.toBeInTheDocument();
  fireEvent.click(screen.getByText("第二批"));
  expect(screen.getByRole("dialog")).toHaveTextContent("私有交付范围");
  expect(screen.getByRole("dialog")).toHaveTextContent("客户书面确认");
});

it("loads only the project summary and keeps finance out of the acceptance tab", async () => {
  get.mockResolvedValue(ok({ batches: [batch], can_create_acceptance: false, can_view_finance: true, invoiced_amount: "90000.00" }));
  render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={vi.fn()} onDenied={vi.fn()} />);
  await screen.findByText("第二批");
  expect(get).toHaveBeenCalledTimes(1);
  expect(get).toHaveBeenCalledWith(expect.stringContaining("settlement-summary"), expect.objectContaining({ params: { path: { project_id: 3 } } }));
  expect(screen.queryByRole("columnheader", { name: "项目" })).not.toBeInTheDocument();
  expect(screen.queryByText("90000.00")).not.toBeInTheDocument();
  expect(screen.queryByText("新增验收批次")).not.toBeInTheDocument();
});

it("refreshes parent and project batches after a command", async () => {
  get.mockResolvedValue(ok({ batches: [{ ...batch, can_submit: true }], can_create_acceptance: true }));
  post.mockResolvedValue(ok(batch));
  const changed = vi.fn();
  render(<ProjectAcceptances projectId={3} navigate={vi.fn()} onChanged={changed} onDenied={vi.fn()} />);
  fireEvent.click(await screen.findByText("提交验收"));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  await waitFor(() => expect(changed).toHaveBeenCalledOnce());
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(await screen.findByText("新增验收批次")).toBeInTheDocument();
});

it("clears an open drawer and notifies the parent after access is lost", async () => {
  get.mockResolvedValue(ok({ batches: [batch], can_create_acceptance: false }));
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
