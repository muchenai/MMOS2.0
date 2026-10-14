import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { projectFixture } from "../../test/fixtures";
import type { Schema } from "./api";
import { ProjectDetail } from "./ProjectDetail";
import { ProjectList } from "./ProjectList";
import { PERMISSIONS_CHANGED_EVENT } from "./permissions";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));
const signing: Schema["ProjectSigningSummary"] = {
  state: "CONFIRMED", quote_id: 17, quote_round: 2, latest_quote_status: "SUBMITTED", has_newer_quote: true,
  aidp_project_id: "AIDP-123", aidp_subproject_id: "", signing_confirmation_result: "CONFIRMED",
  signing_confirmed_at: "2026-10-14T01:00:00Z", signing_file_id: 23,
  signing_file_name: "客户签单.pdf", signing_file_content_type: "application/pdf",
};

beforeEach(() => { get.mockReset(); localStorage.clear(); });

it("shows all five approved signing fields and links to the exact source round", async () => {
  get.mockResolvedValue({ data: { ...projectFixture, signing_summary: signing }, response: new Response() });
  const navigate = vi.fn();
  render(<ProjectDetail id={1} manageAll={false} navigate={navigate} />);
  fireEvent.click(await screen.findByRole("tab", { name: "客户标识与签单" }));
  const region = screen.getByRole("region", { name: "客户标识与签单" });
  for (const label of ["AIDP项目ID", "AIDP子项目ID", "确认结果", "确认时间（北京时间）", "签单凭证"])
    expect(within(region).getByText(label, { exact: true })).toBeInTheDocument();
  expect(within(region).getByText("AIDP-123")).toBeVisible();
  expect(within(region).getByText("2026-10-14 09:00")).toBeVisible();
  expect(within(region).getByText(/来自第 2 轮已通过报价/)).toBeVisible();
  expect(within(region).getByText(/当前有新报价待审核/)).toBeVisible();
  expect(within(region).getByRole("link", { name: "客户签单.pdf" })).toHaveAttribute("href", "/api/v1/integrations/files/23/download");
  expect(within(region).getByRole("link", { name: "预览凭证" })).toHaveAttribute("href", "/api/v1/integrations/files/23/preview");
  fireEvent.click(within(region).getByRole("button", { name: "查看对应报价" }));
  expect(navigate).toHaveBeenLastCalledWith("/quotations/1/history/17");
  expect(within(region).queryByRole("textbox")).not.toBeInTheDocument();
});

it("opens signing directly from the master list without also triggering row navigation", async () => {
  get.mockResolvedValue({ data: { count: 1, items: [{ ...projectFixture, signing_summary: signing }] }, response: new Response() });
  const navigate = vi.fn();
  render(<ProjectList manageAll={false} navigate={navigate} userId={7} />);
  const link = await screen.findByRole("button", { name: "查看签单情况" });
  expect(screen.getByRole("columnheader", { name: "签单情况" })).toBeVisible();
  fireEvent.click(link);
  expect(navigate).toHaveBeenCalledExactlyOnceWith("/projects/1/signing");
});

it.each([["PENDING", "待确认"], ["HISTORICAL", "历史未记录"], ["NOT_REQUIRED", "无需确认"]] as const)("distinguishes %s without inventing confirmed materials", async (state, label) => {
  get.mockResolvedValue({ data: { ...projectFixture, signing_summary: { ...signing, state, quote_id: null, quote_round: null, has_newer_quote: false, aidp_project_id: "", signing_file_id: null, signing_file_name: "", signing_confirmed_at: null } }, response: new Response() });
  render(<ProjectDetail id={1} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("tab", { name: "客户标识与签单" }));
  const region = screen.getByRole("region", { name: "客户标识与签单" });
  expect(within(region).getByText(label, { exact: true })).toBeVisible();
  if (state === "PENDING") expect(within(region).getByText(/当前报价待审核，尚无审核通过记录/)).toBeVisible();
  expect(within(region).queryByRole("link", { name: "预览凭证" })).not.toBeInTheDocument();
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

it("does not expose signing fields or source links without quotation read access", async () => {
  get.mockResolvedValue({ data: { ...projectFixture, signing_summary: null }, response: new Response() });
  render(<ProjectDetail id={1} manageAll={false} navigate={vi.fn()} />);
  fireEvent.click(await screen.findByRole("tab", { name: "客户标识与签单" }));
  const region = screen.getByRole("region", { name: "客户标识与签单" });
  expect(within(region).getByText("暂无报价查看权限，签单资料不可见。")).toBeVisible();
  expect(within(region).queryByText("AIDP项目ID")).not.toBeInTheDocument();
  expect(within(region).queryByRole("button", { name: "查看对应报价" })).not.toBeInTheDocument();
});
