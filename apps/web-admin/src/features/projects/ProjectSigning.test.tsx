import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { projectFixture } from "../../test/fixtures";
import type { Schema } from "./api";
import { ProjectList } from "./ProjectList";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const signing: Schema["ProjectSigningSummary"] = {
  required: true, version: 1, can_manage: false, can_view_quotation: true, state: "CONFIRMED", quote_id: 17, quote_round: 2, latest_quote_status: "SUBMITTED", has_newer_quote: true,
  aidp_project_id: "AIDP-123", aidp_subproject_id: "", signing_confirmation_result: "CONFIRMED",
  signing_confirmed_at: "2026-10-14T01:00:00Z", signing_file_id: 23,
  signing_file_name: "客户签单.pdf", signing_file_content_type: "application/pdf",
};
const notRequired: Schema["ProjectSigningSummary"] = { ...signing, required: false, state: "NOT_REQUIRED", signing_confirmed_at: null, signing_file_id: null, signing_file_name: "", signing_file_content_type: "", aidp_project_id: "", aidp_subproject_id: "", signing_confirmation_result: "" };

beforeEach(() => { get.mockReset(); localStorage.clear(); });

it("opens signing directly from the master list without also triggering row navigation", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ ...projectFixture, signing_summary: signing }] }, response: new Response() });
  const navigate = vi.fn();
  render(<ProjectList manageAll={false} navigate={navigate} userId={7} />);
  const link = await screen.findByRole("button", { name: "查看签单情况" });
  expect(screen.getByRole("columnheader", { name: "签单情况" })).toBeVisible();
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/projects/1/signing");
});

it("shows no-signing projects without a signing detail link", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ ...projectFixture, signing_summary: notRequired }] }, response: new Response() });
  render(<ProjectList manageAll={false} navigate={vi.fn()} userId={7} />);
  expect(await screen.findByText("无需签单")).toBeVisible();
  expect(screen.queryByRole("button", { name: "查看签单情况" })).not.toBeInTheDocument();
});

it("clears signing list content immediately on a permission event and reloads denied scope", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ ...projectFixture, signing_summary: signing }] }, response: new Response() });
  render(<ProjectList manageAll={false} navigate={vi.fn()} userId={7} />);
  await screen.findByRole("button", { name: "查看签单情况" });
  let finish!: (value: unknown) => void;
  get.mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  act(() => window.dispatchEvent(new Event(PERMISSIONS_CHANGED_EVENT)));
  expect(screen.queryByRole("button", { name: "查看签单情况" })).not.toBeInTheDocument();
  await act(async () => finish({ data: { count: 1, items: [{ ...projectFixture, signing_summary: null }] }, response: new Response() }));
  await screen.findByRole("button", { name: /^项目$/ });
  expect(screen.queryByRole("button", { name: "查看签单情况" })).not.toBeInTheDocument();
});
