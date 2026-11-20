import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { AppProviders } from "../../app/AppProviders";
import { ProjectRecruitmentPanel } from "./ProjectRecruitmentPanel";

const { list, options, detail } = vi.hoisted(() => ({ list: vi.fn(), options: vi.fn(), detail: vi.fn() }));
vi.mock("../recruitment/api", () => ({ recruitmentApi: { list, options, detail } }));
const record = { id: 4, version: 1, position_name: "标注员", headcount: 3, status: "PENDING_REVIEW", ownership_name: "项目甲", form: {}, snapshot: {}, capabilities: {}, events: [], deliveries: [] };
beforeEach(() => {
  vi.clearAllMocks();
  list.mockResolvedValue({ items: [record], total: 1 });
  options.mockResolvedValue({ capabilities: { can_submit: false } });
  detail.mockResolvedValue(record);
});
it("queries the project and opens its scoped detail without leaving the list", async () => {
  const navigate = vi.fn();
  render(<AppProviders><ProjectRecruitmentPanel projectId={12} navigate={navigate} /></AppProviders>);
  fireEvent.click(await screen.findByRole("button", { name: "查看详情" }));
  expect(navigate).toHaveBeenCalledWith("/projects/12/recruitment/4");
  expect(list).toHaveBeenCalledWith(expect.objectContaining({ project_id: 12, offset: 0 }), expect.any(AbortSignal));
  expect(detail).not.toHaveBeenCalled();
});
it("discards the previous project's late list response when switching projects", async () => {
  let complete!: (value: unknown) => void;
  const navigate = vi.fn();
  list.mockImplementation(({ project_id }: { project_id: number }) => project_id === 12 ? new Promise(resolve => { complete = resolve; }) : Promise.resolve({ items: [{ ...record, position_name: "项目乙岗位" }], total: 1 }));
  const view = render(<AppProviders><ProjectRecruitmentPanel projectId={12} navigate={navigate} /></AppProviders>);
  await waitFor(() => expect(list).toHaveBeenCalled());
  view.rerender(<AppProviders><ProjectRecruitmentPanel projectId={13} navigate={navigate} /></AppProviders>);
  await screen.findByText("项目乙岗位");
  complete({ items: [record], total: 1 });
  await waitFor(() => expect(screen.queryByText("标注员")).not.toBeInTheDocument());
});
