import { render, screen } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { ProjectMemberProgress } from "./ProjectMemberProgress";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get, POST: vi.fn(), PATCH: vi.fn() } }));
const ok = (data: unknown) => ({ data, response: new Response() });
const row = (id: number, status: string) => ({ id, label: `第 ${id} 批`, status, updated_at: "2026-12-01T00:00:00Z" });

beforeEach(() => vi.clearAllMocks());

it("labels acceptance progress with the same wording as the acceptance list and detail", async () => {
  get.mockResolvedValue(ok({ count: 2, items: [row(1, "NEEDS_CHANGES"), row(2, "ACCEPTED")] }));
  render(<ProjectMemberProgress projectId={12} section="acceptance" />);
  expect(await screen.findByText("待修改")).toBeInTheDocument();
  expect(screen.getByText("已通过")).toBeInTheDocument();
  expect(screen.queryByText("已退回")).not.toBeInTheDocument();
  expect(screen.queryByText("已生效")).not.toBeInTheDocument();
});

it("keeps recruitment and output progress on their own labels", async () => {
  get.mockResolvedValueOnce(ok({ count: 1, items: [row(1, "PENDING_REVIEW")] }));
  const { unmount } = render(<ProjectMemberProgress projectId={12} section="recruitment" />);
  expect(await screen.findByText("待审批")).toBeInTheDocument();
  unmount();
  get.mockResolvedValueOnce(ok({ count: 1, items: [row(1, "NEEDS_REVIEW")] }));
  render(<ProjectMemberProgress projectId={12} section="output" />);
  expect(await screen.findByText("待核对")).toBeInTheDocument();
});
