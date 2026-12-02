import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectRecruitment } from "./ProjectRecruitment";

const { get } = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../shared/api/client", () => ({ erpApi: { GET: get } }));

it("reads scoped history without offering a retry even for a stale retryable row", async () => {
  get.mockResolvedValue({ data: [{ demand_id: 7, headcount: 3, requirement_text: "历史需求", confirmed_count: 1, dispatch_status: "FAILED", can_retry: true }], response: new Response() });
  render(<AppProviders><ProjectRecruitment projectId={12} /></AppProviders>);
  expect(await screen.findByText("历史需求")).toBeInTheDocument();
  expect(get).toHaveBeenCalledWith("/api/v1/annotation-projects/projects/{project_id}/recruitment-demands", expect.objectContaining({ params: { path: { project_id: 12 } } }));
  expect(screen.getByText("失败")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /重\s*试|提报/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("columnheader", { name: "操作" })).not.toBeInTheDocument();
});
